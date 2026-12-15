from pathlib import Path

import pytest
from prompt_fakes import CANCEL, FakePrompts, install_fake_prompts
from typer.testing import CliRunner

from pyarch.cli import add as add_module
from pyarch.cli.app import app
from pyarch.config.manifest import create_manifest, load_manifest, save_manifest
from pyarch.config.models import DatabaseEngine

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
