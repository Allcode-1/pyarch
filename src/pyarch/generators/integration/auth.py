from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from pyarch.config.models import (
    DatabaseAccess,
    DatabaseEngine,
    ProjectManifest,
    ProjectPaths,
)
from pyarch.generators.common.commands import run_command
from pyarch.generators.common.filesystem import (
    DEFAULT_PROJECT_PATHS,
    append_text_once,
    create_empty_dir,
    create_module_path,
)
from pyarch.generators.common.gitignore import (
    AUTH_GITIGNORE_ENTRIES,
    ensure_gitignore_entries,
)
from pyarch.generators.common.renderer import create_file_from_template
from pyarch.generators.common.source_edit import (
    ROUTER_IMPORTS_MARKER,
    ROUTER_INCLUDES_MARKER,
    SETTINGS_CLASS_NAME,
    SETTINGS_FIELDS_MARKER,
    SETTINGS_IMPORTS_MARKER,
    insert_class_body_line,
    insert_import,
    insert_statement,
)
from pyarch.generators.integration.spec import IntegrationSpec
from pyarch.generators.module.layered import (
    ensure_layered_project,
    pluralize_identifier,
    register_model,
)

AUTH_INTEGRATION_NAME = "auth"
AUTH_TABLE_NAMES = frozenset({"users", "refresh_sessions"})
AUTH_SETTINGS_FIELD_LINE = "auth_jwt: AuthJWTSettings = AuthJWTSettings()"
AUTH_ENV_MARKER = "# PyArch auth integration"
AUTH_ENV_BLOCK = f"""
{AUTH_ENV_MARKER}
AUTH_JWT__ALGORITHM=RS256
AUTH_JWT__ACCESS_TOKEN_EXPIRE_MINUTES=15
AUTH_JWT__REFRESH_TOKEN_EXPIRE_DAYS=30
# AUTH_JWT__PUBLIC_KEY_PATH=certs/public.pem
# AUTH_JWT__PRIVATE_KEY_PATH=certs/private.pem

# First admin user, created by the seed script (set a real password first):
# ADMIN_USERNAME=admin
# ADMIN_EMAIL=admin@example.com
# ADMIN_PASSWORD=
"""
AUTH_RUNTIME_DEPENDENCIES = (
    "pyjwt",
    "bcrypt",
    "pydantic[email]",
    "python-multipart",
    "cryptography",
)


