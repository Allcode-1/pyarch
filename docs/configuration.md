# Configuration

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
