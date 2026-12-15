"""Atomicity end-to-end tests: a failing pyarch command must leave no traces.

Every failure scenario asserts exit code 1 with a clean ``Error:`` message and a
project tree that is byte-identical to the snapshot taken before the command.
"""

import hashlib
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from e2e_support import (
    assert_clean_failure,
    clean_env,
    run_pyarch,
    snapshot_tree,
)

# Keep rich output on a single line so substring assertions stay stable.
WIDE_OUTPUT = {"COLUMNS": "300"}

MODULE_FILE_TEMPLATES = (
    "app/models/{name}.py",
    "app/schemas/{name}.py",
    "app/repositories/{name}.py",
    "app/services/{name}.py",
    "app/api/v1/{name}.py",
    "tests/test_{name}.py",
)


def _running_as_root() -> bool:
    geteuid = getattr(os, "geteuid", None)
    if geteuid is None:
        return False
    return bool(geteuid()) == 0


#: Root ignores file permission bits on POSIX, so read-only files stay writable.
skip_if_root = pytest.mark.skipif(
    _running_as_root(), reason="root can write to read-only files on POSIX"
)


def _set_writable(path: Path) -> None:
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


def _tree_diff(
    expected: dict[str, str], actual: dict[str, str]
) -> dict[str, tuple[str | None, str | None]]:
    return {
        path: (expected.get(path), actual.get(path))
        for path in sorted(expected.keys() | actual.keys())
        if expected.get(path) != actual.get(path)
    }


def _assert_tree_unchanged(project: Path, before: dict[str, str]) -> None:
    changed = _tree_diff(before, snapshot_tree(project))
    assert not changed, f"project tree changed: {changed}"


