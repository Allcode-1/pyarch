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
from pyarch.generators.common import commands as command_runner
from pyarch.generators.common.renderer import render_template
from pyarch.generators.integration import auth
from pyarch.generators.layouts import LayeredLayout, ModularLayout, get_layout
from pyarch.services.create_module import create_module
from pyarch.services.enable_cache import enable_cache

PATHS = ProjectPaths(application="backend", tests="checks", migrations="migrations")


def make_project(
    project_dir: Path,
    architecture: Architecture,
    integrations: tuple[str, ...] = (),
    access: DatabaseAccess = DatabaseAccess.SYNC,
) -> None:
    layout = get_layout(architecture, project_dir, PATHS)
    for skeleton_file in layout.skeleton_files():
        skeleton_file.path.parent.mkdir(parents=True, exist_ok=True)
        skeleton_file.path.write_text(
            render_template(skeleton_file.template, app_package=PATHS.application),
            encoding="utf-8",
        )
    config = layout.app_path / "core" / "config.py"
    config.write_text(render_template("app/config.py.j2"), encoding="utf-8")
    project_dir.joinpath(".env.example").write_text("DATABASE_URL=\n", encoding="utf-8")
    manifest = create_manifest(
        project_dir,
        "demo",
        DatabaseEngine.SQLITE,
        PATHS,
        access=access,
        architecture=architecture,
    )
    manifest.state.integrations.extend(integrations)
    save_manifest(project_dir, manifest)


def test_get_layout_returns_the_layout_of_each_architecture(tmp_path: Path) -> None:
    assert isinstance(get_layout(Architecture.LAYERED, tmp_path, PATHS), LayeredLayout)
    assert isinstance(get_layout(Architecture.MODULAR, tmp_path, PATHS), ModularLayout)


def test_create_manifest_stores_architecture(tmp_path: Path) -> None:
    create_manifest(
        tmp_path, "demo", DatabaseEngine.SQLITE, architecture=Architecture.MODULAR
    )

    assert load_manifest(tmp_path).project.architecture is Architecture.MODULAR
    assert 'architecture = "modular"' in (tmp_path / "pyarch.toml").read_text(
        encoding="utf-8"
    )


def test_create_manifest_defaults_to_layered(tmp_path: Path) -> None:
    create_manifest(tmp_path, "demo", DatabaseEngine.SQLITE)

    assert load_manifest(tmp_path).project.architecture is Architecture.LAYERED


def test_layouts_place_module_files_and_imports(tmp_path: Path) -> None:
    layered = get_layout(Architecture.LAYERED, tmp_path, PATHS)
    modular = get_layout(Architecture.MODULAR, tmp_path, PATHS)

    assert layered.module_files("book").service == (
        tmp_path / "backend" / "services" / "book.py"
    )
    assert layered.module_imports("book").service == "backend.services.book"
    assert layered.router_registration("book").import_line == (
        "from backend.api.v1 import book"
    )
    assert layered.router_registration("book").router == "book.router"
    assert layered.pagination_import == "backend.dependencies.pagination"
    assert layered.user_model_import == "backend.models.user"
    assert layered.router_registry_import == "backend.api.v1.router"

    assert modular.module_files("book").service == (
        tmp_path / "backend" / "book" / "service.py"
    )
    assert modular.module_files("book").test == tmp_path / "checks" / "test_book.py"
    assert modular.module_imports("book").repository == "backend.book.repository"
    assert modular.router_registration("book").import_line == (
        "from backend.book.router import router as book_module_router"
    )
    assert modular.router_registration("book").router == "book_module_router"
    assert modular.pagination_import == "backend.core.pagination"
    assert modular.user_model_import == "backend.auth.user"
    assert modular.refresh_session_import == "backend.auth.refresh_session"
    assert modular.router_registry_import == "backend.router"
    assert modular.models_registry == tmp_path / "backend" / "models.py"
    assert tuple(modular.module_files("book").by_role()) == (
        "model",
        "schema",
        "repository",
        "service",
        "router",
        "test",
    )


def test_reserved_module_names_only_apply_to_modular(tmp_path: Path) -> None:
    assert get_layout(Architecture.LAYERED, tmp_path, PATHS).reserved_module_names == (
        frozenset()
    )
    assert get_layout(Architecture.MODULAR, tmp_path, PATHS).reserved_module_names == {
        "core",
        "db",
        "infra",
        "auth",
        "models",
        "router",
        "main",
    }


@pytest.mark.parametrize("access", list(DatabaseAccess))
def test_create_module_in_modular_project(
    tmp_path: Path, access: DatabaseAccess
) -> None:
    make_project(tmp_path, Architecture.MODULAR, access=access)

    module = create_module("inventory-item", start=tmp_path)

    app_dir = tmp_path / "backend" / "inventory_item"
    expected = (
        app_dir / "__init__.py",
        app_dir / "models.py",
        app_dir / "schemas.py",
        app_dir / "repository.py",
        app_dir / "service.py",
        app_dir / "router.py",
        tmp_path / "checks" / "test_inventory_item.py",
    )
    assert module.created_files == expected
    assert all(path.is_file() for path in expected)
    assert not (tmp_path / "backend" / "services").exists()

    service = (app_dir / "service.py").read_text(encoding="utf-8")
    assert "from backend.inventory_item.models import InventoryItem" in service
    assert "from backend.inventory_item.repository import (" in service
    assert "from backend.inventory_item.schemas import (" in service
    router = (app_dir / "router.py").read_text(encoding="utf-8")
    assert "from backend.core.pagination import Pagination, get_pagination" in router
    assert "from backend.inventory_item.service import InventoryItemService" in router

    models_text = (tmp_path / "backend" / "models.py").read_text(encoding="utf-8")
    assert "from backend.inventory_item.models import InventoryItem" in models_text
    assert '"InventoryItem",' in models_text
    router_text = (tmp_path / "backend" / "router.py").read_text(encoding="utf-8")
    assert (
        "from backend.inventory_item.router import router as inventory_item_module_router"
        in router_text
    )
    assert (
        "v1_router.include_router(\n"
        "    inventory_item_module_router,\n"
        '    prefix="/inventory-items",\n'
        '    tags=["inventory_items"],\n'
        ")\n"
    ) in router_text
    assert load_manifest(tmp_path).state.modules == ["inventory_item"]


