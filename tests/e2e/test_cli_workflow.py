"""Happy-path end-to-end tests for the real ``pyarch`` CLI on SQLite projects.

Every scenario runs for both ``--access sync`` and ``--access async`` projects.
Covers generation, naming, the manifest report, migrations, the generated
quality gates, the running app (via ``fastapi.testclient``), integrations
applied at ``init -i`` time and the generated CI workflow executed against a
clean ``git clone`` (historical bug 3).
"""

import json
import re
import shlex
import shutil
import subprocess
import textwrap
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest
from e2e_support import clean_env, describe, run_pyarch

# The harness may leave these set (sometimes empty) in the parent environment;
# the generated project must read them from `.env` or the CI workflow env only.
_ENV_LEAVES = ("DATABASE_URL", "TEST_DATABASE_URL", "REDIS__URL")


@dataclass(frozen=True, slots=True)
class Paths:
    """Directory names requested from `pyarch init`."""

    application: str
    tests: str
    migrations: str
    init_options: tuple[str, ...] = ()


_PATHS = {
    "default": Paths(application="app", tests="tests", migrations="alembic"),
    "custom": Paths(
        application="src_app",
        tests="checks",
        migrations="db/migrations",
        init_options=(
            "--app-dir",
            "src_app",
            "--tests-dir",
            "checks",
            "--migrations-dir",
            "db/migrations",
        ),
    ),
}


@dataclass(frozen=True, slots=True)
class Project:
    """A generated SQLite project with the full happy-path workflow applied."""

    workspace: Path
    directory: Path
    paths: Paths
    access: str
    architecture: str
    ci_env: Mapping[str, str]
    init_result: subprocess.CompletedProcess[str]


_ACCESS_MODES = ("sync", "async")

_LAYERED_PARAMS = [
    pytest.param((paths, access, "layered"), id=f"{paths}-paths-{access}")
    for paths in _PATHS
    for access in _ACCESS_MODES
]
# Modular covers one async and one sync project, with default and custom paths,
# to keep the (slow) happy-path matrix small.
_MODULAR_PARAMS = [
    pytest.param((paths, access, "modular"), id=f"modular-{paths}-paths-{access}")
    for paths, access in (("default", "async"), ("custom", "sync"))
]
_PROJECT_PARAMS = [*_LAYERED_PARAMS, *_MODULAR_PARAMS]


def init_architecture_options(architecture: str) -> tuple[str, ...]:
    return ("-A", architecture)


def module_files(project: Project, module: str) -> list[Path]:
    """Source and test files `generate module` creates, per architecture."""

    app = project.directory / project.paths.application
    tests = project.directory / project.paths.tests
    if project.architecture == "modular":
        files = [
            app / module / f"{role}.py"
            for role in ("models", "schemas", "repository", "service", "router")
        ]
    else:
        files = [
            app / "models" / f"{module}.py",
            app / "api" / "v1" / f"{module}.py",
        ]
    return [*files, tests / f"test_{module}.py"]


@pytest.fixture(scope="module", params=_PROJECT_PARAMS)
def project(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
) -> Project:
    """Init one SQLite project per paths/access/architecture, then run the chain.

    Every test below only reads or re-runs commands on it; the expensive
    `pyarch init` (which installs dependencies) happens once per combination.
    """

    paths_name, access, architecture = request.param
    paths = _PATHS[paths_name]
    workspace = tmp_path_factory.mktemp(
        f"workflow-{architecture}-{paths_name}-{access}"
    )
    init_result = run_pyarch(
        "init",
        "shop",
        "-d",
        "sqlite",
        "--access",
        access,
        "-y",
        *init_architecture_options(architecture),
        *paths.init_options,
        cwd=workspace,
        timeout=1800,
    )
    project_dir = workspace / "shop"
    ci_env, _steps = parse_ci_workflow(project_dir / ".github/workflows/ci.yml")

    for command in (
        ("generate", "module", "book"),
        ("add", "integration", "auth"),
        ("generate", "module", "order", "--protected"),
        ("add", "integration", "redis"),
        ("generate", "module", "author", "--cache"),
        ("generate", "module", "person"),
        ("generate", "module", "news"),
        ("generate", "module", "category"),
        ("generate", "module", "book_store"),
    ):
        run_pyarch(*command, cwd=project_dir)

    return Project(
        workspace=workspace,
        directory=project_dir,
        paths=paths,
        access=access,
        architecture=architecture,
        ci_env=ci_env,
        init_result=init_result,
    )


