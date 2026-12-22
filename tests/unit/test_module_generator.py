import ast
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
from pyarch.generators.common.naming import (
    normalize_module_name,
    pluralize_identifier,
    to_pascal_case,
    url_segment,
)
from pyarch.generators.layouts import get_layout
from pyarch.generators.module.generate import (
    create_module_files,
    render_module_files,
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
    with pytest.raises(PyArchError):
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


def test_create_module_files_works_without_markers(tmp_path: Path) -> None:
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

    create_module_files(
        get_layout(Architecture.LAYERED, tmp_path, paths),
        "inventory_item",
        access=DatabaseAccess.SYNC,
    )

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
        '    prefix="/inventory-items",\n'
        '    tags=["inventory_items"],\n'
        ")\n"
    )
    ast.parse(router_text)


def test_create_module_files_honors_custom_paths(tmp_path: Path) -> None:
    paths = ProjectPaths(application="backend", tests="checks")
    models_init, main_router = _make_layered_skeleton(tmp_path, paths)

    created = create_module_files(
        get_layout(Architecture.LAYERED, tmp_path, paths),
        "inventory_item",
        access=DatabaseAccess.SYNC,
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
        '    prefix="/inventory-items",\n'
        '    tags=["inventory_items"],\n'
        ")\n" in router_text
    )

    service_text = (app_dir / "services" / "inventory_item.py").read_text(
        encoding="utf-8"
    )
    assert "from backend.core.errors import AppError" in service_text
    assert "from backend.repositories.inventory_item import (" in service_text


def test_create_module_files_cached_wires_cache_into_all_layers(
    tmp_path: Path,
) -> None:
    paths = ProjectPaths(application="backend", tests="checks")
    _make_layered_skeleton(tmp_path, paths)

    create_module_files(
        get_layout(Architecture.LAYERED, tmp_path, paths),
        "inventory_item",
        access=DatabaseAccess.SYNC,
        cached=True,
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
    project_dir: Path,
    integrations: tuple[str, ...] = (),
    access: DatabaseAccess = DatabaseAccess.SYNC,
) -> None:
    paths = ProjectPaths()
    _make_layered_skeleton(project_dir, paths)
    manifest = create_manifest(
        project_dir, "demo", DatabaseEngine.SQLITE, paths, access=access
    )
    manifest.state.integrations.extend(integrations)
    save_manifest(project_dir, manifest)


def test_create_module_cached_requires_redis_integration(tmp_path: Path) -> None:
    _make_manifest_project(tmp_path, ("auth",))

    with pytest.raises(PyArchError, match=r"Run `pyarch add integration redis` first"):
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

    with pytest.raises(PyArchError, match=message):
        create_module(name, start=tmp_path)

    assert load_manifest(tmp_path).state.modules == modules


MODULE_VARIANTS = (
    pytest.param(False, False, id="plain"),
    pytest.param(True, False, id="protected"),
    pytest.param(False, True, id="cached"),
    pytest.param(True, True, id="protected-cached"),
)


def _render_task_module(
    project_dir: Path, access: DatabaseAccess, *, protected: bool, cached: bool
) -> dict[str, str]:
    rendered = render_module_files(
        get_layout(Architecture.LAYERED, project_dir, ProjectPaths()),
        "task",
        access=access,
        protected=protected,
        cached=cached,
    )
    files: dict[str, str] = {}
    for path, content in rendered.items():
        parts = path.relative_to(project_dir).parts
        files[parts[1] if parts[0] == "app" else parts[0]] = content
    return files


@pytest.mark.parametrize(("protected", "cached"), MODULE_VARIANTS)
def test_render_async_module_uses_async_session(
    tmp_path: Path, protected: bool, cached: bool
) -> None:
    files = _render_task_module(
        tmp_path, DatabaseAccess.ASYNC, protected=protected, cached=cached
    )

    for content in files.values():
        ast.parse(content)

    repository = files["repositories"]
    assert "from sqlalchemy.ext.asyncio import AsyncSession" in repository
    assert "def __init__(self, db: AsyncSession):" in repository
    assert "async def get_by_id(" in repository
    assert "return await self.db.scalar(statement)" in repository
    assert "result = await self.db.scalars(resources)" in repository
    assert "await self.db.delete(task)" in repository
    assert "self.db.add(task)" in repository
    assert "await self.db.add" not in repository

    service = files["services"]
    assert "from sqlalchemy.ext.asyncio import AsyncSession" in service
    assert "async def create(self, payload: TaskCreate) -> Task:" in service
    assert "await self.db.commit()" in service
    assert "await self.db.refresh(task)" in service
    assert "await self.repository.get_by_id(task_id)" in service
    assert "await self.repository.delete(task)" in service

    router = files["api"]
    assert "from sqlalchemy.ext.asyncio import AsyncSession" in router
    assert "DbSession = Annotated[AsyncSession, Depends(get_db)]" in router
    assert "async def add_task_router(" in router
    assert "async def list_tasks_router(" in router
    assert "async def get_task_router(" in router
    assert "async def update_task_router(" in router
    assert "async def delete_task_router(" in router
    assert "\ndef " not in router
    assert "return await TaskService(" in router

    for content in (repository, service, router):
        assert "sqlalchemy.orm import Session" not in content
        assert "db: Session" not in content
        assert "[Session," not in content


