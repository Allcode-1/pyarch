import ast
from pathlib import Path

import pytest

from pyarch.config.manifest import create_manifest, load_manifest, save_manifest
from pyarch.config.models import DatabaseEngine, ProjectPaths
from pyarch.generators.module.layered import (
    create_layered_module,
    normalize_module_name,
    pluralize_identifier,
    to_pascal_case,
)
from pyarch.services.create_module import create_module


@pytest.mark.parametrize(
    ("raw_name", "normalized_name"),
    (
        ("tasks", "tasks"),
        ("  blog-posts  ", "blog_posts"),
        ("v2_tasks", "v2_tasks"),
    ),
)
def test_normalize_module_name(raw_name: str, normalized_name: str) -> None:
    assert normalize_module_name(raw_name) == normalized_name


@pytest.mark.parametrize("raw_name", ("", "2tasks", "user name", "class"))
def test_normalize_module_name_rejects_invalid_identifiers(raw_name: str) -> None:
    with pytest.raises(ValueError):
        normalize_module_name(raw_name)


@pytest.mark.parametrize(
    ("module_name", "expected_model", "expected_resource"),
    (
        ("task", "Task", "tasks"),
        ("category", "Category", "categories"),
        ("blog_post", "BlogPost", "blog_posts"),
        ("box", "Box", "boxes"),
    ),
)
def test_module_name_derivations(
    module_name: str,
    expected_model: str,
    expected_resource: str,
) -> None:
    assert to_pascal_case(module_name) == expected_model
    assert pluralize_identifier(module_name) == expected_resource


@pytest.mark.parametrize(
    ("module_name", "expected_resource"),
    (
        ("book", "books"),
        ("books", "books"),
        ("blog_posts", "blog_posts"),
        ("categories", "categories"),
        ("status", "statuses"),
        ("address", "addresses"),
        ("alias", "aliases"),
        ("person", "people"),
        ("people", "people"),
        ("user_child", "user_children"),
        ("news", "news"),
        ("metadata", "metadata"),
        ("key", "keys"),
    ),
)
def test_pluralize_identifier_does_not_pluralize_twice(
    module_name: str,
    expected_resource: str,
) -> None:
    assert pluralize_identifier(module_name) == expected_resource


def _make_layered_skeleton(project_dir: Path, paths: ProjectPaths) -> tuple[Path, Path]:
    app_dir = project_dir / paths.application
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
    return models_init, main_router


def test_create_layered_module_works_without_markers(tmp_path: Path) -> None:
    paths = ProjectPaths(application="backend", tests="checks")
    models_init, main_router = _make_layered_skeleton(tmp_path, paths)
    models_init.write_text(
        'from backend.models.user import User\n\n__all__ = ["User"]\n',
        encoding="utf-8",
    )
    main_router.write_text(
        'from fastapi import APIRouter\n\nv1_router = APIRouter(prefix="/api/v1")\n',
        encoding="utf-8",
    )

    create_layered_module(tmp_path, "inventory_item", "sqlite", paths=paths)

    models_text = models_init.read_text(encoding="utf-8")
    assert models_text == (
        "from backend.models.user import User\n"
        "from backend.models.inventory_item import InventoryItem\n"
        "\n"
        "__all__ = [\n"
        '    "User",\n'
        '    "InventoryItem",\n'
        "]\n"
    )

    router_text = main_router.read_text(encoding="utf-8")
    assert router_text == (
        "from fastapi import APIRouter\n"
        "from backend.api.v1 import inventory_item\n"
        "\n"
        'v1_router = APIRouter(prefix="/api/v1")\n'
        "\n"
        "v1_router.include_router(\n"
        "    inventory_item.router,\n"
        '    prefix="/inventory_items",\n'
        '    tags=["inventory_items"],\n'
        ")\n"
    )
    ast.parse(router_text)


