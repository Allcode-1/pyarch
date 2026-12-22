import os
import subprocess
from pathlib import Path

import pytest

from pyarch.config.manifest import load_manifest
from pyarch.config.models import DatabaseAccess, DatabaseEngine, ProjectPaths
from pyarch.services.add_integration import add_integration
from pyarch.services.create_module import create_module
from pyarch.services.create_project import create_project

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize(
    "access",
    [DatabaseAccess.SYNC, DatabaseAccess.ASYNC],
    ids=["sync", "async"],
)
@pytest.mark.parametrize(
    "paths",
    [
        ProjectPaths(),
        ProjectPaths(application="backend", tests="checks", migrations="migrations"),
    ],
    ids=["default-paths", "custom-paths"],
)
def test_generated_project_supports_module_and_auth_workflow(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    paths: ProjectPaths,
    access: DatabaseAccess,
) -> None:
    monkeypatch.chdir(tmp_path)
    project_dir = create_project(
        "demo", DatabaseEngine.SQLITE, access=access, paths=paths
    )

    module_files = create_module("tasks", start=project_dir).created_files
    dashed_module_files = create_module("book_store", start=project_dir).created_files
    _, auth_files = add_integration("auth", start=project_dir)
    protected_module_files = create_module(
        "notes",
        start=project_dir,
        protected=True,
    ).created_files
    _, redis_files = add_integration("redis", start=project_dir)
    cached_module_files = create_module(
        "books", start=project_dir, cached=True
    ).created_files
    cached_protected_files = create_module(
        "drafts",
        start=project_dir,
        protected=True,
        cached=True,
    ).created_files

    manifest = load_manifest(project_dir)
    app_dir = project_dir / paths.application

    assert manifest.paths == paths
    assert manifest.database.access is access
    assert all(file_path.is_file() for file_path in module_files)
    assert all(file_path.is_file() for file_path in dashed_module_files)
    assert all(file_path.is_file() for file_path in auth_files)
    assert all(file_path.is_file() for file_path in protected_module_files)
    assert all(file_path.is_file() for file_path in redis_files)
    assert all(file_path.is_file() for file_path in cached_module_files)
    assert all(file_path.is_file() for file_path in cached_protected_files)
    assert manifest.state.modules == ["tasks", "book_store", "notes", "books", "drafts"]
    assert manifest.state.integrations == ["auth", "redis"]
    assert manifest.state.cached_modules == ["books", "drafts"]
    assert manifest.state.protected_modules == ["notes", "drafts"]
    assert (app_dir / "infra" / "redis" / "cache.py").is_file()
    assert "self.cache" not in (app_dir / "services" / "tasks.py").read_text(
        encoding="utf-8"
    )
    assert "cache_key" in (app_dir / "services" / "books.py").read_text(
        encoding="utf-8"
    )
    assert 'prefix="/book-stores",' in (app_dir / "api" / "v1" / "router.py").read_text(
        encoding="utf-8"
    )
    assert 'MODULE_PATH = "/api/v1/book-stores"' in (
        project_dir / paths.tests / "test_book_store.py"
    ).read_text(encoding="utf-8")
    assert not (project_dir / "docker-compose.yml").exists()
    assert not (project_dir / "Dockerfile").exists()
    assert (project_dir / paths.tests / "test_tasks.py").is_file()
    assert "get_current_active_user" in (app_dir / "api" / "v1" / "notes.py").read_text(
        encoding="utf-8"
    )
    if paths.application != "app":
        assert not (project_dir / "app").exists()

    driver = "+aiosqlite" if access is DatabaseAccess.ASYNC else ""
    environment = {
        **os.environ,
        "DATABASE_URL": f"sqlite{driver}:///./app.db",
        "TEST_DATABASE_URL": f"sqlite{driver}:///./app_test.db",
    }
    environment.pop("VIRTUAL_ENV", None)
    commands = (
        ("ruff", "check", paths.application, paths.tests),
        ("ruff", "format", "--check", paths.application, paths.tests),
        ("mypy", paths.application),
        ("pytest",),
    )
    for command in commands:
        result = subprocess.run(
            ("uv", "run", "python", "-m", *command),
            cwd=project_dir,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

        assert result.returncode == 0, result.stdout + result.stderr
