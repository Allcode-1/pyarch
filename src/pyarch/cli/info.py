import typer
from rich.table import Table

from pyarch.cli.common import console, execute_or_exit
from pyarch.config.manifest import load_current_manifest
from pyarch.config.models import ProjectManifest
from pyarch.generators.integration.registry import INTEGRATIONS

app = typer.Typer(no_args_is_help=True)

DOT = " [dim]·[/dim] "


@app.command("help")
def show_info() -> None:
    """Show information from the current project's manifest."""

    project_root, manifest = execute_or_exit(load_current_manifest)

    console.print(
        f"[bold cyan]{manifest.project.name}[/bold cyan]"
        + DOT
        + DOT.join(
            (
                manifest.project.architecture.value,
                manifest.database.engine.value,
                manifest.database.access.value,
            )
        )
    )
    console.print(f"[dim]{project_root}  ({folder_names(manifest)})[/dim]\n")
    console.print(details_table(manifest))


def folder_names(manifest: ProjectManifest) -> str:
    paths = manifest.paths
    folders = [paths.application, paths.tests]
    if paths.migrations is not None:
        folders.append(str(paths.migrations))
    return "  ".join(f"{folder}/" for folder in folders)


def details_table(manifest: ProjectManifest) -> Table:
    """Sections as label / name / detail rows; the label shows once per section."""

    state = manifest.state
    table = Table.grid(padding=(0, 2))
    table.add_column(style="bold")
    table.add_column()
    table.add_column()

    modules = [
        (
            module,
            DOT.join(
                flag
                for flag, enabled in (
                    ("[yellow]protected[/yellow]", module in state.protected_modules),
                    ("[magenta]cached[/magenta]", module in state.cached_modules),
                )
                if enabled
            ),
        )
        for module in state.modules
    ]
    add_section(table, "Modules", modules)

    integrations = [
        (
            name,
            f"[dim]{INTEGRATIONS[name].summary}[/dim]" if name in INTEGRATIONS else "",
        )
        for name in state.integrations
    ]
    add_section(table, "Integrations", integrations)
    return table


def add_section(table: Table, label: str, rows: list[tuple[str, str]]) -> None:
    if not rows:
        table.add_row(label, "[dim]none[/dim]", "")
        return
    for index, (name, detail) in enumerate(rows):
        table.add_row(label if index == 0 else "", name, detail)
