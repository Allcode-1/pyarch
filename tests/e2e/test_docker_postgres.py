"""End-to-end test of a generated PostgreSQL project running inside Docker.

Every scenario runs twice, for `--access sync` (psycopg) and `--access async`
(asyncpg). One module-scoped `pyarch init` project per access mode is driven
step by step through the
real CLI: `db init` -> `docker compose up` -> CRUD over HTTP -> `generate
module book` -> `db upgrade` -> auth integration -> protected module -> redis
integration -> cached module with invalidation and degradation while redis
is stopped.

The tests deliberately run in file order and share the project's evolving
state; each one is the next step of the documented workflow. Everything is
isolated from other runs via a unique `COMPOSE_PROJECT_NAME` and free host
ports written into the generated `.env`, and teardown always removes the
containers, volumes and images of that compose project.
"""

import json
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from e2e_support import (
    describe,
    free_port,
    http,
    run_in_project,
    run_pyarch,
    set_env_values,
    wait_for_http,
)

pytestmark = pytest.mark.docker

#: SQLAlchemy driver for the host-side DATABASE_URL, per database access mode.
POSTGRES_DRIVERS = {"sync": "psycopg", "async": "asyncpg"}

# Generous: the first run pulls images and builds the API image from scratch.
BUILD_TIMEOUT = 3600.0
CLI_TIMEOUT = 1800.0

USER = "alice"
EMAIL = "alice@example.com"
PASSWORD = "E2e-Str0ng!Pass"


@dataclass(frozen=True)
class Project:
    """A running generated project isolated by compose project name and ports."""

    root: Path
    name: str
    access: str
    postgres_port: int
    env: dict[str, str]
    api: str

    def url(self, path: str) -> str:
        return f"{self.api}{path}"


@pytest.fixture(scope="module", params=["sync", "async"])
def project(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Project]:
    """Generate a Postgres project, bring the stack up and tear it down after."""

    access = str(request.param)
    driver = POSTGRES_DRIVERS[access]
    tag = uuid.uuid4().hex[:8]
    name = f"shop{tag}"
    env = {"COMPOSE_PROJECT_NAME": f"pyarch-e2e-{tag}"}
    workspace = tmp_path_factory.mktemp(f"docker-postgres-{access}")
    postgres_port = free_port()
    api_port = free_port()

    stack: Project | None = None
    try:
        run_pyarch(
            "init",
            name,
            "-d",
            "postgres",
            "--access",
            access,
            "-y",
            cwd=workspace,
            env=env,
            timeout=CLI_TIMEOUT,
        )
        root = workspace / name
        set_env_values(
            root / ".env",
            {
                "POSTGRES_PORT": str(postgres_port),
                "API_PORT": str(api_port),
                "DATABASE_URL": (
                    f"postgresql+{driver}://postgres:postgres@127.0.0.1:"
                    f"{postgres_port}/app"
                ),
                "TEST_DATABASE_URL": (
                    f"postgresql+{driver}://postgres:postgres@127.0.0.1:"
                    f"{postgres_port}/app_test"
                ),
            },
        )
        run_pyarch("db", "init", cwd=root, env=env, timeout=CLI_TIMEOUT)
        run_in_project(
            root,
            "docker",
            "compose",
            "up",
            "-d",
            "--wait",
            env=env,
            timeout=BUILD_TIMEOUT,
        )
        stack = Project(
            root=root,
            name=name,
            access=access,
            postgres_port=postgres_port,
            env=env,
            api=f"http://127.0.0.1:{api_port}",
        )
        wait_for_http(stack.url("/health"), timeout=BUILD_TIMEOUT)
        yield stack
    finally:
        run_in_project(
            workspace / name,
            "docker",
            "compose",
            "down",
            "-v",
            "--remove-orphans",
            "--rmi",
            "local",
            env=env,
            check=False,
            timeout=BUILD_TIMEOUT,
        )
        if stack is not None:
            leftover = run_in_project(
                stack.root,
                "docker",
                "ps",
                "-a",
                "--filter",
                f"name={env['COMPOSE_PROJECT_NAME']}",
                "--format",
                "{{.Names}}",
                env=env,
                check=False,
            )
            assert leftover.stdout.strip() == "", (
                f"leftover containers: {leftover.stdout}"
            )


