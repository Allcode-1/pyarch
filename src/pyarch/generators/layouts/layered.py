from pathlib import Path
from typing import ClassVar

from pyarch.config.models import Architecture
from pyarch.generators.layouts.base import Layout, ModuleFiles, RouterRegistration


class LayeredLayout(Layout):
    """One package per layer: ``models/``, ``schemas/``, ``services/``, ..."""

    architecture: ClassVar[Architecture] = Architecture.LAYERED

    @property
    def models_registry(self) -> Path:
        return self.app_path / "models" / "__init__.py"

    @property
    def router_registry(self) -> Path:
        return self.app_path / "api" / "v1" / "router.py"

    @property
    def pagination_file(self) -> Path:
        return self.app_path / "dependencies" / "pagination.py"

    @property
    def user_model_file(self) -> Path:
        return self.app_path / "models" / "user.py"

    @property
    def refresh_session_file(self) -> Path:
        return self.app_path / "models" / "refresh_session.py"

    def module_files(self, module_name: str) -> ModuleFiles:
        file_name = f"{module_name}.py"
        return ModuleFiles(
            model=self.app_path / "models" / file_name,
            schema=self.app_path / "schemas" / file_name,
            repository=self.app_path / "repositories" / file_name,
            service=self.app_path / "services" / file_name,
            router=self.app_path / "api" / "v1" / file_name,
            test=self.tests_path / f"test_{module_name}.py",
        )

    def module_packages(self, module_name: str) -> tuple[Path, ...]:
        return ()

    def router_registration(self, module_name: str) -> RouterRegistration:
        router_package = self.import_path(self.module_files(module_name).router.parent)
        return RouterRegistration(
            import_line=f"from {router_package} import {module_name}",
            router=f"{module_name}.router",
        )

    def package_dirs(self) -> tuple[Path, ...]:
        return tuple(
            self.app_path.joinpath(*parts)
            for parts in (
                ("core",),
                ("db",),
                ("models",),
                ("schemas",),
                ("api",),
                ("api", "v1"),
                ("services",),
                ("repositories",),
                ("dependencies",),
            )
        )
