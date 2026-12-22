import re
import subprocess
import sys
from pathlib import Path

import pytest

from pyarch.config.models import (
    Architecture,
    DatabaseAccess,
    DatabaseEngine,
    ProjectPaths,
)
from pyarch.generators.common.renderer import TEMPLATES_DIR, render_template
from pyarch.generators.integration.auth import register_auth_settings
from pyarch.generators.layouts import get_layout
from pyarch.generators.module.generate import register_model, register_router
from pyarch.generators.project.base import (
    create_ci_workflow,
    create_docker_compose,
    create_dockerignore,
    create_ruff_config,
)

PATHS = ProjectPaths(application="backend", tests="checks", migrations="db/migrations")
ARCHITECTURES = pytest.mark.parametrize("architecture", list(Architecture))


def render_context(
    architecture: Architecture = Architecture.LAYERED,
) -> dict[str, object]:
    """Context every template may use, as the generators build it."""

    layout = get_layout(architecture, Path("project"), PATHS)
    return {
        "app_package": "backend",
        "protected": False,
        "tests_dir": "checks",
        "migrations_dir": "db/migrations",
        "project_name": "demo",
        "database": "postgres",
        "access": "sync",
        "python_version": "3.13",
        "module_name": "tasks",
        "model_name": "Task",
        "resource_name": "tasks",
        "url_segment": "tasks",
        "table_name": "tasks",
        "id_type": "int",
        "cached": False,
        "redis_image": "redis:7-alpine",
        "imports": layout.module_imports("tasks"),
        "pagination_import": layout.pagination_import,
        "user_model_import": layout.user_model_import,
        "refresh_session_import": layout.refresh_session_import,
        "router_registry_import": layout.router_registry_import,
        "models_registry": layout.models_registry.relative_to(
            layout.project_dir
        ).as_posix(),
        "router_registry": layout.router_registry.relative_to(
            layout.project_dir
        ).as_posix(),
    }


RENDER_CONTEXT = render_context()


def all_templates(pattern: str) -> tuple[str, ...]:
    return tuple(
        sorted(
            path.relative_to(TEMPLATES_DIR).as_posix()
            for path in TEMPLATES_DIR.rglob(pattern)
        )
    )


PYTHON_TEMPLATES = all_templates("*.py.j2")
ALL_TEMPLATES = all_templates("*.j2")

CACHED_MODULE_TEMPLATES = (
    "module/module_service.py.j2",
    "module/module_router.py.j2",
    "module/module_test.py.j2",
)
# Python templates whose first-party imports must follow ruff isort order.
SORTED_IMPORT_TEMPLATES = (
    "project/base/main.py.j2",
    *all_templates("auth/*.py.j2"),
    *all_templates("module/*.py.j2"),
)


def ruff(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ruff", *arguments],
        capture_output=True,
        text=True,
        check=False,
    )


def test_template_lists_cover_every_template_directory() -> None:
    assert {Path(name).parts[0] for name in ALL_TEMPLATES} == {
        "app",
        "auth",
        "module",
        "project",
        "redis",
    }
    assert "app/models_registry.py.j2" in PYTHON_TEMPLATES
    assert "module/module_test.py.j2" in PYTHON_TEMPLATES
    assert not any("_protected" in name for name in ALL_TEMPLATES)
    assert "auth/user_model.py.j2" in PYTHON_TEMPLATES
    assert "redis/cache.py.j2" in PYTHON_TEMPLATES


@ARCHITECTURES
@pytest.mark.parametrize("access", list(DatabaseAccess))
@pytest.mark.parametrize("cached", (False, True))
@pytest.mark.parametrize("protected", (False, True))
def test_python_templates_render_to_valid_python(
    architecture: Architecture,
    access: DatabaseAccess,
    cached: bool,
    protected: bool,
) -> None:
    context = {
        **render_context(architecture),
        "access": access.value,
        "cached": cached,
        "protected": protected,
    }
    for template_name in PYTHON_TEMPLATES:
        source = render_template(template_name, **context)
        compile(source, template_name, "exec")


