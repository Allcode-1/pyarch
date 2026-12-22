from pathlib import Path

import pytest
from typer.testing import CliRunner

from pyarch.cli import db
from pyarch.cli.app import app
from pyarch.config.models import DatabaseEngine
from pyarch.errors import PyArchError
from pyarch.services.database import DatabaseResult

runner = CliRunner()


def postgres_result(tmp_path: Path, *, schema_changed: bool = True) -> DatabaseResult:
    return DatabaseResult(
        project_root=tmp_path,
        engine=DatabaseEngine.POSTGRES,
        app_package="app",
        schema_changed=schema_changed,
    )


def sqlite_result(tmp_path: Path, *, schema_changed: bool = True) -> DatabaseResult:
    return DatabaseResult(
        project_root=tmp_path,
        engine=DatabaseEngine.SQLITE,
        app_package="app",
        schema_changed=schema_changed,
    )


def test_db_init_calls_database_service(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(db, "initialize_database", lambda: postgres_result(tmp_path))

    result = runner.invoke(app, ["db", "init"])

    assert result.exit_code == 0
    assert "Database initialized" in result.stdout
    assert "not started" in result.stdout
    assert "docker compose up -d" in result.stdout
    assert "http://localhost:8000/docs" in result.stdout


def test_db_init_sqlite_next_steps(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(db, "initialize_database", lambda: sqlite_result(tmp_path))

    result = runner.invoke(app, ["db", "init"])

    assert result.exit_code == 0
    assert "Database initialized" in result.stdout
    assert "uv run uvicorn app.main:app --reload" in result.stdout
    assert "docker compose" not in result.stdout


def test_db_upgrade_prompts_for_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    received: list[str] = []

    def upgrade(message: str) -> DatabaseResult:
        received.append(message)
        return postgres_result(tmp_path)

    monkeypatch.setattr(db, "upgrade_database", upgrade)

    result = runner.invoke(app, ["db", "upgrade"], input="add priority\n")

    assert result.exit_code == 0
    assert received == ["add priority"]
    assert "API service restarted" in result.stdout


def test_db_upgrade_accepts_message_option(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    received: list[str] = []

    def upgrade(message: str) -> DatabaseResult:
        received.append(message)
        return postgres_result(tmp_path, schema_changed=False)

    monkeypatch.setattr(db, "upgrade_database", upgrade)

    result = runner.invoke(app, ["db", "upgrade", "-m", "add priority"])

    assert result.exit_code == 0
    assert received == ["add priority"]
    assert "without a migration" in result.stdout


def test_db_upgrade_sqlite_messages(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        db, "upgrade_database", lambda _message: sqlite_result(tmp_path)
    )

    result = runner.invoke(app, ["db", "upgrade", "-m", "add priority"])

    assert result.exit_code == 0
    assert "Database upgraded" in result.stdout
    assert "restarted" not in result.stdout


def test_db_upgrade_sqlite_without_changes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        db,
        "upgrade_database",
        lambda _message: sqlite_result(tmp_path, schema_changed=False),
    )

    result = runner.invoke(app, ["db", "upgrade", "-m", "add priority"])

    assert result.exit_code == 0
    assert "No schema changes detected" in result.stdout
    assert "restart" not in result.stdout.lower()


def test_db_init_reports_docker_error_without_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail() -> DatabaseResult:
        raise PyArchError(
            "Docker is not installed or not on PATH; install Docker Desktop "
            "(or Docker Engine) to run database commands"
        )

    monkeypatch.setattr(db, "initialize_database", fail)

    result = runner.invoke(app, ["db", "init"])

    assert result.exit_code == 1
    assert "Error: Docker is not installed or not on PATH" in result.stdout
    assert "Traceback" not in result.stdout
