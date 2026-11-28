from typing import Annotated

import typer

from pyarch.cli.common import console, execute_or_exit
from pyarch.config.models import DatabaseEngine, ProjectPaths
from pyarch.services.create_project import create_project

app = typer.Typer(no_args_is_help=True)


@app.command("init")
def init_project(
    project_name: Annotated[
        str,
        typer.Argument(help="New project directory name."),
    ],
    database: Annotated[
        DatabaseEngine,
        typer.Option(
            "--database",
            "-d",
            help="Database backend.",
            case_sensitive=False,
        ),
    ] = DatabaseEngine.POSTGRES,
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
    """Create a new Layered FastAPI project."""

    console.print(
        f"Creating [bold]{project_name}[/bold] with [cyan]{database.value}[/cyan]..."
    )
    project_dir = execute_or_exit(
        lambda: create_project(
            project_name,
            database,
            paths=ProjectPaths(
                application=app_dir,
                tests=tests_dir,
                migrations=migrations_dir,
            ),
        )
    )
    console.print(f"[bold green]Project created:[/bold green] {project_dir}")
