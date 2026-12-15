from pathlib import Path

import pytest

from pyarch.config.manifest import (
    ManifestError,
    create_manifest,
    find_project_root,
    load_manifest,
    save_manifest,
)
from pyarch.config.models import (
    ComposeServices,
    DatabaseAccess,
    DatabaseEngine,
    ProjectPaths,
)


def test_manifest_round_trip_and_project_root_discovery(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    manifest = create_manifest(project_dir, "project", DatabaseEngine.SQLITE)
    manifest.state.modules.append("tasks")
    manifest.state.integrations.append("auth")
    manifest.state.cached_modules.append("tasks")
    manifest.state.protected_modules.append("tasks")
    save_manifest(project_dir, manifest)

    nested_dir = project_dir / "app" / "api" / "v1"
    nested_dir.mkdir(parents=True)

    loaded_manifest = load_manifest(project_dir)

    assert find_project_root(nested_dir) == project_dir
    assert loaded_manifest.project.name == "project"
    assert loaded_manifest.database.engine is DatabaseEngine.SQLITE
    assert loaded_manifest.state.modules == ["tasks"]
    assert loaded_manifest.state.integrations == ["auth"]
    assert loaded_manifest.state.cached_modules == ["tasks"]
    assert loaded_manifest.state.protected_modules == ["tasks"]
    assert loaded_manifest.paths == ProjectPaths()


def test_manifest_without_cached_modules_key_loads_empty(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    create_manifest(project_dir, "project", DatabaseEngine.SQLITE)
    manifest_path = project_dir / "pyarch.toml"
    manifest_text = manifest_path.read_text(encoding="utf-8")
    manifest_path.write_text(
        manifest_text.replace("cached_modules = []\n", "", 1),
        encoding="utf-8",
    )

    loaded_manifest = load_manifest(project_dir)

    assert "cached_modules" not in manifest_path.read_text(encoding="utf-8")
    assert loaded_manifest.state.cached_modules == []


def test_legacy_manifest_without_protected_modules_key_loads_empty(
    tmp_path: Path,
) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    create_manifest(project_dir, "project", DatabaseEngine.SQLITE)
    manifest_path = project_dir / "pyarch.toml"
    manifest_text = manifest_path.read_text(encoding="utf-8")
    manifest_path.write_text(
        manifest_text.replace("cached_modules = []\n", "", 1).replace(
            "protected_modules = []\n", "", 1
        ),
        encoding="utf-8",
    )

    loaded_manifest = load_manifest(project_dir)

    assert "protected_modules" not in manifest_path.read_text(encoding="utf-8")
    assert loaded_manifest.state.cached_modules == []
    assert loaded_manifest.state.protected_modules == []


def test_load_manifest_rejects_non_list_protected_modules(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    manifest = create_manifest(project_dir, "project", DatabaseEngine.SQLITE)
    manifest.state.protected_modules = ["tasks", 42]  # type: ignore[list-item]
    save_manifest(project_dir, manifest)

    with pytest.raises(ManifestError, match="'protected_modules' must be an array"):
        load_manifest(project_dir)


def test_load_manifest_rejects_non_list_cached_modules(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    manifest = create_manifest(project_dir, "project", DatabaseEngine.SQLITE)
    manifest.state.cached_modules = ["tasks", 42]  # type: ignore[list-item]
    save_manifest(project_dir, manifest)

    with pytest.raises(ManifestError, match="'cached_modules' must be an array"):
        load_manifest(project_dir)


def test_manifest_custom_paths_round_trip(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    paths = ProjectPaths(
        application="backend",
        tests="checks",
        migrations="db/migrations",
    )
    create_manifest(project_dir, "project", DatabaseEngine.POSTGRES, paths)

    loaded_manifest = load_manifest(project_dir)

    assert loaded_manifest.paths == paths


def test_manifest_without_migrations_round_trip(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    paths = ProjectPaths(migrations=None)
    create_manifest(project_dir, "project", DatabaseEngine.SQLITE, paths)

    loaded_manifest = load_manifest(project_dir)

    assert loaded_manifest.paths == paths
    assert "migrations" not in (project_dir / "pyarch.toml").read_text(encoding="utf-8")


def test_manifest_without_compose_table_keeps_defaults(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    create_manifest(project_dir, "project", DatabaseEngine.POSTGRES)

    loaded_manifest = load_manifest(project_dir)

    assert loaded_manifest.compose == ComposeServices()
    assert "[compose]" not in (project_dir / "pyarch.toml").read_text(encoding="utf-8")


def test_manifest_compose_overrides_round_trip(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    manifest = create_manifest(project_dir, "project", DatabaseEngine.POSTGRES)
    manifest.compose = ComposeServices(api="backend", db="postgres_db")
    save_manifest(project_dir, manifest)

    loaded_manifest = load_manifest(project_dir)

    assert loaded_manifest.compose == ComposeServices(api="backend", db="postgres_db")


def test_manifest_partial_compose_overrides_round_trip(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    manifest = create_manifest(project_dir, "project", DatabaseEngine.POSTGRES)
    manifest.compose = ComposeServices(db="postgres_db")
    save_manifest(project_dir, manifest)

    loaded_manifest = load_manifest(project_dir)

    assert loaded_manifest.compose == ComposeServices(api=None, db="postgres_db")
    manifest_text = (project_dir / "pyarch.toml").read_text(encoding="utf-8")
    assert "api_service" not in manifest_text


def test_load_manifest_rejects_non_table_compose(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    create_manifest(project_dir, "project", DatabaseEngine.POSTGRES)
    manifest_path = project_dir / "pyarch.toml"
    manifest_text = manifest_path.read_text(encoding="utf-8")
    manifest_path.write_text(
        manifest_text.replace("[project]", 'compose = "api"\n\n[project]', 1),
        encoding="utf-8",
    )

    with pytest.raises(ManifestError, match="'compose' must be a TOML table"):
        load_manifest(project_dir)


@pytest.mark.parametrize(
    "application",
    ["my-app", "class", "a/b", "2fast", ""],
)
def test_project_paths_rejects_invalid_application(application: str) -> None:
    with pytest.raises(ValueError, match="Application package"):
        ProjectPaths(application=application)


@pytest.mark.parametrize(
    "tests",
    ["../x", "my-tests", "def", "a/b"],
)
def test_project_paths_rejects_invalid_tests(tests: str) -> None:
    with pytest.raises(ValueError, match="Tests directory"):
        ProjectPaths(tests=tests)


@pytest.mark.parametrize(
    "migrations",
    ["../x", "/etc/alembic", "C:/alembic", "src\\migrations", ""],
)
def test_project_paths_rejects_invalid_migrations(migrations: str) -> None:
    with pytest.raises(ValueError, match="Migrations directory"):
        ProjectPaths(migrations=migrations)


def test_load_manifest_rejects_invalid_paths(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    create_manifest(project_dir, "project", DatabaseEngine.SQLITE)
    manifest_text = (project_dir / "pyarch.toml").read_text(encoding="utf-8")
    (project_dir / "pyarch.toml").write_text(
        manifest_text.replace('application = "app"', 'application = "my-app"'),
        encoding="utf-8",
    )

    with pytest.raises(ManifestError, match="Application package"):
        load_manifest(project_dir)


def test_manifest_defaults_to_async_database_access(tmp_path: Path) -> None:
    manifest = create_manifest(tmp_path, "project", DatabaseEngine.SQLITE)

    assert manifest.database.access is DatabaseAccess.ASYNC
    assert 'access = "async"' in (tmp_path / "pyarch.toml").read_text(encoding="utf-8")
    assert load_manifest(tmp_path).database.access is DatabaseAccess.ASYNC


def test_manifest_round_trips_sync_database_access(tmp_path: Path) -> None:
    create_manifest(
        tmp_path, "project", DatabaseEngine.POSTGRES, access=DatabaseAccess.SYNC
    )

    loaded = load_manifest(tmp_path)

    assert loaded.database.engine is DatabaseEngine.POSTGRES
    assert loaded.database.access is DatabaseAccess.SYNC


def test_load_manifest_rejects_unknown_database_access(tmp_path: Path) -> None:
    create_manifest(tmp_path, "project", DatabaseEngine.SQLITE)
    manifest_path = tmp_path / "pyarch.toml"
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8").replace(
            'access = "async"', 'access = "threads"'
        ),
        encoding="utf-8",
    )

    with pytest.raises(ManifestError):
        load_manifest(tmp_path)
