import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from pyarch.generators.common.changes import record_write

_recorded_commands: ContextVar[list[tuple[str, ...]] | None] = ContextVar(
    "recorded_commands", default=None
)

# Lines of a failed command's output shown in its error.
FAILURE_OUTPUT_LINES = 40


def run_command(*command: str, cwd: Path | None = None) -> None:
    """Run an external command quietly; attach its output tail on failure."""

    recorded = _recorded_commands.get()
    if recorded is not None:
        recorded.append(command)
        return

    result = subprocess.run(
        command,
        cwd=cwd or Path.cwd(),
        check=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode == 0:
        return

    error = subprocess.CalledProcessError(result.returncode, command, result.stdout)
    output_tail = result.stdout.strip().splitlines()[-FAILURE_OUTPUT_LINES:]
    if output_tail:
        error.add_note("\n".join(output_tail))
    raise error


def uv_add(project_dir: Path, *packages: str, dev: bool = False) -> None:
    """``uv add`` packages to the project; its dependency files join the journal."""

    record_write(project_dir / "pyproject.toml")
    record_write(project_dir / "uv.lock")
    flags = ("--dev",) if dev else ()
    run_command("uv", "add", *flags, *packages, cwd=project_dir)


@contextmanager
def record_commands() -> Iterator[list[tuple[str, ...]]]:
    """Collect external commands instead of executing them."""

    recorded: list[tuple[str, ...]] = []
    token = _recorded_commands.set(recorded)
    try:
        yield recorded
    finally:
        _recorded_commands.reset(token)
