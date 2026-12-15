# Migrations

Projects use Alembic. The `pyarch db` commands wrap it for both PostgreSQL
projects running in Docker Compose and SQLite projects without Docker.

## `pyarch db init`

Creates and applies the initial revision without starting the application. Run
it once after `pyarch init`.

For PostgreSQL projects PyArch first starts only the database container
(`docker compose up -d --wait <db>`), then generates and applies the revision.
When it finishes it prints the next steps: `docker compose up -d` to start the
application, then `http://localhost:8000/docs`.

SQLite projects have no containers to start: PyArch runs the Alembic commands
directly and prints how to launch the app locally,
`uv run uvicorn <app_package>.main:app --reload`.

Async projects (the default) run the same commands. Their `alembic/env.py`
creates an async engine (`async_engine_from_config`, `NullPool`), runs the
migrations through `connection.run_sync(...)` and starts them with
`asyncio.run(...)`, so `DATABASE_URL` uses the async driver
(`postgresql+asyncpg://` or `sqlite+aiosqlite://`). Sync projects keep the
classic synchronous `env.py`.

## `pyarch db upgrade`

```bash
pyarch db upgrade -m "add books"
```

After a model change:

1. checks whether the models differ from the database schema;
2. if they do, generates an Alembic revision from the models and applies it;
3. PostgreSQL only: rebuilds and restarts only the API service; the database
   keeps running and PyArch waits until the API is healthy.

Without `-m` PyArch prompts for a message. If the models have not changed, no
empty revision is created.

Migration files are source code: review and commit them. Compose never runs
migrations on its own.

## Docker Requirement

`db init` and `db upgrade` on a PostgreSQL project need Docker: PyArch checks
before doing anything else and stops with a clear error when the `docker`
binary is not on `PATH` or the daemon is not running. Install Docker Desktop
(or Docker Engine), start it, and rerun the command. SQLite database commands
never touch Docker.

## Compose Service Names

PyArch finds the services in `docker compose config`: the API is the service
with a `build` key, the database is the one running a `postgres` image.
Renaming them is fine. If detection is ambiguous, set the names in
`pyarch.toml`:

```toml
[compose]
api_service = "api"
db_service = "db"
```

## Project Files

Database commands require `.env`, `alembic.ini` and the migrations directory
(`[paths] migrations`, with `env.py` and `versions/`) to exist; PostgreSQL
projects additionally need `docker-compose.yml`. PyArch reports the missing
ones and exits before running any command.

## SQLite

SQLite projects have no Docker Compose setup; the `pyarch db` commands run
Alembic against the file database configured in `.env`. The equivalent manual
commands are:

```bash
uv run alembic revision --autogenerate -m "add books"
uv run alembic upgrade head
```
