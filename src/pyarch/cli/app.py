from typing import Annotated

import typer

from pyarch import __version__
from pyarch.cli.add import app as add_app
from pyarch.cli.db import app as db_app
from pyarch.cli.generate import app as generate_app
from pyarch.cli.info import show_info
from pyarch.cli.init import init_project


def _version_callback(show_version: bool) -> None:
    if show_version:
        typer.echo(f"pyarch {__version__}")
        raise typer.Exit


app = typer.Typer(
    name="pyarch",
    help="Generate and extend FastAPI projects.",
    no_args_is_help=True,
)


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            help="Show the version and exit.",
            callback=_version_callback,
            is_eager=True,
        ),
    ] = False,
) -> None:
    """Generate and extend FastAPI projects."""


app.command("init", help="Create a new FastAPI project.")(init_project)
app.command("info", help="Show information from the current project's manifest.")(
    show_info
)

app.add_typer(
    generate_app,
    name="generate",
    help="Generate project components.",
)

app.add_typer(
    add_app,
    name="add",
    help="Add project integrations.",
)

app.add_typer(
    db_app,
    name="db",
    help="Create and apply database migrations.",
)
