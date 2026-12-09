import shlex
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated, Never

import typer
from rich.console import Console
from rich.markup import escape

from pyarch.services.dry_run import ChangeKind, DryRunReport, dry_run

console = Console()

DryRunOption = Annotated[
    bool,
    typer.Option(
        "--dry-run",
        help="Show the files that would change without writing anything.",
    ),
]
DiffOption = Annotated[
    bool,
    typer.Option("--diff", help="With --dry-run, also print the full diff."),
]
CHANGE_STYLES = {
    ChangeKind.CREATE: "green",
    ChangeKind.MODIFY: "yellow",
    ChangeKind.DELETE: "red",
}


def run_dry_or_exit(action: Callable[[Path], object], *, show_diff: bool) -> None:
    report = execute_or_exit(lambda: dry_run(action))
    print_dry_run_report(report, show_diff=show_diff)


def print_dry_run_report(report: DryRunReport, *, show_diff: bool) -> None:
    console.print(
        f"[bold]Dry run:[/bold] no changes were made to {report.project_root}"
    )
    for change in report.changes:
        style = CHANGE_STYLES[change.kind]
        console.print(
            f"  [{style}]{change.kind.value:<6}[/{style}] {change.path.as_posix()}",
            highlight=False,
        )

    if report.commands:
        console.print("[bold]Would run:[/bold]")
        for command in report.commands:
            console.print(f"  {shlex.join(command)}", markup=False, highlight=False)

    if not show_diff:
        return

    for change in report.changes:
        diff = change.unified_diff()
        console.print()
        if diff is None:
            console.print(f"Binary file {change.path.as_posix()} differs", markup=False)
        else:
            console.print(diff, end="", markup=False, highlight=False)


def ensure_diff_with_dry_run(show_diff: bool, dry_run_enabled: bool) -> None:
    if show_diff and not dry_run_enabled:
        abort("`--diff` requires `--dry-run`.")


def execute_or_exit[ResultT](
    action: Callable[[], ResultT], *, status: str | None = None
) -> ResultT:
    """Run `action`, turning expected errors into a clean exit with code 1.

    With `status`, show a spinner with that message while the action runs.
    """

    try:
        if status is None:
            return action()
        with console.status(status):
            return action()
    except (
        OSError,
        NotImplementedError,
        subprocess.CalledProcessError,
        ValueError,
    ) as error:
        abort("\n".join((str(error), *getattr(error, "__notes__", ()))))


def print_next_steps(steps: Sequence[str]) -> None:
    """Print follow-up commands or hints after a successful command."""

    if not steps:
        return
    console.print("[bold]Next steps:[/bold]")
    for step in steps:
        console.print(f"  {escape(step)}", highlight=False)


def abort(message: str) -> Never:
    console.print(f"[bold red]Error:[/bold red] {escape(message)}")
    raise typer.Exit(code=1)
