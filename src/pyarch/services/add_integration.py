from pathlib import Path

from pyarch.config.manifest import find_project_root, load_manifest, save_manifest
from pyarch.errors import PyArchError
from pyarch.generators.common.changes import project_changes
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

    with project_changes():
        created_files = spec.generate(project_root, manifest)
        manifest.state.integrations.append(normalized_name)
        save_manifest(project_root, manifest)

    return project_root, created_files
