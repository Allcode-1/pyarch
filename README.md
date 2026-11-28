# PyArch

[![PyPI](https://img.shields.io/pypi/v/PyArch-CLI)](https://pypi.org/project/PyArch-CLI/)
![Python](https://img.shields.io/badge/Python-3.13%2B-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-green)
![Typer](https://img.shields.io/badge/Typer-CLI-purple)
![Jinja2](https://img.shields.io/badge/Jinja2-templates-orange)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![Status](https://img.shields.io/badge/status-v0.3.0-blue)

PyArch is a CLI for creating and extending Layered FastAPI projects. It sets up
the application structure, database, tests and Alembic, then lets you add CRUD
modules and integrations without wiring every file by hand.

Unlike a one-time project template, PyArch keeps a small manifest in the
generated project. Later commands use it to understand the project and update
the right files.

<p align="center">
  <img src="./assets/pyarch-demo.gif" alt="PyArch CLI demo" width="900">
</p>

## Why PyArch?

PyArch removes repetitive setup while keeping the generated code readable and
ready to change.

- Layered FastAPI project structure
- PostgreSQL and SQLite support
- Complete CRUD modules with models, schemas, repositories, services and routes
- GitHub Actions workflow for generated-project linting and tests
- Automatic model and router registration
- JWT auth integration with generated RSA keys
- Protected CRUD routes
- Alembic setup for relational databases
- Tests and dependency setup through `uv`
- Project-aware generation through `pyarch.toml`
- Atomic project creation and rollback for failed extensions

## v0.3.0 Highlights

- `ruff` and `mypy` moved to dev dependencies, keeping the installed CLI lean
- Auth settings live in `app/auth/config.py` and are registered in
  `app/core/config.py` instead of overwriting the core config file
- Registration works without `# pyarch:*` markers: when a marker is missing
  (older projects or user edits), PyArch finds the insertion point in the
  Python syntax tree, so no manual edits are needed
- Password policy for auth users: at least 8 characters with uppercase,
  lowercase, digit and special characters, limited to 72 bytes
- Refresh-token reuse detection revokes the whole token family
- Configurable application, tests and migrations directories
  (`--app-dir`, `--tests-dir`, `--migrations-dir`), honored by every generator
- `pyarch db upgrade` restarts only the API service, waits until it is healthy,
  and detects Compose service names automatically
- Zero manual setup: `.env` is created with working local defaults, host ports
  are configurable via `POSTGRES_PORT` / `API_PORT`, the test database is
  created automatically, and the project is pinned to Python 3.13 to match the
  Docker image and CI

## Quick Start

PyArch requires Python 3.13 or newer and
[`uv`](https://docs.astral.sh/uv/).

Install the latest release from PyPI:

```bash
pip install pyarch-cli
```

Create a project and move into it:

```bash
pyarch init my_project --database postgres
cd my_project
```

`pyarch init` creates a ready-to-run `.env` from `.env.example` (local
PostgreSQL credentials `postgres`/`postgres`, database `app`). If host ports
5432 or 8000 are taken, change `POSTGRES_PORT` / `API_PORT` in `.env` (and the
port in `DATABASE_URL` / `TEST_DATABASE_URL`). The test suite creates the
`app_test` database on the same server automatically. For a PostgreSQL
project, initialize the database schema before starting the app:

```bash
pyarch db init
```

Start the generated application:

```bash
docker compose up -d
```

After a model change in a PostgreSQL project, generate and apply a reviewed
revision and restart the application with:

```bash
pyarch db upgrade --message "describe schema change"
```

Without `--message`, PyArch prompts for one. Only the API service is stopped
and rebuilt; the database service keeps running. PyArch detects both Compose
service names from `docker compose config` (the service with a `build` key and
the one running a `postgres` image), so renaming them is fine; when detection
is ambiguous, pin the names in `pyarch.toml` with
`[compose] api_service = "..."` / `db_service = "..."`. When Alembic finds no
metadata changes, `db upgrade` restarts the API service but creates no empty
revision. Compose never runs migrations implicitly; migration files remain
source code and should be reviewed and committed.

## Safe Generation

`pyarch init` builds the project in a staging directory and publishes it only
after all generation steps complete. If setup fails, the staging directory is
removed. `generate module` and `add integration` track every affected file and
restore the previous state if a generation step fails, including the manifest
and dependency files.

Open `http://127.0.0.1:8000/docs` to use the generated Swagger UI.

You can now extend the project:

```bash
pyarch generate module user
pyarch add integration auth
pyarch generate module task --protected
pyarch info
```

Module names must be singular identifiers. PyArch derives the plural table and
route names from them: use `user` to generate `/users` and the `users` table,
not `users`.

## What Gets Generated

A new project includes the application layers, database configuration, test
setup and the files needed to run FastAPI:

```text
my_project/
├── app/
│   ├── api/v1/
│   ├── core/
│   ├── db/
│   ├── dependencies/
│   ├── models/
│   ├── repositories/
│   ├── schemas/
│   ├── services/
│   └── main.py
├── tests/
├── alembic/          # PostgreSQL and SQLite only
├── .env              # created from .env.example, git-ignored
├── .env.example
├── pyarch.toml
└── pyproject.toml
```

Each generated CRUD module adds:

- a database model;
- create, update and response schemas;
- repository and service classes;
- list, get, create, update and delete routes;
- CRUD tests;
- model and router registration in the existing application.

## Commands

| Command                                     | Description                                      |
| ------------------------------------------- | ------------------------------------------------ |
| `pyarch init <name>`                        | Create a Layered FastAPI project                 |
| `pyarch init <name> --database <engine>`    | Select PostgreSQL or SQLite                      |
| `pyarch init <name> --app-dir <pkg> --tests-dir <pkg> --migrations-dir <path>` | Custom application package, tests package and Alembic directory |
| `pyarch generate module <singular-name>`    | Add a CRUD module to the current project         |
| `pyarch add integration auth`               | Add JWT authentication and user management       |
| `pyarch generate module <singular-name> --protected` | Generate protected CRUD routes           |
| `pyarch info`                               | Show the current project configuration           |
| `pyarch --help`                             | Show CLI help                                    |

Generation commands must be run inside a project created by PyArch.

## Databases and Current Limitations

| Database   | CRUD modules | Alembic | Auth integration | Protected modules |
| ---------- | ------------ | ------- | ---------------- | ----------------- |
| PostgreSQL | Yes          | Yes     | Yes              | Yes               |
| SQLite     | Yes          | Yes     | Yes              | Yes               |

Current limitations:

- only Layered Architecture is supported;
- generated applications use synchronous database access;
- SQLite projects run locally and do not include Docker Compose; `pyarch db`
  lifecycle commands are PostgreSQL-only. SQLite migrations can be run with
  Alembic directly;
- generated projects are starter scaffolds and still require
  application-specific configuration and code;
- the manifest format may change before a stable release.

## Project Manifest

Every generated project contains `pyarch.toml`. It records the selected
architecture and database, generated modules, enabled integrations and known
project paths.

Commands such as `generate module`, `add integration` and `info` read this file
instead of trying to infer project state from the directory structure. PyArch
updates the manifest after a successful generation step.

## Development

Clone the repository and install the development environment:

```bash
git clone https://github.com/Allcode-1/PyArch.git
cd PyArch
uv sync --group dev
```

Run the CLI from the checkout:

```bash
uv run pyarch --help
```

Or install the current checkout as an editable CLI tool:

```bash
uv tool install --editable .
```

Run the project checks before opening a pull request or releasing a version:

```bash
uv run pytest
uv run ruff check src tests
uv run mypy src tests
uv build
```

## Architecture and Design

<details>
<summary>How PyArch is structured</summary>

```text
Typer CLI
    ↓
Application services
    ↓
Generators
    ↓
Jinja2 templates
    ↓
Generated FastAPI project
    ↑
pyarch.toml
```

The CLI handles user input and delegates work to application services.
Generators render Jinja2 templates and update files at explicit registration
markers. The manifest provides the project context needed by later commands.

</details>

<details>
<summary>Why use a manifest?</summary>

Scanning the filesystem shows which files exist, but not which project choices
produced them. The manifest stores those choices directly, so later commands do
not have to guess the architecture, database or enabled features.

</details>

<details>
<summary>Why marker-based registration?</summary>

PyArch modifies files it generated itself. Explicit markers provide stable and
readable insertion points for model, router and settings registration. When a
marker is missing, PyArch falls back to the Python syntax tree: imports go after
the last import, settings fields into the `Settings` class, model names into
`__all__` and router includes to the end of the router module.

</details>

<details>
<summary>Why Jinja2?</summary>

Templates stay close to the Python code users receive and can edit. Jinja2 is
used with `StrictUndefined`, so missing template context fails during generation
instead of producing incomplete files.

</details>

## Roadmap

### v0.3.0 (current)

- dev-only linting and type-checking dependencies for the CLI itself;
- auth settings registration that preserves the core config;
- marker-free fallback registration via the Python syntax tree;
- password policy and refresh-token family revocation on reuse;
- configurable project paths honored by every generator;
- API-only restart with auto-detected Compose service names;
- ready-to-run `.env`, configurable host ports, auto-created test database.

### v0.2.1

- singular module-name contract and corrected SQLite workflow documentation;
- generated GitHub Actions workflow for linting and tests;
- package and generated-manifest versions kept in sync.

### v0.2.0

- atomic project creation and cleanup on failure;
- rollback for failed module and auth generation;
- PostgreSQL Compose template and SQLite local setup;
- self-test suite and generated-project integration coverage.

### v0.4

- Redis integration foundation;
- opt-in cache-aside generation for CRUD modules;
- dry-run mode.

### Later

- scheduler integration;
- more architectures;
- plugin system;
- asynchronous database access.

## Status

PyArch v0.3.0 is an early alpha release. The main workflow is usable, but
commands, templates, generated code and the manifest may still change before a
stable release.
