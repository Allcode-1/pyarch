from collections.abc import Callable
from pathlib import Path

import pytest

from pyarch.config.manifest import create_manifest, load_manifest, save_manifest
from pyarch.config.models import (
    DatabaseAccess,
    DatabaseEngine,
    ProjectManifest,
    ProjectPaths,
)
from pyarch.generators.common.filesystem import DEFAULT_PROJECT_PATHS
from pyarch.generators.integration import auth, redis, registry
from pyarch.generators.integration.auth import AUTH_SPEC
from pyarch.generators.integration.redis import REDIS_SPEC
from pyarch.generators.integration.registry import get_integration
from pyarch.generators.integration.spec import IntegrationSpec
from pyarch.services.add_integration import add_integration


def make_project(
    tmp_path: Path,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
    access: DatabaseAccess = DatabaseAccess.SYNC,
) -> tuple[Path, ProjectManifest]:
    project_root = tmp_path / "demo"
    project_root.mkdir()
    create_manifest(
        project_root, "demo", DatabaseEngine.SQLITE, paths=paths, access=access
    )
    return project_root, load_manifest(project_root)


def fake_spec(
    name: str,
    generate: Callable[[Path, ProjectManifest], tuple[Path, ...]] | None = None,
    tracked_files: tuple[Path, ...] = (),
    tracked_dirs: tuple[Path, ...] = (),
) -> IntegrationSpec:
    return IntegrationSpec(
        name=name,
        tracked_files=lambda _project, _manifest: tracked_files,
        tracked_dirs=lambda _project, _manifest: tracked_dirs,
        generate=generate if generate is not None else lambda _project, _manifest: (),
    )


def test_get_integration_returns_registered_spec(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec = fake_spec("redis")
    monkeypatch.setitem(registry.INTEGRATIONS, "redis", spec)
    assert get_integration("redis") is spec


def test_get_integration_unknown_lists_available_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        registry,
        "INTEGRATIONS",
        {"redis": fake_spec("redis"), "auth": fake_spec("auth")},
    )
    with pytest.raises(NotImplementedError) as error:
        get_integration("celery")
    assert str(error.value) == (
        "Integration 'celery' does not have a generator yet. "
        "Available integrations: auth, redis"
    )


def test_add_integration_normalizes_name_and_saves_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root, _manifest = make_project(tmp_path)
    marker = project_root / "made-by-fake.txt"

    def generate(project: Path, _manifest: ProjectManifest) -> tuple[Path, ...]:
        marker.write_text("done", encoding="utf-8")
        return (marker,)

    monkeypatch.setitem(
        registry.INTEGRATIONS,
        "fake_name",
        fake_spec("fake_name", generate),
    )

    root, created = add_integration(" Fake-Name ", start=project_root)

    assert root == project_root
    assert created == (marker,)
    assert marker.read_text(encoding="utf-8") == "done"
    assert load_manifest(project_root).state.integrations == ["fake_name"]


def test_add_integration_rejects_unknown_integration(tmp_path: Path) -> None:
    project_root, _manifest = make_project(tmp_path)
    with pytest.raises(NotImplementedError, match="Available integrations: auth"):
        add_integration("celery", start=project_root)
    assert load_manifest(project_root).state.integrations == []


def test_add_integration_rejects_duplicate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root, manifest = make_project(tmp_path)
    manifest.state.integrations.append("fake")
    save_manifest(project_root, manifest)

    monkeypatch.setitem(registry.INTEGRATIONS, "fake", fake_spec("fake"))
    with pytest.raises(FileExistsError, match="'fake' is already registered"):
        add_integration("fake", start=project_root)


def test_add_integration_rejects_empty_name(tmp_path: Path) -> None:
    project_root, _manifest = make_project(tmp_path)
    with pytest.raises(ValueError, match="Integration name cannot be empty"):
        add_integration("  ", start=project_root)


def test_add_integration_rolls_back_when_generate_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root, _manifest = make_project(tmp_path)
    tracked_file = project_root / "app" / "note.txt"
    tracked_file.parent.mkdir(parents=True)
    tracked_file.write_text("before", encoding="utf-8")
    new_file = project_root / "app" / "fresh.txt"
    created_dir = project_root / "app" / "brand-new"

    def generate(_project: Path, _manifest: ProjectManifest) -> tuple[Path, ...]:
        tracked_file.write_text("after", encoding="utf-8")
        new_file.write_text("new", encoding="utf-8")
        created_dir.mkdir(parents=True)
        raise RuntimeError("generation failed")

    monkeypatch.setitem(
        registry.INTEGRATIONS,
        "fake",
        fake_spec(
            "fake",
            generate,
            tracked_files=(tracked_file, new_file),
            tracked_dirs=(created_dir,),
        ),
    )

    with pytest.raises(RuntimeError, match="generation failed"):
        add_integration("fake", start=project_root)

    assert tracked_file.read_text(encoding="utf-8") == "before"
    assert not new_file.exists()
    assert not created_dir.exists()
    assert load_manifest(project_root).state.integrations == []


def test_auth_spec_tracks_manifest_paths(tmp_path: Path) -> None:
    paths = ProjectPaths(application="backend", tests="checks")
    project_root, manifest = make_project(tmp_path, paths=paths)

    assert AUTH_SPEC.name == "auth"
    files = AUTH_SPEC.tracked_files(project_root, manifest)
    assert project_root / "backend" / "auth" / "config.py" in files
    assert project_root / "backend" / "auth" / "seed_admin.py" in files
    assert project_root / "backend" / "core" / "config.py" in files
    assert project_root / "checks" / "test_auth.py" in files
    assert project_root / "certs" / "private.pem" in files
    assert AUTH_SPEC.tracked_dirs(project_root, manifest) == (
        project_root / "backend" / "auth",
        project_root / "certs",
    )


@pytest.mark.parametrize("access", [DatabaseAccess.SYNC, DatabaseAccess.ASYNC])
def test_auth_spec_generate_delegates_to_create_auth_integration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    access: DatabaseAccess,
) -> None:
    project_root, manifest = make_project(tmp_path, access=access)
    calls: list[tuple[Path, DatabaseEngine, DatabaseAccess, ProjectPaths]] = []

    def fake_create(
        project_dir: Path,
        database: DatabaseEngine | str,
        *,
        access: DatabaseAccess,
        paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
    ) -> tuple[Path, ...]:
        calls.append((project_dir, DatabaseEngine(database), access, paths))
        return (project_dir / "made.py",)

    monkeypatch.setattr(auth, "create_auth_integration", fake_create)

    created = AUTH_SPEC.generate(project_root, manifest)

    assert created == (project_root / "made.py",)
    assert calls == [(project_root, DatabaseEngine.SQLITE, access, manifest.paths)]


@pytest.mark.parametrize("access", [DatabaseAccess.SYNC, DatabaseAccess.ASYNC])
def test_redis_spec_generate_passes_manifest_access(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    access: DatabaseAccess,
) -> None:
    project_root, manifest = make_project(tmp_path, access=access)
    calls: list[DatabaseAccess] = []

    def fake_create(
        project_dir: Path,
        *,
        project_name: str,
        access: DatabaseAccess,
        paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
        compose_api_service: str | None = None,
    ) -> tuple[Path, ...]:
        calls.append(access)
        return (project_dir / "made.py",)

    monkeypatch.setattr(redis, "create_redis_integration", fake_create)

    created = REDIS_SPEC.generate(project_root, manifest)

    assert created == (project_root / "made.py",)
    assert calls == [access]
