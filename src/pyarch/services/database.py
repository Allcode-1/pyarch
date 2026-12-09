import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pyarch.config.manifest import find_project_root, load_manifest
from pyarch.config.models import ComposeServices, DatabaseEngine, ProjectManifest
from pyarch.generators.common.commands import run_command


@dataclass(frozen=True, slots=True)
class DatabaseResult:
    """Outcome of a database lifecycle command, enough for the CLI to report it."""

    project_root: Path
    engine: DatabaseEngine
    app_package: str
    schema_changed: bool = True


def ensure_docker_available() -> None:
    """Fail early with an actionable error when Docker cannot serve the command."""

    if shutil.which("docker") is None:
        raise ValueError(
            "Docker is not installed or not on PATH; install Docker Desktop "
            "(or Docker Engine) to run database commands"
        )
    result = subprocess.run(
        ("docker", "info"),
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise ValueError("Docker is not running; start Docker Desktop and retry")


def compose_service_map(project_root: Path) -> dict[str, Any]:
    """Return the rendered Compose services keyed by service name."""

    result = subprocess.run(
        ("docker", "compose", "config", "--format", "json"),
        cwd=project_root,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        details = (result.stderr or result.stdout or "").strip()
        raise ValueError(f"docker compose config failed: {details}")
    try:
        config = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"docker compose config returned invalid JSON: {error}"
        ) from error
    services = config.get("services")
    return services if isinstance(services, dict) else {}


def resolve_compose_services(project_root: Path) -> tuple[str, str]:
    """Resolve the (api, db) Compose service names for the project."""

    services = compose_service_map(project_root)
    compose = load_manifest(project_root).compose
    return (
        resolve_service_role(services, compose, "api"),
        resolve_service_role(services, compose, "db"),
    )


def resolve_db_service(project_root: Path) -> str:
    """Resolve only the database Compose service name for the project."""

    services = compose_service_map(project_root)
    return resolve_service_role(services, load_manifest(project_root).compose, "db")


def resolve_service_role(
    services: dict[str, Any],
    compose: ComposeServices,
    role: str,
) -> str:
    override = getattr(compose, role)
    if override is not None:
        if override not in services:
            available = ", ".join(sorted(services)) or "none"
            raise ValueError(
                f'[compose] {role}_service = "{override}" is not a Compose '
                f"service; available services: {available}"
            )
        return override

    candidates = _role_candidates(services, role)
    if len(candidates) == 1:
        return candidates[0]

    if candidates:
        found = f"found several candidates: {', '.join(candidates)}"
    else:
        available = ", ".join(sorted(services)) or "none"
        found = f"found no candidate among services: {available}"
    raise ValueError(
        f"Cannot detect the {role} Compose service ({found}); set "
        f'[compose] {role}_service = "<name>" in pyarch.toml'
    )


def _role_candidates(services: dict[str, Any], role: str) -> list[str]:
    if role == "api":
        return sorted(
            name
            for name, config in services.items()
            if isinstance(config, dict) and config.get("build") is not None
        )
    return sorted(
        name
        for name, config in services.items()
        if isinstance(config, dict) and _is_postgres_image(config.get("image"))
    )


def _is_postgres_image(image: Any) -> bool:
    if not isinstance(image, str):
        return False
    # Ignore a registry/repository prefix such as "docker.io/library/".
    return image.rsplit("/", 1)[-1].startswith("postgres")


def initialize_database(start: Path | None = None) -> DatabaseResult:
    """Create and apply the initial Alembic revision for the project."""

    project_root, migrations_path, manifest = validate_database_project(start)
    versions_path = migrations_path / "versions"
    if any(versions_path.glob("*.py")):
        raise FileExistsError(
            "The project already has Alembic revisions; use 'pyarch db upgrade' instead"
        )

    if manifest.database.engine is DatabaseEngine.POSTGRES:
        ensure_docker_available()
        db_service = resolve_db_service(project_root)
        run_command(
            "docker", "compose", "up", "-d", "--wait", db_service, cwd=project_root
        )

    autogenerate_and_apply(project_root, "db init")
    return _result(project_root, manifest)


def upgrade_database(message: str, start: Path | None = None) -> DatabaseResult:
    """Generate and apply a schema revision for the project database."""

    project_root, _migrations_path, manifest = validate_database_project(start)
    normalized_message = validate_migration_message(message)

    if manifest.database.engine is DatabaseEngine.SQLITE:
        return upgrade_sqlite_database(project_root, manifest, normalized_message)
    return upgrade_postgres_database(project_root, manifest, normalized_message)


def upgrade_sqlite_database(
    project_root: Path,
    manifest: ProjectManifest,
    message: str,
) -> DatabaseResult:
    """Generate and apply a schema revision against the SQLite file database."""

    if not schema_changes_pending(project_root):
        return _result(project_root, manifest, schema_changed=False)

    autogenerate_and_apply(project_root, message)
    return _result(project_root, manifest)


def upgrade_postgres_database(
    project_root: Path,
    manifest: ProjectManifest,
    message: str,
) -> DatabaseResult:
    """Generate and apply a schema revision, restarting only the Compose API service."""

    ensure_docker_available()
    api_service, db_service = resolve_compose_services(project_root)

    run_command("docker", "compose", "stop", api_service, cwd=project_root)
    run_command("docker", "compose", "up", "-d", "--wait", db_service, cwd=project_root)
    schema_changed = schema_changes_pending(project_root)
    if schema_changed:
        autogenerate_and_apply(project_root, message)
    start_api_service(project_root, api_service)
    return _result(project_root, manifest, schema_changed=schema_changed)


def autogenerate_and_apply(project_root: Path, message: str) -> None:
    run_command(
        "uv",
        "run",
        "alembic",
        "revision",
        "--autogenerate",
        "-m",
        message,
        cwd=project_root,
    )
    run_command("uv", "run", "alembic", "upgrade", "head", cwd=project_root)


def _result(
    project_root: Path,
    manifest: ProjectManifest,
    *,
    schema_changed: bool = True,
) -> DatabaseResult:
    return DatabaseResult(
        project_root=project_root,
        engine=manifest.database.engine,
        app_package=manifest.paths.application,
        schema_changed=schema_changed,
    )


def start_api_service(project_root: Path, api_service: str) -> None:
    run_command(
        "docker",
        "compose",
        "up",
        "-d",
        "--build",
        # Return only once the API passes its healthcheck, so it is usable.
        "--wait",
        api_service,
        cwd=project_root,
    )


def validate_database_project(
    start: Path | None = None,
) -> tuple[Path, Path, ProjectManifest]:
    project_root = find_project_root(start)
    manifest = load_manifest(project_root)

    if manifest.paths.migrations is None:
        raise ValueError(
            "The project manifest does not define a migrations directory "
            "([paths] migrations in pyarch.toml); database commands cannot run"
        )

    migrations_path = project_root / manifest.paths.migrations
    required_paths = [
        project_root / ".env",
        # alembic.ini always lives at the project root.
        project_root / "alembic.ini",
        migrations_path / "env.py",
        migrations_path / "versions",
    ]
    if manifest.database.engine is DatabaseEngine.POSTGRES:
        # Compose files back the Postgres containers the commands drive.
        required_paths.insert(1, project_root / "docker-compose.yml")
    missing_paths = [path.name for path in required_paths if not path.exists()]
    if missing_paths:
        raise FileNotFoundError(
            "Database project setup is incomplete; missing: " + ", ".join(missing_paths)
        )

    return project_root, migrations_path, manifest


def schema_changes_pending(project_root: Path) -> bool:
    command = ("uv", "run", "alembic", "check")
    result = subprocess.run(
        command,
        cwd=project_root,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return False

    output = "\n".join(part for part in (result.stdout, result.stderr) if part)
    if "New upgrade operations detected" in output:
        return True

    details = output.strip() or f"exit status {result.returncode}"
    raise ValueError(f"Alembic check failed: {details}")


def validate_migration_message(message: str) -> str:
    normalized_message = message.strip()
    if not normalized_message:
        raise ValueError("Migration message cannot be empty")
    return normalized_message
