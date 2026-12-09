from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from pyarch import __version__
from pyarch.cli import init as init_module
from pyarch.cli.app import app
from pyarch.config.models import DatabaseEngine

runner = CliRunner()


@pytest.fixture
def interactive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(init_module, "stdin_is_interactive", lambda: True)


@pytest.fixture
def captured_calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def fake_create_project(
        project_name: str,
        database: DatabaseEngine = DatabaseEngine.POSTGRES,
        **kwargs: Any,
    ) -> Path:
        calls.append({"project_name": project_name, "database": database, **kwargs})
        return Path.cwd() / project_name

    monkeypatch.setattr(init_module, "create_project", fake_create_project)
    return calls


def test_version_flag_prints_version() -> None:
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert "pyarch " in result.stdout


def test_version_short_flag_prints_version() -> None:
    result = runner.invoke(app, ["-V"])

    assert result.exit_code == 0
    assert result.stdout.strip() == f"pyarch {__version__}"


def test_bare_invocation_shows_help() -> None:
    result = runner.invoke(app, [])

    assert result.exit_code != 0
    assert "Usage" in result.stdout


def test_missing_name_without_tty_aborts(captured_calls: list[dict[str, Any]]) -> None:
    result = runner.invoke(app, ["init"], input="")

    assert result.exit_code == 1
    assert "Missing project name" in result.stdout
    assert captured_calls == []


def test_non_interactive_init_uses_defaults(
    captured_calls: list[dict[str, Any]],
) -> None:
    result = runner.invoke(app, ["init", "my_project"])

    assert result.exit_code == 0
    assert "Project created" in result.stdout
    assert captured_calls[0]["project_name"] == "my_project"
    assert captured_calls[0]["database"] is DatabaseEngine.POSTGRES
    assert "docker compose up -d" in result.stdout


def test_sqlite_next_steps_use_uvicorn(
    captured_calls: list[dict[str, Any]],
) -> None:
    result = runner.invoke(
        app, ["init", "my_project", "-d", "sqlite", "--app-dir", "svc"]
    )

    assert result.exit_code == 0
    assert captured_calls[0]["database"] is DatabaseEngine.SQLITE
    assert "uv run uvicorn svc.main:app --reload" in result.stdout
    assert "docker compose up -d" not in result.stdout


@pytest.mark.usefixtures("interactive")
def test_interactive_prompts_for_name_and_database(
    captured_calls: list[dict[str, Any]],
) -> None:
    result = runner.invoke(app, ["init"], input="shop_api\nsqlite\n")

    assert result.exit_code == 0
    assert "Project created" in result.stdout
    assert captured_calls[0]["project_name"] == "shop_api"
    assert captured_calls[0]["database"] is DatabaseEngine.SQLITE


@pytest.mark.usefixtures("interactive")
def test_interactive_database_default_postgres(
    captured_calls: list[dict[str, Any]],
) -> None:
    result = runner.invoke(app, ["init"], input="shop_api\n\n")

    assert result.exit_code == 0
    assert captured_calls[0]["project_name"] == "shop_api"
    assert captured_calls[0]["database"] is DatabaseEngine.POSTGRES


@pytest.mark.usefixtures("interactive")
def test_interactive_unknown_database_asks_again(
    captured_calls: list[dict[str, Any]],
) -> None:
    result = runner.invoke(app, ["init"], input="shop_api\nmysql\nSQLite\n")

    assert result.exit_code == 0
    assert captured_calls[0]["database"] is DatabaseEngine.SQLITE


@pytest.mark.usefixtures("interactive")
def test_interactive_explicit_database_skips_prompt(
    captured_calls: list[dict[str, Any]],
) -> None:
    result = runner.invoke(app, ["init", "-d", "sqlite"], input="shop_api\n")

    assert result.exit_code == 0
    assert captured_calls[0]["project_name"] == "shop_api"
    assert captured_calls[0]["database"] is DatabaseEngine.SQLITE
