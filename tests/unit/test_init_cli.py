from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from prompt_fakes import CANCEL, FakePrompts, install_fake_prompts
from typer.testing import CliRunner

from pyarch import __version__
from pyarch.cli import init as init_module
from pyarch.cli.app import app
from pyarch.config.models import (
    Architecture,
    DatabaseAccess,
    DatabaseEngine,
    ProjectPaths,
)
from pyarch.errors import PyArchError

runner = CliRunner()


@pytest.fixture
def fake_prompts(monkeypatch: pytest.MonkeyPatch) -> FakePrompts:
    return install_fake_prompts(monkeypatch)


@dataclass
class Calls:
    create: list[dict[str, Any]] = field(default_factory=list)
    integrations: list[str] = field(default_factory=list)
    fail_integration: str | None = None


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Calls:
    monkeypatch.chdir(tmp_path)
    recorded = Calls()

    def fake_create_project(
        project_name: str,
        database: DatabaseEngine = DatabaseEngine.POSTGRES,
        **kwargs: Any,
    ) -> Path:
        recorded.create.append(
            {"project_name": project_name, "database": database, **kwargs}
        )
        project_dir = tmp_path / project_name
        project_dir.mkdir()
        return project_dir

    def fake_add_integration(name: str, start: Path | None = None) -> None:
        if name == recorded.fail_integration:
            raise PyArchError(f"cannot add {name}")
        assert start == tmp_path / recorded.create[0]["project_name"]
        recorded.integrations.append(name)

    monkeypatch.setattr(init_module, "create_project", fake_create_project)
    monkeypatch.setattr(init_module, "add_integration", fake_add_integration)
    return recorded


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


def test_missing_name_without_tty_aborts(calls: Calls) -> None:
    result = runner.invoke(app, ["init"], input="")

    assert result.exit_code == 1
    assert "Missing project name" in result.stdout
    assert calls.create == []


def test_non_interactive_init_uses_defaults(calls: Calls) -> None:
    result = runner.invoke(app, ["init", "my_project"])

    assert result.exit_code == 0
    assert "Project created" in result.stdout
    assert calls.create == [
        {
            "project_name": "my_project",
            "database": DatabaseEngine.POSTGRES,
            "access": DatabaseAccess.ASYNC,
            "architecture": Architecture.LAYERED,
            "paths": ProjectPaths(),
        }
    ]
    assert calls.integrations == []
    assert "async access" in " ".join(result.stdout.split())
    assert "docker compose up -d" in result.stdout


def test_sqlite_next_steps_use_uvicorn(calls: Calls) -> None:
    result = runner.invoke(
        app, ["init", "my_project", "-d", "sqlite", "--app-dir", "svc"]
    )

    assert result.exit_code == 0
    assert calls.create[0]["database"] is DatabaseEngine.SQLITE
    assert calls.create[0]["paths"] == ProjectPaths(application="svc")
    assert "uv run uvicorn svc.main:app --reload" in result.stdout
    assert "docker compose up -d" not in result.stdout


@pytest.mark.parametrize("flag", ["sync", "SYNC"])
def test_access_flag_is_case_insensitive(calls: Calls, flag: str) -> None:
    result = runner.invoke(app, ["init", "my_project", "--access", flag])

    assert result.exit_code == 0
    assert calls.create[0]["access"] is DatabaseAccess.SYNC


def test_access_short_flag(calls: Calls) -> None:
    result = runner.invoke(app, ["init", "my_project", "-a", "async"])

    assert result.exit_code == 0
    assert calls.create[0]["access"] is DatabaseAccess.ASYNC


def test_invalid_access_is_rejected(calls: Calls) -> None:
    result = runner.invoke(app, ["init", "my_project", "-a", "turbo"])

    assert result.exit_code != 0
    assert calls.create == []


def test_integration_flags_are_applied_in_order(calls: Calls) -> None:
    result = runner.invoke(
        app,
        ["init", "my_project", "-i", "redis", "--integration", "auth", "-i", "redis"],
    )

    assert result.exit_code == 0, result.output
    assert calls.integrations == ["redis", "auth"]
    assert "integrations: redis, auth" in result.stdout


