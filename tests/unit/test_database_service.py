import json
import subprocess
from pathlib import Path

import pytest

from pyarch.config.manifest import create_manifest
from pyarch.config.models import DatabaseEngine
from pyarch.errors import PyArchError
from pyarch.services import database

DEFAULT_SERVICES = {
    "api": {"build": {"context": "."}},
    "db": {"image": "postgres:17-alpine"},
}


def create_database_project(tmp_path: Path) -> Path:
    project_root = tmp_path / "demo"
    project_root.mkdir()
    create_manifest(project_root, "demo", DatabaseEngine.POSTGRES)
    (project_root / ".env").touch()
    (project_root / "docker-compose.yml").touch()
    (project_root / "alembic.ini").touch()
    (project_root / "alembic" / "versions").mkdir(parents=True)
    (project_root / "alembic" / "env.py").touch()
    return project_root


def create_sqlite_project(tmp_path: Path) -> Path:
    project_root = tmp_path / "demo"
    project_root.mkdir()
    create_manifest(project_root, "demo", DatabaseEngine.SQLITE)
    (project_root / ".env").touch()
    (project_root / "alembic.ini").touch()
    (project_root / "alembic" / "versions").mkdir(parents=True)
    (project_root / "alembic" / "env.py").touch()
    return project_root


def stub_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(database, "ensure_docker_available", lambda: None)


