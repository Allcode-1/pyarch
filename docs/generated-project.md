# Generated Project

## Layout

```text
my_project/
├── app/
│   ├── api/v1/         # routers
│   ├── core/           # settings
│   ├── db/             # engine and sessions
│   ├── dependencies/
│   ├── models/
│   ├── repositories/
│   ├── schemas/
│   ├── services/
│   └── main.py
├── tests/
├── alembic/
├── .github/workflows/  # lint and tests, PostgreSQL service for postgres projects
├── Dockerfile          # PostgreSQL projects
├── docker-compose.yml  # PostgreSQL projects
├── .env                # local defaults, git-ignored
├── .env.example
├── pyarch.toml         # PyArch manifest
└── pyproject.toml
```

The application, tests and migrations directories can be renamed at creation
time with `--app-dir`, `--tests-dir` and `--migrations-dir`. Every later command
uses the configured paths.

Integrations add their code under `app/infra/` (for example `app/infra/redis/`)
only when enabled. Auth lives in `app/auth/`.

## CRUD Modules

`pyarch generate module <name>` adds:

- a SQLAlchemy model;
- create, update and response schemas;
- a repository and a service;
- list, get, create, update and delete routes;
- tests for every route;
- model and router registration in the existing application.

Options:

- `--protected` requires a valid access token on every route (needs the auth
  integration);
- `--cache` caches reads by id in Redis (needs the redis integration), see
  [Integrations](integrations.md#caching-crud-modules).

## Naming

Module names are singular Python identifiers. PyArch derives the table and route
names: `book` produces the `books` table and `/api/v1/books`. Names that are
already plural (`books`, `people`, `news`) are kept as they are.
Two modules can not share a table: `book` and `books` both map to `books`, so
the second one is rejected. With the auth integration, names mapping to `users`
or `refresh_sessions` are rejected as well.

## Manifest

`pyarch.toml` records the architecture, database, project paths, generated
modules and enabled integrations:

```toml
schema_version = 1
pyarch_version = "0.4.1"

[project]
name = "my_project"
architecture = "layered"

[database]
engine = "postgres"
access = "sync"

[paths]
application = "app"
tests = "tests"
migrations = "alembic"

[state]
modules = ["book"]
integrations = ["auth"]
cached_modules = []
protected_modules = []
```

`modules` lists every generated module; `integrations` lists enabled
integrations; `cached_modules` and `protected_modules` track modules generated
with `--cache` and `--protected`.

Commands read it instead of guessing from the file tree and update it after a
successful change. Commit it with the rest of the project.
