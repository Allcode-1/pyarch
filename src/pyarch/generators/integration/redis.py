from pathlib import Path

from pyarch.config.models import DatabaseAccess, ProjectManifest, ProjectPaths
from pyarch.errors import PyArchError
from pyarch.generators.common.commands import run_command
from pyarch.generators.common.compose_edit import (
    insert_compose_service,
    insert_service_dependency,
    insert_service_environment,
)
from pyarch.generators.common.filesystem import (
    DEFAULT_PROJECT_PATHS,
    append_text_once,
    create_module_path,
)
from pyarch.generators.common.renderer import create_file_from_template
from pyarch.generators.common.source_edit import (
    SETTINGS_CLASS_NAME,
    SETTINGS_FIELDS_MARKER,
    SETTINGS_IMPORTS_MARKER,
    insert_class_body_line,
    insert_import,
)
from pyarch.generators.integration.spec import IntegrationSpec

REDIS_INTEGRATION_NAME = "redis"
REDIS_SETTINGS_FIELD_LINE = "redis: RedisSettings = RedisSettings()"
REDIS_ENV_MARKER = "# PyArch redis integration"
REDIS_COMPOSE_SERVICE = "redis"
REDIS_COMPOSE_URL = "redis://redis:6379/0"
REDIS_IMAGE = "redis:7-alpine"
REDIS_COMPOSE_BODY = (
    f"image: {REDIS_IMAGE}",
    "ports:",
    '  - "${REDIS_PORT:-6379}:6379"',
    "healthcheck:",
    '  test: ["CMD", "redis-cli", "ping"]',
    "  interval: 5s",
    "  timeout: 3s",
    "  retries: 10",
)
REDIS_CONFTEST_MARKER = "# PyArch redis integration: in-memory cache"
REDIS_RUNTIME_DEPENDENCIES = ("redis",)
REDIS_DEV_DEPENDENCIES = ("fakeredis",)
DEFAULT_COMPOSE_API_SERVICE = "api"


def redis_env_block(*, with_compose: bool) -> str:
    lines = [
        "",
        REDIS_ENV_MARKER,
        "REDIS__URL=redis://localhost:6379/0",
        "# REDIS__TTL_SECONDS=300",
        "# REDIS__FAILURE_COOLDOWN_SECONDS=30",
    ]
    if with_compose:
        lines.append(
            "# Host port published by docker compose; keep REDIS__URL in sync."
        )
        lines.append("REDIS_PORT=6379")
    return "\n".join(lines) + "\n"


def redis_conftest_block(app_package: str, *, access: DatabaseAccess) -> str:
    client_class = "FakeAsyncRedis" if access is DatabaseAccess.ASYNC else "FakeRedis"
    return f"""

{REDIS_CONFTEST_MARKER}
@pytest.fixture(autouse=True)
def fake_cache():
    import fakeredis

    from {app_package}.core.config import settings
    from {app_package}.infra.redis.cache import RedisCache, get_cache

    cache = RedisCache(
        fakeredis.{client_class}(decode_responses=True),
        key_prefix=settings.redis.key_prefix,
        default_ttl_seconds=settings.redis.ttl_seconds,
    )
    fastapi_app.dependency_overrides[get_cache] = lambda: cache
    yield cache
    fastapi_app.dependency_overrides.pop(get_cache, None)
"""


def redis_infra_paths(project_dir: Path, paths: ProjectPaths) -> tuple[Path, Path]:
    infra_path = project_dir / paths.application / "infra"
    return infra_path, infra_path / "redis"


def redis_tracked_files(
    project_dir: Path, manifest: ProjectManifest
) -> tuple[Path, ...]:
    paths = manifest.paths
    infra_path, redis_path = redis_infra_paths(project_dir, paths)
    return (
        infra_path / "__init__.py",
        redis_path / "__init__.py",
        redis_path / "config.py",
        redis_path / "cache.py",
        project_dir / paths.application / "core" / "config.py",
        project_dir / paths.tests / "conftest.py",
        project_dir / ".env.example",
        project_dir / ".env",
        project_dir / "docker-compose.yml",
        project_dir / "pyproject.toml",
        project_dir / "uv.lock",
    )


def redis_tracked_dirs(
    project_dir: Path, manifest: ProjectManifest
) -> tuple[Path, ...]:
    return redis_infra_paths(project_dir, manifest.paths)


