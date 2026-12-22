from pathlib import Path

import pytest
from prompt_fakes import CANCEL, FakePrompts, install_fake_prompts
from typer.testing import CliRunner

from pyarch.cli import add as add_module
from pyarch.cli.app import app
from pyarch.config.manifest import create_manifest, load_manifest, save_manifest
from pyarch.config.models import ComposeServices, DatabaseEngine, ProjectPaths

runner = CliRunner()


@pytest.fixture
def fake_prompts(monkeypatch: pytest.MonkeyPatch) -> FakePrompts:
    return install_fake_prompts(monkeypatch)


def make_project(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *integrations: str
) -> None:
    create_manifest(tmp_path, "demo", DatabaseEngine.SQLITE)
    manifest = load_manifest(tmp_path)
    manifest.state.integrations.extend(integrations)
    save_manifest(tmp_path, manifest)
    monkeypatch.chdir(tmp_path)


def install_fake_add(monkeypatch: pytest.MonkeyPatch, project_root: Path) -> list[str]:
    added: list[str] = []

    def fake_add_integration(
        name: str, start: Path | None = None
    ) -> tuple[Path, tuple[Path, ...]]:
        added.append(name)
        return project_root, ()

    monkeypatch.setattr(add_module, "add_integration", fake_add_integration)
    return added


def test_name_argument_skips_prompt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_prompts: FakePrompts
) -> None:
    make_project(monkeypatch, tmp_path)
    added = install_fake_add(monkeypatch, tmp_path)

    result = runner.invoke(app, ["add", "integration", "auth"])

    assert result.exit_code == 0, result.output
    assert added == ["auth"]
    assert fake_prompts.asked == []


def test_prompt_offers_only_missing_integrations(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_prompts: FakePrompts
) -> None:
    make_project(monkeypatch, tmp_path, "auth")
    fake_prompts.answer("Integration", "redis")
    added = install_fake_add(monkeypatch, tmp_path)

    result = runner.invoke(app, ["add", "integration"])

    assert result.exit_code == 0, result.output
    assert fake_prompts.choices["Integration"] == ["redis"]
    assert added == ["redis"]


def test_prompt_with_everything_installed_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_prompts: FakePrompts
) -> None:
    make_project(monkeypatch, tmp_path, "auth", "redis")
    added = install_fake_add(monkeypatch, tmp_path)

    result = runner.invoke(app, ["add", "integration"])

    assert result.exit_code == 0
    assert "already installed" in " ".join(result.output.split())
    assert fake_prompts.asked == []
    assert added == []


def test_missing_name_without_tty_aborts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_prompts: FakePrompts
) -> None:
    fake_prompts.interactive = False
    added = install_fake_add(monkeypatch, tmp_path)

    result = runner.invoke(app, ["add", "integration"])

    assert result.exit_code == 1
    assert "Missing integration name" in result.output
    assert added == []


def test_cancelled_prompt_adds_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_prompts: FakePrompts
) -> None:
    make_project(monkeypatch, tmp_path)
    fake_prompts.answer("Integration", CANCEL)
    added = install_fake_add(monkeypatch, tmp_path)

    result = runner.invoke(app, ["add", "integration"])

    assert result.exit_code == 1
    assert "Cancelled" in result.output
    assert added == []


def test_auth_next_steps_include_seed_command_for_sqlite(tmp_path: Path) -> None:
    create_manifest(tmp_path, "demo", DatabaseEngine.SQLITE)

    steps = add_module.integration_next_steps(tmp_path, "auth")

    assert steps[0] == 'pyarch db upgrade -m "add auth"'
    assert "ADMIN_PASSWORD" in steps[1]
    assert steps[1].endswith("uv run python -m app.auth.seed_admin")


def test_auth_next_steps_seed_through_docker_for_postgres(tmp_path: Path) -> None:
    create_manifest(
        tmp_path,
        "demo",
        DatabaseEngine.POSTGRES,
        paths=ProjectPaths(application="backend"),
    )

    steps = add_module.integration_next_steps(tmp_path, "auth")

    assert steps[1].endswith(
        "docker compose exec api python -m backend.auth.seed_admin"
    )


def test_add_auth_uses_configured_compose_api_service(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manifest = create_manifest(tmp_path, "demo", DatabaseEngine.POSTGRES)
    manifest.compose = ComposeServices(api="web")
    save_manifest(tmp_path, manifest)
    monkeypatch.chdir(tmp_path)
    install_fake_add(monkeypatch, tmp_path)

    result = runner.invoke(app, ["add", "integration", "auth"])

    assert result.exit_code == 0, result.output
    output = " ".join(result.output.split())
    assert "docker compose exec web python -m app.auth.seed_admin" in output
    assert "exec api" not in output


def test_restart_step_uses_configured_compose_api_service(tmp_path: Path) -> None:
    manifest = create_manifest(tmp_path, "demo", DatabaseEngine.POSTGRES)
    manifest.compose = ComposeServices(api="web")

    assert add_module.restart_step(manifest) == "docker compose up -d --build web"

    manifest.compose = ComposeServices()

    assert add_module.restart_step(manifest) == "docker compose up -d --build api"
