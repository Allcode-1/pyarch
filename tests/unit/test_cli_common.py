import subprocess

import pytest
import typer

from pyarch.cli.common import execute_or_exit
from pyarch.errors import PyArchError


def test_execute_or_exit_returns_action_result() -> None:
    assert execute_or_exit(lambda: 42) == 42


def test_execute_or_exit_prints_expected_errors_and_exits(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail() -> None:
        error = PyArchError("project is broken")
        error.add_note("Fix the project and retry")
        raise error

    with pytest.raises(typer.Exit) as exit_info:
        execute_or_exit(fail)

    output = capsys.readouterr().out
    assert exit_info.value.exit_code == 1
    assert "Error: project is broken" in output
    assert "Fix the project and retry" in output


@pytest.mark.parametrize(
    "error",
    [
        PermissionError("locked"),
        subprocess.CalledProcessError(1, ["docker"]),
    ],
)
def test_execute_or_exit_treats_environment_errors_as_expected(
    error: Exception,
) -> None:
    def fail() -> None:
        raise error

    with pytest.raises(typer.Exit) as exit_info:
        execute_or_exit(fail)

    assert exit_info.value.exit_code == 1


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("bug"),
        ValueError("bug"),
        KeyError("bug"),
        NotImplementedError("bug"),
    ],
)
def test_execute_or_exit_does_not_swallow_unexpected_errors(error: Exception) -> None:
    def fail() -> None:
        raise error

    with pytest.raises(type(error)):
        execute_or_exit(fail)
