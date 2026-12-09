from typing import Annotated

import typer
from rich.markup import escape

from pyarch.cli.common import (
    DiffOption,
    DryRunOption,
    console,
    ensure_diff_with_dry_run,
    execute_or_exit,
    print_next_steps,
    run_dry_or_exit,
)
from pyarch.config.manifest import load_manifest
from pyarch.config.models import DatabaseEngine
from pyarch.services.create_module import create_module

app = typer.Typer(no_args_is_help=True)


@app.command("module")
def generate_module(
    module_name: Annotated[str, typer.Argument(help="Module name.")],
    protected: Annotated[
        bool,
        typer.Option(
            "--protected",
            help="Protect generated routes with the auth integration.",
        ),
    ] = False,
    cached: Annotated[
        bool,
        typer.Option(
            "--cache",
            help="Cache single-item reads in Redis (requires the redis integration).",
        ),
    ] = False,
    dry_run: DryRunOption = False,
    show_diff: DiffOption = False,
) -> None:
    """Generate a CRUD module using the project's manifest."""

    ensure_diff_with_dry_run(show_diff, dry_run)
    if dry_run:
        run_dry_or_exit(
            lambda root: create_module(
                module_name, start=root, protected=protected, cached=cached
            ),
            show_diff=show_diff,
        )
        return

    module = execute_or_exit(
        lambda: create_module(module_name, protected=protected, cached=cached),
        status="Generating module...",
    )
    manifest = load_manifest(module.project_root)

    origin = (
        f" [dim](from '{escape(module_name)}')[/dim]"
        if module_name != module.module_name
        else ""
    )
    console.print(
        f"[green]Created module[/green] [bold]{module.module_name}[/bold]{origin}"
        f" in {module.project_root}"
    )
    console.print(f"  [dim]/api/v1/{module.resource_name}/[/dim]")
    for file_path in module.created_files:
        console.print(f"  [dim]{file_path.relative_to(module.project_root)}[/dim]")

    app_package = manifest.paths.application
    steps = [f'pyarch db upgrade -m "add {module.module_name}"']
    if manifest.database.engine is DatabaseEngine.SQLITE:
        steps.append(
            f"Restart the app (uv run uvicorn {app_package}.main:app --reload)"
        )
    print_next_steps(steps)