@ARCHITECTURES
def test_cached_module_templates_render_to_valid_python(
    architecture: Architecture,
) -> None:
    for protected in (False, True):
        context = {
            **render_context(architecture),
            "cached": True,
            "protected": protected,
        }
        for template_name in CACHED_MODULE_TEMPLATES:
            source = render_template(template_name, **context)
            compile(source, template_name, "exec")
            assert "from backend.infra.redis.cache import" in source


@ARCHITECTURES
def test_cached_module_templates_are_format_stable(
    architecture: Architecture, tmp_path: Path
) -> None:
    for protected in (False, True):
        context = {
            **render_context(architecture),
            "cached": True,
            "protected": protected,
        }
        for template_name in CACHED_MODULE_TEMPLATES:
            source = render_template(template_name, **context)
            file_path = tmp_path / Path(template_name).name.removesuffix(".j2")
            file_path.write_text(source, encoding="utf-8")
            result = ruff("format", "--check", str(file_path))
            assert result.returncode == 0, (
                f"{template_name} (protected={protected}): "
                f"{result.stdout}{result.stderr}"
            )


@ARCHITECTURES
def test_module_templates_are_format_stable_in_every_variant(
    architecture: Architecture, tmp_path: Path
) -> None:
    templates = (
        "module/module_schema.py.j2",
        *CACHED_MODULE_TEMPLATES[1:],
    )
    for access in ("sync", "async"):
        for cached in (False, True):
            for protected in (False, True):
                context = {
                    **render_context(architecture),
                    "access": access,
                    "cached": cached,
                    "protected": protected,
                }
                for template_name in templates:
                    file_path = tmp_path / Path(template_name).name.removesuffix(".j2")
                    file_path.write_text(
                        render_template(template_name, **context), encoding="utf-8"
                    )
                    result = ruff("format", "--check", str(file_path))
                    assert result.returncode == 0, (
                        f"{template_name} ({access}, cached={cached}, "
                        f"protected={protected}): "
                        f"{result.stdout}{result.stderr}"
                    )


@ARCHITECTURES
def test_first_party_imports_follow_isort_order(
    architecture: Architecture, tmp_path: Path
) -> None:
    for access in ("sync", "async"):
        for cached in (False, True):
            for protected in (False, True):
                context = {
                    **render_context(architecture),
                    "access": access,
                    "cached": cached,
                    "protected": protected,
                }
                for template_name in SORTED_IMPORT_TEMPLATES:
                    file_path = tmp_path / Path(template_name).name.removesuffix(".j2")
                    file_path.write_text(
                        render_template(template_name, **context), encoding="utf-8"
                    )
                    result = ruff(
                        "check",
                        "--isolated",
                        "--select",
                        "I",
                        "--config",
                        'lint.isort.known-first-party = ["backend", "checks"]',
                        str(file_path),
                    )
                    assert result.returncode == 0, (
                        f"{template_name} ({architecture}, {access}, "
                        f"cached={cached}, protected={protected}): "
                        f"{result.stdout}{result.stderr}"
                    )


def test_cached_service_and_routers_use_cache_aside() -> None:
    service = render_template(
        "module/module_service.py.j2", **{**RENDER_CONTEXT, "cached": True}
    )
    assert 'CACHE_NAMESPACE = "tasks"' in service
    assert "def __init__(self, db: Session, cache: Cache):" in service
    assert "def get(self, tasks_id: int) -> TaskRead:" in service
    assert "TaskRead.model_validate_json(cached)" in service
    assert "self.cache.set(key, result.model_dump_json())" in service
    assert "self.cache.delete(cache_key(CACHE_NAMESPACE, tasks_id))" in service
    assert "self.db.commit()\n        self.cache.delete" in service

    for protected in (False, True):
        context = {**RENDER_CONTEXT, "cached": True, "protected": protected}
        router = render_template("module/module_router.py.j2", **context)
        assert "from backend.infra.redis.cache import Cache, get_cache" in router
        assert "CacheDep = Annotated[Cache, Depends(get_cache)]" in router
        assert "TaskService(db, cache)" in router

        test_source = render_template("module/module_test.py.j2", **context)
        assert "def test_tasks_get_is_cached(client, fake_cache):" in test_source
        assert "cache_key(" in test_source

    plain_service = render_template("module/module_service.py.j2", **RENDER_CONTEXT)
    assert "cache" not in plain_service
    plain_test = render_template("module/module_test.py.j2", **RENDER_CONTEXT)
    assert "fake_cache" not in plain_test
    protected_test = render_template(
        "module/module_test.py.j2", **{**RENDER_CONTEXT, "protected": True}
    )
    assert "fake_cache" not in protected_test
    assert "from backend.infra.redis.cache" not in protected_test