def test_stack_is_healthy_with_swagger(project: Project) -> None:
    """/health answers 200 and Swagger/OpenAPI are served."""

    status, body = http("GET", project.url("/health"))
    assert status == 200, f"/health returned {status}: {body}"
    assert body == {"status": "ok"}

    status, page = http("GET", project.url("/docs"))
    assert status == 200, f"/docs returned {status}"
    assert "swagger" in str(page).lower()

    status, schema = http("GET", project.url("/openapi.json"))
    assert status == 200, f"/openapi.json returned {status}"
    assert isinstance(schema, dict) and "openapi" in schema


def test_book_module_crud_over_http(project: Project) -> None:
    """`generate module book` + `db upgrade` -> full CRUD via the API container."""

    versions_before = revision_files(project.root)
    run_pyarch("generate", "module", "book", cwd=project.root, env=project.env)
    run_pyarch(
        "db",
        "upgrade",
        "-m",
        "add book",
        cwd=project.root,
        env=project.env,
        timeout=BUILD_TIMEOUT,
    )

    new_revisions = revision_files(project.root) - versions_before
    assert len(new_revisions) == 1, (
        f"expected exactly one new revision: {new_revisions}"
    )

    collection = project.url("/api/v1/books")

    status, first = http(
        "POST", collection, {"title": "Dune", "description": "a novel"}
    )
    assert status == 201, f"create returned {status}: {first}"
    assert isinstance(first, dict) and first["title"] == "Dune"
    book_id = first["id"]

    status, second = http("POST", collection, {"title": "Neuromancer"})
    assert status == 201, f"create returned {status}: {second}"
    assert isinstance(second, dict)
    second_id = second["id"]

    status, fetched = http("GET", project.url(f"/api/v1/books/{book_id}"))
    assert status == 200, f"get returned {status}: {fetched}"
    assert isinstance(fetched, dict) and fetched["title"] == "Dune"

    status, listed = http("GET", collection)
    assert status == 200, f"list returned {status}: {listed}"
    assert isinstance(listed, dict)
    assert {item["id"] for item in listed["items"]} >= {book_id, second_id}
    assert listed["total"] >= 2

    status, patched = http(
        "PATCH", project.url(f"/api/v1/books/{book_id}"), {"title": "Dune (revised)"}
    )
    assert status == 200, f"patch returned {status}: {patched}"
    assert isinstance(patched, dict) and patched["title"] == "Dune (revised)"

    status, _ = http("DELETE", project.url(f"/api/v1/books/{book_id}"))
    assert status == 204, f"delete returned {status}"

    status, missing = http("GET", project.url(f"/api/v1/books/{book_id}"))
    assert status == 404, f"get after delete returned {status}: {missing}"

    status, extra = http("POST", collection, {"title": "Strict", "isbn": "1"})
    assert status == 422, f"unknown field returned {status}: {extra}"

    # Regression for bug 2: PATCH with an explicit null title must be rejected
    # instead of reaching the NOT NULL column as a 500.
    status, rejected = http(
        "PATCH", project.url(f"/api/v1/books/{second_id}"), {"title": None}
    )
    assert status == 422, f"null title returned {status}: {rejected}"


def test_db_upgrade_without_schema_changes(project: Project) -> None:
    """`db upgrade` with untouched models exits 0, says so, creates no revision."""

    versions_before = revision_files(project.root)
    result = run_pyarch(
        "db",
        "upgrade",
        "-m",
        "noop",
        cwd=project.root,
        env=project.env,
        timeout=BUILD_TIMEOUT,
    )
    output = " ".join((result.stdout + result.stderr).split())
    assert "No schema changes detected" in output, describe(result)
    assert revision_files(project.root) == versions_before

    # The API is restarted even on the no-op path and must serve again.
    wait_for_http(project.url("/health"), timeout=BUILD_TIMEOUT)


