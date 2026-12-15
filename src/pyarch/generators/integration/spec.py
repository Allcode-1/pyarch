from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pyarch.config.models import ProjectManifest


@dataclass(frozen=True, slots=True)
class IntegrationSpec:
    """Contract every project integration registers with the CLI."""

    name: str
    tracked_files: Callable[[Path, ProjectManifest], tuple[Path, ...]]
    tracked_dirs: Callable[[Path, ProjectManifest], tuple[Path, ...]]
    generate: Callable[[Path, ProjectManifest], tuple[Path, ...]]
    # One line for prompts and help: what the integration adds to a project.
    summary: str = ""
