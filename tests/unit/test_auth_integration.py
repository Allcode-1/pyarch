import ast
from pathlib import Path

import pytest

from pyarch.config.manifest import create_manifest, load_manifest
from pyarch.config.models import (
    Architecture,
    DatabaseAccess,
    DatabaseEngine,
    ProjectPaths,
)
from pyarch.errors import PyArchError
from pyarch.generators.common import commands as command_runner
from pyarch.generators.common.filesystem import DEFAULT_PROJECT_PATHS
from pyarch.generators.common.renderer import render_template
from pyarch.generators.integration import auth
from pyarch.generators.integration.auth import AUTH_SPEC
from pyarch.generators.layouts import get_layout
from pyarch.services.add_integration import add_integration

LEGACY_CORE_CONFIG = """from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


class PaginationSettings(BaseModel):
    default_limit: int = 50
    max_limit: int = 100


class Settings(BaseSettings):
    database_url: str
    pagination: PaginationSettings = PaginationSettings()

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
    )


settings = Settings()  # type: ignore[call-arg]
"""


def test_auth_integration_registers_into_core_config_without_markers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_path = tmp_path / "app"
    (app_path / "models").mkdir(parents=True)
    (app_path / "models" / "__init__.py").write_text(
        "# pyarch:model-imports\n\n__all__ = [\n    # pyarch:model-exports\n]\n",
        encoding="utf-8",
    )
    (app_path / "api" / "v1").mkdir(parents=True)
    (app_path / "api" / "v1" / "router.py").write_text(
        "# pyarch:router-imports\n# pyarch:router-includes\n", encoding="utf-8"
    )
    (app_path / "core").mkdir()
    core_config = app_path / "core" / "config.py"
    core_config.write_text(LEGACY_CORE_CONFIG, encoding="utf-8")

    commands: list[tuple[str, ...]] = []
    monkeypatch.setattr(
        command_runner,
        "run_command",
        lambda *command, cwd=None: commands.append(command),
    )

    created = auth.create_auth_integration(
        get_layout(Architecture.LAYERED, tmp_path, DEFAULT_PROJECT_PATHS),
        access=DatabaseAccess.SYNC,
    )
    assert created

    text = core_config.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[2] == "from app.auth.config import AuthJWTSettings"
    assert "    auth_jwt: AuthJWTSettings = AuthJWTSettings()" in lines
    assert lines.index(
        "    auth_jwt: AuthJWTSettings = AuthJWTSettings()"
    ) < lines.index("settings = Settings()  # type: ignore[call-arg]")
    ast.parse(text)

    router_text = (app_path / "api" / "v1" / "router.py").read_text(encoding="utf-8")
    assert "from app.auth.routes import router as auth_router" in router_text
    assert "v1_router.include_router(auth_router)" in router_text
    models_text = (app_path / "models" / "__init__.py").read_text(encoding="utf-8")
    assert "from app.models.user import User" in models_text


def test_auth_integration_rejects_missing_core_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_path = tmp_path / "app"
    (app_path / "models").mkdir(parents=True)
    (app_path / "models" / "__init__.py").write_text(
        "# pyarch:model-imports\n# pyarch:model-exports\n", encoding="utf-8"
    )
    (app_path / "api" / "v1").mkdir(parents=True)
    (app_path / "api" / "v1" / "router.py").write_text(
        "# pyarch:router-imports\n# pyarch:router-includes\n", encoding="utf-8"
    )

    def fail_on_command(*command: str, cwd: Path | None = None) -> None:
        raise AssertionError(f"Unexpected command: {command}")

    monkeypatch.setattr(command_runner, "run_command", fail_on_command)

    with pytest.raises(PyArchError, match="core"):
        auth.create_auth_integration(
            get_layout(Architecture.LAYERED, tmp_path, DEFAULT_PROJECT_PATHS),
            access=DatabaseAccess.SYNC,
        )


def build_skeleton(project_dir: Path, paths: ProjectPaths) -> None:
    app_path = project_dir / paths.application

    models_dir = app_path / "models"
    models_dir.mkdir(parents=True)
    (models_dir / "__init__.py").write_text(
        render_template("app/models_registry.py.j2"), encoding="utf-8"
    )

    router_dir = app_path / "api" / "v1"
    router_dir.mkdir(parents=True)
    (router_dir / "router.py").write_text(
        render_template("app/router_registry.py.j2"), encoding="utf-8"
    )

    core_dir = app_path / "core"
    core_dir.mkdir(parents=True)
    (core_dir / "config.py").write_text(
        render_template("app/config.py.j2"), encoding="utf-8"
    )

    project_dir.joinpath(".env.example").write_text("DATABASE_URL=\n", encoding="utf-8")


def snapshot_tree(root: Path) -> dict[str, bytes | None]:
    """Every file (bytes) and directory (None) below ``root``."""

    return {
        path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
        for path in sorted(root.rglob("*"))
    }


