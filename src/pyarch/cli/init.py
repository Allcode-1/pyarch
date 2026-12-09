import sys
from typing import Annotated

import click
import typer

from pyarch.cli.common import (
    abort,
    console,
    execute_or_exit,
    print_next_steps,
)
from pyarch.config.models import DatabaseEngine, ProjectPaths
from pyarch.services.create_project import create_project

app = typer.Typer(no_args_is_help=True)


@app.command("init")
def init_project(
    project_name: Annotated[
        str | None,
        typer.Argument(help="New project directory name."),
    ] = None,
    database: Annotated[
        DatabaseEngine | None,
        typer.Option(
            "--database",
            "-d",
            help="Database backend.",
            case_sensitive=False,
        ),
    ] = None,
    app_dir: Annotated[
        str,
        typer.Option(
            "--app-dir",
            help="Application package name.",
        ),
    ] = "app",
    tests_dir: Annotated[
        str,
        typer.Option(
            "--tests-dir",
            help="Tests package name.",
        ),
    ] = "tests",
    migrations_dir: Annotated[
        str,
        typer.Option(
            "--migrations-dir",
            help="Migrations directory (relative POSIX path).",
        ),
    ] = "alembic",
) -> None:
    """Create a new FastAPI project."""

    name = project_name
    if name is None:
        if not sys.stdin.isatty():
            abort("Missing project name: run `pyarch init <name>`")
        name = str(typer.prompt("Project name")).strip()
        if database is None:
            database = DatabaseEngine(
                typer.prompt(
                    "Database",
                    type=click.Choice([engine.value for engine in DatabaseEngine]),
                    default=DatabaseEngine.POSTGRES.value,
                    show_choices=True,
                )
            )
    engine = database if database is not None else DatabaseEngine.POSTGRES

    console.print(f"Creating [bold]{name}[/bold] with [cyan]{engine.value}[/cyan]...")
    project_dir = execute_or_exit(
        lambda: create_project(
            name,
            engine,
            paths=ProjectPaths(
                application=app_dir,
                tests=tests_dir,
                migrations=migrations_dir,
            ),
        ),
        status=f"Creating {name}...",
    )
    console.print(f"[bold green]Project created:[/bold green] {project_dir}")

    steps = [f"cd {name}", "pyarch db init"]
    if engine is DatabaseEngine.SQLITE:
        steps.append(f"uv run uvicorn {app_dir}.main:app --reload")
    else:
        steps.append("docker compose up -d")
    steps.append("Open http://localhost:8000/docs")
    print_next_steps(steps)
