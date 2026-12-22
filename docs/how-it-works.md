# How It Works

```text
Typer CLI → application services → generators → Jinja2 templates → project
                                                                     ↑
                                                                pyarch.toml
```

The CLI parses input and calls application services. Generators render Jinja2
templates and edit existing files. The manifest gives later commands the
project context.

Where each file goes is decided in one place, the project's layout
(`generators/layouts/`): `LayeredLayout` or `ModularLayout`, picked from
`project.architecture` in the manifest. Generators and services ask the layout
for module file paths, import paths and the model and router registries, so
templates stay the same for both architectures.

## Safe Generation

`pyarch init` builds the project in a staging directory and moves it into place
only after every step succeeds; on failure the staging directory is removed.

`generate module`, `add integration` and `add cache` run inside a change
journal: every file write and directory creation is recorded as it happens,
including the manifest and the `pyproject.toml` / `uv.lock` changes made by
`uv add`. If any step fails, or the command is interrupted, recorded files are
restored and new files and directories are removed.

## Dry Run

```bash
pyarch generate module book --dry-run --diff
```

With `--dry-run` the command runs against a temporary copy of the project and
prints the files it would create or modify and the dependency commands it would
run (`uv add ...`). The project is not changed and no commands are executed.
Validation errors are reported exactly as in a real run. `--diff` adds the full
unified diff. `pyarch init` has no dry run: it only creates a new directory.

## Registration

New models, routers, settings sections and Compose services are inserted at
`# pyarch:*` markers in the generated files. When a marker is missing (older
projects or manual edits), PyArch falls back to the Python syntax tree: imports
go after the last import, settings fields into the `Settings` class, model names
into `__all__` and router includes to the end of the router module.

## Manifest

Scanning the file tree shows which files exist, not which choices produced them.
`pyarch.toml` stores those choices, so commands never guess the architecture,
database or enabled features.

## Access Mode

`database.access` in the manifest (`sync` or `async`) is chosen at `pyarch init`
and applies to the whole project. Generators pass it to the templates as the
`access` variable, so `generate module`, `add integration` and `add cache`
render code that matches the existing engine and session. One engine per
project: see [Configuration](configuration.md#one-engine-per-project).

## Prompts

When a required option is missing, commands ask for it interactively; flags
always win, and `--yes` or a non-interactive terminal skips the questions in
favour of defaults. Prompts only collect input: the generation itself is the
same code path as with flags.

## Templates

Templates are Jinja2 with `StrictUndefined`: missing template context fails
during generation instead of producing incomplete files.