def test_add_integration_rolls_back_every_write_of_the_real_auth_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = ProjectPaths(application="backend", tests="checks")
    build_skeleton(tmp_path, paths)
    create_manifest(
        tmp_path, "demo", DatabaseEngine.SQLITE, paths=paths, access=DatabaseAccess.SYNC
    )
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".env\n", encoding="utf-8")
    before = snapshot_tree(tmp_path)

    def fake_uv_add(*command: str, cwd: Path | None = None) -> None:
        assert cwd is not None
        (cwd / "pyproject.toml").write_text("[project]\n# added\n", encoding="utf-8")
        (cwd / "uv.lock").write_text("lock", encoding="utf-8")

    def fail_last_step(*_args: object, **_kwargs: object) -> Path:
        raise RuntimeError("gitignore failed")

    monkeypatch.setattr(command_runner, "run_command", fake_uv_add)
    monkeypatch.setattr(auth, "ensure_gitignore_entries", fail_last_step)

    with pytest.raises(RuntimeError, match="gitignore failed"):
        add_integration("auth", start=tmp_path)

    assert snapshot_tree(tmp_path) == before


def test_auth_integration_uses_custom_project_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = ProjectPaths(application="backend", tests="checks")
    build_skeleton(tmp_path, paths)

    commands: list[tuple[str, ...]] = []
    monkeypatch.setattr(
        command_runner,
        "run_command",
        lambda *command, cwd=None: commands.append(command),
    )

    created = auth.create_auth_integration(
        get_layout(Architecture.LAYERED, tmp_path, paths),
        access=DatabaseAccess.SYNC,
    )
    assert created

    python_files = sorted(
        [
            path
            for path in tmp_path.rglob("*.py")
            if ".venv" not in path.parts and "__pycache__" not in path.parts
        ]
    )
    assert python_files

    for file_path in python_files:
        content = file_path.read_text(encoding="utf-8")
        assert "from app." not in content, file_path
        assert "import app." not in content, file_path

    core_config = (tmp_path / "backend" / "core" / "config.py").read_text(
        encoding="utf-8"
    )
    assert "from backend.auth.config import AuthJWTSettings" in core_config
    assert "auth_jwt: AuthJWTSettings = AuthJWTSettings()" in core_config

    main_router = (tmp_path / "backend" / "api" / "v1" / "router.py").read_text(
        encoding="utf-8"
    )
    assert "from backend.auth.routes import router as auth_router" in main_router

    models_init = (tmp_path / "backend" / "models" / "__init__.py").read_text(
        encoding="utf-8"
    )
    assert "from backend.models.user import User" in models_init
    assert "from backend.models.refresh_session import RefreshSession" in models_init

    test_auth = (tmp_path / "checks" / "test_auth.py").read_text(encoding="utf-8")
    assert "from checks.helpers import" in test_auth
    assert "async def" not in (tmp_path / "backend" / "auth" / "service.py").read_text(
        encoding="utf-8"
    )


def test_auth_integration_async_generates_async_session_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = ProjectPaths(application="backend", tests="checks")
    build_skeleton(tmp_path, paths)
    monkeypatch.setattr(command_runner, "run_command", lambda *command, cwd=None: None)

    auth.create_auth_integration(
        get_layout(Architecture.LAYERED, tmp_path, paths),
        access=DatabaseAccess.ASYNC,
    )

    auth_path = tmp_path / "backend" / "auth"
    sources = {
        name: (auth_path / name).read_text(encoding="utf-8")
        for name in ("dependencies.py", "routes.py", "service.py")
    }
    for name, source in sources.items():
        ast.parse(source)
        assert "from sqlalchemy.ext.asyncio import AsyncSession" in source, name
        assert "from sqlalchemy.orm import Session" not in source, name

    service = sources["service.py"]
    assert "from starlette.concurrency import run_in_threadpool" in service
    assert "await run_in_threadpool(" in service
    assert "async def register_user(" in service
    assert "await db.commit()" in service
    assert "\n    db.commit()" not in service
    assert "async def get_current_user(" in sources["dependencies.py"]
    assert "await db.get(User, int(user_id))" in sources["dependencies.py"]
    routes = sources["routes.py"]
    assert "Annotated[AsyncSession, Depends(get_db)]" in routes
    assert "\ndef " not in routes
    assert "return await auth_service.login_user(username, password, db)" in routes

    test_auth = (tmp_path / "checks" / "test_auth.py").read_text(encoding="utf-8")
    ast.parse(test_auth)
    assert "async def" not in test_auth


