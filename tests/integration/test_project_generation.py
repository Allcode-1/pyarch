from pathlib import Path

import pytest

import pyarch.services.create_project as create_project_service
from pyarch.config.models import (
    Architecture,
    DatabaseAccess,
    DatabaseEngine,
    ProjectPaths,
)
from pyarch.errors import PyArchError


def test_create_project_removes_staging_directory_after_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def create_base_dir(
        project_dir: Path,
        project_name: str,
        database: DatabaseEngine,
        *,
        access: DatabaseAccess,
        architecture: Architecture,
        paths: ProjectPaths,
    ) -> Path:
        project_dir.mkdir()
        return project_dir

    def fail_to_create_app_skeleton(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("dependency installation failed")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(create_project_service, "create_base_dir", create_base_dir)
    monkeypatch.setattr(
        create_project_service,
        "create_app_skeleton",
        fail_to_create_app_skeleton,
    )

    with pytest.raises(RuntimeError, match="dependency installation failed"):
        create_project_service.create_project("demo")

    assert not (tmp_path / "demo").exists()
    assert not list(tmp_path.glob(".demo.pyarch-*"))


def test_create_project_publishes_completed_staging_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def create_base_dir(
        project_dir: Path,
        project_name: str,
        database: DatabaseEngine,
        *,
        access: DatabaseAccess,
        architecture: Architecture,
        paths: ProjectPaths,
    ) -> Path:
        project_dir.mkdir()
        return project_dir

    def create_app_skeleton(
        project_dir: Path,
        _database: DatabaseEngine,
        *,
        access: DatabaseAccess,
        architecture: Architecture,
        paths: ProjectPaths,
    ) -> None:
        (project_dir / paths.application).mkdir()
        (project_dir / paths.application / "main.py").touch()
        migrations = paths.migrations
        assert migrations is not None
        (project_dir / migrations).mkdir()
        (project_dir / migrations / "env.py").touch()

    def create_readme_file(
        project_dir: Path,
        _project_name: str,
        _database: str,
        *,
        access: DatabaseAccess,
        paths: ProjectPaths,
    ) -> None:
        (project_dir / "README.md").touch()

    def create_manifest(
        project_dir: Path,
        _project_name: str,
        _database: DatabaseEngine,
        paths: ProjectPaths,
        *,
        access: DatabaseAccess,
        architecture: Architecture,
    ) -> None:
        assert paths.application == "app"
        (project_dir / "pyarch.toml").touch()

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(create_project_service, "create_base_dir", create_base_dir)
    monkeypatch.setattr(
        create_project_service,
        "create_app_skeleton",
        create_app_skeleton,
    )
    monkeypatch.setattr(
        create_project_service,
        "create_readme_file",
        create_readme_file,
    )
    monkeypatch.setattr(create_project_service, "create_manifest", create_manifest)
    monkeypatch.setattr(
        create_project_service, "run_command", lambda *_args, **_kwargs: None
    )

    project_dir = create_project_service.create_project(
        "demo",
        DatabaseEngine.SQLITE,
    )

    assert project_dir == tmp_path / "demo"
    assert (project_dir / "pyarch.toml").is_file()
    assert (project_dir / "app" / "main.py").is_file()
    assert (project_dir / "alembic" / "env.py").is_file()
    assert not list(tmp_path.glob(".demo.pyarch-*"))


def test_create_project_rejects_invalid_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(PyArchError, match="valid Python identifier"):
        create_project_service.create_project(
            "demo",
            DatabaseEngine.SQLITE,
            paths=ProjectPaths(application="my-app"),
        )

    assert not (tmp_path / "demo").exists()
    assert not list(tmp_path.glob(".demo.pyarch-*"))


@pytest.mark.parametrize("name", ["my app", "-demo", "demo-", "demo/sub", "..", "дом"])
def test_create_project_rejects_invalid_names(
    name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(PyArchError, match="Invalid project name"):
        create_project_service.create_project(name, DatabaseEngine.SQLITE)

    assert list(tmp_path.iterdir()) == []


def test_create_project_rejects_nesting_inside_existing_project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "pyarch.toml").write_text("", encoding="utf-8")
    nested = tmp_path / "app"
    nested.mkdir()
    monkeypatch.chdir(nested)

    with pytest.raises(PyArchError, match="inside the PyArch project"):
        create_project_service.create_project("demo", DatabaseEngine.SQLITE)

    assert list(nested.iterdir()) == []


def test_create_project_threads_custom_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = ProjectPaths(
        application="backend",
        tests="checks",
        migrations="db/migrations",
    )
    seen: list[ProjectPaths] = []

    def create_base_dir(
        project_dir: Path,
        project_name: str,
        database: DatabaseEngine,
        *,
        access: DatabaseAccess,
        architecture: Architecture,
        paths: ProjectPaths,
    ) -> Path:
        seen.append(paths)
        project_dir.mkdir()
        return project_dir

    def create_app_skeleton(
        project_dir: Path,
        _database: DatabaseEngine,
        *,
        access: DatabaseAccess,
        architecture: Architecture,
        paths: ProjectPaths,
    ) -> None:
        seen.append(paths)

    def create_readme_file(
        project_dir: Path,
        _project_name: str,
        _database: str,
        *,
        access: DatabaseAccess,
        paths: ProjectPaths,
    ) -> None:
        seen.append(paths)
        (project_dir / "README.md").touch()

    def create_manifest(
        project_dir: Path,
        _project_name: str,
        _database: DatabaseEngine,
        paths: ProjectPaths,
        *,
        access: DatabaseAccess,
        architecture: Architecture,
    ) -> None:
        seen.append(paths)
        (project_dir / "pyarch.toml").touch()

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(create_project_service, "create_base_dir", create_base_dir)
    monkeypatch.setattr(
        create_project_service,
        "create_app_skeleton",
        create_app_skeleton,
    )
    monkeypatch.setattr(
        create_project_service,
        "create_readme_file",
        create_readme_file,
    )
    monkeypatch.setattr(create_project_service, "create_manifest", create_manifest)
    monkeypatch.setattr(
        create_project_service, "run_command", lambda *_args, **_kwargs: None
    )

    project_dir = create_project_service.create_project(
        "demo",
        DatabaseEngine.SQLITE,
        paths=paths,
    )

    assert project_dir == tmp_path / "demo"
    assert seen == [paths, paths, paths, paths]


@pytest.mark.parametrize(
    ("access_argument", "expected"),
    [
        (None, DatabaseAccess.ASYNC),
        (DatabaseAccess.SYNC, DatabaseAccess.SYNC),
        ("async", DatabaseAccess.ASYNC),
    ],
)
def test_create_project_threads_database_access(
    access_argument: DatabaseAccess | str | None,
    expected: DatabaseAccess,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, DatabaseAccess] = {}

    def create_base_dir(
        project_dir: Path,
        project_name: str,
        database: DatabaseEngine,
        *,
        access: DatabaseAccess,
        architecture: Architecture,
        paths: ProjectPaths,
    ) -> Path:
        seen["base"] = access
        project_dir.mkdir()
        return project_dir

    def create_app_skeleton(
        project_dir: Path,
        _database: DatabaseEngine,
        *,
        access: DatabaseAccess,
        architecture: Architecture,
        paths: ProjectPaths,
    ) -> None:
        seen["layered"] = access

    def create_readme_file(
        project_dir: Path,
        _project_name: str,
        _database: str,
        *,
        access: DatabaseAccess,
        paths: ProjectPaths,
    ) -> None:
        seen["readme"] = access

    def create_manifest(
        project_dir: Path,
        _project_name: str,
        _database: DatabaseEngine,
        paths: ProjectPaths,
        *,
        access: DatabaseAccess,
        architecture: Architecture,
    ) -> None:
        seen["manifest"] = access

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(create_project_service, "create_base_dir", create_base_dir)
    monkeypatch.setattr(
        create_project_service, "create_app_skeleton", create_app_skeleton
    )
    monkeypatch.setattr(
        create_project_service, "create_readme_file", create_readme_file
    )
    monkeypatch.setattr(create_project_service, "create_manifest", create_manifest)
    monkeypatch.setattr(
        create_project_service, "run_command", lambda *_args, **_kwargs: None
    )

    if access_argument is None:
        create_project_service.create_project("demo", DatabaseEngine.SQLITE)
    else:
        create_project_service.create_project(
            "demo", DatabaseEngine.SQLITE, access=access_argument
        )

    assert seen == {
        "base": expected,
        "layered": expected,
        "readme": expected,
        "manifest": expected,
    }