@ARCHITECTURES
def test_templates_have_no_app_package_leftovers(architecture: Architecture) -> None:
    context = render_context(architecture)
    for template_name in ALL_TEMPLATES:
        source = render_template(template_name, **context)
        assert not re.search(
            r"(?m)^(?:from|import) app[. ]",
            source,
        ), f"{template_name}: leftover application package import"
        assert not re.search(
            r"(?<![\w.-])app/",
            source,
        ), f"{template_name}: leftover application package path"


@ARCHITECTURES
def test_python_templates_are_format_stable(
    architecture: Architecture, tmp_path: Path
) -> None:
    context = render_context(architecture)
    layout = get_layout(architecture, tmp_path, PATHS)
    rendered = {
        "errors.py": render_template("app/errors.py.j2", **context),
        "main.py": render_template("project/base/main.py.j2", **context),
        "conftest.py": render_template("project/base/conftest.py.j2", **context),
        "session.py": render_template("app/session.py.j2", **context),
        "pagination.py": render_template("app/pagination.py.j2", **context),
        "exception_handlers.py": render_template(
            "app/exception_handlers.py.j2", **context
        ),
        "alembic_env.py": render_template("app/alembic_env.py.j2", **context),
    }

    for registry, template_name in (
        (layout.models_registry, "app/models_registry.py.j2"),
        (layout.router_registry, "app/router_registry.py.j2"),
    ):
        registry.parent.mkdir(parents=True, exist_ok=True)
        registry.write_text(render_template(template_name, **context), encoding="utf-8")
    for module_name, model_name in (("tasks", "Task"), ("notes", "Note")):
        register_model(
            layout.models_registry,
            layout.module_imports(module_name).model,
            model_name,
        )
    register_router(layout, "tasks")
    rendered["models_registry.py"] = layout.models_registry.read_text(encoding="utf-8")
    rendered["router_registry.py"] = layout.router_registry.read_text(encoding="utf-8")

    config = render_template("app/config.py.j2", **context)
    config_path = tmp_path / "config.py"
    config_path.write_text(config, encoding="utf-8")
    register_auth_settings(config_path, app_package="backend")
    rendered["config.py"] = config_path.read_text(encoding="utf-8")

    for file_name, source in rendered.items():
        file_path = tmp_path / file_name
        file_path.write_text(source, encoding="utf-8")
        result = ruff("format", "--check", str(file_path))
        assert result.returncode == 0, f"{file_name}: {result.stdout}{result.stderr}"


@ARCHITECTURES
def test_ruff_config_ignores_the_architecture_registries(
    architecture: Architecture,
) -> None:
    source = render_template(
        "project/base/ruff.toml.j2", **render_context(architecture)
    )
    layout = get_layout(architecture, Path("project"), PATHS)

    for registry in (layout.models_registry, layout.router_registry):
        relative = registry.relative_to(layout.project_dir).as_posix()
        assert f'"{relative}" = ["I001"' in source
    assert '"backend/core/config.py" = ["I001"]' in source


def test_ruff_config_without_migrations_drops_exclude() -> None:
    source = render_template(
        "project/base/ruff.toml.j2", **{**RENDER_CONTEXT, "migrations_dir": None}
    )
    assert "extend-exclude" not in source
    assert '"backend/api/v1/router.py"' in source

    with_migrations = render_template("project/base/ruff.toml.j2", **RENDER_CONTEXT)
    assert 'extend-exclude = ["db/migrations/versions"]' in with_migrations


