import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

_recorded_commands: ContextVar[list[tuple[str, ...]] | None] = ContextVar(
    "recorded_commands", default=None
)


def run_command(*command: str, cwd: Path | None = None) -> None:
    recorded = _recorded_commands.get()
    if recorded is not None:
        recorded.append(command)
        return

    subprocess.run(command, cwd=cwd or Path.cwd(), check=True)


@contextmanager
def record_commands() -> Iterator[list[tuple[str, ...]]]:
    """Collect external commands instead of executing them."""

    recorded: list[tuple[str, ...]] = []
    token = _recorded_commands.set(recorded)
    try:
        yield recorded
    finally:
        _recorded_commands.reset(token)
