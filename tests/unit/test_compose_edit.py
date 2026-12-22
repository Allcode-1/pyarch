from pathlib import Path

import pytest

from pyarch.errors import PyArchError
from pyarch.generators.common.compose_edit import (
    COMPOSE_API_ENVIRONMENT_MARKER,
    COMPOSE_SERVICES_MARKER,
    insert_compose_service,
    insert_service_dependency,
    insert_service_environment,
    insert_service_volume,
)
from pyarch.generators.common.renderer import render_template

# PyArch 0.3 rendered docker-compose.yml without any markers.
LEGACY_COMPOSE = """services:
  db:
    image: postgres:17-alpine
    environment:
      POSTGRES_DB: ${POSTGRES_DB}
      POSTGRES_USER: ${POSTGRES_USER}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    ports:
      - "${POSTGRES_PORT:-5432}:5432"
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U $${POSTGRES_USER} -d $${POSTGRES_DB}"]
      interval: 5s
      timeout: 3s
      retries: 10

  api:
    build: .
    env_file: .env
    environment:
      DATABASE_URL: postgresql+psycopg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@db:5432/${POSTGRES_DB}
    ports:
      - "${API_PORT:-8000}:8000"
    depends_on:
      db:
        condition: service_healthy
    healthcheck:
      test:
        [
          "CMD",
          "python",
          "-c",
          "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).read()",
        ]
      interval: 30s
      timeout: 5s
      retries: 5
      start_period: 20s
      start_interval: 1s
    restart: unless-stopped

volumes:
  postgres_data:
"""

LIST_COMPOSE = """services:
  api:
    environment:
      - DATABASE_URL=sqlite:///./app.db
    ports:
      - "8000:8000"

  worker:
    build: .
    command: worker

volumes:
  postgres_data:
"""

NO_SERVICES_COMPOSE = """volumes:
  postgres_data:
"""

REDIS_BODY = [
    "image: redis:7-alpine",
    "restart: unless-stopped",
    "healthcheck:",
    '  test: ["CMD", "redis-cli", "ping"]',
]
REDIS_SERVICE_LINES = [
    "  redis:",
    "    image: redis:7-alpine",
    "    restart: unless-stopped",
    "    healthcheck:",
    '      test: ["CMD", "redis-cli", "ping"]',
]


@pytest.fixture()
def compose_file(tmp_path: Path) -> Path:
    return _written(tmp_path, rendered_compose())


@pytest.fixture()
def legacy_file(tmp_path: Path) -> Path:
    return _written(tmp_path, LEGACY_COMPOSE)


def rendered_compose() -> str:
    return render_template("project/base/docker-compose.postgres.yml.j2", access="sync")


