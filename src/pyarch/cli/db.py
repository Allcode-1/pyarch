from typing import Annotated

import typer

from pyarch.cli.common import console, execute_or_exit, print_next_steps
from pyarch.config.models import DatabaseEngine
from pyarch.services.database import (
    DatabaseResult,
    initialize_database,
    upgrade_database,
)

app = typer.Typer(no_args_is_help=True)


@app.command("init")
def initialize_database_command() -> None:
    """Create and apply the initial database revision without starting the app."""

    result = execute_or_exit(
        initialize_database, status="Creating the initial migration..."
    )
    console.print(_initialized_message(result))
    print_next_steps(_init_next_steps(result))


@app.command("upgrade")
def upgrade_database_command(
    message: Annotated[
        str | None,
        typer.Option("--message", "-m", help="Message for the Alembic revision."),
    ] = None,
) -> None:
    """Generate and apply a schema revision for the project database."""

    migration_message = message
    if migration_message is None:
        migration_message = typer.prompt("Migration message")

    result = execute_or_exit(
        lambda: upgrade_database(migration_message),
        status="Applying migrations...",
    )
    if not result.schema_changed:
        console.print(_no_changes_message(result))
        return

    console.print(_upgraded_message(result))


def _initialized_message(result: DatabaseResult) -> str:
    location = (
        f"[green]Database initialized[/green] in [bold]{result.project_root}[/bold]"
    )
    if result.engine is DatabaseEngine.SQLITE:
        return location
    return f"{location}. The application was not started."


def _init_next_steps(result: DatabaseResult) -> list[str]:
    if result.engine is DatabaseEngine.SQLITE:
        return [
            f"uv run uvicorn {result.app_package}.main:app --reload",
            "Open http://localhost:8000/docs",
        ]
    return ["docker compose up -d", "Open http://localhost:8000/docs"]


def _upgraded_message(result: DatabaseResult) -> str:
    if result.engine is DatabaseEngine.SQLITE:
        return f"[green]Database upgraded[/green] in [bold]{result.project_root}[/bold]"
    return (
        f"[green]Database upgraded and API service restarted[/green] in "
        f"[bold]{result.project_root}[/bold]"
    )


def _no_changes_message(result: DatabaseResult) -> str:
    if result.engine is DatabaseEngine.SQLITE:
        return "[yellow]No schema changes detected; no migration was created.[/yellow]"
    return (
        "[yellow]No schema changes detected; the API service was restarted "
        "without a migration.[/yellow]"
    )
