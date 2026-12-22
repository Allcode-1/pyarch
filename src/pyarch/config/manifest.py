from collections.abc import Callable
from pathlib import Path
from typing import Any

from tomlkit import TOMLDocument, document, dumps, load, parse, table
from tomlkit.exceptions import TOMLKitError

from pyarch import __version__
from pyarch.config.models import (
    Architecture,
    ComposeServices,
    DatabaseAccess,
    DatabaseEngine,
    DatabaseSettings,
    ProjectManifest,
    ProjectPaths,
    ProjectSettings,
    ProjectState,
)
from pyarch.errors import PyArchError
from pyarch.generators.common.changes import record_write
from pyarch.generators.common.filesystem import DEFAULT_PROJECT_PATHS

MANIFEST_NAME = "pyarch.toml"
SCHEMA_VERSION = 1

# Maps a schema version to the function upgrading raw manifest data to the next one.
SCHEMA_UPGRADES: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {}


class ManifestError(PyArchError):
    pass


def load_current_manifest():
    project_root = find_project_root()
    return project_root, load_manifest(project_root)


def create_manifest(
    project_dir: Path,
    project_name: str,
    database: DatabaseEngine,
    paths: ProjectPaths = DEFAULT_PROJECT_PATHS,
    *,
    access: DatabaseAccess = DatabaseAccess.ASYNC,
    architecture: Architecture = Architecture.LAYERED,
) -> ProjectManifest:
    manifest = ProjectManifest(
        schema_version=SCHEMA_VERSION,
        pyarch_version=__version__,
        project=ProjectSettings(name=project_name, architecture=architecture),
        database=DatabaseSettings(engine=database, access=access),
        paths=paths,
    )
    save_manifest(project_dir, manifest)
    return manifest


def find_project_root(start: Path | None = None) -> Path:

    current = (start or Path.cwd()).resolve()

    if current.is_file():
        current = current.parent

    for directory in (current, *current.parents):
        if (directory / MANIFEST_NAME).is_file():
            return directory

    raise PyArchError(
        f"{MANIFEST_NAME} was not found in {current} or its parent directories"
    )


def load_manifest(project_dir: Path) -> ProjectManifest:

    manifest_path = project_dir / MANIFEST_NAME

    if not manifest_path.is_file():
        raise PyArchError(f"Manifest does not exist: {manifest_path}")

    try:
        with manifest_path.open("r", encoding="utf-8") as manifest_file:
            raw = load(manifest_file).unwrap()
    except (TOMLKitError, UnicodeDecodeError) as error:
        raise ManifestError(f"Invalid {MANIFEST_NAME}: {error}") from error

    try:
        schema_version = int(raw["schema_version"])
        if schema_version < 1:
            raise ManifestError(f"Invalid manifest schema version: {schema_version}")
        if schema_version > SCHEMA_VERSION:
            raise ManifestError(
                f"Manifest schema version {schema_version} is newer than the "
                f"supported version {SCHEMA_VERSION}; upgrade pyarch to work "
                "with this project"
            )
        for version in range(schema_version, SCHEMA_VERSION):
            raw = SCHEMA_UPGRADES[version](raw)
        schema_version = SCHEMA_VERSION

        project_data = require_table(raw, "project")
        database_data = require_table(raw, "database")
        paths_data = require_table(raw, "paths")
        state_data = require_table(raw, "state")

        return ProjectManifest(
            schema_version=schema_version,
            pyarch_version=str(raw["pyarch_version"]),
            project=ProjectSettings(
                name=str(project_data["name"]),
                architecture=Architecture(str(project_data["architecture"])),
            ),
            database=DatabaseSettings(
                engine=DatabaseEngine(str(database_data["engine"])),
                access=DatabaseAccess(str(database_data["access"])),
            ),
            paths=ProjectPaths(
                application=str(paths_data["application"]),
                tests=str(paths_data["tests"]),
                migrations=(
                    str(paths_data["migrations"])
                    if "migrations" in paths_data
                    else None
                ),
            ),
            compose=optional_compose_services(raw),
            state=ProjectState(
                modules=require_string_list(state_data, "modules"),
                integrations=require_string_list(state_data, "integrations"),
                cached_modules=optional_string_list(state_data, "cached_modules"),
                protected_modules=optional_string_list(state_data, "protected_modules"),
            ),
        )
    except ManifestError:
        raise
    except (KeyError, TypeError, ValueError, PyArchError) as error:
        raise ManifestError(f"Invalid {MANIFEST_NAME}: {error}") from error


