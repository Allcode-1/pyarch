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
  <img src="https://raw.githubusercontent.com/Allcode-1/pyarch/main/assets/pyarch-demo.gif" alt="PyArch CLI demo" width="900">
</p>

## Why PyArch?

- **Less boilerplate.** A working API with PostgreSQL or SQLite, Alembic,
  Docker Compose, tests and CI in one command.
- **Full CRUD modules.** Model, schemas, repository, service, routes and tests,
  wired into the app automatically.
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
pyarch init my_project      # PostgreSQL by default, or --database sqlite
cd my_project
pyarch db init              # create and apply the initial migration
docker compose up -d
```

`pyarch init` without a project name asks for the name and database
interactively. `pyarch --version` prints the installed version.

Open `http://127.0.0.1:8000/docs` for Swagger UI.

Add features as the project grows:

```bash
pyarch generate module book                  # /api/v1/books
pyarch add integration auth
pyarch generate module order --protected     # routes require a JWT
pyarch add integration redis
pyarch generate module author --cache        # cached reads by id
pyarch db upgrade -m "add books, orders, authors"
```

## Commands

| Command | Description |
| --- | --- |
| `pyarch init [<name>]` | Create a project (asks for a name when omitted) |
| `pyarch generate module <name>` | Add a CRUD module (`--protected`, `--cache`) |
| `pyarch add integration <auth\|redis>` | Add an integration |
| `pyarch db init` | Create and apply the initial migration |
| `pyarch db upgrade -m <message>` | Generate and apply a migration, restart the API |
| `pyarch info` | Show the project configuration |

`generate` and `add` accept `--dry-run` and `--diff`. Run `pyarch <command> --help`
for all options.

## Documentation

- [Generated project](https://github.com/Allcode-1/pyarch/blob/main/docs/generated-project.md): layout, modules, naming, manifest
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