def test_auth_integration_and_protected_order_module(project: Project) -> None:
    """`add integration auth` + `db upgrade` -> register/login/me; a module
    generated with `--protected` is 401 without a token and works with one."""

    run_pyarch(
        "add",
        "integration",
        "auth",
        cwd=project.root,
        env=project.env,
        timeout=CLI_TIMEOUT,
    )
    run_pyarch(
        "db",
        "upgrade",
        "-m",
        "add auth tables",
        cwd=project.root,
        env=project.env,
        timeout=BUILD_TIMEOUT,
    )

    status, registered = http(
        "POST",
        project.url("/api/v1/auth/register"),
        {"username": USER, "email": EMAIL, "password": PASSWORD},
    )
    assert status == 201, f"register returned {status}: {registered}"
    assert isinstance(registered, dict) and registered["username"] == USER

    status, conflict = http(
        "POST",
        project.url("/api/v1/auth/register"),
        {"username": USER, "email": EMAIL, "password": PASSWORD},
    )
    assert status == 409, f"duplicate register returned {status}: {conflict}"

    # The login route takes OAuth2 form fields, not JSON.
    status, tokens = http(
        "POST",
        project.url("/api/v1/auth/login"),
        form={"username": USER, "password": PASSWORD},
    )
    assert status == 200, f"login returned {status}: {tokens}"
    assert isinstance(tokens, dict)
    access_token = tokens["access_token"]
    auth = {"Authorization": f"Bearer {access_token}"}

    status, bad_login = http(
        "POST",
        project.url("/api/v1/auth/login"),
        form={"username": USER, "password": "Wrong-Passw0rd!"},
    )
    assert status == 401, f"bad login returned {status}: {bad_login}"

    status, me = http("GET", project.url("/api/v1/auth/users/me"), headers=auth)
    assert status == 200, f"/users/me returned {status}: {me}"
    assert isinstance(me, dict) and me["username"] == USER

    status, anonymous_me = http("GET", project.url("/api/v1/auth/users/me"))
    assert status == 401, f"/users/me without token returned {status}: {anonymous_me}"

    versions_before = revision_files(project.root)
    run_pyarch(
        "generate", "module", "order", "--protected", cwd=project.root, env=project.env
    )
    run_pyarch(
        "db",
        "upgrade",
        "-m",
        "add order",
        cwd=project.root,
        env=project.env,
        timeout=BUILD_TIMEOUT,
    )
    assert len(revision_files(project.root) - versions_before) == 1

    orders = project.url("/api/v1/orders")
    status, _ = http("GET", orders)
    assert status == 401, "protected list without a token must be rejected"
    status, _ = http("POST", orders, {"title": "First order"})
    assert status == 401, "protected create without a token must be rejected"

    status, created = http("POST", orders, {"title": "First order"}, headers=auth)
    assert status == 201, f"protected create returned {status}: {created}"
    assert isinstance(created, dict)

    status, listed = http("GET", orders, headers=auth)
    assert status == 200, f"protected list returned {status}: {listed}"
    assert isinstance(listed, dict)
    assert [item["id"] for item in listed["items"]] == [created["id"]]
    assert listed["total"] == 1

    status, _ = http("GET", project.url(f"/api/v1/orders/{created['id']}"))
    assert status == 401, "protected item route also requires a token"


