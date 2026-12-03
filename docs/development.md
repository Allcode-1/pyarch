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
