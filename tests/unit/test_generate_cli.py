from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pyarch.cli import generate
from pyarch.cli.app import app
from pyarch.config.manifest import create_manifest, load_manifest, save_manifest
from pyarch.config.models import DatabaseEngine, ProjectPaths
from pyarch.services import create_module as create_module_service
from pyarch.services.create_module import GeneratedModule, create_module

runner = CliRunner()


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
    assert "/api/v1/book_stores/" in output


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
        "create_layered_module",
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
        raise ValueError(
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
