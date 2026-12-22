from pathlib import Path

from pyarch.config.models import DatabaseAccess
from pyarch.errors import PyArchError
from pyarch.generators.common.filesystem import create_module_path
from pyarch.generators.common.naming import (
    dasherize,
    normalize_module_name,
    pluralize_identifier,
    to_pascal_case,
    url_segment,
)
from pyarch.generators.common.renderer import render_template
from pyarch.generators.common.source_edit import (
    MODEL_EXPORTS_MARKER,
    MODEL_IMPORTS_MARKER,
    ROUTER_IMPORTS_MARKER,
    ROUTER_INCLUDES_MARKER,
    insert_import,
    insert_list_item,
    insert_statement,
)
from pyarch.generators.layouts import Layout

MODULE_TEMPLATES = {
    "model": "module/module_model.py.j2",
    "schema": "module/module_schema.py.j2",
    "repository": "module/module_repo.py.j2",
    "service": "module/module_service.py.j2",
    "router": "module/module_router.py.j2",
    "test": "module/module_test.py.j2",
}
PROTECTED_MODULE_TEMPLATES = {
    **MODULE_TEMPLATES,
    "router": "module/module_router_protected.py.j2",
    "test": "module/module_test_protected.py.j2",
}


def create_module_files(
    layout: Layout,
    module_name: str,
    *,
    access: DatabaseAccess,
    protected: bool = False,
    cached: bool = False,
) -> tuple[Path, ...]:
    """Write a module into the project and register it; return the new files."""

    module_name = normalize_module_name(module_name)
    ensure_registries(layout)

    rendered_files = render_module_files(
        layout,
        module_name,
        access=access,
        protected=protected,
        cached=cached,
    )

    existing_targets = [path for path in rendered_files if path.exists()]
    if existing_targets:
        existing = ", ".join(str(path) for path in existing_targets)
        raise PyArchError(f"Module files already exist: {existing}")

    created_files: list[Path] = []
    for package_dir in layout.module_packages(module_name):
        created_files.append(create_module_path(package_dir) / "__init__.py")
    for output_path, content in rendered_files.items():
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(content, encoding="utf-8")
        created_files.append(output_path)

    register_model(
        layout.models_registry,
        layout.module_imports(module_name).model,
        to_pascal_case(module_name),
    )
    register_router(layout, module_name)
    return tuple(created_files)


def render_module_files(
    layout: Layout,
    module_name: str,
    *,
    access: DatabaseAccess,
    protected: bool = False,
    cached: bool = False,
) -> dict[Path, str]:
    """Render module files to text without touching the project on disk."""

    module_name = normalize_module_name(module_name)
    resource_name = pluralize_identifier(module_name)

    context = {
        "app_package": layout.app_package,
        "tests_dir": layout.paths.tests,
        "module_name": module_name,
        "model_name": to_pascal_case(module_name),
        "resource_name": resource_name,
        "url_segment": url_segment(module_name),
        "table_name": resource_name,
        "id_type": "int",
        "cached": cached,
        "access": DatabaseAccess(access).value,
        "imports": layout.module_imports(module_name),
        "pagination_import": layout.pagination_import,
        "user_model_import": layout.user_model_import,
    }

    templates = PROTECTED_MODULE_TEMPLATES if protected else MODULE_TEMPLATES
    return {
        output_path: render_template(templates[role], **context)
        for role, output_path in layout.module_files(module_name).by_role().items()
    }


def ensure_registries(layout: Layout) -> None:
    for file_path in (layout.models_registry, layout.router_registry):
        if not file_path.is_file():
            raise PyArchError(f"Required project file is missing: {file_path}")


def register_model(
    models_registry: Path,
    model_module: str,
    model_name: str,
) -> None:
    insert_import(
        models_registry,
        f"from {model_module} import {model_name}",
        marker=MODEL_IMPORTS_MARKER,
    )
    insert_list_item(
        models_registry,
        f'"{model_name}",',
        variable="__all__",
        marker=MODEL_EXPORTS_MARKER,
    )


def register_router(layout: Layout, module_name: str) -> None:
    registration = layout.router_registration(module_name)
    resource_name = pluralize_identifier(module_name)
    insert_import(
        layout.router_registry,
        registration.import_line,
        marker=ROUTER_IMPORTS_MARKER,
    )
    insert_statement(
        layout.router_registry,
        (
            "v1_router.include_router(",
            f"    {registration.router},",
            f'    prefix="/{dasherize(resource_name)}",',
            f'    tags=["{resource_name}"],',
            ")",
        ),
        marker=ROUTER_INCLUDES_MARKER,
    )