def stub_no_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test if any Docker entry point is reached."""

    def forbid(*_args: object) -> None:
        raise AssertionError("SQLite projects must not use Docker")

    monkeypatch.setattr(database, "ensure_docker_available", forbid)
    monkeypatch.setattr(database, "compose_service_map", forbid)
    monkeypatch.setattr(database.subprocess, "run", forbid)


def stub_compose_services(
    monkeypatch: pytest.MonkeyPatch,
    services: dict[str, object] | None = None,
) -> None:
    monkeypatch.setattr(
        database,
        "compose_service_map",
        lambda _root: DEFAULT_SERVICES if services is None else services,
    )


def test_initialize_database_starts_only_db_and_creates_initial_revision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    calls: list[tuple[str, ...]] = []
    stub_docker(monkeypatch)
    stub_compose_services(monkeypatch)

    monkeypatch.setattr(
        database,
        "run_command",
        lambda *command, cwd: calls.append(command),
    )
    result = database.initialize_database(project_root)
    assert result.project_root == project_root
    assert result.engine is DatabaseEngine.POSTGRES
    assert result.schema_changed is True
    assert calls == [
        ("docker", "compose", "up", "-d", "--wait", "db"),
        (
            "uv",
            "run",
            "alembic",
            "revision",
            "--autogenerate",
            "-m",
            "db init",
        ),
        ("uv", "run", "alembic", "upgrade", "head"),
    ]


def test_upgrade_restarts_compose_without_creating_empty_revision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    calls: list[tuple[str, ...]] = []
    stub_docker(monkeypatch)
    stub_compose_services(monkeypatch)

    monkeypatch.setattr(
        database,
        "run_command",
        lambda *command, cwd: calls.append(command),
    )
    monkeypatch.setattr(database, "schema_changes_pending", lambda _root: False)

    result = database.upgrade_database("add task priority", project_root)
    assert result.project_root == project_root
    assert result.engine is DatabaseEngine.POSTGRES
    assert result.schema_changed is False
    assert calls == [
        ("docker", "compose", "stop", "api"),
        ("docker", "compose", "up", "-d", "--wait", "db"),
        ("docker", "compose", "up", "-d", "--build", "--wait", "api"),
    ]


def test_upgrade_restarts_compose_only_after_schema_change(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    calls: list[tuple[str, ...]] = []
    stub_docker(monkeypatch)
    stub_compose_services(monkeypatch)

    monkeypatch.setattr(
        database,
        "run_command",
        lambda *command, cwd: calls.append(command),
    )
    monkeypatch.setattr(database, "schema_changes_pending", lambda _root: True)

    result = database.upgrade_database("add task priority", project_root)
    assert result.project_root == project_root
    assert result.engine is DatabaseEngine.POSTGRES
    assert result.schema_changed is True
    assert calls == [
        ("docker", "compose", "stop", "api"),
        ("docker", "compose", "up", "-d", "--wait", "db"),
        (
            "uv",
            "run",
            "alembic",
            "revision",
            "--autogenerate",
            "-m",
            "add task priority",
        ),
        ("uv", "run", "alembic", "upgrade", "head"),
        ("docker", "compose", "up", "-d", "--build", "--wait", "api"),
    ]


def test_upgrade_restarts_api_and_keeps_original_error_when_alembic_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    calls: list[tuple[str, ...]] = []
    stub_docker(monkeypatch)
    stub_compose_services(monkeypatch)

    def fake_run_command(*command: str, cwd: Path) -> None:
        calls.append(command)
        if command[:3] == ("uv", "run", "alembic"):
            raise RuntimeError("alembic exploded")

    monkeypatch.setattr(database, "run_command", fake_run_command)
    monkeypatch.setattr(database, "schema_changes_pending", lambda _root: True)

    with pytest.raises(RuntimeError, match="alembic exploded"):
        database.upgrade_database("add task priority", project_root)

    assert calls[-1] == ("docker", "compose", "up", "-d", "--build", "--wait", "api")


def test_upgrade_failure_to_restart_api_does_not_mask_original_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    stub_docker(monkeypatch)
    stub_compose_services(monkeypatch)

    def fake_run_command(*command: str, cwd: Path) -> None:
        if command[:3] == ("uv", "run", "alembic"):
            raise RuntimeError("alembic exploded")
        if "--build" in command:
            raise RuntimeError("restart failed")

    monkeypatch.setattr(database, "run_command", fake_run_command)
    monkeypatch.setattr(database, "schema_changes_pending", lambda _root: True)

    with pytest.raises(RuntimeError, match="alembic exploded"):
        database.upgrade_database("add task priority", project_root)


def test_failed_postgres_upgrade_removes_the_revision_it_just_generated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    versions = project_root / "alembic" / "versions"
    older_revision = versions / "0001_older.py"
    older_revision.touch()
    stub_docker(monkeypatch)
    stub_compose_services(monkeypatch)

    def fake_run_command(*command: str, cwd: Path) -> None:
        if "revision" in command:
            (versions / "0002_new.py").touch()
        elif "upgrade" in command:
            raise RuntimeError("upgrade failed")

    monkeypatch.setattr(database, "run_command", fake_run_command)
    monkeypatch.setattr(database, "schema_changes_pending", lambda _root: True)

    with pytest.raises(RuntimeError, match="upgrade failed"):
        database.upgrade_database("add task priority", project_root)

    assert older_revision.exists()
    assert not (versions / "0002_new.py").exists()


def test_failed_sqlite_upgrade_keeps_the_revision_and_notes_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_sqlite_project(tmp_path)
    versions = project_root / "alembic" / "versions"
    new_revision = versions / "0002_new.py"

    def fake_run_command(*command: str, cwd: Path) -> None:
        if "revision" in command:
            new_revision.touch()
        elif "upgrade" in command:
            raise RuntimeError("upgrade failed")

    monkeypatch.setattr(database, "run_command", fake_run_command)
    monkeypatch.setattr(database, "schema_changes_pending", lambda _root: True)

    with pytest.raises(RuntimeError, match="upgrade failed") as excinfo:
        database.upgrade_database("add task priority", project_root)

    assert new_revision.exists()
    notes = "\n".join(excinfo.value.__notes__)
    assert str(new_revision) in notes
    assert "partially migrated" in notes


def test_initialize_database_detects_renamed_services(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    calls: list[tuple[str, ...]] = []
    stub_docker(monkeypatch)
    stub_compose_services(
        monkeypatch,
        {
            "backend": {"build": {"context": "."}},
            "postgres_db": {"image": "postgres:17"},
        },
    )

    monkeypatch.setattr(
        database,
        "run_command",
        lambda *command, cwd: calls.append(command),
    )

    database.initialize_database(project_root)

    assert calls[0] == ("docker", "compose", "up", "-d", "--wait", "postgres_db")


def test_upgrade_database_detects_registry_prefixed_postgres_image(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    calls: list[tuple[str, ...]] = []
    stub_docker(monkeypatch)
    stub_compose_services(
        monkeypatch,
        {
            "api": {"build": {"context": "."}},
            "db": {"image": "docker.io/library/postgres:17-alpine"},
        },
    )

    monkeypatch.setattr(
        database,
        "run_command",
        lambda *command, cwd: calls.append(command),
    )
    monkeypatch.setattr(database, "schema_changes_pending", lambda _root: False)

    database.upgrade_database("add task priority", project_root)

    assert calls == [
        ("docker", "compose", "stop", "api"),
        ("docker", "compose", "up", "-d", "--wait", "db"),
        ("docker", "compose", "up", "-d", "--build", "--wait", "api"),
    ]


def test_compose_service_map_parses_docker_compose_config_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    services = {"backend": {"build": {"context": "."}}}
    result = subprocess.CompletedProcess(
        args=("docker", "compose", "config", "--format", "json"),
        returncode=0,
        stdout=json.dumps({"name": "demo", "services": services}),
        stderr="",
    )
    monkeypatch.setattr(database.subprocess, "run", lambda *args, **kwargs: result)

    assert database.compose_service_map(tmp_path) == services


def test_compose_service_map_reports_docker_compose_config_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = subprocess.CompletedProcess(
        args=("docker", "compose", "config", "--format", "json"),
        returncode=15,
        stdout="",
        stderr="no configuration file provided: not found",
    )
    monkeypatch.setattr(database.subprocess, "run", lambda *args, **kwargs: result)

    with pytest.raises(PyArchError, match="no configuration file provided"):
        database.compose_service_map(tmp_path)


def test_manifest_compose_override_wins_over_detection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    manifest_path = project_root / "pyarch.toml"
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8")
        + '[compose]\napi_service = "worker"\ndb_service = "db"\n',
        encoding="utf-8",
    )
    calls: list[tuple[str, ...]] = []
    stub_docker(monkeypatch)
    stub_compose_services(
        monkeypatch,
        {
            "api": {"build": {"context": "."}},
            "worker": {"build": {"context": "./worker"}},
            "db": {"image": "postgres:17"},
        },
    )

    monkeypatch.setattr(
        database,
        "run_command",
        lambda *command, cwd: calls.append(command),
    )
    monkeypatch.setattr(database, "schema_changes_pending", lambda _root: False)

    database.upgrade_database("add task priority", project_root)

    assert calls == [
        ("docker", "compose", "stop", "worker"),
        ("docker", "compose", "up", "-d", "--wait", "db"),
        ("docker", "compose", "up", "-d", "--build", "--wait", "worker"),
    ]


def test_ambiguous_services_require_compose_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    stub_compose_services(
        monkeypatch,
        {
            "api": {"build": {"context": "."}},
            "db": {"image": "postgres:17"},
            "replica": {"image": "postgres:17"},
        },
    )

    with pytest.raises(PyArchError, match=r'\[compose\] db_service = "<name>"'):
        database.resolve_compose_services(project_root)
    with pytest.raises(PyArchError, match="replica"):
        database.resolve_compose_services(project_root)


def test_missing_services_require_compose_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    stub_compose_services(monkeypatch, {"cache": {"image": "redis:7"}})

    with pytest.raises(PyArchError, match=r'\[compose\] api_service = "<name>"'):
        database.resolve_compose_services(project_root)


def test_unknown_compose_override_lists_available_services(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    manifest_path = project_root / "pyarch.toml"
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8")
        + '[compose]\napi_service = "webapp"\n',
        encoding="utf-8",
    )
    stub_compose_services(
        monkeypatch,
        {"api": {"build": {"context": "."}}, "db": {"image": "postgres:17"}},
    )

    with pytest.raises(PyArchError, match="webapp.*available services: api, db"):
        database.resolve_compose_services(project_root)


def test_schema_changes_pending_uses_alembic_marker_not_windows_exit_code(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = subprocess.CompletedProcess(
        args=("uv", "run", "alembic", "check"),
        returncode=4294967295,
        stderr="FAILED: New upgrade operations detected: [('add_table', 'tasks')]",
        stdout="",
    )
    monkeypatch.setattr(database.subprocess, "run", lambda *args, **kwargs: result)

    assert database.schema_changes_pending(tmp_path) is True


def test_schema_changes_pending_reports_an_actual_alembic_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = subprocess.CompletedProcess(
        args=("uv", "run", "alembic", "check"),
        returncode=255,
        stderr="ERROR: invalid database URL",
        stdout="",
    )
    monkeypatch.setattr(database.subprocess, "run", lambda *args, **kwargs: result)

    with pytest.raises(PyArchError, match="invalid database URL"):
        database.schema_changes_pending(tmp_path)


def test_sqlite_initialize_runs_alembic_without_docker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_sqlite_project(tmp_path)
    calls: list[tuple[str, ...]] = []

    stub_no_docker(monkeypatch)
    monkeypatch.setattr(
        database,
        "run_command",
        lambda *command, cwd: calls.append(command),
    )

    result = database.initialize_database(project_root)

    assert result.project_root == project_root
    assert result.engine is DatabaseEngine.SQLITE
    assert result.app_package == "app"
    assert result.schema_changed is True
    assert calls == [
        (
            "uv",
            "run",
            "alembic",
            "revision",
            "--autogenerate",
            "-m",
            "db init",
        ),
        ("uv", "run", "alembic", "upgrade", "head"),
    ]


def test_sqlite_upgrade_creates_and_applies_revision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_sqlite_project(tmp_path)
    calls: list[tuple[str, ...]] = []

    stub_no_docker(monkeypatch)
    monkeypatch.setattr(database, "run_command", lambda *c, cwd: calls.append(c))
    monkeypatch.setattr(database, "schema_changes_pending", lambda _root: True)

    result = database.upgrade_database("add task priority", project_root)

    assert result.engine is DatabaseEngine.SQLITE
    assert result.schema_changed is True
    assert calls == [
        (
            "uv",
            "run",
            "alembic",
            "revision",
            "--autogenerate",
            "-m",
            "add task priority",
        ),
        ("uv", "run", "alembic", "upgrade", "head"),
    ]


def test_sqlite_upgrade_without_changes_creates_no_revision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_sqlite_project(tmp_path)
    calls: list[tuple[str, ...]] = []

    stub_no_docker(monkeypatch)
    monkeypatch.setattr(database, "run_command", lambda *c, cwd: calls.append(c))
    monkeypatch.setattr(database, "schema_changes_pending", lambda _root: False)

    result = database.upgrade_database("add task priority", project_root)

    assert result.schema_changed is False
    assert calls == []


def test_sqlite_initialize_rejects_existing_revisions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_sqlite_project(tmp_path)
    (project_root / "alembic" / "versions" / "existing.py").touch()

    with pytest.raises(PyArchError, match="already has Alembic revisions"):
        database.initialize_database(project_root)


def test_ensure_docker_available_reports_missing_binary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(database.shutil, "which", lambda _name: None)
    monkeypatch.setattr(
        database.subprocess,
        "run",
        lambda *args, **kwargs: calls.append(args[0]),
    )

    with pytest.raises(PyArchError, match="not installed or not on PATH"):
        database.ensure_docker_available()

    assert calls == []


def test_ensure_docker_available_reports_stopped_daemon(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = subprocess.CompletedProcess(
        args=("docker", "info"),
        returncode=1,
        stdout="",
        stderr="Cannot connect to the Docker daemon",
    )
    monkeypatch.setattr(database.shutil, "which", lambda _name: tmp_path / "docker")
    monkeypatch.setattr(database.subprocess, "run", lambda *args, **kwargs: result)

    with pytest.raises(PyArchError, match="Docker is not running"):
        database.ensure_docker_available()


def test_ensure_docker_available_passes_when_daemon_answers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = subprocess.CompletedProcess(
        args=("docker", "info"), returncode=0, stdout="Server Version: 27", stderr=""
    )
    monkeypatch.setattr(database.shutil, "which", lambda _name: tmp_path / "docker")
    monkeypatch.setattr(database.subprocess, "run", lambda *args, **kwargs: result)

    database.ensure_docker_available()


def test_postgres_upgrade_without_docker_binary_runs_no_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = create_database_project(tmp_path)
    calls: list[tuple[str, ...]] = []
    stub_compose_services(monkeypatch)

    monkeypatch.setattr(
        database,
        "run_command",
        lambda *command, cwd: calls.append(command),
    )
    monkeypatch.setattr(
        database, "ensure_docker_available", _raise_docker_not_installed
    )

    with pytest.raises(PyArchError, match="Docker is not installed"):
        database.upgrade_database("add task priority", project_root)

    assert calls == []


def _raise_docker_not_installed() -> None:
    raise PyArchError("Docker is not installed or not on PATH")


def test_initialize_rejects_existing_revisions(tmp_path: Path) -> None:
    project_root = create_database_project(tmp_path)
    (project_root / "alembic" / "versions" / "existing.py").touch()

    with pytest.raises(PyArchError, match="already has Alembic revisions"):
        database.initialize_database(project_root)


def test_validate_database_project_returns_migrations_path(tmp_path: Path) -> None:
    project_root = create_database_project(tmp_path)

    root, migrations_path, manifest = database.validate_database_project(project_root)

    assert (root, migrations_path) == (project_root, project_root / "alembic")
    assert manifest.database.engine is DatabaseEngine.POSTGRES


def test_sqlite_project_requires_no_compose_file(tmp_path: Path) -> None:
    project_root = tmp_path / "demo"
    project_root.mkdir()
    create_manifest(project_root, "demo", DatabaseEngine.SQLITE)
    (project_root / ".env").touch()
    (project_root / "alembic.ini").touch()
    (project_root / "alembic" / "versions").mkdir(parents=True)
    (project_root / "alembic" / "env.py").touch()

    root, migrations_path, manifest = database.validate_database_project(project_root)

    assert (root, migrations_path) == (project_root, project_root / "alembic")
    assert manifest.database.engine is DatabaseEngine.SQLITE


def test_sqlite_project_lists_only_its_own_required_files(tmp_path: Path) -> None:
    project_root = tmp_path / "demo"
    project_root.mkdir()
    create_manifest(project_root, "demo", DatabaseEngine.SQLITE)

    with pytest.raises(PyArchError) as error:
        database.validate_database_project(project_root)

    message = str(error.value)
    assert ".env" in message
    assert "docker-compose.yml" not in message


def test_postgres_project_requires_compose_file(tmp_path: Path) -> None:
    project_root = create_database_project(tmp_path)
    (project_root / "docker-compose.yml").unlink()

    with pytest.raises(PyArchError, match="docker-compose.yml"):
        database.validate_database_project(project_root)


def test_validate_database_project_requires_migrations_path(tmp_path: Path) -> None:
    project_root = create_database_project(tmp_path)
    manifest_path = project_root / "pyarch.toml"
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8").replace(
            'migrations = "alembic"\n', ""
        ),
        encoding="utf-8",
    )

    with pytest.raises(PyArchError, match="migrations"):
        database.validate_database_project(project_root)


@pytest.mark.parametrize("message", ("", "   "))
def test_upgrade_rejects_blank_migration_message(message: str) -> None:
    with pytest.raises(PyArchError, match="cannot be empty"):
        database.validate_migration_message(message)
