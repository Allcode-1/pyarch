# Generated Project

## Architectures

`pyarch init` creates one of two architectures, chosen with `--architecture`
(`-A`) and stored in `pyarch.toml` as `project.architecture`. Every later
command follows it.

### Layered (default)

Code is grouped by layer: all models together, all services together.

```text
my_project/
├── app/
│   ├── api/v1/         # routers, router.py registers them
│   ├── core/           # settings, errors
│   ├── db/             # engine and sessions
│   ├── dependencies/   # pagination
│   ├── models/         # models, __init__.py registers them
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

### Modular

A modular monolith: one package per feature, with the same layers inside it.
Everything about `book` lives in `app/book/`, so a feature is read, changed or
moved out as one folder. Shared code stays at the top of the package.

```text
my_project/
├── app/
│   ├── book/           # one package per module
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── repository.py
│   │   ├── service.py
│   │   └── router.py
│   ├── auth/           # auth integration, incl. user.py and refresh_session.py
│   ├── core/           # settings, errors, pagination
│   ├── db/             # engine and sessions
│   ├── models.py       # registers every model for Alembic and tests
│   ├── router.py       # registers every module router under /api/v1
│   └── main.py
├── tests/              # test_book.py, ...
└── ...                 # same project files as layered
```

Module names that would clash with these shared names (`core`, `db`, `infra`,
`auth`, `models`, `router`, `main`) are rejected in modular projects.

Both architectures generate the same code inside the files; only where it lives
and how it is imported differ. Routes, tables, tests and integrations behave
the same.

### Paths

The application, tests and migrations directories can be renamed at creation
time with `--app-dir`, `--tests-dir` and `--migrations-dir`. Every later command
uses the configured paths.

Integrations add their code under `app/infra/` (for example `app/infra/redis/`)
only when enabled. Auth lives in `app/auth/`.

The database layer follows the project's access mode (`database.access` in
`pyarch.toml`, chosen at `pyarch init`). In an async project (the default)
`app/db/session.py` exports `Base`, an `AsyncEngine` (`engine`),
`SessionLocal = async_sessionmaker(...)` and the `get_db` dependency that
yields an `AsyncSession`; routes, services and repositories are `async def`.
Sync projects (`--access sync`) use `Engine`, `sessionmaker` and plain `def`.
Generated tests are ordinary sync functions on `TestClient` in both modes. See
[Configuration](configuration.md#database-access-mode).

## CRUD Modules

`pyarch generate module <name>` adds:

- a SQLAlchemy model;
- create, update and response schemas;
- a repository and a service;
- list, get, create, update and delete routes;
- tests for every route;
- model and router registration in the existing application.

The code follows the project's access mode: `async def` routes, services and
repositories on `AsyncSession` in async projects, `def` on `Session` in sync
ones.

Options:

- `--protected` / `--public` requires (or not) a valid access token on every
  route (needs the auth integration);
- `--cache` / `--no-cache` caches reads by id in Redis (needs the redis
  integration), see [Integrations](integrations.md#caching-crud-modules).

Without these options `pyarch generate module` asks in an interactive terminal,
and only when the matching integration is installed; otherwise the defaults
(public, not cached) apply. The access mode is not an option here: it comes from
the manifest.

## Naming

Module names are singular Python identifiers. PyArch derives the table and route
names: `book` produces the `books` table and `/api/v1/books`. Names that are
already plural (`books`, `people`, `news`) are kept as they are.
Underscores become dashes in the URL only: `book_store` produces the
`book_stores` table and `/api/v1/book-stores`.
Collection routes have no trailing slash (`/api/v1/books`, not
`/api/v1/books/`), so requests are never redirected. Create and update schemas
reject unknown fields with a 422.
The collection route takes `limit` and `offset` and returns a page:
`{"items": [...], "total": 237, "limit": 50, "offset": 0}`. `total` counts all
rows with a separate `count(*)`, so clients can show page numbers.
Two modules can not share a table: `book` and `books` both map to `books`, so
the second one is rejected. With the auth integration, names mapping to `users`
or `refresh_sessions` are rejected as well.

## Manifest

`pyarch.toml` records the architecture, database, project paths, generated
modules and enabled integrations:

```toml
schema_version = 1
pyarch_version = "0.4.2"

[project]
name = "my_project"
architecture = "layered"

[database]
engine = "postgres"
access = "async"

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
with `--cache` and `--protected`. `database.access` is `"async"` or `"sync"`:
the project-wide SQLAlchemy access mode, set by `pyarch init --access`. Manifests
created before async support say `"sync"` and keep working unchanged.

Commands read it instead of guessing from the file tree and update it after a
successful change. Commit it with the rest of the project.
