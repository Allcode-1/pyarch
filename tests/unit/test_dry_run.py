import subprocess
from pathlib import Path

import pytest

from pyarch.config.manifest import ManifestError, create_manifest, load_manifest
from pyarch.config.models import DatabaseAccess, DatabaseEngine, ProjectPaths
from pyarch.errors import PyArchError
from pyarch.generators.common.renderer import render_template
from pyarch.services.add_integration import add_integration
from pyarch.services.dry_run import ChangeKind, dry_run

PATHS = ProjectPaths(application="backend", tests="checks", migrations="migrations")


@pytest.fixture(autouse=True)
def forbid_subprocesses(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"dry run executed a command: {args}")

    monkeypatch.setattr(subprocess, "run", fail)


def make_project(root: Path, access: DatabaseAccess = DatabaseAccess.SYNC) -> None:
    app_path = root / PATHS.application
    (app_path / "core").mkdir(parents=True)
    (app_path / "core" / "config.py").write_text(
        render_template("app/config.py.j2"), encoding="utf-8"
    )
    (root / PATHS.tests).mkdir()
    (root / PATHS.tests / "conftest.py").write_text(
        render_template(
            "project/base/conftest.py.j2",
            app_package=PATHS.application,
            access=access.value,
        ),
        encoding="utf-8",
    )
    env_example = render_template(
        "app/env.example.j2", database="postgres", access=access.value
    )
    (root / ".env.example").write_text(env_example, encoding="utf-8")
    (root / ".env").write_text(env_example, encoding="utf-8")
    (root / "docker-compose.yml").write_text(
        render_template(
            "project/base/docker-compose.postgres.yml.j2", access=access.value
        ),
        encoding="utf-8",
    )
    (root / ".venv").mkdir()
    (root / ".venv" / "marker").write_text("ignored", encoding="utf-8")
    create_manifest(root, "demo", DatabaseEngine.POSTGRES, PATHS, access=access)


def snapshot(root: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}


def test_dry_run_reports_changes_without_touching_project(tmp_path: Path) -> None:
    make_project(tmp_path)
    before = snapshot(tmp_path)

    report = dry_run(lambda root: add_integration("redis", start=root), tmp_path)

    assert snapshot(tmp_path) == before
    assert report.project_root == tmp_path.resolve()
    changes = {change.path.as_posix(): change.kind for change in report.changes}
    assert changes == {
        ".env": ChangeKind.MODIFY,
        ".env.example": ChangeKind.MODIFY,
        "backend/core/config.py": ChangeKind.MODIFY,
        "backend/infra/__init__.py": ChangeKind.CREATE,
        "backend/infra/redis/__init__.py": ChangeKind.CREATE,
        "backend/infra/redis/cache.py": ChangeKind.CREATE,
        "backend/infra/redis/config.py": ChangeKind.CREATE,
        "checks/conftest.py": ChangeKind.MODIFY,
        "docker-compose.yml": ChangeKind.MODIFY,
        "pyarch.toml": ChangeKind.MODIFY,
    }
    assert report.commands == (
        ("uv", "add", "redis"),
        ("uv", "add", "--dev", "fakeredis"),
    )

    config_change = next(
        change for change in report.changes if change.path.name == "config.py"
    )
    diff = config_change.unified_diff()
    assert diff is not None
    assert "+from backend.infra.redis.config import RedisSettings" in diff


def test_dry_run_reports_real_project_paths_in_errors(tmp_path: Path) -> None:
    make_project(tmp_path)
    existing = tmp_path / "backend" / "infra" / "redis" / "cache.py"
    existing.parent.mkdir(parents=True)
    existing.write_text("", encoding="utf-8")

    with pytest.raises(PyArchError) as error:
        dry_run(lambda root: add_integration("redis", start=root), tmp_path)

    message = str(error.value)
    assert str(existing.resolve()) in message
    assert "pyarch-dry-run-" not in message


def test_dry_run_async_project_reads_access_from_manifest(tmp_path: Path) -> None:
    make_project(tmp_path, DatabaseAccess.ASYNC)
    before = snapshot(tmp_path)
    assert load_manifest(tmp_path).database.access is DatabaseAccess.ASYNC

    report = dry_run(lambda root: add_integration("redis", start=root), tmp_path)

    assert snapshot(tmp_path) == before
    changes = {change.path.as_posix(): change.kind for change in report.changes}
    assert changes["backend/infra/redis/cache.py"] is ChangeKind.CREATE
    assert changes["checks/conftest.py"] is ChangeKind.MODIFY
    assert changes["pyarch.toml"] is ChangeKind.MODIFY
    cache_change = next(
        change for change in report.changes if change.path.name == "cache.py"
    )
    diff = cache_change.unified_diff()
    assert diff is not None
    assert "redis.asyncio" in diff


@pytest.mark.parametrize(
    "error_type", [PermissionError, ManifestError], ids=lambda cls: cls.__name__
)
def test_dry_run_translates_error_subclasses_and_keeps_notes(
    tmp_path: Path, error_type: type[Exception]
) -> None:
    make_project(tmp_path)

    def fail(root: Path) -> None:
        error = error_type(f"cannot write {root / 'file.txt'}")
        error.add_note(f"checked {root}")
        raise error

    with pytest.raises(error_type) as error:
        dry_run(fail, tmp_path)

    real_root = str(tmp_path.resolve())
    assert str(error.value) == f"cannot write {Path(real_root, 'file.txt')}"
    assert error.value.__notes__ == [f"checked {real_root}"]