def create_auth_integration(
    project_dir: Path,
    database: DatabaseEngine | str,
    *,
    access: DatabaseAccess,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> tuple[Path, ...]:
    database = DatabaseEngine(database)

    app_path = project_dir / paths.application
    auth_path = app_path / "auth"
    models_init = app_path / "models" / "__init__.py"
    main_router = app_path / "api" / "v1" / "router.py"

    core_config = app_path / "core" / "config.py"

    auth_targets = (
        ("layered/auth/config.py.j2", auth_path / "config.py"),
        ("layered/auth/dependencies.py.j2", auth_path / "dependencies.py"),
        ("layered/auth/routes.py.j2", auth_path / "routes.py"),
        ("layered/auth/schemas.py.j2", auth_path / "schemas.py"),
        ("layered/auth/seed_admin.py.j2", auth_path / "seed_admin.py"),
        ("layered/auth/service.py.j2", auth_path / "service.py"),
        ("layered/auth/tokens.py.j2", auth_path / "tokens.py"),
        ("layered/auth/utils.py.j2", auth_path / "utils.py"),
        ("layered/auth/user_model.py.j2", app_path / "models" / "user.py"),
        (
            "layered/auth/refresh_session_model.py.j2",
            app_path / "models" / "refresh_session.py",
        ),
        ("layered/auth/test_helpers.py.j2", project_dir / paths.tests / "helpers.py"),
        (
            "layered/auth/test_auth.py.j2",
            project_dir / paths.tests / "test_auth.py",
        ),
    )

    ensure_layered_project(models_init, main_router)
    if not core_config.is_file():
        raise FileNotFoundError(f"Required Layered file is missing: {core_config}")

    generated_targets = [path for _, path in auth_targets]
    generated_targets.extend(
        (
            project_dir / "certs" / "private.pem",
            project_dir / "certs" / "public.pem",
        )
    )

    existing_targets = [path for path in generated_targets if path.exists()]
    if existing_targets:
        existing = ", ".join(str(path) for path in existing_targets)
        raise FileExistsError(f"Auth integration files already exist: {existing}")

    install_auth_dependencies(project_dir)

    created_files: list[Path] = []
    create_module_path(auth_path)
    created_files.append(auth_path / "__init__.py")

    created_files.extend(
        create_file_from_template(
            template_name,
            output_path,
            app_package=paths.application,
            tests_dir=paths.tests,
            access=access.value,
        )
        for template_name, output_path in auth_targets
    )
    created_files.append(
        register_auth_settings(core_config, app_package=paths.application)
    )
    created_files.extend(create_auth_key_pair(project_dir / "certs"))

    register_model(models_init, "user", "User", app_package=paths.application)
    register_model(
        models_init,
        "refresh_session",
        "RefreshSession",
        app_package=paths.application,
    )
    register_auth_router(main_router, app_package=paths.application)
    created_files.append(append_auth_env(project_dir / ".env.example"))
    env_path = project_dir / ".env"
    if env_path.exists():
        created_files.append(append_auth_env(env_path))
    created_files.append(
        ensure_gitignore_entries(project_dir, "auth", AUTH_GITIGNORE_ENTRIES)
    )

    return tuple(created_files)


def install_auth_dependencies(project_dir: Path) -> None:
    run_command("uv", "add", *AUTH_RUNTIME_DEPENDENCIES, cwd=project_dir)


def create_auth_key_pair(certs_dir: Path) -> tuple[Path, Path]:
    create_empty_dir(certs_dir)
    private_path = certs_dir / "private.pem"
    public_path = certs_dir / "public.pem"

    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )
    public_key = private_key.public_key()

    private_path.write_bytes(
        private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    public_path.write_bytes(
        public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )

    return private_path, public_path


def register_auth_settings(core_config: Path, *, app_package: str) -> Path:
    insert_import(
        core_config,
        f"from {app_package}.auth.config import AuthJWTSettings",
        marker=SETTINGS_IMPORTS_MARKER,
    )
    insert_class_body_line(
        core_config,
        AUTH_SETTINGS_FIELD_LINE,
        class_name=SETTINGS_CLASS_NAME,
        marker=SETTINGS_FIELDS_MARKER,
    )
    return core_config


def register_auth_router(main_router: Path, *, app_package: str) -> None:
    insert_import(
        main_router,
        f"from {app_package}.auth.routes import router as auth_router",
        marker=ROUTER_IMPORTS_MARKER,
    )
    insert_statement(
        main_router,
        ["v1_router.include_router(auth_router)"],
        marker=ROUTER_INCLUDES_MARKER,
    )


def append_auth_env(env_file: Path) -> Path:
    append_text_once(env_file, AUTH_ENV_MARKER, AUTH_ENV_BLOCK)
    return env_file


def auth_tracked_files(
    project_dir: Path,
    manifest: ProjectManifest,
) -> tuple[Path, ...]:
    """Files the auth integration creates or edits (snapshotted for rollback)."""

    app_path = project_dir / manifest.paths.application
    auth_path = app_path / "auth"
    certs_path = project_dir / "certs"
    return (
        auth_path / "__init__.py",
        auth_path / "config.py",
        auth_path / "dependencies.py",
        auth_path / "routes.py",
        auth_path / "schemas.py",
        auth_path / "seed_admin.py",
        auth_path / "service.py",
        auth_path / "tokens.py",
        auth_path / "utils.py",
        app_path / "models" / "user.py",
        app_path / "models" / "refresh_session.py",
        project_dir / manifest.paths.tests / "helpers.py",
        project_dir / manifest.paths.tests / "test_auth.py",
        app_path / "core" / "config.py",
        certs_path / "private.pem",
        certs_path / "public.pem",
        app_path / "models" / "__init__.py",
        app_path / "api" / "v1" / "router.py",
        project_dir / ".env.example",
        project_dir / ".env",
        project_dir / ".gitignore",
        project_dir / "pyproject.toml",
        project_dir / "uv.lock",
    )


def auth_tracked_dirs(
    project_dir: Path,
    manifest: ProjectManifest,
) -> tuple[Path, ...]:
    """Directories auth owns and rollback removes when it created them."""

    app_path = project_dir / manifest.paths.application
    return (app_path / "auth", project_dir / "certs")


def _generate_auth(project_dir: Path, manifest: ProjectManifest) -> tuple[Path, ...]:
    for module_name in manifest.state.modules:
        if pluralize_identifier(module_name) in AUTH_TABLE_NAMES:
            raise ValueError(
                f"Auth integration tables conflict with module {module_name!r}"
            )
    return create_auth_integration(
        project_dir,
        manifest.database.engine,
        access=manifest.database.access,
        paths=manifest.paths,
    )


AUTH_SPEC = IntegrationSpec(
    name=AUTH_INTEGRATION_NAME,
    tracked_files=auth_tracked_files,
    tracked_dirs=auth_tracked_dirs,
    generate=_generate_auth,
    summary="JWT register/login/refresh, users table",
)
