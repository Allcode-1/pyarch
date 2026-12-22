from abc import ABC, abstractmethod
from dataclasses import dataclass, fields
from pathlib import Path
from typing import ClassVar

from pyarch.config.models import Architecture, ProjectPaths


@dataclass(frozen=True, slots=True)
class ModuleFiles:
    """Files generated for one module; one field per template role."""

    model: Path
    schema: Path
    repository: Path
    service: Path
    router: Path
    test: Path

    def by_role(self) -> dict[str, Path]:
        return {field.name: getattr(self, field.name) for field in fields(self)}


@dataclass(frozen=True, slots=True)
class ModuleImports:
    """Dotted import paths of the files a module's code imports from each other."""

    model: str
    schema: str
    repository: str
    service: str


@dataclass(frozen=True, slots=True)
class RouterRegistration:
    """How the router registry wires a module router into ``v1_router``."""

    import_line: str
    router: str


@dataclass(frozen=True, slots=True)
class SkeletonFile:
    """A file of the application skeleton rendered from a template."""

    template: str
    path: Path


@dataclass(frozen=True)
class Layout(ABC):
    """Where the files of one architecture live, bound to a project."""

    project_dir: Path
    paths: ProjectPaths

    architecture: ClassVar[Architecture]
    # Module names that would collide with files or packages of the application.
    reserved_module_names: ClassVar[frozenset[str]] = frozenset()

    @property
    def app_package(self) -> str:
        return self.paths.application

    @property
    def app_path(self) -> Path:
        return self.project_dir / self.paths.application

    @property
    def tests_path(self) -> Path:
        return self.project_dir / self.paths.tests

    @property
    @abstractmethod
    def models_registry(self) -> Path:
        """File importing every model so Alembic and tests see the metadata."""

    @property
    @abstractmethod
    def router_registry(self) -> Path:
        """File defining ``v1_router`` and including every module router."""

    @property
    @abstractmethod
    def pagination_file(self) -> Path: ...

    @property
    @abstractmethod
    def user_model_file(self) -> Path: ...

    @property
    @abstractmethod
    def refresh_session_file(self) -> Path: ...

    @abstractmethod
    def module_files(self, module_name: str) -> ModuleFiles: ...

    @abstractmethod
    def module_packages(self, module_name: str) -> tuple[Path, ...]:
        """Directories that must become packages for a new module."""

    @abstractmethod
    def router_registration(self, module_name: str) -> RouterRegistration: ...

    @abstractmethod
    def package_dirs(self) -> tuple[Path, ...]:
        """Packages of the application skeleton, created before any module."""

    def import_path(self, file_path: Path) -> str:
        """Dotted module path of ``file_path`` inside the project."""

        parts = file_path.relative_to(self.project_dir).with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        return ".".join(parts)

    def module_imports(self, module_name: str) -> ModuleImports:
        files = self.module_files(module_name)
        return ModuleImports(
            model=self.import_path(files.model),
            schema=self.import_path(files.schema),
            repository=self.import_path(files.repository),
            service=self.import_path(files.service),
        )

    @property
    def router_registry_import(self) -> str:
        return self.import_path(self.router_registry)

    @property
    def pagination_import(self) -> str:
        return self.import_path(self.pagination_file)

    @property
    def user_model_import(self) -> str:
        return self.import_path(self.user_model_file)

    @property
    def refresh_session_import(self) -> str:
        return self.import_path(self.refresh_session_file)

    def skeleton_files(self) -> tuple[SkeletonFile, ...]:
        """Layout-dependent files of a new application."""

        core_path = self.app_path / "core"
        return (
            SkeletonFile("app/errors.py.j2", core_path / "errors.py"),
            SkeletonFile(
                "app/exception_handlers.py.j2", core_path / "exception_handlers.py"
            ),
            SkeletonFile("app/pagination.py.j2", self.pagination_file),
            SkeletonFile("app/models_registry.py.j2", self.models_registry),
            SkeletonFile("app/router_registry.py.j2", self.router_registry),
        )
