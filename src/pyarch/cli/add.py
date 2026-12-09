from pathlib import Path
from typing import Annotated

import typer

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
from pyarch.config.models import DatabaseEngine, ProjectManifest
from pyarch.generators.integration.auth import AUTH_INTEGRATION_NAME
from pyarch.generators.integration.redis import (
    REDIS_COMPOSE_BODY,
    REDIS_INTEGRATION_NAME,
)
from pyarch.services.add_integration import add_integration
from pyarch.services.enable_cache import enable_cache

app = typer.Typer(no_args_is_help=True)

REDIS_IMAGE = REDIS_COMPOSE_BODY[0].removeprefix("image: ")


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
        lambda: add_integration(integration_name),
        status=f"Adding {integration_name} integration...",
    )
    console.print(
        f"[green]Added integration[/green] [bold]{integration_name}[/bold]"
        f" in {project_root}"
    )
    for file_path in created_files:
        console.print(f"  [dim]{file_path.relative_to(project_root)}[/dim]")

    print_next_steps(integration_next_steps(project_root, integration_name))


@app.command("cache")
def add_cache_command(
    module_name: Annotated[
        str,
        typer.Argument(help="Module to enable Redis caching for."),
    ],
    dry_run: DryRunOption = False,
    show_diff: DiffOption = False,
) -> None:
    """Enable Redis caching for an already generated module."""

    ensure_diff_with_dry_run(show_diff, dry_run)
    if dry_run:
        run_dry_or_exit(
            lambda root: enable_cache(module_name, start=root),
            show_diff=show_diff,
        )
        return

    project_root, changed_files = execute_or_exit(
        lambda: enable_cache(module_name),
        status=f"Enabling caching for {module_name}...",
    )
    console.print(
        f"[green]Enabled caching for module[/green] [bold]{module_name}[/bold]"
        f" in {project_root}"
    )
    for file_path in changed_files:
        console.print(f"  [dim]{file_path.relative_to(project_root)}[/dim]")

    print_next_steps([restart_step(load_manifest(project_root))])


def integration_next_steps(project_root: Path, integration_name: str) -> list[str]:
    """Suggest follow-up commands for the integration just added."""

    normalized = integration_name.strip().lower().replace("-", "_")
    manifest = load_manifest(project_root)

    if normalized == AUTH_INTEGRATION_NAME:
        return ['pyarch db upgrade -m "add auth"']

    if normalized == REDIS_INTEGRATION_NAME:
        steps: list[str] = []
        if manifest.database.engine is DatabaseEngine.POSTGRES:
            steps.append('pyarch db upgrade -m "add redis"')
        else:
            steps.append(f"docker run -d -p 6379:6379 {REDIS_IMAGE}")
            steps.append(restart_step(manifest))
        steps.append("pyarch generate module <name> --cache")
        steps.append("pyarch add cache <module>")
        return steps

    return []


def restart_step(manifest: ProjectManifest) -> str:
    """How to restart the application of this project after a code change."""

    if manifest.database.engine is DatabaseEngine.POSTGRES:
        return "docker compose up -d --build api"
    app_package = manifest.paths.application
    return f"Restart the app (uv run uvicorn {app_package}.main:app --reload)"
