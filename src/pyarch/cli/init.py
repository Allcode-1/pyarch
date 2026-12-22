import shutil
from functools import partial
from pathlib import Path
from typing import Annotated

import typer

from pyarch.cli import prompts
from pyarch.cli.add import auth_seed_step
from pyarch.cli.common import (
    abort,
    console,
    execute_or_exit,
    print_next_steps,
)
from pyarch.config.models import (
    Architecture,
    DatabaseAccess,
    DatabaseEngine,
    ProjectPaths,
)
from pyarch.errors import PyArchError
from pyarch.generators.integration.auth import AUTH_INTEGRATION_NAME
from pyarch.generators.integration.redis import (
    DEFAULT_COMPOSE_API_SERVICE,
    REDIS_IMAGE,
    REDIS_INTEGRATION_NAME,
)
from pyarch.generators.integration.registry import INTEGRATIONS, get_integration
from pyarch.services.add_integration import add_integration
from pyarch.services.create_project import PROJECT_NAME_PATTERN, create_project

app = typer.Typer(no_args_is_help=True)

DEFAULT_PATHS = ProjectPaths()
DEFAULT_ACCESS = DatabaseAccess.ASYNC
DEFAULT_ENGINE = DatabaseEngine.POSTGRES
DEFAULT_ARCHITECTURE = Architecture.LAYERED

ARCHITECTURE_HINTS = {
    Architecture.LAYERED: "one package per layer: models/, services/, api/",
    Architecture.MODULAR: "one package per feature: book/models.py, book/router.py",
}

DATABASE_HINTS = {
    DatabaseEngine.POSTGRES: "Docker Compose stack: API + Postgres",
    DatabaseEngine.SQLITE: "local file, no Docker",
}
ACCESS_HINTS = {
    DatabaseAccess.ASYNC: "asyncpg / aiosqlite, async def routes",
    DatabaseAccess.SYNC: "psycopg / sqlite3, def routes",
}