@pytest.fixture(scope="module", params=["sync", "async"])
def shop(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Path:
    """One shared SQLite project per access mode with ``book`` and auth."""

    access = str(request.param)
    workspace = tmp_path_factory.mktemp(f"shop-workspace-{access}")
    run_pyarch(
        "init",
        "shop",
        "-d",
        "sqlite",
        "--access",
        access,
        "-y",
        cwd=workspace,
        env=WIDE_OUTPUT,
    )
    project = workspace / "shop"
    run_pyarch("generate", "module", "book", cwd=project, env=WIDE_OUTPUT)
    run_pyarch("add", "integration", "auth", cwd=project, env=WIDE_OUTPUT)
    return project


@skip_if_root
def test_generate_module_rolls_back_when_router_is_read_only(shop: Path) -> None:
    """A late OS error during module generation rolls every file back."""

    before = snapshot_tree(shop)
    router = shop / "app" / "api" / "v1" / "router.py"
    os.chmod(router, stat.S_IREAD)
    try:
        result = run_pyarch(
            "generate", "module", "contract", cwd=shop, env=WIDE_OUTPUT, check=False
        )
    finally:
        _set_writable(router)

    assert_clean_failure(result, "Permission denied")
    _assert_tree_unchanged(shop, before)
    assert "contract" not in (shop / "pyarch.toml").read_text(encoding="utf-8")
    for template in MODULE_FILE_TEMPLATES:
        assert not (shop / template.format(name="contract")).exists()


@skip_if_root
def test_add_integration_redis_rolls_back_when_conftest_is_read_only(
    shop: Path,
) -> None:
    """A late OS error while adding redis also undoes `uv add` dependency edits."""

    before = snapshot_tree(shop)
    conftest = shop / "tests" / "conftest.py"
    os.chmod(conftest, stat.S_IREAD)
    try:
        result = run_pyarch(
            "add", "integration", "redis", cwd=shop, env=WIDE_OUTPUT, check=False
        )
    finally:
        _set_writable(conftest)

    assert_clean_failure(result, "Permission denied")
    _assert_tree_unchanged(shop, before)
    assert "redis" not in (shop / "pyarch.toml").read_text(encoding="utf-8")
    assert not (shop / "app" / "infra" / "redis" / "cache.py").exists()


def test_generate_module_rejects_pre_existing_service_file(shop: Path) -> None:
    """A hand-written file in the module's way aborts the generation untouched."""

    before = snapshot_tree(shop)
    planted = shop / "app" / "services" / "author.py"
    content = b"from __future__ import annotations\n"
    planted.write_bytes(content)
    try:
        result = run_pyarch(
            "generate", "module", "author", cwd=shop, env=WIDE_OUTPUT, check=False
        )
        assert_clean_failure(result, "Module files already exist")
        _assert_tree_unchanged(
            shop,
            {**before, "app/services/author.py": hashlib.sha256(content).hexdigest()},
        )
    finally:
        planted.unlink()


@pytest.mark.parametrize(
    ("module_name", "expected_message"),
    [
        ("books", "would reuse table and URL 'books' of module 'book'"),
        ("user", "would reuse table 'users' of the auth integration"),
        ("users", "would reuse table 'users' of the auth integration"),
    ],
)
def test_generate_module_rejects_table_and_url_collisions(
    shop: Path, module_name: str, expected_message: str
) -> None:
    """Modules clashing with an existing table/URL prefix fail instead of breaking imports."""

    before = snapshot_tree(shop)
    result = run_pyarch(
        "generate", "module", module_name, cwd=shop, env=WIDE_OUTPUT, check=False
    )
    assert_clean_failure(result, expected_message)
    _assert_tree_unchanged(shop, before)


def test_generate_module_rejects_already_registered_module(shop: Path) -> None:
    before = snapshot_tree(shop)
    result = run_pyarch(
        "generate", "module", "book", cwd=shop, env=WIDE_OUTPUT, check=False
    )
    assert_clean_failure(result, "Module 'book' is already registered")
    _assert_tree_unchanged(shop, before)


def test_add_integration_rejects_already_registered_integration(shop: Path) -> None:
    before = snapshot_tree(shop)
    result = run_pyarch(
        "add", "integration", "auth", cwd=shop, env=WIDE_OUTPUT, check=False
    )
    assert_clean_failure(result, "Integration 'auth' is already registered")
    _assert_tree_unchanged(shop, before)


def test_generate_module_cache_without_redis_is_rejected(shop: Path) -> None:
    before = snapshot_tree(shop)
    result = run_pyarch(
        "generate", "module", "memo", "--cache", cwd=shop, env=WIDE_OUTPUT, check=False
    )
    assert_clean_failure(result, "requires redis integration")
    _assert_tree_unchanged(shop, before)
    assert not (shop / "app" / "models" / "memo.py").exists()


def test_dry_run_generate_module_changes_nothing(shop: Path) -> None:
    before = snapshot_tree(shop)
    listing = run_pyarch(
        "generate", "module", "widget", "--dry-run", cwd=shop, env=WIDE_OUTPUT
    )
    for expected in (
        "create app/models/widget.py",
        "create app/schemas/widget.py",
        "create app/repositories/widget.py",
        "create app/services/widget.py",
        "create app/api/v1/widget.py",
        "create tests/test_widget.py",
        "modify app/models/__init__.py",
        "modify app/api/v1/router.py",
        "modify pyarch.toml",
    ):
        assert expected in listing.stdout
    _assert_tree_unchanged(shop, before)

    diffing = run_pyarch(
        "generate",
        "module",
        "widget",
        "--dry-run",
        "--diff",
        cwd=shop,
        env=WIDE_OUTPUT,
    )
    assert "@@" in diffing.stdout
    assert "+++ b/app/models/widget.py" in diffing.stdout
    _assert_tree_unchanged(shop, before)


def test_dry_run_add_integration_redis_changes_nothing(shop: Path) -> None:
    before = snapshot_tree(shop)
    listing = run_pyarch(
        "add", "integration", "redis", "--dry-run", cwd=shop, env=WIDE_OUTPUT
    )
    for expected in (
        "create app/infra/__init__.py",
        "create app/infra/redis/__init__.py",
        "create app/infra/redis/config.py",
        "create app/infra/redis/cache.py",
        "modify app/core/config.py",
        "modify tests/conftest.py",
        "modify pyarch.toml",
        "Would run:",
        "uv add redis",
        "uv add --dev fakeredis",
    ):
        assert expected in listing.stdout
    _assert_tree_unchanged(shop, before)

    diffing = run_pyarch(
        "add",
        "integration",
        "redis",
        "--dry-run",
        "--diff",
        cwd=shop,
        env=WIDE_OUTPUT,
    )
    assert "@@" in diffing.stdout
    assert "+++ b/app/infra/redis/cache.py" in diffing.stdout
    _assert_tree_unchanged(shop, before)
    assert "redis" not in (shop / "pyarch.toml").read_text(encoding="utf-8")


def test_init_failure_during_dependency_install_leaves_no_project(
    workspace: Path,
) -> None:
    """With a network-disabled empty uv cache the install step fails mid-init."""

    empty_cache = workspace.parent / "empty-uv-cache"
    result = run_pyarch(
        "init",
        "demo",
        "-d",
        "sqlite",
        "-y",
        cwd=workspace,
        env={**WIDE_OUTPUT, "UV_OFFLINE": "1", "UV_CACHE_DIR": str(empty_cache)},
        check=False,
    )
    assert_clean_failure(result, "Command")
    assert not (workspace / "demo").exists()
    assert not list(workspace.glob(".demo.pyarch-*"))
    assert list(workspace.iterdir()) == []


def test_init_rejects_invalid_name(workspace: Path) -> None:
    result = run_pyarch(
        "init",
        "bad name",
        "-d",
        "sqlite",
        "-y",
        cwd=workspace,
        env=WIDE_OUTPUT,
        check=False,
    )
    assert_clean_failure(result, "Invalid project name")
    assert list(workspace.iterdir()) == []


def test_init_inside_existing_project_is_rejected(shop: Path) -> None:
    before = snapshot_tree(shop)
    result = run_pyarch(
        "init", "inner", "-d", "sqlite", "-y", cwd=shop, env=WIDE_OUTPUT, check=False
    )
    assert_clean_failure(result, "Cannot create a project inside")
    assert not (shop / "inner").exists()
    _assert_tree_unchanged(shop, before)


def test_closed_stdout_pipe_does_not_leak_traceback(shop: Path) -> None:
    """`--dry-run --diff` into a reader that goes away must not crash with a traceback."""

    process = subprocess.Popen(
        (
            sys.executable,
            "-m",
            "pyarch.main",
            "generate",
            "module",
            "gadget",
            "--dry-run",
            "--diff",
        ),
        cwd=shop,
        env=clean_env(WIDE_OUTPUT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert process.stdout is not None
    assert process.stderr is not None
    try:
        head = process.stdout.read(16)
        process.stdout.close()
        error_output = process.stderr.read()
        process.wait(timeout=300)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=30)

    assert head, "the CLI produced no stdout at all"
    assert "Traceback" not in error_output, error_output