def _written(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "docker-compose.yml"
    path.write_text(text, encoding="utf-8")
    return path


def test_template_markers_are_the_only_v03_difference() -> None:
    rendered = rendered_compose()
    assert f"\n  {COMPOSE_SERVICES_MARKER}\n" in rendered
    assert f"\n      {COMPOSE_API_ENVIRONMENT_MARKER}\n" in rendered
    stripped = "".join(
        f"{line}\n"
        for line in rendered.splitlines()
        if line.strip() not in {COMPOSE_SERVICES_MARKER, COMPOSE_API_ENVIRONMENT_MARKER}
    )
    assert stripped == LEGACY_COMPOSE


# --- insert_compose_service --------------------------------------------------


def test_insert_compose_service_before_marker(compose_file: Path) -> None:
    before = compose_file.read_text(encoding="utf-8")

    assert insert_compose_service(compose_file, "redis", REDIS_BODY) is True

    assert compose_file.read_text(encoding="utf-8") == before.replace(
        f"\n  {COMPOSE_SERVICES_MARKER}",
        "\n\n" + "\n".join(REDIS_SERVICE_LINES) + f"\n\n  {COMPOSE_SERVICES_MARKER}",
        1,
    )
    assert "volumes:\n  postgres_data:" in compose_file.read_text(encoding="utf-8")


def test_insert_compose_service_falls_back_before_volumes(legacy_file: Path) -> None:
    before = legacy_file.read_text(encoding="utf-8")

    assert insert_compose_service(legacy_file, "redis", REDIS_BODY) is True

    assert legacy_file.read_text(encoding="utf-8") == before.replace(
        "\n\nvolumes:",
        "\n\n" + "\n".join(REDIS_SERVICE_LINES) + "\n\nvolumes:",
        1,
    )
    assert "volumes:\n  postgres_data:" in legacy_file.read_text(encoding="utf-8")


def test_insert_compose_service_is_idempotent(compose_file: Path) -> None:
    assert insert_compose_service(compose_file, "redis", REDIS_BODY) is True
    before = compose_file.read_bytes()

    assert insert_compose_service(compose_file, "redis", ["image: redis:7"]) is False
    assert insert_compose_service(compose_file, "api", ["build: ."]) is False
    assert insert_compose_service(compose_file, "db", ["image: postgres"]) is False
    assert compose_file.read_bytes() == before


def test_insert_compose_service_without_services_key_raises(tmp_path: Path) -> None:
    path = _written(tmp_path, NO_SERVICES_COMPOSE)

    with pytest.raises(PyArchError, match="No top-level 'services:' mapping"):
        insert_compose_service(path, "redis", REDIS_BODY)

    assert path.read_text(encoding="utf-8") == NO_SERVICES_COMPOSE


def test_insert_compose_service_keeps_trailing_comments(legacy_file: Path) -> None:
    legacy_file.write_text(
        LEGACY_COMPOSE.replace(
            "\n\nvolumes:", "\n\n  # integrations appended below\n\nvolumes:"
        ),
        encoding="utf-8",
    )
    before = legacy_file.read_text(encoding="utf-8")

    assert insert_compose_service(legacy_file, "redis", REDIS_BODY) is True

    assert legacy_file.read_text(encoding="utf-8") == before.replace(
        "\n\n  # integrations appended below",
        "\n\n" + "\n".join(REDIS_SERVICE_LINES) + "\n\n  # integrations appended below",
        1,
    )


# --- insert_service_environment ----------------------------------------------


def test_insert_service_environment_before_marker(compose_file: Path) -> None:
    before = compose_file.read_text(encoding="utf-8")

    assert (
        insert_service_environment(
            compose_file, "api", "REDIS_URL", "redis://redis:6379/0"
        )
        is True
    )

    assert compose_file.read_text(encoding="utf-8") == before.replace(
        f"\n      {COMPOSE_API_ENVIRONMENT_MARKER}",
        "\n      REDIS_URL: redis://redis:6379/0"
        f"\n      {COMPOSE_API_ENVIRONMENT_MARKER}",
        1,
    )
    assert "volumes:\n  postgres_data:" in compose_file.read_text(encoding="utf-8")


def test_insert_service_environment_falls_back_in_service_block(
    legacy_file: Path,
) -> None:
    before = legacy_file.read_text(encoding="utf-8")

    assert (
        insert_service_environment(
            legacy_file, "api", "REDIS_URL", "redis://redis:6379/0"
        )
        is True
    )

    assert legacy_file.read_text(encoding="utf-8") == before.replace(
        "/${POSTGRES_DB}\n    ports:",
        "/${POSTGRES_DB}\n      REDIS_URL: redis://redis:6379/0\n    ports:",
        1,
    )
    assert "POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}\n    ports:" in (
        legacy_file.read_text(encoding="utf-8")
    )


def test_insert_service_environment_targets_one_service_only(
    compose_file: Path,
) -> None:
    assert (
        insert_service_environment(compose_file, "api", "REDIS_URL", "redis://x:6379/0")
        is True
    )
    assert insert_service_environment(compose_file, "db", "PGDATA", "/pgdata") is True

    after = compose_file.read_text(encoding="utf-8")
    assert "      PGDATA: /pgdata\n    ports:" in after
    assert (
        f"      REDIS_URL: redis://x:6379/0\n      {COMPOSE_API_ENVIRONMENT_MARKER}"
        in after
    )
    assert after.count("REDIS_URL") == 1
    assert after.count("PGDATA") == 1


def test_insert_service_environment_is_idempotent(compose_file: Path) -> None:
    assert (
        insert_service_environment(compose_file, "api", "REDIS_URL", "redis://x:6379/0")
        is True
    )
    before = compose_file.read_bytes()

    assert (
        insert_service_environment(compose_file, "api", "REDIS_URL", "other") is False
    )
    assert insert_service_environment(compose_file, "api", "DATABASE_URL", "x") is False
    assert compose_file.read_bytes() == before


def test_insert_service_environment_creates_missing_environment(
    tmp_path: Path,
) -> None:
    path = _written(tmp_path, LIST_COMPOSE)

    assert (
        insert_service_environment(path, "worker", "REDIS_URL", "redis://redis:6379/0")
        is True
    )

    assert path.read_text(encoding="utf-8") == LIST_COMPOSE.replace(
        "    command: worker\n",
        "    command: worker\n    environment:\n      REDIS_URL: redis://redis:6379/0\n",
        1,
    )


def test_insert_service_environment_appends_list_form(tmp_path: Path) -> None:
    path = _written(tmp_path, LIST_COMPOSE)

    assert (
        insert_service_environment(path, "api", "REDIS_URL", "redis://x:6379/0") is True
    )
    assert insert_service_environment(path, "api", "SENTRY_DSN", "") is True

    after = path.read_text(encoding="utf-8")
    assert (
        "    environment:\n"
        "      - DATABASE_URL=sqlite:///./app.db\n"
        "      - REDIS_URL=redis://x:6379/0\n"
        "      - SENTRY_DSN=\n"
        "    ports:\n"
    ) in after
    assert "- REDIS_URL" not in after.split("  worker:")[1]


def test_insert_service_environment_without_service_raises(compose_file: Path) -> None:
    before = compose_file.read_bytes()

    with pytest.raises(PyArchError, match="'worker' was not found"):
        insert_service_environment(compose_file, "worker", "REDIS_URL", "redis://x")

    assert compose_file.read_bytes() == before


def test_insert_service_environment_without_services_key_raises(tmp_path: Path) -> None:
    path = _written(tmp_path, NO_SERVICES_COMPOSE)

    with pytest.raises(PyArchError, match="No top-level 'services:' mapping"):
        insert_service_environment(path, "api", "REDIS_URL", "redis://x")

    assert path.read_text(encoding="utf-8") == NO_SERVICES_COMPOSE


def test_insert_service_environment_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        insert_service_environment(tmp_path / "absent.yml", "api", "REDIS_URL", "x")


def test_insert_service_environment_crlf_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "docker-compose.yml"
    path.write_bytes(LEGACY_COMPOSE.replace("\n", "\r\n").encode("utf-8"))

    assert insert_compose_service(path, "redis", REDIS_BODY) is True
    assert (
        insert_service_environment(path, "api", "REDIS_URL", "redis://x:6379/0") is True
    )

    data = path.read_bytes()
    assert data.count(b"\r\n") == data.count(b"\n")
    assert b"\r\n  redis:\r\n" in data
    assert b"\r\n      REDIS_URL: redis://x:6379/0\r\n" in data


def test_insert_service_dependency_extends_long_form(compose_file: Path) -> None:
    assert insert_service_dependency(compose_file, "api", "redis") is True

    assert (
        "    depends_on:\n"
        "      db:\n"
        "        condition: service_healthy\n"
        "      redis:\n"
        "        condition: service_started\n"
    ) in compose_file.read_text(encoding="utf-8")


def test_insert_service_dependency_is_idempotent(compose_file: Path) -> None:
    insert_service_dependency(compose_file, "api", "redis")
    before = compose_file.read_text(encoding="utf-8")

    assert insert_service_dependency(compose_file, "api", "redis") is False
    assert insert_service_dependency(compose_file, "api", "db") is False
    assert compose_file.read_text(encoding="utf-8") == before


def test_insert_service_dependency_creates_missing_block(tmp_path: Path) -> None:
    path = _written(tmp_path, LIST_COMPOSE)

    assert insert_service_dependency(path, "worker", "redis") is True

    assert (
        "    command: worker\n"
        "    depends_on:\n"
        "      redis:\n"
        "        condition: service_started\n"
        "\n"
        "volumes:\n"
    ) in path.read_text(encoding="utf-8")


def test_insert_service_dependency_appends_list_form(tmp_path: Path) -> None:
    path = _written(
        tmp_path,
        "services:\n  api:\n    depends_on:\n      - db\n    ports:\n      - 1:1\n",
    )

    assert insert_service_dependency(path, "api", "redis") is True

    assert path.read_text(encoding="utf-8") == (
        "services:\n  api:\n    depends_on:\n      - db\n      - redis\n"
        "    ports:\n      - 1:1\n"
    )


def test_insert_service_dependency_rejects_inline_form(tmp_path: Path) -> None:
    text = "services:\n  api:\n    depends_on: [db]\n"
    path = _written(tmp_path, text)

    with pytest.raises(PyArchError, match="Inline 'depends_on:'"):
        insert_service_dependency(path, "api", "redis")

    assert path.read_text(encoding="utf-8") == text


def test_insert_service_environment_edits_key_with_trailing_comment(
    tmp_path: Path,
) -> None:
    path = _written(
        tmp_path,
        "services:\n  api:\n    environment:  # runtime settings\n"
        "      A: b\n    ports:\n      - 1:1\n",
    )

    assert insert_service_environment(path, "api", "REDIS_URL", "redis://x") is True
    assert insert_service_environment(path, "api", "REDIS_URL", "redis://x") is False

    after = path.read_text(encoding="utf-8")
    assert after.count("environment:") == 1
    assert after == (
        "services:\n  api:\n    environment:  # runtime settings\n"
        "      A: b\n      REDIS_URL: redis://x\n    ports:\n      - 1:1\n"
    )


def test_insert_service_environment_into_empty_block_with_comment(
    tmp_path: Path,
) -> None:
    path = _written(tmp_path, "services:\n  api:\n    environment:  # none yet\n")

    assert insert_service_environment(path, "api", "A", "b") is True

    assert path.read_text(encoding="utf-8") == (
        "services:\n  api:\n    environment:  # none yet\n      A: b\n"
    )


@pytest.mark.parametrize("inline", ["{A: b}", "[A=b]", "*shared"])
def test_insert_service_environment_rejects_inline_form(
    tmp_path: Path, inline: str
) -> None:
    text = f"services:\n  api:\n    environment: {inline}\n"
    path = _written(tmp_path, text)

    with pytest.raises(PyArchError, match="Inline 'environment:'"):
        insert_service_environment(path, "api", "REDIS_URL", "redis://x")

    assert path.read_text(encoding="utf-8") == text


def test_insert_service_volume_creates_missing_block(compose_file: Path) -> None:
    assert insert_service_volume(compose_file, "api", "./certs:/app/certs:ro") is True

    after = compose_file.read_text(encoding="utf-8")
    api = after.split("  api:\n")[1]
    assert ("    volumes:\n      - ./certs:/app/certs:ro\n") in api
    assert "./certs" not in after.split("  api:\n")[0]
    assert "volumes:\n  postgres_data:" in after


def test_insert_service_volume_is_idempotent(compose_file: Path) -> None:
    insert_service_volume(compose_file, "api", "./certs:/app/certs:ro")
    before = compose_file.read_text(encoding="utf-8")

    assert insert_service_volume(compose_file, "api", "./certs:/app/certs:ro") is False
    assert compose_file.read_text(encoding="utf-8") == before
    assert before.count("./certs:/app/certs:ro") == 1


def test_insert_service_volume_appends_to_existing_list(tmp_path: Path) -> None:
    path = _written(
        tmp_path,
        "services:\n  api:\n    volumes:  # data\n"
        '      - "./data:/data"\n    ports:\n      - 1:1\n',
    )

    assert insert_service_volume(path, "api", "./certs:/app/certs:ro") is True
    assert insert_service_volume(path, "api", "./data:/data") is False

    assert path.read_text(encoding="utf-8") == (
        "services:\n  api:\n    volumes:  # data\n"
        '      - "./data:/data"\n      - ./certs:/app/certs:ro\n'
        "    ports:\n      - 1:1\n"
    )


def test_insert_service_volume_appends_to_indentless_list(tmp_path: Path) -> None:
    path = _written(
        tmp_path,
        "services:\n  api:\n    volumes:\n    - ./data:/data\n    ports:\n    - 1:1\n",
    )

    assert insert_service_volume(path, "api", "./certs:/app/certs:ro") is True
    assert insert_service_volume(path, "api", "./data:/data") is False
    assert insert_service_volume(path, "api", "./certs:/app/certs:ro") is False

    assert path.read_text(encoding="utf-8") == (
        "services:\n  api:\n    volumes:\n    - ./data:/data\n"
        "    - ./certs:/app/certs:ro\n    ports:\n    - 1:1\n"
    )


def test_compose_edit_rejects_non_utf8_file(tmp_path: Path) -> None:
    path = tmp_path / "docker-compose.yml"
    path.write_bytes("services:\n  api:\n    # привет\n".encode("cp1251"))

    with pytest.raises(PyArchError, match="is not valid UTF-8 text"):
        insert_service_volume(path, "api", "./certs:/app/certs:ro")


def test_insert_service_volume_rejects_inline_form(tmp_path: Path) -> None:
    text = "services:\n  api:\n    volumes: [./data:/data]\n"
    path = _written(tmp_path, text)

    with pytest.raises(PyArchError, match="Inline 'volumes:'"):
        insert_service_volume(path, "api", "./certs:/app/certs:ro")

    assert path.read_text(encoding="utf-8") == text


def test_insert_service_volume_without_service_raises(compose_file: Path) -> None:
    before = compose_file.read_bytes()

    with pytest.raises(PyArchError, match="'worker' was not found"):
        insert_service_volume(compose_file, "worker", "./certs:/app/certs:ro")

    assert compose_file.read_bytes() == before