def test_unknown_integration_aborts_before_creating(calls: Calls) -> None:
    result = runner.invoke(app, ["init", "my_project", "-i", "kafka"])

    assert result.exit_code == 1
    assert "Unknown integration" in result.stdout
    assert "auth" in result.stdout
    assert calls.create == []


def test_failed_integration_removes_the_project(calls: Calls, tmp_path: Path) -> None:
    calls.fail_integration = "redis"

    result = runner.invoke(app, ["init", "my_project", "-i", "auth", "-i", "redis"])

    assert result.exit_code == 1
    assert "cannot add redis" in result.stdout
    assert calls.integrations == ["auth"]
    assert not (tmp_path / "my_project").exists()
    assert "Project created" not in result.stdout


def test_sqlite_with_redis_suggests_starting_redis(calls: Calls) -> None:
    result = runner.invoke(app, ["init", "my_project", "-d", "sqlite", "-i", "redis"])

    assert result.exit_code == 0, result.output
    assert "docker run -d -p 6379:6379" in result.stdout


def test_yes_flag_skips_prompts_even_on_tty(
    calls: Calls, fake_prompts: FakePrompts
) -> None:
    result = runner.invoke(app, ["init", "my_project", "-y"])

    assert result.exit_code == 0
    assert fake_prompts.asked == []
    assert calls.create[0]["access"] is DatabaseAccess.ASYNC
    assert calls.create[0]["database"] is DatabaseEngine.POSTGRES


def test_yes_flag_still_requires_a_name(
    calls: Calls, fake_prompts: FakePrompts
) -> None:
    result = runner.invoke(app, ["init", "-y"])

    assert result.exit_code == 1
    assert "Missing project name" in result.stdout
    assert fake_prompts.asked == []


def test_non_tty_never_prompts(calls: Calls, fake_prompts: FakePrompts) -> None:
    fake_prompts.interactive = False

    result = runner.invoke(app, ["init", "my_project"])

    assert result.exit_code == 0
    assert fake_prompts.asked == []


def test_interactive_asks_everything_in_order(
    calls: Calls, fake_prompts: FakePrompts
) -> None:
    fake_prompts.answer("Project name", "shop_api")
    fake_prompts.answer("Architecture", Architecture.LAYERED)
    fake_prompts.answer("Database", DatabaseEngine.SQLITE)
    fake_prompts.answer("Database access", DatabaseAccess.SYNC)
    fake_prompts.answer("Add auth?", True)
    fake_prompts.answer("Add redis?", False)
    fake_prompts.answer("Rename default folders?", False)

    result = runner.invoke(app, ["init"])

    assert result.exit_code == 0, result.output
    assert fake_prompts.asked == [
        "Project name",
        "Architecture",
        "Database",
        "Database access",
        "Add auth?",
        "Add redis?",
        "Rename default folders?",
    ]
    assert calls.create == [
        {
            "project_name": "shop_api",
            "database": DatabaseEngine.SQLITE,
            "access": DatabaseAccess.SYNC,
            "architecture": Architecture.LAYERED,
            "paths": ProjectPaths(),
        }
    ]
    assert calls.integrations == ["auth"]


def test_interactive_defaults_and_choices(
    calls: Calls, fake_prompts: FakePrompts
) -> None:
    fake_prompts.answer("Project name", "shop_api")
    fake_prompts.answer("Architecture", Architecture.LAYERED)
    fake_prompts.answer("Database", DatabaseEngine.POSTGRES)
    fake_prompts.answer("Database access", DatabaseAccess.ASYNC)
    fake_prompts.answer("Add auth?", False)
    fake_prompts.answer("Add redis?", False)
    fake_prompts.answer("Rename default folders?", False)

    runner.invoke(app, ["init"])

    assert fake_prompts.defaults["Architecture"] is Architecture.LAYERED
    assert set(fake_prompts.choices["Architecture"]) == set(Architecture)
    assert fake_prompts.defaults["Database"] is DatabaseEngine.POSTGRES
    assert fake_prompts.defaults["Database access"] is DatabaseAccess.ASYNC
    assert fake_prompts.defaults["Add auth?"] is False
    assert fake_prompts.defaults["Add redis?"] is False
    assert fake_prompts.defaults["Rename default folders?"] is False
    assert set(fake_prompts.choices["Database access"]) == set(DatabaseAccess)


