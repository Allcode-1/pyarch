import keyword
import re
from pathlib import Path

from pyarch.config.models import DatabaseAccess, DatabaseEngine, ProjectPaths
from pyarch.generators.common.filesystem import DEFAULT_PROJECT_PATHS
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

MODULE_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


def create_layered_module(
    project_dir: Path,
    module_name: str,
    database: DatabaseEngine | str = DatabaseEngine.POSTGRES,
    *,
    access: DatabaseAccess,
    protected: bool = False,
    cached: bool = False,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> tuple[Path, ...]:

    database = DatabaseEngine(database)

    module_name = normalize_module_name(module_name)

    app_path = project_dir / paths.application
    models_init = app_path / "models" / "__init__.py"
    main_router = app_path / "api" / "v1" / "router.py"

    ensure_layered_project(models_init, main_router)

    rendered_files = render_layered_module_files(
        project_dir,
        module_name,
        access=access,
        protected=protected,
        cached=cached,
        paths=paths,
    )

    existing_targets = [path for path in rendered_files if path.exists()]
    if existing_targets:
        existing = ", ".join(str(path) for path in existing_targets)
        raise FileExistsError(f"Module files already exist: {existing}")

    created_files: list[Path] = []
    for output_path, content in rendered_files.items():
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(content, encoding="utf-8")
        created_files.append(output_path)

    register_model(
        models_init,
        module_name,
        to_pascal_case(module_name),
        app_package=paths.application,
    )
    register_router(
        main_router,
        module_name,
        pluralize_identifier(module_name),
        app_package=paths.application,
    )
    return tuple(created_files)


def render_layered_module_files(
    project_dir: Path,
    module_name: str,
    *,
    access: DatabaseAccess,
    protected: bool = False,
    cached: bool = False,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
) -> dict[Path, str]:
    """Render module files to text without touching the project on disk."""

    module_name = normalize_module_name(module_name)
    model_name = to_pascal_case(module_name)
    resource_name = pluralize_identifier(module_name)

    app_path = project_dir / paths.application
    targets = (
        (
            "layered/module/module_model.py.j2",
            app_path / "models" / f"{module_name}.py",
        ),
        (
            "layered/module/module_schema.py.j2",
            app_path / "schemas" / f"{module_name}.py",
        ),
        (
            "layered/module/module_repo.py.j2",
            app_path / "repositories" / f"{module_name}.py",
        ),
        (
            "layered/module/module_service.py.j2",
            app_path / "services" / f"{module_name}.py",
        ),
        (
            (
                "layered/module/module_router_protected.py.j2"
                if protected
                else "layered/module/module_router.py.j2"
            ),
            app_path / "api" / "v1" / f"{module_name}.py",
        ),
        (
            (
                "layered/module/module_test_protected.py.j2"
                if protected
                else "layered/module/module_test.py.j2"
            ),
            project_dir / paths.tests / f"test_{module_name}.py",
        ),
    )

    context = {
        "app_package": paths.application,
        "tests_dir": paths.tests,
        "module_name": module_name,
        "model_name": model_name,
        "resource_name": resource_name,
        "url_segment": url_segment(module_name),
        "table_name": resource_name,
        "id_type": "int",
        "cached": cached,
        "access": DatabaseAccess(access).value,
    }

    return {
        output_path: render_template(template_name, **context)
        for template_name, output_path in targets
    }


def normalize_module_name(module_name: str) -> str:
    normalized = module_name.strip().lower().replace("-", "_")

    if not MODULE_NAME_PATTERN.fullmatch(normalized):
        raise ValueError(
            "Module name must start with a letter and contain only "
            "lowercase letters, numbers, and underscores"
        )

    if keyword.iskeyword(normalized):
        raise ValueError(f"Module name cannot be a Python keyword: {normalized}")

    return normalized


def to_pascal_case(module_name: str) -> str:
    return "".join(part.capitalize() for part in module_name.split("_"))


IRREGULAR_PLURALS = {
    "child": "children",
    "foot": "feet",
    "goose": "geese",
    "man": "men",
    "mouse": "mice",
    "person": "people",
    "tooth": "teeth",
    "woman": "women",
}
UNCOUNTABLE_WORDS = frozenset(
    {
        "data",
        "equipment",
        "feedback",
        "info",
        "information",
        "media",
        "metadata",
        "news",
        "series",
        "species",
    }
)
SINGULAR_WORDS_ENDING_WITH_S = frozenset(
    {"alias", "atlas", "bias", "bus", "canvas", "gas", "lens", "plus"}
)


def pluralize_identifier(module_name: str) -> str:
    prefix, separator, word = module_name.rpartition("_")
    plural = _pluralize_word(word)
    return f"{prefix}{separator}{plural}" if prefix else plural


def url_segment(module_name: str) -> str:
    """URL path segment of a module: the plural resource name with dashes."""

    return dasherize(pluralize_identifier(module_name))


def dasherize(identifier: str) -> str:
    return identifier.replace("_", "-")


def _pluralize_word(word: str) -> str:
    if word in IRREGULAR_PLURALS:
        return IRREGULAR_PLURALS[word]
    if word in UNCOUNTABLE_WORDS or word in IRREGULAR_PLURALS.values():
        return word
    if _looks_plural(word):
        return word
    if word.endswith(("s", "x", "z", "ch", "sh")):
        return f"{word}es"
    if word.endswith("y") and len(word) > 1 and word[-2] not in "aeiou":
        return f"{word[:-1]}ies"
    return f"{word}s"


def _looks_plural(word: str) -> bool:
    if word in SINGULAR_WORDS_ENDING_WITH_S:
        return False
    return word.endswith("s") and not word.endswith(("ss", "us", "is"))


def ensure_layered_project(models_init: Path, main_router: Path) -> None:
    for file_path in (models_init, main_router):
        if not file_path.is_file():
            raise FileNotFoundError(f"Required Layered file is missing: {file_path}")


def register_model(
    models_init: Path,
    module_name: str,
    model_name: str,
    *,
    app_package: str = "app",
) -> None:
    insert_import(
        models_init,
        f"from {app_package}.models.{module_name} import {model_name}",
        marker=MODEL_IMPORTS_MARKER,
    )
    insert_list_item(
        models_init,
        f'"{model_name}",',
        variable="__all__",
        marker=MODEL_EXPORTS_MARKER,
    )


def register_router(
    main_router: Path,
    module_name: str,
    resource_name: str,
    *,
    app_package: str = "app",
) -> None:
    insert_import(
        main_router,
        f"from {app_package}.api.v1 import {module_name}",
        marker=ROUTER_IMPORTS_MARKER,
    )
    insert_statement(
        main_router,
        (
            "v1_router.include_router(",
            f"    {module_name}.router,",
            f'    prefix="/{dasherize(resource_name)}",',
            f'    tags=["{resource_name}"],',
            ")",
        ),
        marker=ROUTER_INCLUDES_MARKER,
    )
