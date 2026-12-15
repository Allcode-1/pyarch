"""Interactive prompts shared by the CLI commands.

Thin wrappers over `questionary`. Every command asks questions through this
module, so tests replace these functions in a single place. A cancelled prompt
(Ctrl-C) ends the command with a non-zero exit code.
"""

import sys
from collections.abc import Callable, Mapping, Sequence
from typing import Never, TextIO

import questionary
import typer

from pyarch.cli.common import console

type Choices[ValueT] = Sequence[tuple[str, ValueT]]
type Validator = Callable[[str], str | None]

# ANSI color names follow the user's terminal theme. `noreverse` drops the
# inverted block prompt_toolkit draws under the highlighted choice.
STYLE = questionary.Style(
    [
        ("qmark", "fg:ansicyan bold"),
        ("question", "bold"),
        ("answer", "fg:ansicyan"),
        ("pointer", "fg:ansicyan bold"),
        ("highlighted", "fg:ansicyan bold noreverse"),
        ("selected", "fg:ansicyan noreverse"),
        ("instruction", "fg:ansibrightblack"),
        ("text", ""),
    ]
)
QMARK = "?"
POINTER = "›"


def is_interactive() -> bool:
    """Prompts only make sense when a person is on both ends of the terminal."""

    return _is_terminal(sys.stdin) and _is_terminal(sys.stdout)


def _is_terminal(stream: TextIO) -> bool:
    return stream.isatty() and _is_console(stream)


def _is_console(stream: TextIO) -> bool:
    """On Windows `isatty()` is also true for `NUL`; only a console has a mode."""

    if sys.platform != "win32":
        return True

    import ctypes
    import msvcrt

    try:
        handle = msvcrt.get_osfhandle(stream.fileno())
    except (OSError, ValueError):
        return False
    mode = ctypes.c_ulong()
    return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))


def text(message: str, *, default: str = "", validate: Validator | None = None) -> str:
    """Ask for a line of text; `validate` returns an error message or None."""

    answer = questionary.text(
        message,
        default=default,
        validate=_adapt_validator(validate),
        qmark=QMARK,
        style=STYLE,
    ).ask()
    return _answered(answer).strip()


def select[ValueT](
    message: str,
    choices: Choices[ValueT],
    *,
    default: ValueT | None = None,
    hints: Mapping[ValueT, str] | None = None,
) -> ValueT:
    """Pick one of `choices`, given as `(title, value)` pairs.

    `hints` describe a choice; the hint of the highlighted one shows under the list.
    """

    hints = hints or {}
    options = [
        questionary.Choice(title=title, value=value, description=hints.get(value))
        for title, value in choices
    ]
    initial = next((option for option in options if option.value == default), None)
    answer = questionary.select(
        message,
        choices=options,
        default=initial,
        qmark=QMARK,
        pointer=POINTER,
        style=STYLE,
        instruction="↑↓ to move, enter to confirm",
        show_description=bool(hints),
    ).ask()
    return _answered(answer)


def confirm(message: str, *, default: bool = False, hint: str = "") -> bool:
    """Ask yes/no; `hint` is shown dimmed before the `(y/N)` marker."""

    marker = "(Y/n)" if default else "(y/N)"
    answer = questionary.confirm(
        message,
        default=default,
        qmark=QMARK,
        style=STYLE,
        # questionary keeps a custom instruction after the answer, so end it
        # with a space to keep `Yes`/`No` apart from the marker.
        instruction=f"{hint}  {marker} " if hint else None,
    ).ask()
    return _answered(answer)


def cancel() -> Never:
    console.print("[yellow]Cancelled.[/yellow]")
    raise typer.Exit(code=1)


def _answered[AnswerT](answer: AnswerT | None) -> AnswerT:
    """questionary returns None when the user cancels with Ctrl-C."""

    if answer is None:
        cancel()
    return answer


def _adapt_validator(validate: Validator | None) -> Callable[[str], bool | str]:
    def adapted(value: str) -> bool | str:
        if validate is None:
            return True
        error = validate(value)
        return True if error is None else error

    return adapted
