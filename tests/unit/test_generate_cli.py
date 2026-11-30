from pathlib import Path

import pytest
from typer.testing import CliRunner

from pyarch.cli import generate
from pyarch.cli.app import app

runner = CliRunner()


def test_generate_module_passes_flags(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    received: dict[str, object] = {}

    def fake_create_module(
        module_name: str,
        start: Path | None = None,
        protected: bool = False,
        cached: bool = False,
    ) -> tuple[Path, tuple[Path, ...]]:
        received.update(module_name=module_name, protected=protected, cached=cached)
        return tmp_path, ()

    monkeypatch.setattr(generate, "create_module", fake_create_module)

    result = runner.invoke(
        app, ["generate", "module", "tasks", "--cache", "--protected"]
    )

    assert result.exit_code == 0, result.output
    assert received == {"module_name": "tasks", "protected": True, "cached": True}


def test_generate_module_cache_reports_missing_redis(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fail_create_module(*args: object, **kwargs: object) -> tuple[Path, tuple[()]]:
        raise ValueError(
            "Cached module requires redis integration. "
            "Run `pyarch add integration redis` first."
        )

    monkeypatch.setattr(generate, "create_module", fail_create_module)

    result = runner.invoke(app, ["generate", "module", "tasks", "--cache"])

    assert result.exit_code == 1
    output = " ".join(result.output.split())
    assert "Run `pyarch add integration redis` first." in output


def test_generate_module_diff_requires_dry_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_create_module(*args: object, **kwargs: object) -> None:
        raise AssertionError("module generation must not start")

    monkeypatch.setattr(generate, "create_module", fail_create_module)

    result = runner.invoke(app, ["generate", "module", "tasks", "--diff"])

    assert result.exit_code == 1
    assert "--diff" in result.output