def run_in_venv(
    cwd: Path,
    argv: Sequence[str],
    env_values: Mapping[str, str] | None = None,
    *,
    stdin: str | None = None,
    timeout: float = 900,
) -> subprocess.CompletedProcess[str]:
    """Run a command inside a generated project with a controlled environment.

    Unlike `e2e_support.run_in_project`, environment variables that leak into
    the pytest process (for example an empty ``DATABASE_URL``) are removed
    before the workflow values are applied, so the project sees exactly the
    environment a CI runner would.
    """

    environment = clean_env()
    for name in _ENV_LEAVES:
        environment.pop(name, None)
    environment.update(env_values or {})

    result = subprocess.run(
        tuple(argv),
        cwd=cwd,
        env=environment,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    assert result.returncode == 0, describe(result)
    return result


def last_json_line(output: str) -> object:
    return json.loads(output.strip().splitlines()[-1])


@dataclass(frozen=True, slots=True)
class CiStep:
    name: str
    run: tuple[str, ...]
    condition_file: str | None = None


_HASH_FILES = re.compile(r"hashFiles\('([^']+)'\)")


def parse_ci_workflow(workflow_file: Path) -> tuple[dict[str, str], list[CiStep]]:
    """Extract the job-level `env` map and the shell `run` steps of a workflow.

    A deliberately small line-based parser (PyYAML is not a dependency): it
    understands the fixed layout of the generated `.github/workflows/ci.yml`.
    """

    lines = workflow_file.read_text(encoding="utf-8").splitlines()
    env: dict[str, str] = {}
    steps: list[CiStep] = []
    index = 0

    def indent_of(line: str) -> int:
        return len(line) - len(line.lstrip(" "))

    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        indent = indent_of(raw)

        if indent == 4 and stripped == "env:":
            index += 1
            while index < len(lines):
                raw = lines[index]
                if (
                    not raw.strip()
                    or indent_of(raw) <= 4
                    or raw.lstrip().startswith("- ")
                ):
                    break
                key, _, value = raw.strip().partition(":")
                env[key.strip()] = value.strip().strip('"').strip("'")
                index += 1
            continue

        if indent == 6 and stripped.startswith("- name: "):
            name = stripped.removeprefix("- name: ").strip().strip('"')
            run_lines: list[str] = []
            condition_file: str | None = None
            index += 1
            while index < len(lines):
                raw = lines[index]
                stripped = raw.strip()
                if indent_of(raw) <= 6 or stripped.startswith("- "):
                    break
                if stripped.startswith("if:"):
                    match = _HASH_FILES.search(stripped)
                    condition_file = match.group(1) if match else None
                elif stripped == "run: |":
                    index += 1
                    while index < len(lines):
                        block = lines[index]
                        if not block.strip() or indent_of(block) <= 8:
                            break
                        run_lines.append(block.strip())
                        index += 1
                    continue
                elif stripped.startswith("run: "):
                    run_lines.append(stripped.removeprefix("run: ").strip())
                index += 1
            steps.append(
                CiStep(name=name, run=tuple(run_lines), condition_file=condition_file)
            )
            continue

        index += 1

    return env, steps


def test_init_creates_clean_sqlite_project(project: Project) -> None:
    assert "Project created" in project.init_result.stdout
    assert project.directory.is_dir()
    assert (project.directory / "pyarch.toml").is_file()
    assert (project.directory / project.paths.application).is_dir()

    leftovers = [
        path.name
        for path in project.workspace.iterdir()
        if path.name.startswith(".") and ".pyarch-" in path.name
    ]
    assert leftovers == [], f"staging directories survived init: {leftovers}"

    if project.paths.application != "app":
        assert not (project.directory / "app").exists()
        assert not (project.directory / "tests").exists()
        assert not (project.directory / "alembic").exists()


def test_generated_module_files_follow_configured_paths(project: Project) -> None:
    app = project.directory / project.paths.application

    for module in (
        "book",
        "order",
        "author",
        "person",
        "news",
        "category",
        "book_store",
    ):
        for path in module_files(project, module):
            assert path.is_file(), f"missing {path}"

    if project.architecture == "modular":
        assert (app / "auth" / "user.py").is_file()
        assert (app / "auth" / "refresh_session.py").is_file()
        assert (app / "models.py").is_file()
        assert (app / "router.py").is_file()
        assert not (app / "api").exists()
        assert not (app / "repositories").exists()
    else:
        assert (app / "models" / "user.py").is_file()
        assert (app / "api" / "v1" / "router.py").is_file()
    assert (app / "auth" / "routes.py").is_file()
    assert (app / "infra" / "redis" / "cache.py").is_file()
    assert (project.directory / project.paths.migrations / "env.py").is_file()


def test_naming_is_visible_in_tables_and_urls(project: Project) -> None:
    package = project.paths.application
    snippet = textwrap.dedent(
        f"""
        import json

        import {package}.models  # noqa: F401
        from {package}.db.session import Base
        from {package}.main import app

        print(json.dumps({{
            "tables": sorted(Base.metadata.tables),
            "paths": sorted(app.openapi()["paths"]),
        }}))
        """
    )
    payload = last_json_line(
        run_in_venv(
            project.directory,
            ("uv", "run", "python", "-"),
            project.ci_env,
            stdin=snippet,
        ).stdout
    )
    assert isinstance(payload, dict)

    tables = payload["tables"]
    for expected in (
        "books",
        "orders",
        "authors",
        "people",
        "news",
        "categories",
        "book_stores",
        "users",
        "refresh_sessions",
    ):
        assert expected in tables, f"missing table in {tables}"
    assert "persons" not in tables
    assert "newss" not in tables

    paths = payload["paths"]
    for expected in (
        "/api/v1/books/{book_id}",
        "/api/v1/orders/{order_id}",
        "/api/v1/authors/{author_id}",
        "/api/v1/people/{person_id}",
        "/api/v1/news/{news_id}",
        "/api/v1/categories/{category_id}",
        "/api/v1/book-stores/{book_store_id}",
        "/api/v1/auth/register",
    ):
        assert expected in paths, f"missing route in {paths}"
    assert "/api/v1/persons/{person_id}" not in paths
    assert "/api/v1/book_stores/{book_store_id}" not in paths
    for collection in ("books", "orders", "authors", "book-stores"):
        assert f"/api/v1/{collection}" in paths, f"missing collection in {paths}"
        assert f"/api/v1/{collection}/" not in paths, f"trailing slash in {paths}"


def test_info_lists_modules_and_integrations(project: Project) -> None:
    result = run_pyarch("info", cwd=project.directory, env={"COLUMNS": "300"})
    output = result.stdout
    assert re.search(
        rf"^shop · {project.architecture} · sqlite · {project.access}$",
        output,
        re.MULTILINE,
    ), output
    for module in ("person", "news", "category", "book_store"):
        assert re.search(rf"^\s+{module}\s*$", output, re.MULTILINE), output
    assert re.search(r"^Modules\s+book\s*$", output, re.MULTILINE), output
    assert re.search(r"^\s+order\s+protected\s*$", output, re.MULTILINE), output
    assert re.search(r"^\s+author\s+cached\s*$", output, re.MULTILINE), output
    assert re.search(r"^Integrations\s+auth\s+JWT", output, re.MULTILINE), output
    assert re.search(r"^\s+redis\s+Redis cache", output, re.MULTILINE), output


def test_migrations_and_quality_gates_pass(project: Project) -> None:
    package = project.paths.application
    tests = project.paths.tests
    versions = project.directory / project.paths.migrations / "versions"

    before = set(versions.glob("*.py"))
    run_in_venv(
        project.directory,
        ("uv", "run", "alembic", "revision", "--autogenerate", "-m", "e2e schema"),
        project.ci_env,
    )
    generated = set(versions.glob("*.py")) - before
    assert len(generated) == 1, f"expected one new revision, got {generated}"

    run_in_venv(
        project.directory,
        ("uv", "run", "alembic", "upgrade", "head"),
        project.ci_env,
    )
    check = textwrap.dedent(
        """
        import sqlite3

        connection = sqlite3.connect("app.db")
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
        print(",".join(row[0] for row in rows))
        """
    )
    created_tables = run_in_venv(
        project.directory,
        ("uv", "run", "python", "-"),
        project.ci_env,
        stdin=check,
    ).stdout.strip()
    for table in ("books", "people", "refresh_sessions", "alembic_version"):
        assert table in created_tables.split(",")

    for command in (
        ("uv", "run", "pytest"),
        ("uv", "run", "ruff", "check", package, tests),
        ("uv", "run", "ruff", "format", "--check", package, tests),
        ("uv", "run", "mypy", package, tests),
    ):
        run_in_venv(project.directory, command, project.ci_env)


def test_app_serves_crud_protected_and_cached_routes(project: Project) -> None:
    package = project.paths.application
    if project.access == "async":
        create_schema = textwrap.dedent(
            """
            async def create_schema() -> None:
                async with engine.begin() as connection:
                    await connection.run_sync(Base.metadata.create_all)
                # Connections must not outlive this event loop.
                await engine.dispose()


            asyncio.run(create_schema())
            """
        )
        smoke_url, smoke_test_url = (
            "sqlite+aiosqlite:///./e2e_smoke.db",
            "sqlite+aiosqlite:///./e2e_smoke_test.db",
        )
    else:
        create_schema = "Base.metadata.create_all(bind=engine)\n"
        smoke_url, smoke_test_url = (
            "sqlite:///./e2e_smoke.db",
            "sqlite:///./e2e_smoke_test.db",
        )
    snippet = (
        textwrap.dedent(
            f"""
        import asyncio
        import contextlib

        import {package}.models  # noqa: F401
        from {package}.db.session import Base, engine
        from {package}.main import app
        from fastapi.testclient import TestClient

        """
        )
        + create_schema
        + textwrap.dedent(
            """
        # One portal (event loop) for the whole session, as async engines need.
        stack = contextlib.ExitStack()
        client = stack.enter_context(TestClient(app))
        """
        )
    )
    snippet += textwrap.dedent(
        """

        assert client.get("/health").status_code == 200

        books = "/api/v1/books"
        created = client.post(
            books, json={"title": "E2E book"}, follow_redirects=False
        )
        assert created.status_code == 201, created.text
        book = created.json()
        assert book["title"] == "E2E book"

        got = client.get(f"{books}/{book['id']}")
        assert got.status_code == 200 and got.json()["id"] == book["id"], got.text

        listed = client.get(books, follow_redirects=False)
        assert listed.status_code == 200, listed.text
        page = listed.json()
        assert [item["id"] for item in page["items"]] == [book["id"]]
        assert page["total"] == 1

        patched = client.patch(
            f"{books}/{book['id']}", json={"title": "Renamed book"}
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["title"] == "Renamed book"

        null_title = client.patch(f"{books}/{book['id']}", json={"title": None})
        assert null_title.status_code == 422, null_title.text

        unknown = client.post(books, json={"title": "Strict", "isbn": "1"})
        assert unknown.status_code == 422, unknown.text
        unknown_patch = client.patch(f"{books}/{book['id']}", json={"isbn": "1"})
        assert unknown_patch.status_code == 422, unknown_patch.text

        deleted = client.delete(f"{books}/{book['id']}")
        assert deleted.status_code == 204, deleted.text
        assert client.get(f"{books}/{book['id']}").status_code == 404

        registered = client.post(
            "/api/v1/auth/register",
            json={
                "username": "e2e_user",
                "email": "e2e@example.com",
                "password": "Secret123!",
            },
        )
        assert registered.status_code == 201, registered.text
        tokens = client.post(
            "/api/v1/auth/login",
            data={"username": "e2e_user", "password": "Secret123!"},
        )
        assert tokens.status_code == 200, tokens.text
        header = {"Authorization": f"Bearer {tokens.json()['access_token']}"}
        me = client.get("/api/v1/auth/users/me", headers=header)
        assert me.status_code == 200, me.text
        assert me.json()["username"] == "e2e_user"

        orders = "/api/v1/orders"
        assert client.get(orders).status_code == 401
        order = client.post(orders, json={"title": "Guarded"}, headers=header)
        assert order.status_code == 201, order.text
        assert client.get(orders, headers=header).status_code == 200

        authors = "/api/v1/authors"
        author = client.post(authors, json={"title": "Written"})
        assert author.status_code == 201, author.text
        author_id = author.json()["id"]
        first = client.get(f"{authors}/{author_id}")
        second = client.get(f"{authors}/{author_id}")
        assert first.status_code == 200, first.text
        assert second.json() == first.json()

        stores = "/api/v1/book-stores"
        store = client.post(stores, json={"title": "Dashed"}, follow_redirects=False)
        assert store.status_code == 201, store.text
        listed_stores = client.get(stores, follow_redirects=False)
        stores_page = listed_stores.json()
        assert [item["id"] for item in stores_page["items"]] == [store.json()["id"]]
        assert client.get("/api/v1/book_stores").status_code == 404

        stack.close()
        print("SMOKE_OK")
        """
    )
    smoke_env = {
        **project.ci_env,
        "DATABASE_URL": smoke_url,
        "TEST_DATABASE_URL": smoke_test_url,
    }
    result = run_in_venv(
        project.directory,
        ("uv", "run", "python", "-"),
        smoke_env,
        stdin=snippet,
    )
    assert "SMOKE_OK" in result.stdout


def test_ci_workflow_passes_on_clean_clone(project: Project, tmp_path: Path) -> None:
    env_values, steps = parse_ci_workflow(
        project.directory / ".github/workflows/ci.yml"
    )
    # Bug 3: a workflow without the database env cannot even collect tests,
    # because `.env` is git-ignored and missing in a clean clone.
    assert "DATABASE_URL" in env_values, env_values
    assert "TEST_DATABASE_URL" in env_values, env_values

    def git(*args: str, cwd: Path) -> None:
        run_in_venv(cwd, ("git", *args))

    git("add", "-A", cwd=project.directory)
    git(
        "-c",
        "user.name=e2e",
        "-c",
        "user.email=e2e@example.com",
        "commit",
        "-q",
        "-m",
        "e2e baseline",
        cwd=project.directory,
    )

    clone = tmp_path / "clone/shop"
    git("clone", "-q", str(project.directory), str(clone), cwd=tmp_path)
    assert (clone / ".git").is_dir()
    assert not (clone / ".env").exists()
    assert not (clone / "certs").exists()

    auth_needed = False
    for step in steps:
        if step.condition_file is not None:
            if not (clone / step.condition_file).is_file():
                continue
            auth_needed = True
        for line in step.run:
            argv = shlex.split(line)
            if argv == ["pip", "install", "uv"]:
                continue  # `uv` is already provisioned for the tests
            if argv[:2] == ["mkdir", "-p"]:
                (clone / argv[2]).mkdir(parents=True, exist_ok=True)
                continue
            if argv and argv[0] == "openssl" and shutil.which("openssl") is None:
                pytest.skip(
                    "openssl is unavailable; cannot run the workflow's auth "
                    "key generation step"
                )
            run_in_venv(clone, argv, env_values)

    if auth_needed:
        assert (clone / "certs/private.pem").is_file()
        assert (clone / "certs/public.pem").is_file()


_INTEGRATED_PARAMS = [
    *(pytest.param((access, "layered"), id=access) for access in _ACCESS_MODES),
    pytest.param(("async", "modular"), id="modular-async"),
]


@pytest.fixture(scope="module", params=_INTEGRATED_PARAMS)
def integrated(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Project:
    """A project created with `init -i auth -i redis`: integrations at init time."""

    access, architecture = request.param
    workspace = tmp_path_factory.mktemp(f"init-integrations-{architecture}-{access}")
    init_result = run_pyarch(
        "init",
        "shop",
        "-d",
        "sqlite",
        "--access",
        access,
        "-i",
        "auth",
        "-i",
        "redis",
        "-y",
        *init_architecture_options(architecture),
        cwd=workspace,
        timeout=1800,
    )
    project_dir = workspace / "shop"
    ci_env, _steps = parse_ci_workflow(project_dir / ".github/workflows/ci.yml")
    return Project(
        workspace=workspace,
        directory=project_dir,
        paths=_PATHS["default"],
        access=access,
        architecture=architecture,
        ci_env=ci_env,
        init_result=init_result,
    )


def test_init_applies_integrations_and_generated_project_passes_gates(
    integrated: Project,
) -> None:
    root = integrated.directory
    assert "Project created" in integrated.init_result.stdout
    assert (root / "app/auth/routes.py").is_file()
    assert (root / "app/infra/redis/cache.py").is_file()
    auth_models = (
        ("app/auth/user.py", "app/auth/refresh_session.py")
        if integrated.architecture == "modular"
        else ("app/models/user.py", "app/models/refresh_session.py")
    )
    for relative in auth_models:
        assert (root / relative).is_file(), relative

    info = run_pyarch("info", cwd=root, env={"COLUMNS": "300"}).stdout
    assert re.search(r"^Integrations\s+auth\b", info, re.MULTILINE), info
    assert re.search(r"^\s+redis\b", info, re.MULTILINE), info
    assert re.search(rf"· {integrated.access}$", info, re.MULTILINE), info
    assert f"· {integrated.architecture} ·" in info, info

    # Modules generated on top of the init-time integrations.
    run_pyarch("generate", "module", "order", "--protected", "--cache", cwd=root)
    run_pyarch("generate", "module", "note", "--public", "--no-cache", cwd=root)
    for module in ("order", "note"):
        for path in module_files(integrated, module):
            assert path.is_file(), f"missing {path}"
    info = run_pyarch("info", cwd=root, env={"COLUMNS": "300"}).stdout
    assert re.search(
        r"^Modules\s+order\s+protected · cached\s*$", info, re.MULTILINE
    ), info
    assert re.search(r"^\s+note\s*$", info, re.MULTILINE), info

    for command in (
        ("uv", "run", "pytest"),
        ("uv", "run", "ruff", "check", "app", "tests"),
        ("uv", "run", "mypy", "app", "tests"),
    ):
        run_in_venv(root, command, integrated.ci_env)


def test_init_rejects_unknown_integration(workspace: Path) -> None:
    result = run_pyarch(
        "init",
        "shop",
        "-d",
        "sqlite",
        "-i",
        "kafka",
        "-y",
        cwd=workspace,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 1, describe(result)
    assert "Traceback" not in output, describe(result)
    assert "Unknown integration" in output, describe(result)
    assert list(workspace.iterdir()) == []
