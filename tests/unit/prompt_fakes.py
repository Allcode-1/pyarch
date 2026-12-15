from collections.abc import Callable, Mapping, Sequence
from typing import Any

import pytest

from pyarch.cli import prompts

CANCEL = object()


class FakePrompts:
    """Scripted answers for `pyarch.cli.prompts`, keyed by the prompt message."""

    def __init__(self) -> None:
        self.interactive = True
        self.answers: dict[str, Any] = {}
        self.asked: list[str] = []
        self.choices: dict[str, list[Any]] = {}
        self.defaults: dict[str, Any] = {}
        self.validators: dict[str, Callable[[str], str | None] | None] = {}

    def answer(self, message: str, value: Any) -> None:
        self.answers[message] = value

    def _ask(self, message: str) -> Any:
        self.asked.append(message)
        if message not in self.answers:
            raise AssertionError(f"Unexpected prompt: {message!r}")
        value = self.answers[message]
        if value is CANCEL:
            prompts.cancel()
        return value

    def text(
        self,
        message: str,
        *,
        default: str = "",
        validate: Callable[[str], str | None] | None = None,
    ) -> str:
        self.defaults[message] = default
        self.validators[message] = validate
        return str(self._ask(message))

    def select(
        self,
        message: str,
        choices: Sequence[tuple[str, Any]],
        *,
        default: Any = None,
        hints: Mapping[Any, str] | None = None,
    ) -> Any:
        self.choices[message] = [value for _title, value in choices]
        self.defaults[message] = default
        return self._ask(message)

    def confirm(self, message: str, *, default: bool = False, hint: str = "") -> bool:
        self.defaults[message] = default
        return bool(self._ask(message))


def install_fake_prompts(monkeypatch: pytest.MonkeyPatch) -> FakePrompts:
    """Replace `pyarch.cli.prompts` with scripted answers for one test."""
    fake = FakePrompts()
    monkeypatch.setattr(prompts, "is_interactive", lambda: fake.interactive)
    monkeypatch.setattr(prompts, "text", fake.text)
    monkeypatch.setattr(prompts, "select", fake.select)
    monkeypatch.setattr(prompts, "confirm", fake.confirm)
    return fake
