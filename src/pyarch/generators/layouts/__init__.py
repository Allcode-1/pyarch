from pathlib import Path

from pyarch.config.models import Architecture, ProjectPaths
from pyarch.generators.layouts.base import (
    Layout,
    ModuleFiles,
    ModuleImports,
    RouterRegistration,
    SkeletonFile,
)
from pyarch.generators.layouts.layered import LayeredLayout
from pyarch.generators.layouts.modular import ModularLayout

__all__ = [
    "LAYOUTS",
    "LayeredLayout",
    "Layout",
    "ModularLayout",
    "ModuleFiles",
    "ModuleImports",
    "RouterRegistration",
    "SkeletonFile",
    "get_layout",
]

LAYOUTS: dict[Architecture, type[Layout]] = {
    layout.architecture: layout for layout in (LayeredLayout, ModularLayout)
}


def get_layout(
    architecture: Architecture, project_dir: Path, paths: ProjectPaths
) -> Layout:
    """Return the file layout of ``architecture`` for the project at ``project_dir``."""

    return LAYOUTS[architecture](project_dir, paths)
