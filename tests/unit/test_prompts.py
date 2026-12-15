import os
from typing import Any

import pytest
import typer

from pyarch.cli import prompts


class FakeQuestion:
    def __init__(self, answer: Any) -> None:
        self.answer = answer

    def ask(self) -> Any:
        return self.answer


@pytest.mark.parametrize(
    ("stdin_tty", "stdout_tty", "expected"),
    [
        (True, True, True),
        (True, False, False),
        (False, True, False),
        (False, False, False),
    ],
)
def test_is_interactive_needs_both_ends_on_a_tty(
    monkeypatch: pytest.MonkeyPatch,
    stdin_tty: bool,
    stdout_tty: bool,
    expected: bool,
) -> None:
    class Stream:
        def __init__(self, tty: bool) -> None:
            self.tty = tty

        def isatty(self) -> bool:
            return self.tty

    monkeypatch.setattr("sys.stdin", Stream(stdin_tty))
    monkeypatch.setattr("sys.stdout", Stream(stdout_tty))
    monkeypatch.setattr(prompts, "_is_console", lambda stream: True)

    assert prompts.is_interactive() is expected


def test_null_device_is_not_a_terminal() -> None:
    # Windows reports `NUL` as a tty; prompting there would crash prompt_toolkit.
    with open(os.devnull, "w", encoding="utf-8") as null:
        assert prompts._is_terminal(null) is False


def test_text_strips_answer_and_adapts_validator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_text(message: str, **kwargs: Any) -> FakeQuestion:
        captured.update(message=message, **kwargs)
        return FakeQuestion("  shop  ")

    monkeypatch.setattr(prompts.questionary, "text", fake_text)

    answer = prompts.text(
        "Name", default="demo", validate=lambda v: None if v == "ok" else "bad"
    )

    assert answer == "shop"
    assert captured["message"] == "Name"
    assert captured["default"] == "demo"
    assert captured["validate"]("ok") is True
    assert captured["validate"]("nope") == "bad"


def test_text_without_validator_accepts_anything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_text(message: str, **kwargs: Any) -> FakeQuestion:
        captured.update(kwargs)
        return FakeQuestion("x")

    monkeypatch.setattr(prompts.questionary, "text", fake_text)

    prompts.text("Name")

    assert captured["validate"]("anything") is True


def test_select_returns_value_and_preselects_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_select(message: str, **kwargs: Any) -> FakeQuestion:
        captured.update(kwargs)
        return FakeQuestion(2)

    monkeypatch.setattr(prompts.questionary, "select", fake_select)

    answer = prompts.select("Pick", [("one", 1), ("two", 2)], default=2)

    assert answer == 2
    assert [choice.value for choice in captured["choices"]] == [1, 2]
    assert captured["default"].value == 2


def test_confirm_returns_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        prompts.questionary, "confirm", lambda message, **kw: FakeQuestion(False)
    )

    assert prompts.confirm("Sure?", default=True) is False


@pytest.mark.parametrize(
    "call",
    [
        lambda: prompts.text("Name"),
        lambda: prompts.select("Pick", [("a", 1)]),
        lambda: prompts.confirm("Sure?"),
    ],
)
def test_cancelled_prompt_exits_non_zero(
    monkeypatch: pytest.MonkeyPatch, call: Any
) -> None:
    for kind in ("text", "select", "confirm"):
        monkeypatch.setattr(
            prompts.questionary, kind, lambda message, **kw: FakeQuestion(None)
        )

    with pytest.raises(typer.Exit) as raised:
        call()

    assert raised.value.exit_code == 1