def test_interactive_asks_only_what_flags_left_open(
    calls: Calls, fake_prompts: FakePrompts
) -> None:
    fake_prompts.answer("Architecture", Architecture.LAYERED)
    fake_prompts.answer("Database access", DatabaseAccess.SYNC)
    fake_prompts.answer("Rename default folders?", False)

    result = runner.invoke(app, ["init", "shop_api", "-d", "sqlite", "-i", "redis"])

    assert result.exit_code == 0, result.output
    assert fake_prompts.asked == [
        "Architecture",
        "Database access",
        "Rename default folders?",
    ]
    assert calls.create[0]["database"] is DatabaseEngine.SQLITE
    assert calls.create[0]["access"] is DatabaseAccess.SYNC
    assert calls.integrations == ["redis"]


def test_interactive_all_flags_ask_nothing(
    calls: Calls, fake_prompts: FakePrompts
) -> None:
    result = runner.invoke(
        app,
        [
            "init",
            "shop_api",
            "-d",
            "sqlite",
            "-a",
            "sync",
            "-A",
            "layered",
            "-i",
            "auth",
            "--app-dir",
            "svc",
        ],
    )

    assert result.exit_code == 0, result.output
    assert fake_prompts.asked == []


def test_path_flag_skips_customize_prompt(
    calls: Calls, fake_prompts: FakePrompts
) -> None:
    fake_prompts.answer("Architecture", Architecture.LAYERED)
    fake_prompts.answer("Add auth?", False)
    fake_prompts.answer("Add redis?", False)

    result = runner.invoke(
        app, ["init", "shop_api", "-d", "sqlite", "-a", "sync", "--tests-dir", "spec"]
    )

    assert result.exit_code == 0, result.output
    assert fake_prompts.asked == ["Architecture", "Add auth?", "Add redis?"]
    assert calls.create[0]["paths"] == ProjectPaths(tests="spec")


def test_customize_paths_asks_three_questions(
    calls: Calls, fake_prompts: FakePrompts
) -> None:
    fake_prompts.answer("Architecture", Architecture.LAYERED)
    fake_prompts.answer("Rename default folders?", True)
    fake_prompts.answer("App package folder", "backend")
    fake_prompts.answer("Tests folder", "checks")
    fake_prompts.answer("Migrations folder", "db/migrations")

    result = runner.invoke(
        app, ["init", "shop_api", "-d", "sqlite", "-a", "sync", "-i", "auth"]
    )

    assert result.exit_code == 0, result.output
    assert fake_prompts.defaults["App package folder"] == "app"
    assert fake_prompts.defaults["Tests folder"] == "tests"
    assert fake_prompts.defaults["Migrations folder"] == "alembic"
    assert calls.create[0]["paths"] == ProjectPaths(
        application="backend", tests="checks", migrations="db/migrations"
    )
    assert "uv run uvicorn backend.main:app --reload" in result.stdout


