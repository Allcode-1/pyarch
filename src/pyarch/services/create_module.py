from dataclasses import dataclass
from pathlib import Path

from pyarch.config.manifest import find_project_root, load_manifest, save_manifest
from pyarch.config.models import Architecture
from pyarch.generators.common.filesystem import rollback_file_changes
from pyarch.generators.integration.auth import AUTH_INTEGRATION_NAME, AUTH_TABLE_NAMES
from pyarch.generators.integration.redis import REDIS_INTEGRATION_NAME
from pyarch.generators.module.layered import (
    create_layered_module,
    normalize_module_name,
    pluralize_identifier,
)


@dataclass(frozen=True, slots=True)
class GeneratedModule:
    """Result of a successful module generation."""

    project_root: Path
    created_files: tuple[Path, ...]
    module_name: str
    resource_name: str


def create_module(
    module_name: str,
    start: Path | None = None,
    protected: bool = False,
    cached: bool = False,
) -> GeneratedModule:
    project_root = find_project_root(start)
    manifest = load_manifest(project_root)
    normalized_name = normalize_module_name(module_name)

    if normalized_name in manifest.state.modules:
        raise FileExistsError(f"Module {normalized_name!r} is already registered")

    if manifest.project.architecture is not Architecture.LAYERED:
        raise ValueError(
            f"Unsupported architecture: {manifest.project.architecture.value}"
        )

    if protected and AUTH_INTEGRATION_NAME not in manifest.state.integrations:
        raise ValueError(
            "Protected module requires auth integration. "
            "Run `pyarch add integration auth` first."
        )

    if cached and REDIS_INTEGRATION_NAME not in manifest.state.integrations:
        raise ValueError(
            "Cached module requires redis integration. "
            "Run `pyarch add integration redis` first."
        )

    ensure_unique_table_name(
        normalized_name,
        manifest.state.modules,
        auth_enabled=AUTH_INTEGRATION_NAME in manifest.state.integrations,
    )

    app_path = project_root / manifest.paths.application
    tracked_files = (
        app_path / "models" / f"{normalized_name}.py",
        app_path / "schemas" / f"{normalized_name}.py",
        app_path / "repositories" / f"{normalized_name}.py",
        app_path / "services" / f"{normalized_name}.py",
        app_path / "api" / "v1" / f"{normalized_name}.py",
        project_root / manifest.paths.tests / f"test_{normalized_name}.py",
        app_path / "models" / "__init__.py",
        app_path / "api" / "v1" / "router.py",
        project_root / "pyarch.toml",
    )

    with rollback_file_changes(tracked_files):
        created_files = create_layered_module(
            project_root,
            normalized_name,
            manifest.database.engine,
            access=manifest.database.access,
            protected=protected,
            cached=cached,
            paths=manifest.paths,
        )
        manifest.state.modules.append(normalized_name)
        if protected:
            manifest.state.protected_modules.append(normalized_name)
        if cached:
            manifest.state.cached_modules.append(normalized_name)
        save_manifest(project_root, manifest)

    return GeneratedModule(
        project_root=project_root,
        created_files=created_files,
        module_name=normalized_name,
        resource_name=pluralize_identifier(normalized_name),
    )


def ensure_unique_table_name(
    module_name: str,
    existing_modules: list[str],
    *,
    auth_enabled: bool,
) -> None:
    """Reject modules whose table name and URL prefix are already taken."""

    table_name = pluralize_identifier(module_name)
    for existing in existing_modules:
        if pluralize_identifier(existing) == table_name:
            raise ValueError(
                f"Module {module_name!r} would reuse table and URL "
                f"{table_name!r} of module {existing!r}"
            )

    if auth_enabled and table_name in AUTH_TABLE_NAMES:
        raise ValueError(
            f"Module {module_name!r} would reuse table {table_name!r} "
            "of the auth integration"
        )