def test_redis_cached_author_module(project: Project) -> None:
    """`add integration redis` + `generate module author --cache`: the redis
    container starts on `db upgrade` (bug 6), caching and invalidation work,
    and with redis stopped the API keeps answering fast (bug 4)."""

    redis_port = free_port()
    run_pyarch(
        "add",
        "integration",
        "redis",
        cwd=project.root,
        env=project.env,
        timeout=CLI_TIMEOUT,
    )
    set_env_values(
        project.root / ".env",
        {
            "REDIS_PORT": str(redis_port),
            "REDIS__URL": f"redis://localhost:{redis_port}/0",
        },
    )
    run_pyarch(
        "generate", "module", "author", "--cache", cwd=project.root, env=project.env
    )
    run_pyarch(
        "db",
        "upgrade",
        "-m",
        "add author",
        cwd=project.root,
        env=project.env,
        timeout=BUILD_TIMEOUT,
    )

    # Bug 6: `db upgrade` restarts only `api`, which now depends on redis, so
    # the redis container must have come up with it.
    services = compose_entries(project, service="redis")
    assert services, "no redis container was started by db upgrade"
    assert all(entry.get("State") == "running" for entry in services), services

    status, author = http(
        "POST", project.url("/api/v1/authors"), {"title": "Ursula Le Guin"}
    )
    assert status == 201, f"create returned {status}: {author}"
    assert isinstance(author, dict)
    author_url = project.url(f"/api/v1/authors/{author['id']}")
    # key_prefix is the project name; cache_key namespaces it as author:<id>.
    cache_entry = f"{project.name}:author:{author['id']}"

    status, first_get = http("GET", author_url)
    assert status == 200, f"get returned {status}: {first_get}"
    assert first_get == author
    assert cache_entry in redis_keys(project), "GET did not populate the cache"

    status, second_get = http("GET", author_url)
    assert status == 200 and second_get == author, f"cached get returned {second_get}"

    status, patched = http("PATCH", author_url, {"title": "Ursula K. Le Guin"})
    assert status == 200, f"patch returned {status}: {patched}"
    assert cache_entry not in redis_keys(project), "PATCH did not invalidate the cache"

    status, refreshed = http("GET", author_url)
    assert status == 200, f"get after patch returned {status}: {refreshed}"
    assert isinstance(refreshed, dict)
    assert refreshed["title"] == "Ursula K. Le Guin", "GET returned a stale value"

    run_in_project(project.root, "docker", "compose", "stop", "redis", env=project.env)

    # The first read after the outage detects the failure and arms the cooldown.
    status, degraded = http("GET", author_url)
    assert status == 200, f"GET failed while redis was stopped: {status} {degraded}"
    assert degraded == refreshed

    started = time.perf_counter()
    for _ in range(5):
        status, body = http("GET", author_url)
        assert status == 200 and body == refreshed
    elapsed = time.perf_counter() - started
    # Bug 4 made every such request hang ~7.7s; with no retries plus the
    # failure cooldown the database answers quickly instead.
    assert elapsed < 5.0, f"5 GETs without redis took {elapsed:.1f}s"


def test_generated_quality_gates_run_against_postgres(project: Project) -> None:
    """The generated project's own pytest + mypy pass against the stack's
    Postgres (the suite creates and drops its `app_test` database itself)."""

    driver = POSTGRES_DRIVERS[project.access]
    port = project.postgres_port
    values = {
        **project.env,
        "DATABASE_URL": f"postgresql+{driver}://postgres:postgres@127.0.0.1:{port}/app",
        "TEST_DATABASE_URL": (
            f"postgresql+{driver}://postgres:postgres@127.0.0.1:{port}/app_test"
        ),
    }
    run_in_project(project.root, "uv", "run", "pytest", env=values, timeout=CLI_TIMEOUT)
    run_in_project(
        project.root,
        "uv",
        "run",
        "mypy",
        "app",
        "tests",
        env=values,
        timeout=CLI_TIMEOUT,
    )


def revision_files(root: Path) -> set[str]:
    """Names of all Alembic revision files in the default migrations layout."""

    return {path.name for path in (root / "alembic" / "versions").glob("*.py")}


def compose_entries(
    project: Project, *, service: str | None = None
) -> list[dict[str, Any]]:
    """Running/stopped container entries from `docker compose ps --format json`."""

    result = run_in_project(
        project.root,
        "docker",
        "compose",
        "ps",
        "--format",
        "json",
        env=project.env,
    )
    entries = parse_compose_json(result.stdout)
    if service is None:
        return entries
    return [entry for entry in entries if entry.get("Service") == service]


def parse_compose_json(stdout: str) -> list[dict[str, Any]]:
    """Accept both one-JSON-object-per-line and a single JSON array."""

    raw = stdout.strip()
    if not raw:
        return []
    try:
        whole: Any = json.loads(raw)
    except json.JSONDecodeError:
        whole = None
    if isinstance(whole, list):
        return [item for item in whole if isinstance(item, dict)]
    if isinstance(whole, dict):
        return [whole]
    entries: list[dict[str, Any]] = []
    for line in raw.splitlines():
        text = line.strip().rstrip(",").strip()
        if text:
            parsed: Any = json.loads(text)
            if isinstance(parsed, dict):
                entries.append(parsed)
    return entries


def redis_keys(project: Project) -> list[str]:
    """All keys currently stored in the redis container."""

    result = run_in_project(
        project.root,
        "docker",
        "compose",
        "exec",
        "-T",
        "redis",
        "redis-cli",
        "--scan",
        env=project.env,
    )
    return result.stdout.split()
