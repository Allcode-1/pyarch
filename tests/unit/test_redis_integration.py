import ast
from pathlib import Path

import pytest

from pyarch.config.models import ProjectPaths
from pyarch.generators.common.renderer import render_template
from pyarch.generators.integration import redis

PATHS = ProjectPaths(application="backend", tests="checks", migrations="migrations")


def make_project(root: Path, *, with_compose: bool, with_env: bool = True) -> None:
    app_path = root / PATHS.application
    (app_path / "core").mkdir(parents=True)
    (app_path / "core" / "config.py").write_text(
        render_template("layered/config.py.j2"), encoding="utf-8"
    )
    (root / PATHS.tests).mkdir()
    (root / PATHS.tests / "conftest.py").write_text(
        render_template("project/base/conftest.py.j2", app_package=PATHS.application),
        encoding="utf-8",
    )
    env_example = render_template("layered/env.example.j2", database="postgres")
    (root / ".env.example").write_text(env_example, encoding="utf-8")
    if with_env:
        (root / ".env").write_text(env_example, encoding="utf-8")
    if with_compose:
        (root / "docker-compose.yml").write_text(
            render_template("project/base/docker-compose.postgres.yml.j2"),
            encoding="utf-8",
        )


@pytest.fixture
def commands(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(
        redis, "run_command", lambda *command, cwd=None: calls.append(command)
    )
    return calls


def test_redis_integration_wires_project_with_compose(
    tmp_path: Path, commands: list[tuple[str, ...]]
) -> None:
    make_project(tmp_path, with_compose=True)

    redis.create_redis_integration(tmp_path, project_name="demo", paths=PATHS)

    assert commands == [("uv", "add", "redis"), ("uv", "add", "--dev", "fakeredis")]
    redis_path = tmp_path / "backend" / "infra" / "redis"
    for name in ("__init__.py", "config.py", "cache.py"):
        ast.parse((redis_path / name).read_text(encoding="utf-8"))
    assert (tmp_path / "backend" / "infra" / "__init__.py").is_file()
    assert 'key_prefix: str = "demo"' in (redis_path / "config.py").read_text(
        encoding="utf-8"
    )

    config = (tmp_path / "backend" / "core" / "config.py").read_text(encoding="utf-8")
    ast.parse(config)
    assert "from backend.infra.redis.config import RedisSettings" in config
    assert f"    {redis.REDIS_SETTINGS_FIELD_LINE}" in config.splitlines()

    conftest = (tmp_path / "checks" / "conftest.py").read_text(encoding="utf-8")
    ast.parse(conftest)
    assert "from backend.infra.redis.cache import RedisCache, get_cache" in conftest

    for env_name in (".env", ".env.example"):
        env = (tmp_path / env_name).read_text(encoding="utf-8")
        assert "REDIS__URL=redis://localhost:6379/0" in env
        assert "REDIS_PORT=6379" in env

    compose = (tmp_path / "docker-compose.yml").read_text(encoding="utf-8")
    assert "  redis:\n    image: redis:7-alpine\n" in compose
    assert f"REDIS__URL: {redis.REDIS_COMPOSE_URL}" in compose


def test_redis_integration_without_compose_or_env(
    tmp_path: Path, commands: list[tuple[str, ...]]
) -> None:
    make_project(tmp_path, with_compose=False, with_env=False)

    created = redis.create_redis_integration(tmp_path, project_name="demo", paths=PATHS)

    assert not (tmp_path / "docker-compose.yml").exists()
    assert not (tmp_path / ".env").exists()
    assert tmp_path / "docker-compose.yml" not in created
    env_example = (tmp_path / ".env.example").read_text(encoding="utf-8")
    assert "REDIS__URL=" in env_example
    assert "REDIS_PORT" not in env_example


def test_redis_integration_rejects_existing_files_before_installing(
    tmp_path: Path, commands: list[tuple[str, ...]]
) -> None:
    make_project(tmp_path, with_compose=False)
    redis.create_redis_integration(tmp_path, project_name="demo", paths=PATHS)
    commands.clear()

    with pytest.raises(FileExistsError, match="Redis integration files already exist"):
        redis.create_redis_integration(tmp_path, project_name="demo", paths=PATHS)

    assert commands == []


def test_redis_integration_reports_unknown_compose_api_service(
    tmp_path: Path, commands: list[tuple[str, ...]]
) -> None:
    make_project(tmp_path, with_compose=True)

    with pytest.raises(ValueError, match=r"\[compose\]"):
        redis.create_redis_integration(
            tmp_path,
            project_name="demo",
            paths=PATHS,
            compose_api_service="backend-api",
        )
