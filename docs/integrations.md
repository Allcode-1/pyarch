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

Limits:

- list endpoints are not cached;
- a read that races with an update can store the old value until the TTL
  expires;
- changes made outside the generated service do not invalidate the cache;
- caching can not be enabled for an already generated module.
