"""
Create a base for any project.
"""

from pathlib import Path

from pyarch.config.models import (
    Architecture,
    DatabaseAccess,
    DatabaseEngine,
    ProjectPaths,
)
from pyarch.generators.common.commands import run_command
from pyarch.generators.common.filesystem import (
    DEFAULT_PROJECT_PATHS,
    create_empty_dir,
    create_empty_file,
)
from pyarch.generators.common.gitignore import (
    BASE_GITIGNORE_ENTRIES,
    ensure_gitignore_entries,
)
from pyarch.generators.common.renderer import create_file_from_template
from pyarch.generators.integration.redis import REDIS_IMAGE
from pyarch.generators.layouts import Layout, get_layout

# Must match the python image in the Dockerfile and the CI interpreter.
PROJECT_PYTHON_VERSION = "3.13"


def create_base_dir(
    project_dir: Path,
    project_name: str,
    database: DatabaseEngine,
    *,
    access: DatabaseAccess,
    architecture: Architecture = Architecture.LAYERED,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> Path:

    project_dir.mkdir(parents=True, exist_ok=False)

    # Plain application layout: no build backend, no src/<name> package.
    run_command(
        "uv",
        "init",
        "--name",
        project_name,
        "--app",
        "--no-package",
        "--python",
        PROJECT_PYTHON_VERSION,
        "--no-workspace",
        ".",
        cwd=project_dir,
    )

    # .gitignote
    ensure_gitignore_entries(project_dir, "base", BASE_GITIGNORE_ENTRIES)

    if database is DatabaseEngine.POSTGRES:
        create_dockerfile(project_dir, paths=paths)
        create_dockerignore(project_dir, paths=paths)
        create_docker_compose(project_dir, access=access)

    create_ruff_config(project_dir, get_layout(architecture, project_dir, paths))
    create_ci_workflow(project_dir, database, access=access, paths=paths)

    # docs
    create_docs_dir(project_dir)

    return project_dir


def create_dockerfile(
    project_dir: Path,
    *,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> None:
    create_file_from_template(
        template_name="project/base/Dockerfile.j2",
        output_path=project_dir / "Dockerfile",
        app_package=paths.application,
        python_version=PROJECT_PYTHON_VERSION,
    )


def create_dockerignore(
    project_dir: Path,
    *,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> None:
    create_file_from_template(
        template_name="project/base/dockerignore.j2",
        output_path=project_dir / ".dockerignore",
        tests_dir=paths.tests,
        migrations_dir=paths.migrations,
    )


def create_docker_compose(project_dir: Path, *, access: DatabaseAccess) -> None:
    create_file_from_template(
        template_name="project/base/docker-compose.postgres.yml.j2",
        output_path=project_dir / "docker-compose.yml",
        access=access.value,
    )


def create_ruff_config(project_dir: Path, layout: Layout) -> None:
    create_file_from_template(
        template_name="project/base/ruff.toml.j2",
        output_path=project_dir / "ruff.toml",
        app_package=layout.app_package,
        migrations_dir=layout.paths.migrations,
        models_registry=layout.models_registry.relative_to(project_dir).as_posix(),
        router_registry=layout.router_registry.relative_to(project_dir).as_posix(),
    )


def create_ci_workflow(
    project_dir: Path,
    database: DatabaseEngine,
    *,
    access: DatabaseAccess,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> None:
    create_file_from_template(
        template_name="project/base/ci.yml.j2",
        output_path=project_dir / ".github" / "workflows" / "ci.yml",
        app_package=paths.application,
        tests_dir=paths.tests,
        python_version=PROJECT_PYTHON_VERSION,
        database=database.value,
        access=access.value,
    )


def create_docs_dir(project_dir: Path) -> None:
    docs_dir = create_empty_dir(project_dir / "docs")
    create_empty_file(docs_dir / "RBAC.md")
    create_empty_file(docs_dir / "ARCHITECTURE.md")


def create_readme_file(
    project_dir: Path,
    project_name: str,
    database: str,
    *,
    access: DatabaseAccess,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> None:
    create_file_from_template(
        template_name="project/base/README.md.j2",
        output_path=project_dir / "README.md",
        project_name=project_name,
        database=database,
        access=access.value,
        app_package=paths.application,
        redis_image=REDIS_IMAGE,
    )