@pytest.mark.parametrize(("protected", "cached"), MODULE_VARIANTS)
def test_render_sync_module_has_no_async_code(
    tmp_path: Path, protected: bool, cached: bool
) -> None:
    files = _render_task_module(
        tmp_path, DatabaseAccess.SYNC, protected=protected, cached=cached
    )

    for name, content in files.items():
        ast.parse(content)
        assert "async" not in content, name
        assert "await" not in content, name
        assert "AsyncSession" not in content, name
    assert "from sqlalchemy.orm import Session" in files["repositories"]


def test_render_async_cached_module_awaits_cache(tmp_path: Path) -> None:
    files = _render_task_module(
        tmp_path, DatabaseAccess.ASYNC, protected=False, cached=True
    )

    service = files["services"]
    assert "def __init__(self, db: AsyncSession, cache: Cache):" in service
    assert "cached = await self.cache.get(key)" in service
    assert "await self.cache.set(key, result.model_dump_json())" in service
    assert "await self.cache.delete(key)" in service
    assert "await self.cache.delete(cache_key(CACHE_NAMESPACE, task_id))" in service
    assert "TaskService(db, cache)" in files["api"]

    test_text = files["tests"]
    assert "import asyncio\n" in test_text
    assert "asyncio.run(fake_cache.get(key))" in test_text
    assert "def test_task_get_is_cached(client, fake_cache):" in test_text
    assert "async def" not in test_text


def test_render_async_protected_module_keeps_auth_dependency(tmp_path: Path) -> None:
    files = _render_task_module(
        tmp_path, DatabaseAccess.ASYNC, protected=True, cached=True
    )

    router = files["api"]
    assert "CurrentUser = Annotated[User, Depends(get_current_active_user)]" in router
    assert "import asyncio\n" in files["tests"]


def test_render_module_requires_access(tmp_path: Path) -> None:
    layout = get_layout(Architecture.LAYERED, tmp_path, ProjectPaths())
    with pytest.raises(TypeError):
        render_module_files(layout, "task")  # type: ignore[call-arg]


def test_create_module_uses_manifest_access(tmp_path: Path) -> None:
    _make_manifest_project(tmp_path, access=DatabaseAccess.ASYNC)

    create_module("tasks", start=tmp_path)

    service_text = (tmp_path / "app" / "services" / "tasks.py").read_text(
        encoding="utf-8"
    )
    assert "async def create(" in service_text
    assert "AsyncSession" in service_text


def test_create_module_sync_manifest_generates_sync_code(tmp_path: Path) -> None:
    _make_manifest_project(tmp_path, access=DatabaseAccess.SYNC)

    create_module("tasks", start=tmp_path)

    service_text = (tmp_path / "app" / "services" / "tasks.py").read_text(
        encoding="utf-8"
    )
    assert "async" not in service_text
    assert "from sqlalchemy.orm import Session" in service_text


@pytest.mark.parametrize(
    ("module_name", "expected_segment"),
    (
        ("book", "books"),
        ("book_store", "book-stores"),
        ("category", "categories"),
        ("inventory_item", "inventory-items"),
    ),
)
def test_url_segment_uses_dashes(module_name: str, expected_segment: str) -> None:
    assert url_segment(module_name) == expected_segment


@pytest.mark.parametrize("access", list(DatabaseAccess))
@pytest.mark.parametrize(("protected", "cached"), MODULE_VARIANTS)
def test_render_module_uses_slashless_dashed_collection_routes(
    tmp_path: Path, access: DatabaseAccess, protected: bool, cached: bool
) -> None:
    rendered = render_module_files(
        get_layout(Architecture.LAYERED, tmp_path, ProjectPaths()),
        "book_store",
        access=access,
        protected=protected,
        cached=cached,
    )
    files = {path.parent.name: content for path, content in rendered.items()}

    router = files["v1"]
    assert '@router.get("", response_model=BookStorePage)' in router
    assert '@router.post(\n    "",' in router
    assert '"/"' not in router
    assert '"/{book_store_id}"' in router

    assert 'MODULE_PATH = "/api/v1/book-stores"' in next(
        content for path, content in rendered.items() if path.name.startswith("test_")
    )
    assert '__tablename__ = "book_stores"' in files["models"]


@pytest.mark.parametrize("access", list(DatabaseAccess))
@pytest.mark.parametrize(("protected", "cached"), MODULE_VARIANTS)
def test_render_module_schemas_forbid_unknown_fields(
    tmp_path: Path, access: DatabaseAccess, protected: bool, cached: bool
) -> None:
    rendered = render_module_files(
        get_layout(Architecture.LAYERED, tmp_path, ProjectPaths()),
        "task",
        access=access,
        protected=protected,
        cached=cached,
    )
    schema = next(
        content for path, content in rendered.items() if path.parent.name == "schemas"
    )
    test_text = next(
        content for path, content in rendered.items() if path.name.startswith("test_")
    )

    assert schema.count('model_config = ConfigDict(extra="forbid")') == 2
    assert (
        'class TaskCreate(BaseModel):\n    model_config = ConfigDict(extra="forbid")'
        in schema
    )
    assert (
        'class TaskUpdate(BaseModel):\n    model_config = ConfigDict(extra="forbid")'
        in schema
    )
    assert "def test_task_create_rejects_unknown_fields(client):" in test_text
    assert "def test_task_patch_rejects_unknown_fields(client):" in test_text


def test_create_module_registers_dashed_url_prefix(tmp_path: Path) -> None:
    _make_manifest_project(tmp_path)

    create_module("book_store", start=tmp_path)

    router_text = (tmp_path / "app" / "api" / "v1" / "router.py").read_text(
        encoding="utf-8"
    )
    assert 'prefix="/book-stores",' in router_text
    assert 'tags=["book_stores"],' in router_text
