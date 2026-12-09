# Integrations

Integrations are added with `pyarch add integration <name>`. Each one installs
its dependencies, generates its code and registers its settings section.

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
- a test fixture that replaces Redis with in-memory `fakeredis`.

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
