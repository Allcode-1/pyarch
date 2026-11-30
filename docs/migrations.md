# Migrations

Projects use Alembic. The `pyarch db` commands wrap it for PostgreSQL projects
running in Docker Compose.

## `pyarch db init`

Creates and applies the initial revision without starting the application. Run
it once after `pyarch init`.

## `pyarch db upgrade`

```bash
pyarch db upgrade -m "add books"
```

After a model change:

1. generates an Alembic revision from the models;
2. applies it;
3. rebuilds and restarts only the API service; the database keeps running and
   PyArch waits until the API is healthy.

Without `-m` PyArch prompts for a message. If the models have not changed, no
empty revision is created.

Migration files are source code: review and commit them. Compose never runs
migrations on its own.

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

## SQLite

SQLite projects have no Docker Compose setup, and `pyarch db` commands are not
available. Run Alembic directly:

```bash
uv run alembic revision --autogenerate -m "add books"
uv run alembic upgrade head
```