@app.command("init")
def init_project(
    project_name: Annotated[
        str | None,
        typer.Argument(help="New project directory name."),
    ] = None,
    architecture: Annotated[
        Architecture | None,
        typer.Option(
            "--architecture",
            "-A",
            help="Code layout: layered or modular (default: layered).",
            case_sensitive=False,
        ),
    ] = None,
    database: Annotated[
        DatabaseEngine | None,
        typer.Option(
            "--database",
            "-d",
            help="Database backend (default: postgres).",
            case_sensitive=False,
        ),
    ] = None,
    access: Annotated[
        DatabaseAccess | None,
        typer.Option(
            "--access",
            "-a",
            help="Database access mode for the whole project (default: async).",
            case_sensitive=False,
        ),
    ] = None,
    integrations: Annotated[
        list[str] | None,
        typer.Option(
            "--integration",
            "-i",
            help=(
                "Integration to add right away (repeatable). "
                f"Available: {', '.join(INTEGRATIONS)}."
            ),
        ),
    ] = None,
    app_dir: Annotated[
        str | None,
        typer.Option(
            "--app-dir",
            help="Application package name (default: app).",
        ),
    ] = None,
    tests_dir: Annotated[
        str | None,
        typer.Option(
            "--tests-dir",
            help="Tests package name (default: tests).",
        ),
    ] = None,
    migrations_dir: Annotated[
        str | None,
        typer.Option(
            "--migrations-dir",
            help="Migrations directory (relative POSIX path, default: alembic).",
        ),
    ] = None,
    yes: Annotated[
        bool,
        typer.Option(
            "--yes",
            "-y",
            help="Never prompt: use defaults for everything not given as a flag.",
        ),
    ] = False,
) -> None:
    """Create a new FastAPI project."""

    interactive = not yes and prompts.is_interactive()
    chosen_integrations = normalize_integrations(integrations)
    if interactive:
        console.print(
            "[bold cyan]pyarch init[/bold cyan] [dim]· new FastAPI project"
            " · Ctrl-C to cancel[/dim]\n"
        )

    name = project_name
    if name is None:
        if not interactive:
            abort("Missing project name: run `pyarch init <name>`")
        name = prompts.text("Project name", validate=validate_project_name)

    if architecture is None:
        architecture = (
            prompts.select(
                "Architecture",
                [(kind.value, kind) for kind in Architecture],
                default=DEFAULT_ARCHITECTURE,
                hints=ARCHITECTURE_HINTS,
            )
            if interactive
            else DEFAULT_ARCHITECTURE
        )

    if database is None:
        database = (
            prompts.select(
                "Database",
                [(engine.value, engine) for engine in DatabaseEngine],
                default=DEFAULT_ENGINE,
                hints=DATABASE_HINTS,
            )
            if interactive
            else DEFAULT_ENGINE
        )
    if access is None:
        access = (
            prompts.select(
                "Database access",
                [(mode.value, mode) for mode in DatabaseAccess],
                default=DEFAULT_ACCESS,
                hints=ACCESS_HINTS,
            )
            if interactive
            else DEFAULT_ACCESS
        )
    if integrations is None and interactive:
        chosen_integrations = [
            name
            for name, spec in INTEGRATIONS.items()
            if prompts.confirm(f"Add {name}?", hint=spec.summary)
        ]

    paths_given = any(
        value is not None for value in (app_dir, tests_dir, migrations_dir)
    )
    if (
        interactive
        and not paths_given
        and prompts.confirm(
            "Rename default folders?",
            hint=f"{DEFAULT_PATHS.application}/, {DEFAULT_PATHS.tests}/, "
            f"{DEFAULT_PATHS.migrations}/",
        )
    ):
        app_dir = prompts.text(
            "App package folder",
            default=DEFAULT_PATHS.application,
            validate=path_validator("application"),
        )
        tests_dir = prompts.text(
            "Tests folder",
            default=DEFAULT_PATHS.tests,
            validate=path_validator("tests"),
        )
        migrations_dir = prompts.text(
            "Migrations folder",
            default=str(DEFAULT_PATHS.migrations),
            validate=path_validator("migrations"),
        )
    application = app_dir if app_dir is not None else DEFAULT_PATHS.application

    console.print(
        f"Creating [bold]{name}[/bold] ([cyan]{architecture.value}[/cyan]) with"
        f" [cyan]{database.value}[/cyan] ([cyan]{access.value}[/cyan] access)..."
    )
    project_dir = execute_or_exit(
        lambda: create_project(
            name,
            database,
            access=access,
            architecture=architecture,
            paths=ProjectPaths(
                application=application,
                tests=tests_dir if tests_dir is not None else DEFAULT_PATHS.tests,
                migrations=(
                    migrations_dir
                    if migrations_dir is not None
                    else DEFAULT_PATHS.migrations
                ),
            ),
        ),
        status=f"Creating {name}...",
    )
    apply_integrations(project_dir, chosen_integrations)
    console.print(f"[bold green]Project created:[/bold green] {project_dir}")
    if chosen_integrations:
        console.print(f"  [dim]integrations: {', '.join(chosen_integrations)}[/dim]")

    seed_steps = []
    if AUTH_INTEGRATION_NAME in chosen_integrations:
        seed_steps = [
            "Set ADMIN_USERNAME, ADMIN_EMAIL and ADMIN_PASSWORD in .env, then "
            + auth_seed_step(application, database, DEFAULT_COMPOSE_API_SERVICE)
        ]
    steps = [f"cd {name}", "pyarch db init"]
    if database is DatabaseEngine.SQLITE:
        if REDIS_INTEGRATION_NAME in chosen_integrations:
            steps.append(f"docker run -d -p 6379:6379 {REDIS_IMAGE}")
        steps.extend(seed_steps)
        steps.append(f"uv run uvicorn {application}.main:app --reload")
    else:
        steps.append("docker compose up -d")
        steps.extend(seed_steps)
    steps.append("Open http://localhost:8000/docs")
    print_next_steps(steps)


def normalize_integrations(requested: list[str] | None) -> list[str]:
    """Validate `--integration` values and drop duplicates, keeping order."""

    normalized: list[str] = []
    for value in requested or []:
        integration = value.strip().lower().replace("-", "_")
        execute_or_exit(partial(get_integration, integration))
        if integration not in normalized:
            normalized.append(integration)
    return normalized


def apply_integrations(project_dir: Path, integrations: list[str]) -> None:
    """Add integrations to the new project; on failure remove the project."""

    try:
        for integration in integrations:
            execute_or_exit(
                partial(add_integration, integration, start=project_dir),
                status=f"Adding {integration} integration...",
            )
    except BaseException:
        shutil.rmtree(project_dir, ignore_errors=True)
        console.print(f"[dim]Removed {project_dir}[/dim]")
        raise


def validate_project_name(value: str) -> str | None:
    if PROJECT_NAME_PATTERN.fullmatch(value.strip()):
        return None
    return (
        "Use letters, digits, '.', '_' or '-', "
        "starting and ending with a letter or digit"
    )


def path_validator(field: str) -> prompts.Validator:
    def validate(value: str) -> str | None:
        try:
            ProjectPaths(**{field: value.strip()})
        except PyArchError as error:
            return str(error)
        return None

    return validate
