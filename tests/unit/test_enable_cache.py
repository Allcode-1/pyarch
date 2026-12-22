import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from pyarch.config.manifest import create_manifest, load_manifest, save_manifest
from pyarch.config.models import (
    Architecture,
    DatabaseAccess,
    DatabaseEngine,
    ProjectPaths,
)
from pyarch.errors import PyArchError
from pyarch.generators.layouts import get_layout
from pyarch.generators.module.generate import render_module_files
from pyarch.services.create_module import create_module
from pyarch.services.enable_cache import enable_cache

PATHS = ProjectPaths(application="backend", tests="checks", migrations="migrations")


@pytest.fixture(autouse=True)
def forbid_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"external command was run: {args}")

    monkeypatch.setattr(subprocess, "run", fail)


def make_project(
    project_dir: Path,
    integrations: tuple[str, ...],
    access: DatabaseAccess = DatabaseAccess.SYNC,
) -> None:
    app_dir = project_dir / PATHS.application
    models_init = app_dir / "models" / "__init__.py"
    models_init.parent.mkdir(parents=True, exist_ok=True)
    models_init.write_text(
        "# pyarch:model-imports\n__all__ = [\n    # pyarch:model-exports\n]\n",
        encoding="utf-8",
    )
    main_router = app_dir / "api" / "v1" / "router.py"
    main_router.parent.mkdir(parents=True, exist_ok=True)
    main_router.write_text(
        "from fastapi import APIRouter\n"
        "\n"
        "# pyarch:router-imports\n"
        "\n"
        'v1_router = APIRouter(prefix="/api/v1")\n'
        "\n"
        "# pyarch:router-includes\n",
        encoding="utf-8",
    )
    manifest = create_manifest(
        project_dir, "demo", DatabaseEngine.SQLITE, PATHS, access=access
    )
    manifest.state.integrations.extend(integrations)
    save_manifest(project_dir, manifest)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def cached_module_files(
    project_dir: Path,
    module_name: str,
    *,
    protected: bool = False,
    access: DatabaseAccess = DatabaseAccess.SYNC,
) -> tuple[Path, ...]:
    rendered = render_module_files(
        get_layout(Architecture.LAYERED, project_dir, PATHS),
        module_name,
        access=access,
        protected=protected,
        cached=True,
    )
    return tuple(rendered)