def test_prompt_validators_reject_bad_input(
    calls: Calls, fake_prompts: FakePrompts
) -> None:
    fake_prompts.answer("Project name", "shop_api")
    fake_prompts.answer("Architecture", Architecture.LAYERED)
    fake_prompts.answer("Database", DatabaseEngine.SQLITE)
    fake_prompts.answer("Database access", DatabaseAccess.SYNC)
    fake_prompts.answer("Add auth?", False)
    fake_prompts.answer("Add redis?", False)
    fake_prompts.answer("Rename default folders?", True)
    fake_prompts.answer("App package folder", "app")
    fake_prompts.answer("Tests folder", "tests")
    fake_prompts.answer("Migrations folder", "alembic")

    runner.invoke(app, ["init"])

    name_validator = fake_prompts.validators["Project name"]
    assert name_validator is not None
    assert name_validator("shop_api") is None
    assert name_validator("bad name") is not None
    assert name_validator("") is not None
    app_validator = fake_prompts.validators["App package folder"]
    assert app_validator is not None
    assert app_validator("app") is None
    assert app_validator("my-app") is not None
    migrations_validator = fake_prompts.validators["Migrations folder"]
    assert migrations_validator is not None
    assert migrations_validator("db/migrations") is None
    assert migrations_validator("../escape") is not None


@pytest.mark.parametrize(
    "cancel_at",
    ["Project name", "Architecture", "Database", "Database access", "Add auth?"],
)
def test_cancelled_prompt_aborts_without_creating(
    calls: Calls, fake_prompts: FakePrompts, cancel_at: str
) -> None:
    fake_prompts.answer("Project name", "shop_api")
    fake_prompts.answer("Architecture", Architecture.LAYERED)
    fake_prompts.answer("Database", DatabaseEngine.SQLITE)
    fake_prompts.answer("Database access", DatabaseAccess.SYNC)
    fake_prompts.answer("Add auth?", False)
    fake_prompts.answer("Add redis?", False)
    fake_prompts.answer(cancel_at, CANCEL)

    result = runner.invoke(app, ["init"])

    assert result.exit_code == 1
    assert "Cancelled" in result.stdout
    assert calls.create == []


def test_init_help_lists_new_flags() -> None:
    result = runner.invoke(app, ["init", "--help"])

    assert result.exit_code == 0
    for flag in ("--access", "--integration", "--yes", "-a", "-i", "-y"):
        assert flag in result.stdout


def test_architecture_flag_passes_modular_and_asks_nothing(
    calls: Calls, fake_prompts: FakePrompts
) -> None:
    fake_prompts.answer("Add auth?", False)
    fake_prompts.answer("Add redis?", False)
    fake_prompts.answer("Rename default folders?", False)

    result = runner.invoke(
        app,
        ["init", "shop_api", "-A", "modular", "-d", "sqlite", "-a", "sync"],
    )

    assert result.exit_code == 0, result.output
    assert "Architecture" not in fake_prompts.asked
    assert calls.create[0]["architecture"] is Architecture.MODULAR


def test_architecture_long_flag_is_case_insensitive(calls: Calls) -> None:
    result = runner.invoke(app, ["init", "shop_api", "--architecture", "MODULAR"])

    assert result.exit_code == 0, result.output
    assert calls.create[0]["architecture"] is Architecture.MODULAR


def test_invalid_architecture_is_rejected(calls: Calls) -> None:
    result = runner.invoke(app, ["init", "shop_api", "-A", "hexagonal"])

    assert result.exit_code != 0
    assert calls.create == []


def test_interactive_modular_choice_is_passed_through(
    calls: Calls, fake_prompts: FakePrompts
) -> None:
    fake_prompts.answer("Project name", "shop_api")
    fake_prompts.answer("Architecture", Architecture.MODULAR)
    fake_prompts.answer("Database", DatabaseEngine.SQLITE)
    fake_prompts.answer("Database access", DatabaseAccess.SYNC)
    fake_prompts.answer("Add auth?", False)
    fake_prompts.answer("Add redis?", False)
    fake_prompts.answer("Rename default folders?", False)

    result = runner.invoke(app, ["init"])

    assert result.exit_code == 0, result.output
    assert calls.create[0]["architecture"] is Architecture.MODULAR


def test_yes_flag_defaults_to_layered(calls: Calls, fake_prompts: FakePrompts) -> None:
    result = runner.invoke(app, ["init", "my_project", "-y"])

    assert result.exit_code == 0, result.output
    assert fake_prompts.asked == []
    assert calls.create[0]["architecture"] is Architecture.LAYERED
