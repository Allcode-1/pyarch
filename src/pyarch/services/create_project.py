import re
import shutil
from pathlib import Path
from uuid import uuid4

from pyarch.config.manifest import MANIFEST_NAME, create_manifest, find_project_root
from pyarch.config.models import (
    Architecture,
    DatabaseAccess,
    DatabaseEngine,
    ProjectPaths,
    validate_project_paths,
)
from pyarch.errors import PyArchError
from pyarch.generators.common.commands import run_command
from pyarch.generators.common.filesystem import DEFAULT_PROJECT_PATHS
from pyarch.generators.project.app import create_app_skeleton
from pyarch.generators.project.base import create_base_dir, create_readme_file

# PEP 508 distribution name; it doubles as the project directory name.
PROJECT_NAME_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")


def create_project(
    project_name: str,
    database: DatabaseEngine | str = DatabaseEngine.POSTGRES,
    *,
    access: DatabaseAccess | str = DatabaseAccess.ASYNC,
    architecture: Architecture | str = Architecture.LAYERED,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> Path:
    database = DatabaseEngine(database)
    access = DatabaseAccess(access)
    architecture = Architecture(architecture)
    validate_project_paths(paths)
    if not PROJECT_NAME_PATTERN.fullmatch(project_name):
        raise PyArchError(
            f"Invalid project name {project_name!r}: use letters, digits, '.', '_' "
            "or '-', starting and ending with a letter or digit"
        )
    project_dir = (Path.cwd() / project_name).resolve()

    if project_dir.exists():
        raise PyArchError(f"Project directory already exists: {project_dir}")

    try:
        parent_project = find_project_root(project_dir.parent)
    except PyArchError:
        pass
    else:
        raise PyArchError(
            f"Cannot create a project inside the PyArch project at {parent_project} "
            f"({MANIFEST_NAME} found); run `pyarch init` outside of it"
        )

    staging_dir = project_dir.parent / f".{project_dir.name}.pyarch-{uuid4().hex}"
    published = False

    try:
        create_base_dir(
            staging_dir,
            project_dir.name,
            database,
            access=access,
            architecture=architecture,
            paths=paths,
        )
        create_app_skeleton(
            staging_dir,
            database,
            access=access,
            architecture=architecture,
            paths=paths,
        )
        create_readme_file(
            staging_dir, project_name, database.value, access=access, paths=paths
        )
        create_manifest(
            staging_dir,
            project_name,
            database,
            paths,
            access=access,
            architecture=architecture,
        )
        staging_dir.rename(project_dir)
        published = True
        run_command("uv", "sync", "--reinstall", cwd=project_dir)
    except BaseException:
        shutil.rmtree(project_dir if published else staging_dir, ignore_errors=True)
        raise

    return project_dir
