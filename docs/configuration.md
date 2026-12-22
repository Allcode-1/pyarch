# Configuration

## `pyarch init`

```bash
pyarch init [<name>] [--architecture layered|modular] \
  [--database postgres|sqlite] [--access sync|async] \
  [--integration auth] [--integration redis] [--yes]
```

In an interactive terminal `pyarch init` asks only for what the flags did not
set:

1. project name;
2. architecture: `layered` or `modular` (layered by default, see
   [Generated Project](generated-project.md#architectures));
3. database (PostgreSQL by default);
4. database access mode: `sync` or `async` (async by default);
5. integrations to add: auth, redis;
6. optionally, custom application, tests and migrations directories.

`--architecture` (`-A`), `--access` (`-a`), `--integration` (`-i`, repeatable)
and `--yes` (`-y`) answer the corresponding questions up front. With `-y`, or
when the terminal is not interactive (CI, pipes), nothing is asked and unset
options take their defaults: layered, PostgreSQL, async, no integrations,
default paths. A missing project name is still an error in that case.

Other commands prompt the same way for missing choices:

- `pyarch generate module` without a name asks for it; without
  `--protected` / `--public` it asks whether the routes require a token (only
  when the auth integration is installed); without `--cache` / `--no-cache` it
  asks about Redis caching (only when the redis integration is installed);
- `pyarch add integration` without a name shows a picker.

## Database Access Mode

The access mode is a project-wide choice made once at `pyarch init` and stored
in `pyarch.toml`:

```toml
[database]
engine = "postgres"
access = "async"
```

`generate module`, `add integration` and `add cache` read it from the manifest,
so modules, auth and the Redis cache always match the project. There is no
per-module flag and the mode can not be switched by a command later.

| | `async` (default) | `sync` (`--access sync`) |
| --- | --- | --- |
| PostgreSQL URL | `postgresql+asyncpg://...` | `postgresql+psycopg://...` |
| SQLite URL | `sqlite+aiosqlite:///./app.db` | `sqlite:///./app.db` |
| Driver dependency | `asyncpg` / `aiosqlite` | `psycopg` / built-in |
| SQLAlchemy dependency | `sqlalchemy[asyncio]` | `sqlalchemy` |
| Session | `AsyncSession`, `async_sessionmaker` | `Session`, `sessionmaker` |
| Routes, services, repositories | `async def` | `def` |
| Alembic `env.py` | async engine | sync engine |
| Redis cache | `redis.asyncio` | `redis` |

Sync projects are generated exactly as before.

Async PostgreSQL uses `asyncpg`, not async `psycopg`: psycopg async can not run
on the Windows `ProactorEventLoop`, and the generated tests run locally on
Windows too.

### One engine per project

A project has one engine, not a sync and an async one side by side:

- two connection pools add up against the server's `max_connections`;
- the two engines use separate transactions, so a write made through one is not
  part of the other's transaction;
- a request holding a connection from one pool while waiting for the other can
  deadlock inside the application, which PostgreSQL can not see or resolve;
- ORM objects loaded by one session can not be shared with the other.

Mixing styles inside one async project is still possible:

- call blocking libraries with `await run_in_threadpool(func, ...)`
  (`starlette.concurrency`), as the generated auth does for password hashing;
- run legacy synchronous ORM code through `await session.run_sync(func)`, which
  hands `func` a sync `Session` bound to the same connection and transaction.

Async code can not lazy-load relationships (`MissingGreenlet`): use explicit
queries or eager loading.

## Settings

`app/core/config.py` groups settings into sections:

| Section | Environment variables |
| --- | --- |
| `settings.database` | `DATABASE_URL` |
| `settings.pagination` | `PAGINATION__DEFAULT_LIMIT` (50), `PAGINATION__MAX_LIMIT` (100) |
| `settings.auth_jwt` | `AUTH_JWT__*`, e.g. `AUTH_JWT__ALGORITHM` |
| `settings.redis` | `REDIS__*`, e.g. `REDIS__URL`, `REDIS__TTL_SECONDS` |

Sections are nested with `__` as the delimiter. Integration sections appear only
after the integration is added.

## `.env`

`pyarch init` creates `.env` from `.env.example` with working local defaults:
PostgreSQL user and password `postgres`, database `app`. `.env` is git-ignored;
`.env.example` is committed.

If host ports 5432 or 8000 are taken, change `POSTGRES_PORT` / `API_PORT` in
`.env` together with the port in `DATABASE_URL` and `TEST_DATABASE_URL`.

## Tests

`uv run pytest` runs the generated tests. For PostgreSQL projects the test suite
uses `TEST_DATABASE_URL` and creates the `app_test` database on the same server
automatically.