def test_create_layered_module_honors_custom_paths(tmp_path: Path) -> None:
    paths = ProjectPaths(application="backend", tests="checks")
    models_init, main_router = _make_layered_skeleton(tmp_path, paths)

    created = create_layered_module(
        tmp_path,
        "inventory_item",
        "sqlite",
        paths=paths,
    )

    app_dir = tmp_path / "backend"
    expected = (
        app_dir / "models" / "inventory_item.py",
        app_dir / "schemas" / "inventory_item.py",
        app_dir / "repositories" / "inventory_item.py",
        app_dir / "services" / "inventory_item.py",
        app_dir / "api" / "v1" / "inventory_item.py",
        tmp_path / "checks" / "test_inventory_item.py",
    )
    assert created == expected
    assert all(path.is_file() for path in expected)
    assert not (tmp_path / "app").exists()
    assert not (tmp_path / "tests").exists()

    touched = (*expected, models_init, main_router)
    for path in touched:
        content = path.read_text(encoding="utf-8")
        assert "from app." not in content, path

    models_text = models_init.read_text(encoding="utf-8")
    assert "from backend.models.inventory_item import InventoryItem" in models_text
    assert '"InventoryItem",' in models_text

    router_text = main_router.read_text(encoding="utf-8")
    assert "from backend.api.v1 import inventory_item" in router_text
    assert (
        "v1_router.include_router(\n"
        "    inventory_item.router,\n"
        '    prefix="/inventory_items",\n'
        '    tags=["inventory_items"],\n'
        ")\n" in router_text
    )

    service_text = (app_dir / "services" / "inventory_item.py").read_text(
        encoding="utf-8"
    )
    assert "from backend.core.errors import AppError" in service_text
    assert "from backend.repositories.inventory_item import (" in service_text


def test_create_layered_module_cached_wires_cache_into_all_layers(
    tmp_path: Path,
) -> None:
    paths = ProjectPaths(application="backend", tests="checks")
    _make_layered_skeleton(tmp_path, paths)

    create_layered_module(
        tmp_path,
        "inventory_item",
        "sqlite",
        cached=True,
        paths=paths,
    )

    app_dir = tmp_path / "backend"
    service_text = (app_dir / "services" / "inventory_item.py").read_text(
        encoding="utf-8"
    )
    assert "from backend.infra.redis.cache import Cache, cache_key" in service_text
    assert 'CACHE_NAMESPACE = "inventory_item"' in service_text
    assert "def __init__(self, db: Session, cache: Cache):" in service_text

    router_text = (app_dir / "api" / "v1" / "inventory_item.py").read_text(
        encoding="utf-8"
    )
    assert "from backend.infra.redis.cache import Cache, get_cache" in router_text
    assert "CacheDep = Annotated[Cache, Depends(get_cache)]" in router_text
    assert "InventoryItemService(db, cache)" in router_text

    test_text = (tmp_path / "checks" / "test_inventory_item.py").read_text(
        encoding="utf-8"
    )
    assert "from backend.infra.redis.cache import cache_key" in test_text
    assert "def test_inventory_item_get_is_cached(client, fake_cache):" in test_text


def _make_manifest_project(
    project_dir: Path, integrations: tuple[str, ...] = ()
) -> None:
    paths = ProjectPaths()
    _make_layered_skeleton(project_dir, paths)
    manifest = create_manifest(project_dir, "demo", DatabaseEngine.SQLITE, paths)
    manifest.state.integrations.extend(integrations)
    save_manifest(project_dir, manifest)


def test_create_module_cached_requires_redis_integration(tmp_path: Path) -> None:
    _make_manifest_project(tmp_path, ("auth",))

    with pytest.raises(ValueError, match=r"Run `pyarch add integration redis` first"):
        create_module("tasks", start=tmp_path, cached=True)

    assert not (tmp_path / "app" / "services" / "tasks.py").exists()


def test_create_module_cached_records_module_in_manifest(tmp_path: Path) -> None:
    _make_manifest_project(tmp_path, ("redis",))

    create_module("tasks", start=tmp_path, cached=True)
    create_module("notes", start=tmp_path)

    manifest = load_manifest(tmp_path)
    assert manifest.state.modules == ["tasks", "notes"]
    assert manifest.state.cached_modules == ["tasks"]


@pytest.mark.parametrize(
    ("name", "modules", "integrations", "message"),
    [
        ("books", ["book"], (), "reuse table and URL 'books' of module 'book'"),
        ("person", ["people"], (), "reuse table and URL 'people'"),
        ("user", [], ("auth",), "table 'users' of the auth integration"),
        ("refresh_session", [], ("auth",), "'refresh_sessions' of the auth"),
    ],
)
def test_create_module_rejects_table_collisions(
    tmp_path: Path,
    name: str,
    modules: list[str],
    integrations: tuple[str, ...],
    message: str,
) -> None:
    _make_manifest_project(tmp_path, integrations)
    manifest = load_manifest(tmp_path)
    manifest.state.modules.extend(modules)
    save_manifest(tmp_path, manifest)

    with pytest.raises(ValueError, match=message):
        create_module(name, start=tmp_path)

    assert load_manifest(tmp_path).state.modules == modules
