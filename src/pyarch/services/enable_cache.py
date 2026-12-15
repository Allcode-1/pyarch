from pathlib import Path

from pyarch.config.manifest import (
    MANIFEST_NAME,
    find_project_root,
    load_manifest,
    save_manifest,
)
from pyarch.config.models import DatabaseAccess, ProjectPaths
from pyarch.generators.common.filesystem import rollback_file_changes
from pyarch.generators.integration.redis import REDIS_INTEGRATION_NAME
from pyarch.generators.module.layered import (
    normalize_module_name,
    render_layered_module_files,
)


def enable_cache(
    module_name: str,
    start: Path | None = None,
) -> tuple[Path, tuple[Path, ...]]:
    """Rewrite an untouched generated module with its Redis-cached variant."""

    project_root = find_project_root(start)
    manifest = load_manifest(project_root)
    normalized_name = normalize_module_name(module_name)

    if normalized_name not in manifest.state.modules:
        raise ValueError(
            f"Module {normalized_name!r} was not generated in this project. "
            f"Run `pyarch generate module {normalized_name}` first."
        )

    if REDIS_INTEGRATION_NAME not in manifest.state.integrations:
        raise ValueError(
            "Cached module requires redis integration. "
            "Run `pyarch add integration redis` first."
        )

    if normalized_name in manifest.state.cached_modules:
        raise ValueError(f"Module {normalized_name!r} already uses Redis caching")

    paths = manifest.paths
    access = manifest.database.access
    targets = _cache_targets(project_root, normalized_name, paths)
    current = {path: _read_normalized(path) for path in targets.values()}

    router = targets["router"]
    variants = {
        protected: _render_uncached(
            project_root,
            normalized_name,
            access=access,
            protected=protected,
            paths=paths,
        )
        for protected in (False, True)
    }
    matched = next(
        (
            protected
            for protected, variant in variants.items()
            if variant[router] == current[router]
        ),
        None,
    )
    if matched is None:
        # The router file matches neither template variant: it was edited.
        modified = [router] + [
            path
            for path in targets.values()
            if path != router
            and all(variant[path] != current[path] for variant in variants.values())
        ]
        protected_flag = False
    else:
        variant = variants[matched]
        modified = [path for path in targets.values() if variant[path] != current[path]]
        protected_flag = matched

    if modified:
        changed = ", ".join(
            path.relative_to(project_root).as_posix() for path in modified
        )
        raise ValueError(
            f"Cannot enable Redis caching for module {normalized_name!r}: "
            f"these files were changed after generation: {changed}. "
            "Edit the module by hand to add caching instead; "
            "see docs/integrations.md."
        )

    cached = render_layered_module_files(
        project_root,
        normalized_name,
        access=access,
        protected=protected_flag,
        cached=True,
        paths=paths,
    )
    changed_files = tuple(targets.values())

    with rollback_file_changes((*changed_files, project_root / MANIFEST_NAME)):
        for file_path in changed_files:
            file_path.write_text(cached[file_path], encoding="utf-8")
        manifest.state.cached_modules.append(normalized_name)
        save_manifest(project_root, manifest)

    return project_root, changed_files


def _render_uncached(
    project_root: Path,
    module_name: str,
    *,
    access: DatabaseAccess,
    protected: bool,
    paths: ProjectPaths,
) -> dict[Path, str]:
    rendered = render_layered_module_files(
        project_root,
        module_name,
        access=access,
        protected=protected,
        cached=False,
        paths=paths,
    )
    return {
        path: _normalize_line_endings(content) for path, content in rendered.items()
    }


def _cache_targets(
    project_root: Path,
    module_name: str,
    paths: ProjectPaths,
) -> dict[str, Path]:
    app_path = project_root / paths.application
    return {
        "service": app_path / "services" / f"{module_name}.py",
        "router": app_path / "api" / "v1" / f"{module_name}.py",
        "test": project_root / paths.tests / f"test_{module_name}.py",
    }


def _read_normalized(file_path: Path) -> str:
    """Read a module file with Windows line endings normalized for comparison."""

    if not file_path.is_file():
        raise FileNotFoundError(f"Module file is missing: {file_path}")
    return _normalize_line_endings(file_path.read_text(encoding="utf-8"))


def _normalize_line_endings(text: str) -> str:
    return text.replace("\r\n", "\n")
