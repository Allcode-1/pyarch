from dataclasses import dataclass
from pathlib import Path

from pyarch.config.manifest import (
    MANIFEST_NAME,
    find_project_root,
    load_manifest,
    save_manifest,
)
from pyarch.errors import PyArchError
from pyarch.generators.common.filesystem import rollback_file_changes
from pyarch.generators.common.naming import (
    normalize_module_name,
    pluralize_identifier,
)
from pyarch.generators.integration.auth import AUTH_INTEGRATION_NAME, AUTH_TABLE_NAMES
from pyarch.generators.integration.redis import REDIS_INTEGRATION_NAME
from pyarch.generators.layouts import get_layout
from pyarch.generators.module.generate import create_module_files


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
    layout = get_layout(manifest.project.architecture, project_root, manifest.paths)

    if normalized_name in layout.reserved_module_names:
        raise PyArchError(
            f"Module name {normalized_name!r} is reserved by the "
            f"{manifest.project.architecture.value} architecture; choose another name"
        )

    if normalized_name in manifest.state.modules:
        raise PyArchError(f"Module {normalized_name!r} is already registered")

    if protected and AUTH_INTEGRATION_NAME not in manifest.state.integrations:
        raise PyArchError(
            "Protected module requires auth integration. "
            "Run `pyarch add integration auth` first."
        )

    if cached and REDIS_INTEGRATION_NAME not in manifest.state.integrations:
        raise PyArchError(
            "Cached module requires redis integration. "
            "Run `pyarch add integration redis` first."
        )

    ensure_unique_table_name(
        normalized_name,
        manifest.state.modules,
        auth_enabled=AUTH_INTEGRATION_NAME in manifest.state.integrations,
    )

    module_files = layout.module_files(normalized_name)
    module_packages = layout.module_packages(normalized_name)
    tracked_files = (
        *module_files.by_role().values(),
        *(package / "__init__.py" for package in module_packages),
        layout.models_registry,
        layout.router_registry,
        project_root / MANIFEST_NAME,
    )

    with rollback_file_changes(tracked_files, module_packages):
        created_files = create_module_files(
            layout,
            normalized_name,
            access=manifest.database.access,
            protected=protected,
            cached=cached,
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
            raise PyArchError(
                f"Module {module_name!r} would reuse table and URL "
                f"{table_name!r} of module {existing!r}"
            )

    if auth_enabled and table_name in AUTH_TABLE_NAMES:
        raise PyArchError(
            f"Module {module_name!r} would reuse table {table_name!r} "
            "of the auth integration"
        )
