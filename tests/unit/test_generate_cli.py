from collections.abc import Callable
from pathlib import Path

import pytest
from prompt_fakes import CANCEL, FakePrompts, install_fake_prompts
from typer.testing import CliRunner

from pyarch.cli import generate
from pyarch.cli.app import app
from pyarch.config.manifest import create_manifest, load_manifest, save_manifest
from pyarch.config.models import DatabaseEngine, ProjectPaths
from pyarch.errors import PyArchError
from pyarch.services import create_module as create_module_service
from pyarch.services.create_module import GeneratedModule, create_module

runner = CliRunner()


@pytest.fixture
def fake_prompts(monkeypatch: pytest.MonkeyPatch) -> FakePrompts:
    return install_fake_prompts(monkeypatch)


def install_fake_create_module(
    monkeypatch: pytest.MonkeyPatch, build: Callable[[str], GeneratedModule]
) -> dict[str, object]:
    received: dict[str, object] = {}

    def fake_create_module(
        module_name: str,
        start: Path | None = None,
        protected: bool = False,
        cached: bool = False,
    ) -> GeneratedModule:
        received.update(module_name=module_name, protected=protected, cached=cached)
        return build(module_name)

    monkeypatch.setattr(generate, "create_module", fake_create_module)
    return received


def module_result(project_root: Path, name: str) -> GeneratedModule:
    return GeneratedModule(
        project_root=project_root,
        created_files=(),
        module_name=name,
        resource_name=f"{name}s",
    )


