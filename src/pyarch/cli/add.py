from typing import Annotated

import typer

from pyarch.cli.common import (
    DiffOption,
    DryRunOption,
    console,
    ensure_diff_with_dry_run,
    execute_or_exit,
    run_dry_or_exit,
)
from pyarch.services.add_integration import add_integration

app = typer.Typer(no_args_is_help=True)


@app.command("integration")
def add_integration_command(
    integration_name: Annotated[
        str,
        typer.Argument(help="Integration name."),
    ],
    dry_run: DryRunOption = False,
    show_diff: DiffOption = False,
) -> None:
    """Add a supported integration to the current project."""

    ensure_diff_with_dry_run(show_diff, dry_run)
    if dry_run:
        run_dry_or_exit(
            lambda root: add_integration(integration_name, start=root),
            show_diff=show_diff,
        )
        return

    project_root, created_files = execute_or_exit(
        lambda: add_integration(integration_name)
    )
    console.print(
        f"[green]Added integration[/green] [bold]{integration_name}[/bold]"
        f" in {project_root}"
    )
    for file_path in created_files:
        console.print(f"  [dim]{file_path.relative_to(project_root)}[/dim]")
