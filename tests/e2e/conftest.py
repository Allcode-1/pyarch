"""End-to-end tests drive the real `pyarch` CLI against freshly generated projects.

They are slow (dependency installs; Docker image builds for the `docker` marker),
so the default `pytest` run deselects them. Run them with `uv run pytest -m e2e`.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from e2e_support import docker_available

E2E_DIR = Path(__file__).parent


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    docker_checked: bool | None = None
    for item in items:
        if E2E_DIR not in item.path.parents:
            continue
        item.add_marker(pytest.mark.e2e)
        if item.get_closest_marker("docker") is None:
            continue
        if docker_checked is None:
            docker_checked = docker_available()
        if not docker_checked:
            item.add_marker(pytest.mark.skip(reason="Docker daemon is unavailable"))


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    """An empty directory to run `pyarch init` in."""

    directory = tmp_path / "workspace"
    directory.mkdir()
    yield directory
