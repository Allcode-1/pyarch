# Integrations

Integrations are added with `pyarch add integration <name>`, or picked from a
list when the name is omitted in an interactive terminal; `pyarch init
--integration <name>` adds them while creating the project. Each one installs
its dependencies, generates its code and registers its settings section.

Integrations follow the project's database access mode (`database.access`):
in an async project the generated code is async, in a sync project it is sync.

## Auth

```bash
pyarch add integration auth
```

Adds JWT authentication with generated RSA keys and a `User` model.

| Route | Description |
| --- | --- |
| `POST /auth/register` | Create a user |
| `POST /auth/login` | Get an access and refresh token pair |
| `POST /auth/refresh` | Rotate the refresh token |
| `POST /auth/logout` | Revoke the refresh token |
| `GET /auth/users/me` | Current user |
| `GET /auth/users` | List users |

- Passwords need at least 8 characters with uppercase, lowercase, digit and
  special characters, up to 72 bytes.
- Refresh tokens rotate on every use; reusing a revoked token revokes the whole
  token family.
- In async projects password hashing and verification (bcrypt, CPU-bound) run
  in a threadpool via `await run_in_threadpool(...)`, so they do not block the
  event loop; routes and database access are `async def` on `AsyncSession`.
- The RSA keys live in `certs/`, which is excluded from the Docker image
  (`.dockerignore`) and from git. For projects with `docker-compose.yml` the
  `api` service gets a read-only bind mount `./certs:/app/certs:ro`. Projects
  generated before 0.5.1 should add `certs/` to `.dockerignore` themselves.

### Admin seed

`GET /auth/users` is admin-only, and registration always creates plain users, so
the first admin comes from a seed script. Put the credentials in `.env` (the
`.env.example` block has commented placeholders) or in the environment:

```bash
ADMIN_USERNAME=admin
ADMIN_EMAIL=admin@example.com
ADMIN_PASSWORD=<a password that passes the policy above>
```

After applying the auth migration (`pyarch db upgrade -m "add auth"`), run:

```bash
uv run python -m app.auth.seed_admin                   # SQLite
docker compose exec api python -m app.auth.seed_admin  # PostgreSQL
```

(`app` is your application package.) On PostgreSQL the `api` container reads
`ADMIN_*` from `.env` through `env_file`; rebuild or recreate it
(`docker compose up -d api`) after editing `.env`.

- A missing variable, an invalid email or a password that breaks the policy
  prints an error and exits with code 1, without a traceback.
- The script is idempotent: an unknown username creates an admin; an existing
  username is promoted to admin and keeps its current password; an existing
  admin is left as is. It prints which of the three happened.
- An email already used by another username is an error.

Protect a module's routes with `pyarch generate module <name> --protected`.

## Redis

```bash
pyarch add integration redis
```

Adds:

- the `redis` dependency and `fakeredis` as a dev dependency;
- `app/infra/redis/` with the client and cache helpers;
- `RedisSettings` in `Settings` and `REDIS__URL` in `.env` / `.env.example`;
- for PostgreSQL projects, a `redis` service in `docker-compose.yml`; the api
  service gets `REDIS__URL` and `depends_on: redis` (`service_started`, so an
  unhealthy cache never blocks the API);
- a test fixture that replaces Redis with in-memory `fakeredis`
  (`FakeAsyncRedis` in async projects).

After adding Redis, make the running application use it: on PostgreSQL projects
run `pyarch db upgrade -m "add redis"` (it rebuilds the API service and starts
Redis); on SQLite projects start a Redis server yourself
(`docker run -d -p 6379:6379 redis:7-alpine`) and restart the app.

## Caching CRUD Modules

```bash
pyarch generate module author --cache
```

Requires the redis integration; can be combined with `--protected`.

- `GET /<items>/{id}` reads from Redis, falls back to the database on a miss and
  stores the response for `REDIS__TTL_SECONDS` (300 by default).
- `PATCH` and `DELETE` invalidate the entry after a successful commit.
- `404` responses are not cached.
- An entry that no longer matches the response schema is dropped and reloaded.
- Redis errors never fail a request: they are logged and the request goes to
  the database. After a failure reads and writes skip Redis for
  `REDIS__FAILURE_COOLDOWN_SECONDS` (30 by default), so an unavailable Redis
  costs one connection timeout instead of one per request; invalidation is
  always attempted.

In async projects the cache uses `redis.asyncio`: `RedisCache.get`, `set` and
`delete` are coroutines and the generated services `await` them. Sync projects
use the blocking `redis` client. Degradation and cooldown behave the same in
both.

Enable caching for a module that was already generated without `--cache`:

```bash
pyarch add cache author
```

The command rewrites the module's service, router and test files with the same
content `pyarch generate module author --cache` would have produced, and
records the module as cached in `pyarch.toml`. It only works while those files
are exactly as they were generated: if you edited any of them, PyArch refuses
to touch the module and lists the changed files, so wire the cache in by hand
instead. Preview the rewrite with `pyarch add cache author --dry-run --diff`,
and restart the application afterwards so the new code is picked up.

Limits:

- list endpoints are not cached;
- a read that races with an update can store the old value until the TTL
  expires;
- changes made outside the generated service do not invalidate the cache.
