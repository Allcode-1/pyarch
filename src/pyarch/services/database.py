import json
import subprocess
from pathlib import Path
from typing import Any

from pyarch.config.manifest import find_project_root, load_manifest
from pyarch.config.models import ComposeServices, DatabaseEngine
from pyarch.generators.common.commands import run_command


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


def initialize_database(start: Path | None = None) -> Path:
    """Create and apply the initial Alembic revision for a PostgreSQL project."""

    project_root, migrations_path = validate_database_project(start)
    versions_path = migrations_path / "versions"
    if any(versions_path.glob("*.py")):
        raise FileExistsError(
            "The project already has Alembic revisions; use 'pyarch db upgrade' instead"
        )

    db_service = resolve_db_service(project_root)
    run_command("docker", "compose", "up", "-d", "--wait", db_service, cwd=project_root)
    run_command(
        "uv",
        "run",
        "alembic",
        "revision",
        "--autogenerate",
        "-m",
        "db init",
        cwd=project_root,
    )
    run_command("uv", "run", "alembic", "upgrade", "head", cwd=project_root)
    return project_root


def upgrade_database(message: str, start: Path | None = None) -> tuple[Path, bool]:
    """Generate and apply a schema revision, restarting only the Compose API service."""

    project_root, _migrations_path = validate_database_project(start)
    normalized_message = validate_migration_message(message)
    api_service, db_service = resolve_compose_services(project_root)

    run_command("docker", "compose", "stop", api_service, cwd=project_root)
    run_command("docker", "compose", "up", "-d", "--wait", db_service, cwd=project_root)
    if not schema_changes_pending(project_root):
        start_api_service(project_root, api_service)
        return project_root, False

    run_command(
        "uv",
        "run",
        "alembic",
        "revision",
        "--autogenerate",
        "-m",
        normalized_message,
        cwd=project_root,
    )
    run_command("uv", "run", "alembic", "upgrade", "head", cwd=project_root)
    start_api_service(project_root, api_service)
    return project_root, True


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


def validate_database_project(start: Path | None = None) -> tuple[Path, Path]:
    project_root = find_project_root(start)
    manifest = load_manifest(project_root)

    if manifest.database.engine is not DatabaseEngine.POSTGRES:
        raise NotImplementedError(
            "Database lifecycle commands currently support PostgreSQL projects only"
        )

    if manifest.paths.migrations is None:
        raise ValueError(
            "The project manifest does not define a migrations directory "
            "([paths] migrations in pyarch.toml); database commands cannot run"
        )

    migrations_path = project_root / manifest.paths.migrations
    required_paths = (
        project_root / ".env",
        project_root / "docker-compose.yml",
        # alembic.ini always lives at the project root.
        project_root / "alembic.ini",
        migrations_path / "env.py",
        migrations_path / "versions",
    )
    missing_paths = [path.name for path in required_paths if not path.exists()]
    if missing_paths:
        raise FileNotFoundError(
            "Database project setup is incomplete; missing: " + ", ".join(missing_paths)
        )

    return project_root, migrations_path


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
