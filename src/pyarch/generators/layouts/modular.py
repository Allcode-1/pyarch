from pathlib import Path
from typing import ClassVar

from pyarch.config.models import Architecture
from pyarch.generators.layouts.base import Layout, ModuleFiles, RouterRegistration


class ModularLayout(Layout):
    """One package per feature module, with the layers as files inside it."""

    architecture: ClassVar[Architecture] = Architecture.MODULAR
    reserved_module_names: ClassVar[frozenset[str]] = frozenset(
        {"core", "db", "infra", "auth", "models", "router", "main"}
    )

    @property
    def models_registry(self) -> Path:
        return self.app_path / "models.py"

    @property
    def router_registry(self) -> Path:
        return self.app_path / "router.py"

    @property
    def pagination_file(self) -> Path:
        return self.app_path / "core" / "pagination.py"

    @property
    def user_model_file(self) -> Path:
        return self.app_path / "auth" / "user.py"

    @property
    def refresh_session_file(self) -> Path:
        return self.app_path / "auth" / "refresh_session.py"

    def module_files(self, module_name: str) -> ModuleFiles:
        module_path = self.app_path / module_name
        return ModuleFiles(
            model=module_path / "models.py",
            schema=module_path / "schemas.py",
            repository=module_path / "repository.py",
            service=module_path / "service.py",
            router=module_path / "router.py",
            test=self.tests_path / f"test_{module_name}.py",
        )

    def module_packages(self, module_name: str) -> tuple[Path, ...]:
        return (self.app_path / module_name,)

    def router_registration(self, module_name: str) -> RouterRegistration:
        router_module = self.import_path(self.module_files(module_name).router)
        # Never ``<name>_router``: for a module named ``v1`` that is the registry's own
        # ``v1_router`` variable.
        router_name = f"{module_name}_module_router"
        return RouterRegistration(
            import_line=f"from {router_module} import router as {router_name}",
            router=router_name,
        )

    def package_dirs(self) -> tuple[Path, ...]:
        return (self.app_path / "core", self.app_path / "db")