def snapshot(project_dir: Path) -> dict[Path, bytes]:
    return {
        path: path.read_bytes()
        for path in project_dir.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def test_enable_cache_matches_fresh_cached_generation(tmp_path: Path) -> None:
    project = tmp_path / "live"
    make_project(project, ("redis",))
    create_module("tasks", start=project)

    reference = tmp_path / "reference"
    make_project(reference, ("redis",))
    create_module("tasks", start=reference, cached=True)

    project_root, changed = enable_cache("tasks", start=project)

    assert project_root == project
    assert changed == (
        project / "backend" / "services" / "tasks.py",
        project / "backend" / "api" / "v1" / "tasks.py",
        project / "checks" / "test_tasks.py",
    )
    for enabled_file in cached_module_files(project, "tasks"):
        reference_file = reference / enabled_file.relative_to(project)
        assert read(enabled_file) == read(reference_file), enabled_file

    manifest = load_manifest(project)
    assert manifest.state.modules == ["tasks"]
    assert manifest.state.cached_modules == ["tasks"]


def test_enable_cache_protected_module(tmp_path: Path) -> None:
    project = tmp_path / "live"
    make_project(project, ("redis", "auth"))
    create_module("tasks", start=project, protected=True)

    reference = tmp_path / "reference"
    make_project(reference, ("redis", "auth"))
    create_module("tasks", start=reference, protected=True, cached=True)

    enable_cache("tasks", start=project)

    router_text = read(project / "backend" / "api" / "v1" / "tasks.py")
    assert "CurrentUser" in router_text
    assert "TasksService(db, cache)" in router_text
    for enabled_file in cached_module_files(project, "tasks", protected=True):
        reference_file = reference / enabled_file.relative_to(project)
        assert read(enabled_file) == read(reference_file), enabled_file
    assert load_manifest(project).state.cached_modules == ["tasks"]


def test_enable_cache_rejects_modified_module(tmp_path: Path) -> None:
    project = tmp_path / "live"
    make_project(project, ("redis",))
    create_module("tasks", start=project)
    service = project / "backend" / "services" / "tasks.py"
    service.write_text(read(service) + "\n# hand written\n", encoding="utf-8")
    before = snapshot(project)

    with pytest.raises(PyArchError, match="backend/services/tasks.py") as error:
        enable_cache("tasks", start=project)

    assert "changed after generation" in str(error.value)
    assert snapshot(project) == before
    assert load_manifest(project).state.cached_modules == []


def test_enable_cache_rolls_back_every_rewritten_file_without_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "live"
    make_project(project, ("redis",))
    create_module("tasks", start=project)
    before = snapshot(project)

    def fail(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("manifest write failed")

    monkeypatch.setattr("pyarch.services.enable_cache.save_manifest", fail)

    with pytest.raises(RuntimeError, match="manifest write failed"):
        enable_cache("tasks", start=project)

    assert snapshot(project) == before
    assert load_manifest(project).state.cached_modules == []


def test_enable_cache_requires_existing_module(tmp_path: Path) -> None:
    project = tmp_path / "live"
    make_project(project, ("redis",))

    with pytest.raises(PyArchError, match="was not generated"):
        enable_cache("tasks", start=project)


def test_enable_cache_requires_redis_integration(tmp_path: Path) -> None:
    project = tmp_path / "live"
    make_project(project, ())
    create_module("tasks", start=project)

    message = r"Run `pyarch add integration redis` first"
    with pytest.raises(PyArchError, match=message):
        enable_cache("tasks", start=project)

    assert "cache" not in read(project / "backend" / "services" / "tasks.py")


def test_enable_cache_rejects_already_cached_module(tmp_path: Path) -> None:
    project = tmp_path / "live"
    make_project(project, ("redis",))
    create_module("tasks", start=project, cached=True)

    with pytest.raises(PyArchError, match="already uses Redis caching"):
        enable_cache("tasks", start=project)


def test_enable_cache_async_project_matches_fresh_cached_generation(
    tmp_path: Path,
) -> None:
    access = DatabaseAccess.ASYNC
    project = tmp_path / "live"
    make_project(project, ("redis",), access)
    create_module("tasks", start=project)
    assert "async def create(" in read(project / "backend" / "services" / "tasks.py")

    reference = tmp_path / "reference"
    make_project(reference, ("redis",), access)
    create_module("tasks", start=reference, cached=True)

    enable_cache("tasks", start=project)

    for enabled_file in cached_module_files(project, "tasks", access=access):
        reference_file = reference / enabled_file.relative_to(project)
        assert read(enabled_file) == read(reference_file), enabled_file
    service_text = read(project / "backend" / "services" / "tasks.py")
    assert "await self.cache.get(key)" in service_text
    assert load_manifest(project).state.cached_modules == ["tasks"]


def test_enable_cache_async_protected_module(tmp_path: Path) -> None:
    access = DatabaseAccess.ASYNC
    project = tmp_path / "live"
    make_project(project, ("redis", "auth"), access)
    create_module("tasks", start=project, protected=True)

    reference = tmp_path / "reference"
    make_project(reference, ("redis", "auth"), access)
    create_module("tasks", start=reference, protected=True, cached=True)

    enable_cache("tasks", start=project)

    for enabled_file in cached_module_files(
        project, "tasks", protected=True, access=access
    ):
        reference_file = reference / enabled_file.relative_to(project)
        assert read(enabled_file) == read(reference_file), enabled_file


def test_enable_cache_rejects_module_generated_with_other_access_mode(
    tmp_path: Path,
) -> None:
    project = tmp_path / "live"
    make_project(project, ("redis",), DatabaseAccess.SYNC)
    create_module("tasks", start=project)
    manifest = load_manifest(project)
    manifest.database = replace(manifest.database, access=DatabaseAccess.ASYNC)
    save_manifest(project, manifest)

    with pytest.raises(PyArchError, match="changed after generation"):
        enable_cache("tasks", start=project)


def test_enable_cache_multi_word_module_keeps_dashed_url(tmp_path: Path) -> None:
    project = tmp_path / "live"
    make_project(project, ("redis",))
    create_module("book_store", start=project)

    enable_cache("book_store", start=project)

    test_text = read(project / "checks" / "test_book_store.py")
    assert 'MODULE_PATH = "/api/v1/book-stores"' in test_text
    assert "def test_book_store_get_is_cached(client, fake_cache):" in test_text
    router_text = read(project / "backend" / "api" / "v1" / "book_store.py")
    assert '@router.get("", response_model=BookStorePage)' in router_text
    assert load_manifest(project).state.cached_modules == ["book_store"]


def test_enable_cache_treats_module_with_trailing_slash_routes_as_edited(
    tmp_path: Path,
) -> None:
    """Modules generated before slashless collection routes no longer match."""

    project = tmp_path / "live"
    make_project(project, ("redis",))
    create_module("tasks", start=project)
    router = project / "backend" / "api" / "v1" / "tasks.py"
    router.write_text(
        read(router).replace('@router.get("",', '@router.get("/",'), encoding="utf-8"
    )
    test_file = project / "checks" / "test_tasks.py"
    test_file.write_text(
        read(test_file).replace('/api/v1/tasks"', '/api/v1/tasks/"'), encoding="utf-8"
    )
    before = snapshot(project)

    with pytest.raises(PyArchError, match="changed after generation") as error:
        enable_cache("tasks", start=project)

    message = str(error.value)
    assert "backend/api/v1/tasks.py" in message
    assert "checks/test_tasks.py" in message
    assert "backend/services/tasks.py" not in message
    assert snapshot(project) == before
