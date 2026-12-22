from pathlib import Path

from pyarch.config.manifest import (
    MANIFEST_NAME,
    find_project_root,
    load_manifest,
    save_manifest,
)
from pyarch.errors import PyArchError
from pyarch.generators.common.filesystem import rollback_file_changes
from pyarch.generators.integration.registry import get_integration


def add_integration(
    integration_name: str,
    start: Path | None = None,
) -> tuple[Path, tuple[Path, ...]]:
    project_root = find_project_root(start)
    manifest = load_manifest(project_root)
    normalized_name = integration_name.strip().lower().replace("-", "_")

    if not normalized_name:
        raise PyArchError("Integration name cannot be empty")

    if normalized_name in manifest.state.integrations:
        raise PyArchError(f"Integration {normalized_name!r} is already registered")

    spec = get_integration(normalized_name)

    with rollback_file_changes(
        (
            *spec.tracked_files(project_root, manifest),
            project_root / MANIFEST_NAME,
        ),
        spec.tracked_dirs(project_root, manifest),
    ):
        created_files = spec.generate(project_root, manifest)
        manifest.state.integrations.append(normalized_name)
        save_manifest(project_root, manifest)

    return project_root, created_files
