from typing import Annotated

import typer
from rich.markup import escape

from pyarch.cli import prompts
from pyarch.cli.common import (
    DiffOption,
    DryRunOption,
    abort,
    console,
    ensure_diff_with_dry_run,
    execute_or_exit,
    print_next_steps,
    run_dry_or_exit,
)
from pyarch.config.manifest import find_project_root, load_manifest
from pyarch.config.models import DatabaseEngine
from pyarch.generators.integration.auth import AUTH_INTEGRATION_NAME
from pyarch.generators.integration.redis import REDIS_INTEGRATION_NAME
from pyarch.generators.module.layered import url_segment
from pyarch.services.create_module import create_module

app = typer.Typer(no_args_is_help=True)


@app.command("module")
def generate_module(
    module_name: Annotated[
        str | None,
        typer.Argument(help="Module name (asked for when omitted)."),
    ] = None,
    protected: Annotated[
        bool | None,
        typer.Option(
            "--protected/--public",
            help=(
                "Protect generated routes with the auth integration "
                "(asked for when auth is installed and no flag is given)."
            ),
        ),
    ] = None,
    cached: Annotated[
        bool | None,
        typer.Option(
            "--cache/--no-cache",
            help=(
                "Cache single-item reads in Redis, requires the redis integration "
                "(asked for when redis is installed and no flag is given)."
            ),
        ),
    ] = None,
    dry_run: DryRunOption = False,
    show_diff: DiffOption = False,
) -> None:
    """Generate a CRUD module using the project's manifest."""

    ensure_diff_with_dry_run(show_diff, dry_run)
    module_name, protected, cached = resolve_module_options(
        module_name, protected, cached
    )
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
    console.print(f"  [dim]/api/v1/{url_segment(module.module_name)}[/dim]")
    for file_path in module.created_files:
        console.print(f"  [dim]{file_path.relative_to(module.project_root)}[/dim]")

    app_package = manifest.paths.application
    steps = [f'pyarch db upgrade -m "add {module.module_name}"']
    if manifest.database.engine is DatabaseEngine.SQLITE:
        steps.append(
            f"Restart the app (uv run uvicorn {app_package}.main:app --reload)"
        )
    print_next_steps(steps)


def resolve_module_options(
    module_name: str | None, protected: bool | None, cached: bool | None
) -> tuple[str, bool, bool]:
    """Fill in what the flags left open: ask when interactive, else use defaults.

    Auth/cache questions are only asked when the integration they need is
    installed in the project.
    """

    interactive = prompts.is_interactive()
    if module_name is None and not interactive:
        abort("Missing module name: run `pyarch generate module <name>`")

    integrations: list[str] = []
    if interactive and (module_name is None or protected is None or cached is None):
        integrations = execute_or_exit(
            lambda: load_manifest(find_project_root()).state.integrations
        )

    if module_name is None:
        module_name = prompts.text("Module name", validate=validate_module_name)
    if protected is None:
        protected = AUTH_INTEGRATION_NAME in integrations and prompts.confirm(
            "Protect routes with auth?"
        )
    if cached is None:
        cached = REDIS_INTEGRATION_NAME in integrations and prompts.confirm(
            "Cache single-item reads in Redis?"
        )
    return module_name, protected, cached


def validate_module_name(value: str) -> str | None:
    return None if value.strip() else "Module name cannot be empty"
