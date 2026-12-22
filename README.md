# PyArch

[![PyPI](https://img.shields.io/pypi/v/PyArch-CLI)](https://pypi.org/project/PyArch-CLI/)
![Python](https://img.shields.io/badge/Python-3.13%2B-blue)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

PyArch is a CLI for creating and growing FastAPI projects.

Starting a FastAPI service usually means an hour of the same setup: project
layout, database session, Alembic, settings, Docker, tests, CI. Every new entity
then needs a model, schemas, a repository, a service, routes and tests, plus
registration in a few shared files. PyArch does this with one command and
produces ordinary, readable code you own and edit as usual.

It is not a one-shot template: PyArch remembers what it generated in
`pyarch.toml`, so you can keep adding modules and integrations to a project
that already has your code in it.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Allcode-1/pyarch/main/assets/pyarch-demo-dark.gif">
    <img src="https://raw.githubusercontent.com/Allcode-1/pyarch/main/assets/pyarch-demo-light.gif" alt="PyArch CLI demo" width="900">
  </picture>
</p>

## Why PyArch?

- **Less boilerplate.** A working API with PostgreSQL or SQLite, Alembic,
  Docker Compose, tests and CI in one command. Async SQLAlchemy by default,
  sync on request.
- **Full CRUD modules.** Model, schemas, repository, service, routes and tests,
  wired into the app automatically.
- **Layered or modular.** Group code by layer (`models/`, `services/`, ...) or
  as a modular monolith with one package per feature (`app/book/`).
- **Integrations on demand.** JWT auth with protected routes, Redis with
  cache-aside reads.
- **Safe to run on a live project.** Preview changes with `--dry-run --diff`;
  a failed command rolls back every file it touched.
- **No lock-in.** Generated code has no runtime dependency on PyArch.

## Installation

Requires Python 3.13+ and [uv](https://docs.astral.sh/uv/).

```bash
pip install pyarch-cli
```

## Quick Start

```bash
pyarch init my_project      # asks for the rest; async + PostgreSQL by default
cd my_project
pyarch db init              # create and apply the initial migration
docker compose up -d
```

`pyarch init` asks only for what the flags did not set: project name,
architecture (`layered` or `modular`, layered by default), database, access
mode (`sync` or `async`, async by default), integrations (auth, redis) and
optional custom paths. Pass everything as flags, or `-y` / `--yes`, to skip
the questions; a non-interactive terminal uses the defaults as well:

```bash
pyarch init my_project -A modular --database sqlite --access sync -i auth -i redis -y
```

`pyarch --version` prints the installed version.

Open `http://127.0.0.1:8000/docs` for Swagger UI.

Add features as the project grows:

```bash
pyarch generate module book                  # /api/v1/books
pyarch generate module book_store            # /api/v1/book-stores
pyarch add integration auth
pyarch generate module order --protected     # routes require a JWT
pyarch add integration redis
pyarch generate module author --cache        # cached reads by id
pyarch db upgrade -m "add books, book stores, orders, authors"
```

## Commands

| Command | Description |
| --- | --- |
| `pyarch init [<name>]` | Create a project (`--architecture`, `--database`, `--access`, `--integration`, `--yes`; prompts for what is missing) |
| `pyarch generate module [<name>]` | Add a CRUD module (`--protected\|--public`, `--cache\|--no-cache`; prompts for what is missing) |
| `pyarch add integration [<auth\|redis>]` | Add an integration (shows a picker when omitted) |
| `pyarch add cache <module>` | Enable Redis caching for an existing module |
| `pyarch db init` | Create and apply the initial migration |
| `pyarch db upgrade -m <message>` | Generate and apply a migration, restart the API |
| `pyarch info` | Show the project configuration |

The database access mode (`sync` or `async`) is chosen once, at `pyarch init`,
and applies to the whole project: modules and integrations follow it. See
[Configuration](https://github.com/Allcode-1/pyarch/blob/main/docs/configuration.md#database-access-mode).

`generate` and `add` accept `--dry-run` and `--diff`. Run `pyarch <command> --help`
for all options.

## Documentation

- [Generated project](https://github.com/Allcode-1/pyarch/blob/main/docs/generated-project.md): layered and modular layouts, modules, naming, manifest
- [Configuration](https://github.com/Allcode-1/pyarch/blob/main/docs/configuration.md): settings, `.env`, ports
- [Integrations](https://github.com/Allcode-1/pyarch/blob/main/docs/integrations.md): auth, Redis and caching
- [Migrations](https://github.com/Allcode-1/pyarch/blob/main/docs/migrations.md): `pyarch db` and Docker Compose
- [How it works](https://github.com/Allcode-1/pyarch/blob/main/docs/how-it-works.md): rollback, dry-run, registration
- [Development](https://github.com/Allcode-1/pyarch/blob/main/docs/development.md): working on PyArch itself

## Status

PyArch is in alpha: commands, templates and the manifest format may change.
Release notes are on [GitHub Releases](https://github.com/Allcode-1/pyarch/releases).

## License

[MIT](https://github.com/Allcode-1/pyarch/blob/main/LICENSE)