def test_generate_module_passes_flags(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    create_manifest(tmp_path, "demo", DatabaseEngine.SQLITE)
    received = install_fake_create_module(
        monkeypatch, lambda name: module_result(tmp_path, name)
    )

    result = runner.invoke(
        app, ["generate", "module", "tasks", "--cache", "--protected"]
    )

    assert result.exit_code == 0, result.output
    assert received == {"module_name": "tasks", "protected": True, "cached": True}


def test_generate_module_reports_normalized_name_and_url(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    create_manifest(tmp_path, "demo", DatabaseEngine.POSTGRES)
    install_fake_create_module(
        monkeypatch,
        lambda name: GeneratedModule(
            project_root=tmp_path,
            created_files=(),
            module_name="book_store",
            resource_name="book_stores",
        ),
    )

    result = runner.invoke(app, ["generate", "module", "Book-Store"])

    assert result.exit_code == 0, result.output
    output = " ".join(result.output.split())
    assert "Created module book_store (from 'Book-Store')" in output
    assert "/api/v1/book-stores" in output


def test_generate_module_suggests_db_upgrade_for_postgres(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    create_manifest(tmp_path, "demo", DatabaseEngine.POSTGRES)
    install_fake_create_module(monkeypatch, lambda name: module_result(tmp_path, name))

    result = runner.invoke(app, ["generate", "module", "tasks"])

    assert result.exit_code == 0, result.output
    output = " ".join(result.output.split())
    assert 'pyarch db upgrade -m "add tasks"' in output
    assert "Restart the app" not in output


def test_generate_module_suggests_restart_for_sqlite(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    create_manifest(
        tmp_path,
        "demo",
        DatabaseEngine.SQLITE,
        paths=ProjectPaths(application="backend"),
    )
    install_fake_create_module(monkeypatch, lambda name: module_result(tmp_path, name))

    result = runner.invoke(app, ["generate", "module", "tasks"])

    assert result.exit_code == 0, result.output
    output = " ".join(result.output.split())
    assert 'pyarch db upgrade -m "add tasks"' in output
    assert "uv run uvicorn backend.main:app --reload" in output


def test_create_module_protected_records_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    create_manifest(tmp_path, "demo", DatabaseEngine.SQLITE)
    manifest = load_manifest(tmp_path)
    manifest.state.integrations.append("auth")
    save_manifest(tmp_path, manifest)
    monkeypatch.setattr(
        create_module_service,
        "create_module_files",
        lambda *args, **kwargs: (),
    )

    module = create_module("Book-Store", start=tmp_path, protected=True)

    assert module.module_name == "book_store"
    assert module.resource_name == "book_stores"
    saved = load_manifest(tmp_path)
    assert saved.state.modules == ["book_store"]
    assert saved.state.protected_modules == ["book_store"]
    assert saved.state.cached_modules == []


def test_generate_module_cache_reports_missing_redis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_create_module(*args: object, **kwargs: object) -> GeneratedModule:
        raise PyArchError(
            "Cached module requires redis integration. "
            "Run `pyarch add integration redis` first."
        )

    monkeypatch.setattr(generate, "create_module", fail_create_module)

    result = runner.invoke(app, ["generate", "module", "tasks", "--cache"])

    assert result.exit_code == 1
    output = " ".join(result.output.split())
    assert "Run `pyarch add integration redis` first." in output


def test_generate_module_diff_requires_dry_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_create_module(*args: object, **kwargs: object) -> None:
        raise AssertionError("module generation must not start")

    monkeypatch.setattr(generate, "create_module", fail_create_module)

    result = runner.invoke(app, ["generate", "module", "tasks", "--diff"])

    assert result.exit_code == 1
    assert "--diff" in result.output


def project_with_integrations(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *integrations: str
) -> None:
    create_manifest(tmp_path, "demo", DatabaseEngine.SQLITE)
    manifest = load_manifest(tmp_path)
    manifest.state.integrations.extend(integrations)
    save_manifest(tmp_path, manifest)
    monkeypatch.chdir(tmp_path)


def test_generate_module_non_interactive_defaults_to_plain_module(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_prompts: FakePrompts
) -> None:
    fake_prompts.interactive = False
    project_with_integrations(monkeypatch, tmp_path, "auth", "redis")
    received = install_fake_create_module(
        monkeypatch, lambda name: module_result(tmp_path, name)
    )

    result = runner.invoke(app, ["generate", "module", "tasks"])

    assert result.exit_code == 0, result.output
    assert received == {"module_name": "tasks", "protected": False, "cached": False}
    assert fake_prompts.asked == []


def test_generate_module_missing_name_without_tty_aborts(
    monkeypatch: pytest.MonkeyPatch, fake_prompts: FakePrompts
) -> None:
    fake_prompts.interactive = False
    received = install_fake_create_module(monkeypatch, lambda name: pytest.fail(name))

    result = runner.invoke(app, ["generate", "module"])

    assert result.exit_code == 1
    assert "Missing module name" in result.output
    assert received == {}


def test_generate_module_asks_for_name_and_installed_integrations(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_prompts: FakePrompts
) -> None:
    project_with_integrations(monkeypatch, tmp_path, "auth", "redis")
    fake_prompts.answer("Module name", "tasks")
    fake_prompts.answer("Protect routes with auth?", True)
    fake_prompts.answer("Cache single-item reads in Redis?", False)
    received = install_fake_create_module(
        monkeypatch, lambda name: module_result(tmp_path, name)
    )

    result = runner.invoke(app, ["generate", "module"])

    assert result.exit_code == 0, result.output
    assert fake_prompts.asked == [
        "Module name",
        "Protect routes with auth?",
        "Cache single-item reads in Redis?",
    ]
    assert received == {"module_name": "tasks", "protected": True, "cached": False}


def test_generate_module_skips_questions_without_integrations(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_prompts: FakePrompts
) -> None:
    project_with_integrations(monkeypatch, tmp_path)
    received = install_fake_create_module(
        monkeypatch, lambda name: module_result(tmp_path, name)
    )

    result = runner.invoke(app, ["generate", "module", "tasks"])

    assert result.exit_code == 0, result.output
    assert fake_prompts.asked == []
    assert received == {"module_name": "tasks", "protected": False, "cached": False}


def test_generate_module_asks_only_about_installed_integration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_prompts: FakePrompts
) -> None:
    project_with_integrations(monkeypatch, tmp_path, "redis")
    fake_prompts.answer("Cache single-item reads in Redis?", True)
    received = install_fake_create_module(
        monkeypatch, lambda name: module_result(tmp_path, name)
    )

    result = runner.invoke(app, ["generate", "module", "tasks"])

    assert result.exit_code == 0, result.output
    assert fake_prompts.asked == ["Cache single-item reads in Redis?"]
    assert received == {"module_name": "tasks", "protected": False, "cached": True}


def test_generate_module_flags_skip_questions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_prompts: FakePrompts
) -> None:
    project_with_integrations(monkeypatch, tmp_path, "auth", "redis")
    received = install_fake_create_module(
        monkeypatch, lambda name: module_result(tmp_path, name)
    )

    result = runner.invoke(
        app, ["generate", "module", "tasks", "--public", "--no-cache"]
    )

    assert result.exit_code == 0, result.output
    assert fake_prompts.asked == []
    assert received == {"module_name": "tasks", "protected": False, "cached": False}


def test_generate_module_cancelled_prompt_creates_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_prompts: FakePrompts
) -> None:
    project_with_integrations(monkeypatch, tmp_path, "auth")
    fake_prompts.answer("Protect routes with auth?", CANCEL)
    received = install_fake_create_module(
        monkeypatch, lambda name: module_result(tmp_path, name)
    )

    result = runner.invoke(app, ["generate", "module", "tasks"])

    assert result.exit_code == 1
    assert "Cancelled" in result.output
    assert received == {}


def test_generate_module_prompts_outside_project_report_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_prompts: FakePrompts
) -> None:
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["generate", "module"])

    assert result.exit_code == 1
    assert fake_prompts.asked == []