def test_module_named_v1_does_not_shadow_the_registry_router(tmp_path: Path) -> None:
    make_project(tmp_path, Architecture.MODULAR)

    create_module("v1", start=tmp_path)

    router_text = (tmp_path / "backend" / "router.py").read_text(encoding="utf-8")
    assert "from backend.v1.router import router as v1_module_router" in router_text
    assert "v1_router = APIRouter(" in router_text
    assert "v1_router.include_router(\n    v1_module_router," in router_text
    assert "as v1_router" not in router_text


@pytest.mark.parametrize("name", ["core", "db", "infra", "auth", "models", "router"])
def test_create_module_rejects_reserved_names_in_modular_project(
    tmp_path: Path, name: str
) -> None:
    make_project(tmp_path, Architecture.MODULAR)

    with pytest.raises(PyArchError, match="reserved"):
        create_module(name, start=tmp_path)

    assert load_manifest(tmp_path).state.modules == []
    assert not (tmp_path / "backend" / name / "service.py").exists()


def test_create_module_allows_the_same_names_in_layered_project(
    tmp_path: Path,
) -> None:
    make_project(tmp_path, Architecture.LAYERED)

    create_module("core", start=tmp_path)

    assert (tmp_path / "backend" / "services" / "core.py").is_file()


def test_failed_modular_generation_rolls_back_module_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_project(tmp_path, Architecture.MODULAR)

    def fail(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("manifest write failed")

    monkeypatch.setattr("pyarch.services.create_module.save_manifest", fail)

    with pytest.raises(RuntimeError, match="manifest write failed"):
        create_module("tasks", start=tmp_path)

    assert not (tmp_path / "backend" / "tasks").exists()
    assert not (tmp_path / "checks" / "test_tasks.py").exists()
    models_text = (tmp_path / "backend" / "models.py").read_text(encoding="utf-8")
    assert "tasks" not in models_text


def test_modular_generation_failing_after_registry_edit_restores_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_project(tmp_path, Architecture.MODULAR)
    before = {
        path.relative_to(tmp_path).as_posix(): path.read_bytes()
        if path.is_file()
        else None
        for path in sorted(tmp_path.rglob("*"))
    }

    def fail(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("router registration failed")

    monkeypatch.setattr("pyarch.generators.module.generate.register_router", fail)

    with pytest.raises(RuntimeError, match="router registration failed"):
        create_module("tasks", start=tmp_path)

    after = {
        path.relative_to(tmp_path).as_posix(): path.read_bytes()
        if path.is_file()
        else None
        for path in sorted(tmp_path.rglob("*"))
    }
    assert after == before
    assert not (tmp_path / "backend" / "tasks").exists()


def test_auth_integration_in_modular_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_project(tmp_path, Architecture.MODULAR)
    monkeypatch.setattr(command_runner, "run_command", lambda *command, cwd=None: None)
    manifest = load_manifest(tmp_path)

    created = auth.create_auth_integration(
        get_layout(manifest.project.architecture, tmp_path, manifest.paths),
        access=manifest.database.access,
    )

    auth_dir = tmp_path / "backend" / "auth"
    assert auth_dir / "user.py" in created
    assert auth_dir / "refresh_session.py" in created
    assert not (tmp_path / "backend" / "models").exists()
    models_text = (tmp_path / "backend" / "models.py").read_text(encoding="utf-8")
    assert "from backend.auth.user import User" in models_text
    assert "from backend.auth.refresh_session import RefreshSession" in models_text
    service = (auth_dir / "service.py").read_text(encoding="utf-8")
    assert "from backend.auth.refresh_session import RefreshSession" in service
    assert "from backend.auth.user import User, UserRole" in service
    router_text = (tmp_path / "backend" / "router.py").read_text(encoding="utf-8")
    assert "from backend.auth.routes import router as auth_router" in router_text
    assert "v1_router.include_router(auth_router)" in router_text


def test_enable_cache_in_modular_project_matches_cached_generation(
    tmp_path: Path,
) -> None:
    live = tmp_path / "live"
    reference = tmp_path / "reference"
    for project in (live, reference):
        make_project(project, Architecture.MODULAR, ("redis",))
    create_module("tasks", start=live)
    create_module("tasks", start=reference, cached=True)

    _, changed = enable_cache("tasks", start=live)

    app_dir = live / "backend" / "tasks"
    assert changed == (
        app_dir / "service.py",
        app_dir / "router.py",
        live / "checks" / "test_tasks.py",
    )
    for path in changed:
        reference_path = reference / path.relative_to(live)
        assert path.read_text(encoding="utf-8") == reference_path.read_text(
            encoding="utf-8"
        ), path
    assert "from backend.infra.redis.cache import Cache, cache_key" in (
        app_dir / "service.py"
    ).read_text(encoding="utf-8")
    assert load_manifest(live).state.cached_modules == ["tasks"]
