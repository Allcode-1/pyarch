# Development

```bash
git clone https://github.com/Allcode-1/pyarch.git
cd pyarch
uv sync --group dev
uv run pyarch --help
```

Install the checkout as an editable CLI tool:

```bash
uv tool install --editable .
```

Run the GitHub Actions checks locally with Python 3.13, in workflow order:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run mypy src tests
uv build
```

`uv run pytest` skips the end-to-end suite in `tests/e2e`. It drives the real CLI:
generates projects, checks that failed commands leave them unchanged, and runs
the generated stack in Docker. It is slow and needs network access for
dependency installs; Docker tests are skipped when no daemon is running.

```bash
uv run pytest -m e2e                    # everything
uv run pytest -m "e2e and not docker"   # generation and rollback only
uv run pytest -m "e2e and docker"       # Docker Compose stack
```

CI runs both groups in the `e2e` job after the regular checks.
