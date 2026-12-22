import shutil
from pathlib import Path

from pyarch.config.models import (
    Architecture,
    DatabaseAccess,
    DatabaseEngine,
    ProjectPaths,
)
from pyarch.generators.common.changes import record_write
from pyarch.generators.common.commands import run_command, uv_add
from pyarch.generators.common.filesystem import (
    DEFAULT_PROJECT_PATHS,
    create_module_path,
)
from pyarch.generators.common.renderer import create_file_from_template
from pyarch.generators.layouts import Layout, get_layout

COMMON_RUNTIME_DEPENDENCIES = (
    "fastapi",
    "uvicorn",
    "python-dotenv",
    "pydantic-settings",
)

SQL_RUNTIME_DEPENDENCIES = {
    DatabaseAccess.SYNC: ("sqlalchemy", "alembic"),
    DatabaseAccess.ASYNC: ("sqlalchemy[asyncio]", "alembic"),
}

DATABASE_RUNTIME_DEPENDENCIES = {
    (DatabaseEngine.POSTGRES, DatabaseAccess.SYNC): ("psycopg[binary]",),
    (DatabaseEngine.SQLITE, DatabaseAccess.SYNC): (),
    # asyncpg, not psycopg: psycopg async cannot run on the Windows Proactor loop.
    (DatabaseEngine.POSTGRES, DatabaseAccess.ASYNC): ("asyncpg",),
    (DatabaseEngine.SQLITE, DatabaseAccess.ASYNC): ("aiosqlite",),
}

COMMON_DEV_DEPENDENCIES = (
    "pytest",
    "httpx",
    "ruff",
    "mypy",
)


def create_app_skeleton(
    project_dir: Path,
    database: DatabaseEngine,
    *,
    access: DatabaseAccess,
    architecture: Architecture = Architecture.LAYERED,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> Path:
    layout = get_layout(architecture, project_dir, paths)
    install_dependencies(project_dir, database, access)

    generated_main = project_dir / "main.py"
    if generated_main.exists():
        generated_main.unlink()

    app_path = create_module_path(layout.app_path)
    create_app_structure(layout)
    create_database_setup(project_dir, app_path, database, access, paths=paths)
    create_test_setup(project_dir, access, paths=paths)

    initialize_alembic(project_dir, access, paths=paths)

    return app_path


def install_dependencies(
    project_dir: Path,
    database: DatabaseEngine,
    access: DatabaseAccess,
) -> None:

    runtime_dependencies = list(COMMON_RUNTIME_DEPENDENCIES)
    runtime_dependencies.extend(SQL_RUNTIME_DEPENDENCIES[access])
    runtime_dependencies.extend(DATABASE_RUNTIME_DEPENDENCIES[(database, access)])

    uv_add(project_dir, *runtime_dependencies)
    uv_add(project_dir, *COMMON_DEV_DEPENDENCIES, dev=True)


def create_app_structure(layout: Layout) -> None:
    """Create the packages and layout-dependent files of the application."""

    create_file_from_template(
        template_name="project/base/main.py.j2",
        output_path=layout.app_path / "main.py",
        app_package=layout.app_package,
        router_registry_import=layout.router_registry_import,
    )

    for package_dir in layout.package_dirs():
        create_module_path(package_dir)

    for skeleton_file in layout.skeleton_files():
        create_file_from_template(
            template_name=skeleton_file.template,
            output_path=skeleton_file.path,
            app_package=layout.app_package,
        )


def create_database_setup(
    project_dir: Path,
    app_path: Path,
    database: DatabaseEngine,
    access: DatabaseAccess,
    *,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> None:

    create_file_from_template(
        template_name="app/config.py.j2",
        output_path=app_path / "core" / "config.py",
    )
    create_file_from_template(
        template_name="app/session.py.j2",
        output_path=app_path / "db" / "session.py",
        database=database.value,
        access=access.value,
        app_package=paths.application,
    )
    create_file_from_template(
        template_name="app/env.example.j2",
        output_path=project_dir / ".env.example",
        database=database.value,
        access=access.value,
    )
    # Ready-to-run local settings; never overwrite user values.
    env_path = project_dir / ".env"
    if not env_path.exists():
        record_write(env_path)
        shutil.copyfile(project_dir / ".env.example", env_path)


def create_test_setup(
    project_dir: Path,
    access: DatabaseAccess,
    *,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> None:

    tests_path = project_dir / paths.tests
    create_module_path(tests_path)

    create_file_from_template(
        template_name="project/base/conftest.py.j2",
        output_path=tests_path / "conftest.py",
        app_package=paths.application,
        access=access.value,
    )


def initialize_alembic(
    project_dir: Path,
    access: DatabaseAccess,
    *,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> None:
    if paths.migrations is None:
        return

    migrations_dir = paths.migrations
    run_command("uv", "run", "alembic", "init", migrations_dir, cwd=project_dir)

    create_file_from_template(
        template_name="app/alembic_env.py.j2",
        output_path=project_dir / migrations_dir / "env.py",
        app_package=paths.application,
        access=access.value,
    )