def create_redis_integration(
    project_dir: Path,
    *,
    project_name: str,
    access: DatabaseAccess,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
    compose_api_service: str | None = None,
) -> tuple[Path, ...]:
    app_path = project_dir / paths.application
    infra_path, redis_path = redis_infra_paths(project_dir, paths)
    core_config = app_path / "core" / "config.py"
    conftest = project_dir / paths.tests / "conftest.py"
    compose_file = project_dir / "docker-compose.yml"

    for required in (core_config, conftest):
        if not required.is_file():
            raise PyArchError(f"Required project file is missing: {required}")

    targets = (
        ("redis/config.py.j2", redis_path / "config.py"),
        ("redis/cache.py.j2", redis_path / "cache.py"),
    )
    existing_targets = [path for _, path in targets if path.exists()]
    if existing_targets:
        existing = ", ".join(str(path) for path in existing_targets)
        raise PyArchError(f"Redis integration files already exist: {existing}")

    install_redis_dependencies(project_dir)

    created_files: list[Path] = []
    create_module_path(infra_path)
    create_module_path(redis_path)
    created_files.extend((infra_path / "__init__.py", redis_path / "__init__.py"))
    created_files.extend(
        create_file_from_template(
            template_name,
            output_path,
            app_package=paths.application,
            project_name=project_name,
            access=access.value,
        )
        for template_name, output_path in targets
    )
    created_files.append(
        register_redis_settings(core_config, app_package=paths.application)
    )
    created_files.append(
        append_redis_conftest(conftest, app_package=paths.application, access=access)
    )

    with_compose = compose_file.is_file()
    env_block = redis_env_block(with_compose=with_compose)
    created_files.append(append_redis_env(project_dir / ".env.example", env_block))
    env_path = project_dir / ".env"
    if env_path.exists():
        created_files.append(append_redis_env(env_path, env_block))

    if with_compose:
        created_files.append(
            register_redis_compose(
                compose_file,
                api_service=compose_api_service or DEFAULT_COMPOSE_API_SERVICE,
            )
        )

    return tuple(created_files)


def generate_redis_integration(
    project_dir: Path, manifest: ProjectManifest
) -> tuple[Path, ...]:
    return create_redis_integration(
        project_dir,
        project_name=manifest.project.name,
        access=manifest.database.access,
        paths=manifest.paths,
        compose_api_service=manifest.compose.api,
    )


def install_redis_dependencies(project_dir: Path) -> None:
    run_command("uv", "add", *REDIS_RUNTIME_DEPENDENCIES, cwd=project_dir)
    run_command("uv", "add", "--dev", *REDIS_DEV_DEPENDENCIES, cwd=project_dir)


def register_redis_settings(core_config: Path, *, app_package: str) -> Path:
    insert_import(
        core_config,
        f"from {app_package}.infra.redis.config import RedisSettings",
        marker=SETTINGS_IMPORTS_MARKER,
    )
    insert_class_body_line(
        core_config,
        REDIS_SETTINGS_FIELD_LINE,
        class_name=SETTINGS_CLASS_NAME,
        marker=SETTINGS_FIELDS_MARKER,
    )
    return core_config


def append_redis_conftest(
    conftest: Path, *, app_package: str, access: DatabaseAccess
) -> Path:
    append_text_once(
        conftest,
        REDIS_CONFTEST_MARKER,
        redis_conftest_block(app_package, access=access),
    )
    return conftest


def append_redis_env(env_file: Path, env_block: str) -> Path:
    append_text_once(env_file, REDIS_ENV_MARKER, env_block)
    return env_file


def register_redis_compose(compose_file: Path, *, api_service: str) -> Path:
    insert_compose_service(compose_file, REDIS_COMPOSE_SERVICE, REDIS_COMPOSE_BODY)
    try:
        insert_service_environment(
            compose_file, api_service, "REDIS__URL", REDIS_COMPOSE_URL
        )
        # service_started, not service_healthy: the cache is optional, so an
        # unhealthy Redis must not keep the API down.
        insert_service_dependency(
            compose_file, api_service, REDIS_COMPOSE_SERVICE, "service_started"
        )
    except PyArchError as error:
        raise PyArchError(
            f"{error}. Set `api_service` in the [compose] table of pyarch.toml "
            "if the API service has a different name."
        ) from error
    return compose_file


REDIS_SPEC = IntegrationSpec(
    name=REDIS_INTEGRATION_NAME,
    tracked_files=redis_tracked_files,
    tracked_dirs=redis_tracked_dirs,
    generate=generate_redis_integration,
    summary="Redis cache for single-item reads",
)