def test_auth_integration_sync_generates_admin_seed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = ProjectPaths(application="backend", tests="checks")
    build_skeleton(tmp_path, paths)
    monkeypatch.setattr(command_runner, "run_command", lambda *command, cwd=None: None)

    auth.create_auth_integration(
        get_layout(Architecture.LAYERED, tmp_path, paths),
        access=DatabaseAccess.SYNC,
    )

    seed = (tmp_path / "backend" / "auth" / "seed_admin.py").read_text(encoding="utf-8")
    ast.parse(seed)
    assert "uv run python -m backend.auth.seed_admin" in seed
    assert "from sqlalchemy.orm import Session" in seed
    assert "async def" not in seed
    assert "asyncio" not in seed
    assert "role=UserRole.ADMIN" in seed
    assert "with SessionLocal() as db:" in seed

    service = (tmp_path / "backend" / "auth" / "service.py").read_text(encoding="utf-8")
    assert "role: UserRole = UserRole.USER," in service

    test_auth = (tmp_path / "checks" / "test_auth.py").read_text(encoding="utf-8")
    ast.parse(test_auth)
    assert "from backend.auth import seed_admin" in test_auth
    assert "def test_seed_admin_creates_admin_who_can_list_users(" in test_auth
    assert "async_sessionmaker" not in test_auth


def test_auth_integration_async_generates_async_admin_seed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = ProjectPaths(application="backend", tests="checks")
    build_skeleton(tmp_path, paths)
    monkeypatch.setattr(command_runner, "run_command", lambda *command, cwd=None: None)

    auth.create_auth_integration(
        get_layout(Architecture.LAYERED, tmp_path, paths),
        access=DatabaseAccess.ASYNC,
    )

    seed = (tmp_path / "backend" / "auth" / "seed_admin.py").read_text(encoding="utf-8")
    ast.parse(seed)
    assert "from sqlalchemy.ext.asyncio import AsyncSession" in seed
    assert "async def seed_admin(" in seed
    assert "await auth_service.register_user(payload, db, role=UserRole.ADMIN)" in seed
    assert "asyncio.run(run(payload))" in seed
    assert "await engine.dispose()" in seed

    test_auth = (tmp_path / "checks" / "test_auth.py").read_text(encoding="utf-8")
    ast.parse(test_auth)
    assert "async_sessionmaker(test_engine, expire_on_commit=False)" in test_auth
    assert "async def" not in test_auth


def test_auth_env_block_documents_admin_seed_placeholders(
    tmp_path: Path,
) -> None:
    env_file = tmp_path / ".env.example"

    auth.append_auth_env(env_file)

    lines = env_file.read_text(encoding="utf-8").splitlines()
    for name in ("ADMIN_USERNAME", "ADMIN_EMAIL", "ADMIN_PASSWORD"):
        assert any(line.startswith(f"# {name}=") for line in lines)
    assert not any(line.startswith("ADMIN_") for line in lines)
    assert "# ADMIN_PASSWORD=" in lines


def test_dockerignore_excludes_auth_private_key() -> None:
    rendered = render_template(
        "project/base/dockerignore.j2", migrations_dir="migrations", tests_dir="tests"
    )

    assert "certs/" in rendered.splitlines()


def test_auth_spec_generate_mounts_certs_into_api_service_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_dir = tmp_path / "demo"
    project_dir.mkdir()
    build_skeleton(project_dir, DEFAULT_PROJECT_PATHS)
    create_manifest(
        project_dir,
        "demo",
        DatabaseEngine.POSTGRES,
        paths=DEFAULT_PROJECT_PATHS,
        access=DatabaseAccess.SYNC,
    )
    compose_file = project_dir / "docker-compose.yml"
    compose_file.write_text(
        render_template("project/base/docker-compose.postgres.yml.j2", access="sync"),
        encoding="utf-8",
    )
    monkeypatch.setattr(command_runner, "run_command", lambda *command, cwd=None: None)
    manifest = load_manifest(project_dir)

    created = AUTH_SPEC.generate(project_dir, manifest)

    assert compose_file in created
    text = compose_file.read_text(encoding="utf-8")
    api_section = text.split("\n  api:\n")[1]
    assert api_section.count("      - ./certs:/app/certs:ro\n") == 1
    assert text.count("./certs:/app/certs:ro") == 1

    assert auth.register_auth_compose(compose_file, api_service="api") == compose_file
    assert compose_file.read_text(encoding="utf-8") == text


def test_auth_spec_generate_leaves_projects_without_compose_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_dir = tmp_path / "demo"
    project_dir.mkdir()
    build_skeleton(project_dir, DEFAULT_PROJECT_PATHS)
    create_manifest(
        project_dir,
        "demo",
        DatabaseEngine.SQLITE,
        paths=DEFAULT_PROJECT_PATHS,
        access=DatabaseAccess.SYNC,
    )
    monkeypatch.setattr(command_runner, "run_command", lambda *command, cwd=None: None)

    AUTH_SPEC.generate(project_dir, load_manifest(project_dir))

    assert not (project_dir / "docker-compose.yml").exists()
