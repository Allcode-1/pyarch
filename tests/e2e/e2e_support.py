"""Helpers for end-to-end tests that drive the real `pyarch` CLI."""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any

SNAPSHOT_IGNORED_DIRS = frozenset(
    {
        ".venv",
        "__pycache__",
        ".ruff_cache",
        ".mypy_cache",
        ".pytest_cache",
    }
)
SNAPSHOT_IGNORED_SUFFIXES = (".db", ".db-journal")


def clean_env(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """Environment for child processes without this repo's virtualenv leaking in."""

    environment = {**os.environ, "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}
    environment.pop("VIRTUAL_ENV", None)
    if extra:
        environment.update(extra)
    return environment


def run_pyarch(
    *args: str,
    cwd: Path,
    env: Mapping[str, str] | None = None,
    check: bool = True,
    timeout: float = 900,
) -> subprocess.CompletedProcess[str]:
    """Run the real CLI as a subprocess (same entry point as the `pyarch` script)."""

    result = subprocess.run(
        (sys.executable, "-m", "pyarch.main", *args),
        cwd=cwd,
        env=clean_env(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if check:
        assert result.returncode == 0, describe(result)
    return result


def run_in_project(
    project_dir: Path,
    *command: str,
    env: Mapping[str, str] | None = None,
    check: bool = True,
    timeout: float = 900,
) -> subprocess.CompletedProcess[str]:
    """Run a command inside a generated project, e.g. `uv run pytest`."""

    result = subprocess.run(
        command,
        cwd=project_dir,
        env=clean_env(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if check:
        assert result.returncode == 0, describe(result)
    return result


def describe(result: subprocess.CompletedProcess[str]) -> str:
    command = " ".join(map(str, result.args))
    return (
        f"`{command}` exited with {result.returncode}\n"
        f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
    )


def assert_clean_failure(
    result: subprocess.CompletedProcess[str], message: str | None = None
) -> None:
    """A user-facing failure: exit 1, `Error:` line, no Python traceback."""

    output = result.stdout + result.stderr
    assert result.returncode == 1, describe(result)
    assert "Traceback" not in output, describe(result)
    assert "Error:" in output, describe(result)
    if message is not None:
        assert message in output, describe(result)


def snapshot_tree(root: Path) -> dict[str, str]:
    """Map every project file (POSIX relative path) to a content hash.

    Tool caches, virtualenvs and SQLite databases are ignored; everything else,
    including pyproject.toml, uv.lock and pyarch.toml, is part of the snapshot.
    """

    snapshot: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if any(part in SNAPSHOT_IGNORED_DIRS for part in relative.parts):
            continue
        if path.is_dir():
            snapshot[relative.as_posix() + "/"] = "<dir>"
            continue
        if path.name.endswith(SNAPSHOT_IGNORED_SUFFIXES):
            continue
        snapshot[relative.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


def set_env_values(env_file: Path, values: Mapping[str, str]) -> None:
    """Replace or append KEY=VALUE lines in a generated `.env` file."""

    lines = env_file.read_text(encoding="utf-8").splitlines()
    pending = dict(values)
    for index, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if not line.lstrip().startswith("#") and key in pending:
            lines[index] = f"{key}={pending.pop(key)}"
    lines.extend(f"{key}={value}" for key, value in pending.items())
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http(
    method: str,
    url: str,
    payload: Any = None,
    *,
    headers: Mapping[str, str] | None = None,
    form: Mapping[str, str] | None = None,
    timeout: float = 30,
) -> tuple[int, Any]:
    """Minimal HTTP client: returns (status, decoded JSON body or text or None)."""

    request_headers = dict(headers or {})
    data: bytes | None = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        request_headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif payload is not None:
        data = json.dumps(payload).encode()
        request_headers["Content-Type"] = "application/json"

    request = urllib.request.Request(
        url, data=data, method=method, headers=request_headers
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()

    if not raw:
        return status, None
    try:
        return status, json.loads(raw)
    except json.JSONDecodeError:
        return status, raw.decode("utf-8", errors="replace")


def wait_for_http(url: str, *, timeout: float = 180) -> None:
    deadline = time.monotonic() + timeout
    last_error: object = None
    while time.monotonic() < deadline:
        try:
            status, _ = http("GET", url, timeout=5)
            if status == 200:
                return
            last_error = f"HTTP {status}"
        except (OSError, urllib.error.URLError) as error:
            last_error = error
        time.sleep(1)
    raise AssertionError(f"{url} did not answer 200 within {timeout}s: {last_error}")


def docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    result = subprocess.run(
        ("docker", "info", "--format", "{{.ServerVersion}}"),
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0