def test_compose_templates_do_not_manage_migrations() -> None:
    postgres_compose = render_template(
        "project/base/docker-compose.postgres.yml.j2", access="sync"
    )
    assert "alembic revision" not in postgres_compose
    assert "alembic upgrade" not in postgres_compose
    assert "migrate:" not in postgres_compose
    assert "service_completed_successfully" not in postgres_compose
    assert "image: backend:dev" not in postgres_compose
    assert "tests_db:" not in postgres_compose
    assert "postgres_data:" in postgres_compose


def test_postgres_compose_and_dockerignore_are_generated(
    tmp_path: Path,
) -> None:
    postgres_dir = tmp_path / "postgres"
    postgres_dir.mkdir()

    create_docker_compose(postgres_dir, access=DatabaseAccess.SYNC)
    create_dockerignore(postgres_dir)
    create_ruff_config(
        postgres_dir, get_layout(Architecture.LAYERED, postgres_dir, ProjectPaths())
    )

    postgres_compose = (postgres_dir / "docker-compose.yml").read_text(encoding="utf-8")
    dockerignore = (postgres_dir / ".dockerignore").read_text(encoding="utf-8")
    ruff_config = (postgres_dir / "ruff.toml").read_text(encoding="utf-8")

    assert "tests_db:" not in postgres_compose
    assert ".env" in dockerignore
    assert ".venv/" in dockerignore
    assert "alembic/versions" in ruff_config


def test_generated_ci_runs_only_lint_and_tests(tmp_path: Path) -> None:
    create_ci_workflow(tmp_path, DatabaseEngine.SQLITE, access=DatabaseAccess.SYNC)

    workflow = (tmp_path / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )

    assert "push:" in workflow
    assert "pull_request:" in workflow
    assert "uv run ruff check app tests" in workflow
    assert "uv run pytest" in workflow
    assert "mypy" not in workflow
    assert "uv build" not in workflow
    assert "DATABASE_URL: sqlite:///./app.db" in workflow
    assert "TEST_DATABASE_URL: sqlite:///./app_test.db" in workflow
    assert "services:" not in workflow
    assert "hashFiles('app/auth/config.py')" in workflow


def test_generated_postgres_ci_starts_database_service(tmp_path: Path) -> None:
    create_ci_workflow(tmp_path, DatabaseEngine.POSTGRES, access=DatabaseAccess.SYNC)

    workflow = (tmp_path / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )

    assert "image: postgres:17-alpine" in workflow
    assert "- 5432:5432" in workflow
    assert (
        "TEST_DATABASE_URL: "
        "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/app_test"
    ) in workflow


ASYNC_PROJECT_PYTHON_TEMPLATES = (
    "project/base/conftest.py.j2",
    "app/alembic_env.py.j2",
    "app/session.py.j2",
)


def test_async_project_python_templates_compile() -> None:
    for database in ("postgres", "sqlite"):
        context = {**RENDER_CONTEXT, "database": database, "access": "async"}
        for template_name in ASYNC_PROJECT_PYTHON_TEMPLATES:
            source = render_template(template_name, **context)
            compile(source, template_name, "exec")


