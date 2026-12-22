import keyword
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import PurePosixPath, PureWindowsPath

from pyarch.errors import PyArchError


class Architecture(StrEnum):
    LAYERED = "layered"
    MODULAR = "modular"


class DatabaseEngine(StrEnum):
    POSTGRES = "postgres"
    SQLITE = "sqlite"


class DatabaseAccess(StrEnum):
    SYNC = "sync"
    ASYNC = "async"


@dataclass(frozen=True, slots=True)
class ProjectSettings:
    name: str
    architecture: Architecture = Architecture.LAYERED


@dataclass(frozen=True, slots=True)
class DatabaseSettings:
    engine: DatabaseEngine
    access: DatabaseAccess = DatabaseAccess.ASYNC


@dataclass(frozen=True, slots=True)
class ComposeServices:
    api: str | None = None
    db: str | None = None


@dataclass(frozen=True, slots=True)
class ProjectPaths:
    application: str = "app"
    tests: str = "tests"
    migrations: str | None = "alembic"

    def __post_init__(self) -> None:
        validate_project_paths(self)


def validate_project_paths(paths: ProjectPaths) -> None:
    """Reject project paths that cannot be rendered into generated code safely."""

    _validate_package("Application package", paths.application)
    _validate_package("Tests directory", paths.tests)
    if paths.migrations is not None:
        _validate_relative_dir("Migrations directory", paths.migrations)


def _validate_package(name: str, value: str) -> None:
    if not value.isidentifier():
        raise PyArchError(f"{name} must be a valid Python identifier: {value!r}")
    if keyword.iskeyword(value):
        raise PyArchError(f"{name} cannot be a Python keyword: {value!r}")


def _validate_relative_dir(name: str, value: str) -> None:
    if not value:
        raise PyArchError(f"{name} must be a non-empty relative path")
    if "\\" in value:
        raise PyArchError(f"{name} must be a POSIX path without backslashes: {value!r}")
    if (
        value.startswith("/")
        or PurePosixPath(value).is_absolute()
        or PureWindowsPath(value).is_absolute()
    ):
        raise PyArchError(f"{name} must be a relative path: {value!r}")
    if any(segment == ".." for segment in value.split("/")):
        raise PyArchError(f"{name} must not contain '..' segments: {value!r}")


@dataclass(slots=True)
class ProjectState:
    modules: list[str] = field(default_factory=list)
    integrations: list[str] = field(default_factory=list)
    cached_modules: list[str] = field(default_factory=list)
    protected_modules: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ProjectManifest:
    schema_version: int
    pyarch_version: str
    project: ProjectSettings
    database: DatabaseSettings
    paths: ProjectPaths = field(default_factory=ProjectPaths)
    compose: ComposeServices = field(default_factory=ComposeServices)
    state: ProjectState = field(default_factory=ProjectState)