def save_manifest(project_dir: Path, manifest: ProjectManifest) -> Path:

    manifest_path = project_dir / MANIFEST_NAME
    temporary_path = manifest_path.with_suffix(".toml.tmp")

    doc = read_manifest_document(manifest_path)
    doc["schema_version"] = SCHEMA_VERSION
    doc["pyarch_version"] = __version__

    update_table(
        doc,
        "project",
        {
            "name": manifest.project.name,
            "architecture": manifest.project.architecture.value,
        },
    )
    update_table(
        doc,
        "database",
        {
            "engine": manifest.database.engine.value,
            "access": manifest.database.access.value,
        },
    )
    update_table(
        doc,
        "paths",
        {
            "application": manifest.paths.application,
            "tests": manifest.paths.tests,
            "migrations": manifest.paths.migrations,
        },
    )
    update_table(
        doc,
        "compose",
        {
            "api_service": manifest.compose.api,
            "db_service": manifest.compose.db,
        },
    )
    update_table(
        doc,
        "state",
        {
            "modules": manifest.state.modules,
            "integrations": manifest.state.integrations,
            "cached_modules": manifest.state.cached_modules,
            "protected_modules": manifest.state.protected_modules,
        },
    )

    record_write(manifest_path)
    record_write(temporary_path)
    temporary_path.write_text(dumps(doc), encoding="utf-8")
    temporary_path.replace(manifest_path)
    manifest.schema_version = SCHEMA_VERSION
    manifest.pyarch_version = __version__
    return manifest_path


def read_manifest_document(manifest_path: Path) -> TOMLDocument:
    if not manifest_path.is_file():
        return document()
    try:
        return parse(manifest_path.read_text(encoding="utf-8"))
    except (TOMLKitError, UnicodeDecodeError) as error:
        raise ManifestError(f"Invalid {MANIFEST_NAME}: {error}") from error


def update_table(doc: TOMLDocument, key: str, values: dict[str, Any]) -> None:
    """Set PyArch-owned keys in place, dropping None values and empty new tables.

    Comments and keys PyArch does not own are left untouched.
    """
    section = doc.get(key)
    if section is None:
        section = table()
        for name, value in values.items():
            if value is not None:
                section.add(name, value)
        if section:
            doc.add(key, section)
        return

    if not isinstance(section, dict):
        raise ManifestError(f"Invalid {MANIFEST_NAME}: {key!r} must be a TOML table")
    for name, value in values.items():
        if value is None:
            section.pop(name, None)
        else:
            section[name] = value
    if not section:
        del doc[key]


def require_table(raw: dict[str, Any], key: str) -> dict[str, Any]:
    value = raw[key]
    if not isinstance(value, dict):
        raise ManifestError(f"{key!r} must be a TOML table")
    return value


def optional_compose_services(raw: dict[str, Any]) -> ComposeServices:
    value = raw.get("compose")
    if value is None:
        return ComposeServices()
    if not isinstance(value, dict):
        raise ManifestError("'compose' must be a TOML table")
    api = value.get("api_service")
    db = value.get("db_service")
    return ComposeServices(
        api=str(api) if api is not None else None,
        db=str(db) if db is not None else None,
    )


def require_string_list(data: dict[str, Any], key: str) -> list[str]:
    value = data[key]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ManifestError(f"{key!r} must be an array of strings")
    return list(value)


def optional_string_list(data: dict[str, Any], key: str) -> list[str]:
    value = data.get(key)
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ManifestError(f"{key!r} must be an array of strings")
    return list(value)