def test_async_project_python_templates_are_format_stable(tmp_path: Path) -> None:
    context = {**RENDER_CONTEXT, "access": "async"}
    for template_name in ASYNC_PROJECT_PYTHON_TEMPLATES:
        file_path = tmp_path / Path(template_name).name.removesuffix(".j2")
        file_path.write_text(
            render_template(template_name, **context), encoding="utf-8"
        )
        result = subprocess.run(
            [sys.executable, "-m", "ruff", "format", "--check", str(file_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, (
            f"{template_name}: {result.stdout}{result.stderr}"
        )


def test_async_session_uses_a_single_async_engine() -> None:
    session = render_template(
        "app/session.py.j2", **{**RENDER_CONTEXT, "access": "async"}
    )

    assert "engine = create_async_engine(settings.database.url, echo=False)" in session
    assert "SessionLocal = async_sessionmaker(" in session
    assert "async def get_db() -> AsyncGenerator[AsyncSession]:" in session
    assert "async with SessionLocal() as session:" in session
    assert "create_engine(" not in session
    assert "check_same_thread" not in session

    sync_session = render_template("app/session.py.j2", **RENDER_CONTEXT)
    assert "async" not in sync_session


def test_async_alembic_env_uses_async_engine() -> None:
    source = render_template(
        "app/alembic_env.py.j2", **{**RENDER_CONTEXT, "access": "async"}
    )

    assert "async_engine_from_config" in source
    assert "connection.run_sync(do_run_migrations)" in source
    assert "asyncio.run(run_async_migrations())" in source
    assert "poolclass=pool.NullPool" in source


def test_async_conftest_keeps_tests_sync_and_isolates_event_loops() -> None:
    source = render_template(
        "project/base/conftest.py.j2", **{**RENDER_CONTEXT, "access": "async"}
    )

    assert "poolclass=NullPool" in source
    assert 'isolation_level="AUTOCOMMIT"' in source
    assert "asyncio.run(reset_schema())" in source
    assert "def client(test_engine):" in source
    assert "async def override_get_db() -> AsyncGenerator[AsyncSession]:" in source
    assert "async def client" not in source


def test_async_env_example_uses_async_drivers() -> None:
    postgres = render_template(
        "app/env.example.j2", **{**RENDER_CONTEXT, "access": "async"}
    )
    sqlite = render_template(
        "app/env.example.j2",
        **{**RENDER_CONTEXT, "database": "sqlite", "access": "async"},
    )

    assert "DATABASE_URL=postgresql+asyncpg://" in postgres
    assert "TEST_DATABASE_URL=postgresql+asyncpg://" in postgres
    assert "psycopg" not in postgres
    assert "DATABASE_URL=sqlite+aiosqlite:///./app.db" in sqlite
    assert "TEST_DATABASE_URL=sqlite+aiosqlite:///./app_test.db" in sqlite

    sync_postgres = render_template("app/env.example.j2", **RENDER_CONTEXT)
    assert "DATABASE_URL=postgresql+psycopg://" in sync_postgres
    assert "asyncpg" not in sync_postgres


def test_async_compose_and_ci_use_async_drivers(tmp_path: Path) -> None:
    create_docker_compose(tmp_path, access=DatabaseAccess.ASYNC)
    compose = (tmp_path / "docker-compose.yml").read_text(encoding="utf-8")
    assert "DATABASE_URL: postgresql+asyncpg://" in compose
    assert "psycopg" not in compose

    postgres_dir = tmp_path / "postgres"
    sqlite_dir = tmp_path / "sqlite"
    create_ci_workflow(
        postgres_dir, DatabaseEngine.POSTGRES, access=DatabaseAccess.ASYNC
    )
    create_ci_workflow(sqlite_dir, DatabaseEngine.SQLITE, access=DatabaseAccess.ASYNC)
    postgres_ci = (postgres_dir / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )
    sqlite_ci = (sqlite_dir / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )

    assert (
        "DATABASE_URL: postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/app"
    ) in postgres_ci
    assert (
        "TEST_DATABASE_URL: "
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/app_test"
    ) in postgres_ci
    assert "DATABASE_URL: sqlite+aiosqlite:///./app.db" in sqlite_ci
    assert "TEST_DATABASE_URL: sqlite+aiosqlite:///./app_test.db" in sqlite_ci


def test_readme_documents_sync_code_in_async_projects_only() -> None:
    async_readme = render_template(
        "project/base/README.md.j2", **{**RENDER_CONTEXT, "access": "async"}
    )
    sync_readme = render_template("project/base/README.md.j2", **RENDER_CONTEXT)

    assert "run_in_threadpool" in async_readme
    assert "AsyncSession.run_sync" in async_readme
    assert "run_in_threadpool" not in sync_readme


def test_readme_initializes_database_and_explains_redis_for_sqlite() -> None:
    sqlite_readme = render_template(
        "project/base/README.md.j2", **{**RENDER_CONTEXT, "database": "sqlite"}
    )
    postgres_readme = render_template("project/base/README.md.j2", **RENDER_CONTEXT)

    for readme in (sqlite_readme, postgres_readme):
        assert "pyarch db init" in readme
        assert 'pyarch db upgrade --message "describe schema change"' in readme
    assert "docker run -d --name demo-redis -p 6379:6379 redis:7-alpine" in (
        sqlite_readme
    )
    assert "REDIS__URL" in sqlite_readme
    assert "## Redis" not in postgres_readme
