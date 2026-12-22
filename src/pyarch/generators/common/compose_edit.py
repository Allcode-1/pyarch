"""Marker-first insertion of Compose services, environment, dependencies, volumes.

Generated projects carry two marker comments in ``docker-compose.yml``:
``# pyarch:compose-services`` as the last line of the top-level ``services``
mapping and ``# pyarch:api-environment`` as the last entry of the api
service's ``environment`` mapping.  Both functions fall back to plain
structural parsing for projects generated before the markers existed.
``insert_service_dependency`` and ``insert_service_volume`` need no marker:
they append to the service's ``depends_on`` / ``volumes`` block, creating it
when missing.  Inline forms (``environment: {A: b}``, ``depends_on: [db]``)
are rejected instead of being edited blindly.
"""

from collections.abc import Sequence
from pathlib import Path

from pyarch.errors import PyArchError
from pyarch.generators.common.changes import record_write
from pyarch.generators.common.filesystem import read_utf8

COMPOSE_SERVICES_MARKER = "# pyarch:compose-services"
COMPOSE_API_ENVIRONMENT_MARKER = "# pyarch:api-environment"

SERVICES_KEY = "services:"
ENVIRONMENT_KEY = "environment:"
DEPENDS_ON_KEY = "depends_on:"
VOLUMES_KEY = "volumes:"
SERVICE_INDENT = 2
SERVICE_BODY_INDENT = 4
ENVIRONMENT_INDENT = 4
ENVIRONMENT_ENTRY_INDENT = 6


def insert_compose_service(
    compose_path: Path,
    service_name: str,
    body: Sequence[str],
) -> bool:
    """Insert a top-level Compose service with ``body`` lines relative to it.

    ``body`` entries such as ``["image: redis:7-alpine", "healthcheck:",
    "  test: [\\"CMD\\", \\"redis-cli ping\\"]"]`` are re-indented under
    ``  {service_name}:`` by four spaces.  Returns ``False`` when a service
    with that name is already defined.
    """

    lines, newline = _read_lines(compose_path)
    block_start, block_end = _services_block(lines, compose_path)
    if _find_service(lines, block_start, block_end, service_name) is not None:
        return False

    new_lines = [f"{' ' * SERVICE_INDENT}{service_name}:"]
    new_lines.extend(f"{' ' * SERVICE_BODY_INDENT}{line}".rstrip() for line in body)

    marker = _find_marker(lines, block_start, block_end, COMPOSE_SERVICES_MARKER)
    index = (
        marker if marker is not None else _content_end(lines, block_start, block_end)
    )
    if index > 0 and _is_mapping_content(lines[index - 1]):
        new_lines.insert(0, "")
    if index < len(lines) and lines[index].strip():
        new_lines.append("")

    lines[index:index] = new_lines
    _write_lines(compose_path, lines, newline)
    return True


def insert_service_environment(
    compose_path: Path,
    service_name: str,
    key: str,
    value: str,
) -> bool:
    """Add ``{key}: {value}`` to the ``environment`` mapping of a service.

    Creates the ``environment`` mapping when the service lacks one and
    appends a ``- {key}={value}`` item when the mapping uses the list form.
    Returns ``False`` when the key is already present.
    """

    lines, newline = _read_lines(compose_path)
    services_start, services_end = _services_block(lines, compose_path)
    service = _find_service(lines, services_start, services_end, service_name)
    if service is None:
        raise PyArchError(
            f"Service {service_name!r} was not found under "
            f"{SERVICES_KEY!r} in {compose_path}"
        )
    body_start, body_end = _service_body(lines, service, services_end)

    marker = _find_marker(lines, body_start, body_end, COMPOSE_API_ENVIRONMENT_MARKER)
    environment = _find_key(
        lines,
        body_start,
        body_end,
        ENVIRONMENT_KEY,
        service_name=service_name,
        compose_path=compose_path,
    )
    if environment is None:
        index = (
            marker if marker is not None else _content_end(lines, body_start, body_end)
        )
        lines[index:index] = [
            f"{' ' * ENVIRONMENT_INDENT}{ENVIRONMENT_KEY}",
            f"{' ' * ENVIRONMENT_ENTRY_INDENT}{key}: {value}".rstrip(),
        ]
        _write_lines(compose_path, lines, newline)
        return True

    entry_start, entry_end = _environment_entries(lines, environment, body_end)
    if _environment_contains(lines, entry_start, entry_end, key):
        return False

    list_form = _environment_is_list(lines, entry_start, entry_end)
    if marker is not None and entry_start <= marker < entry_end:
        index = marker
    else:
        index = environment + 1
        for position in range(entry_start, entry_end):
            if lines[position].strip():
                index = position + 1

    lines[index:index] = [_environment_entry(lines[index - 1], key, value, list_form)]
    _write_lines(compose_path, lines, newline)
    return True


def insert_service_dependency(
    compose_path: Path,
    service_name: str,
    dependency: str,
    condition: str = "service_started",
) -> bool:
    """Add ``dependency`` to the ``depends_on`` of a service.

    Creates ``depends_on`` in long form (``{dependency}: {condition: ...}``)
    when the service lacks it, follows the existing form otherwise, and
    returns ``False`` when the dependency is already listed.
    """

    lines, newline = _read_lines(compose_path)
    services_start, services_end = _services_block(lines, compose_path)
    service = _find_service(lines, services_start, services_end, service_name)
    if service is None:
        raise PyArchError(
            f"Service {service_name!r} was not found under "
            f"{SERVICES_KEY!r} in {compose_path}"
        )
    body_start, body_end = _service_body(lines, service, services_end)

    depends_on = _find_key(
        lines,
        body_start,
        body_end,
        DEPENDS_ON_KEY,
        service_name=service_name,
        compose_path=compose_path,
    )
    if depends_on is None:
        index = _content_end(lines, body_start, body_end)
        lines[index:index] = [
            f"{' ' * SERVICE_BODY_INDENT}{DEPENDS_ON_KEY}",
            *_dependency_entry(
                " " * ENVIRONMENT_ENTRY_INDENT, dependency, condition, list_form=False
            ),
        ]
        _write_lines(compose_path, lines, newline)
        return True

    entry_start, entry_end = _environment_entries(lines, depends_on, body_end)
    entries = [
        index
        for index in range(entry_start, entry_end)
        if _is_mapping_content(lines[index])
    ]
    entry_indent = _indent(lines[entries[0]]) if entries else ENVIRONMENT_ENTRY_INDENT
    list_form = bool(entries) and lines[entries[0]].strip().startswith("-")
    for index in entries:
        if _indent(lines[index]) != entry_indent:
            continue
        stripped = lines[index].strip()
        name = stripped[1:] if list_form else stripped.partition(":")[0]
        if name.strip().strip("\"'") == dependency:
            return False

    index = entries[-1] + 1 if entries else depends_on + 1
    lines[index:index] = _dependency_entry(
        " " * entry_indent, dependency, condition, list_form=list_form
    )
    _write_lines(compose_path, lines, newline)
    return True


def insert_service_volume(compose_path: Path, service_name: str, volume: str) -> bool:
    """Add the ``volume`` item (e.g. ``./certs:/app/certs:ro``) to a service.

    Creates the ``volumes`` list when the service lacks one and returns
    ``False`` when the item is already listed.
    """

    lines, newline = _read_lines(compose_path)
    services_start, services_end = _services_block(lines, compose_path)
    service = _find_service(lines, services_start, services_end, service_name)
    if service is None:
        raise PyArchError(
            f"Service {service_name!r} was not found under "
            f"{SERVICES_KEY!r} in {compose_path}"
        )
    body_start, body_end = _service_body(lines, service, services_end)

    volumes = _find_key(
        lines,
        body_start,
        body_end,
        VOLUMES_KEY,
        service_name=service_name,
        compose_path=compose_path,
    )
    if volumes is None:
        index = _content_end(lines, body_start, body_end)
        lines[index:index] = [
            f"{' ' * SERVICE_BODY_INDENT}{VOLUMES_KEY}",
            f"{' ' * ENVIRONMENT_ENTRY_INDENT}- {volume}",
        ]
        _write_lines(compose_path, lines, newline)
        return True

    entry_start, entry_end = _environment_entries(lines, volumes, body_end)
    entries = [
        index
        for index in range(entry_start, entry_end)
        if _is_mapping_content(lines[index])
    ]
    if any(_list_item(lines[index]) == volume for index in entries):
        return False

    entry_indent = _indent(lines[entries[0]]) if entries else ENVIRONMENT_ENTRY_INDENT
    index = entries[-1] + 1 if entries else volumes + 1
    lines[index:index] = [f"{' ' * entry_indent}- {volume}"]
    _write_lines(compose_path, lines, newline)
    return True


def _dependency_entry(
    indent: str, dependency: str, condition: str, *, list_form: bool
) -> list[str]:
    if list_form:
        return [f"{indent}- {dependency}"]
    return [f"{indent}{dependency}:", f"{indent}  condition: {condition}"]


def _environment_entry(previous: str, key: str, value: str, list_form: bool) -> str:
    if list_form:
        entry = f"- {key}={value}"
    else:
        entry = f"{key}: {value}"
    if (
        not previous.strip()
        or _is_comment(previous)
        or _indent(previous) <= ENVIRONMENT_INDENT
    ):
        indent = " " * ENVIRONMENT_ENTRY_INDENT
    else:
        indent = _leading_whitespace(previous)
    return f"{indent}{entry}".rstrip()


def _read_lines(path: Path) -> tuple[list[str], str]:
    text = read_utf8(path)
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines, newline


def _write_lines(path: Path, lines: Sequence[str], newline: str) -> None:
    record_write(path)
    path.write_bytes((newline.join(lines) + newline).encode("utf-8"))


def _services_block(lines: Sequence[str], path: Path) -> tuple[int, int]:
    """Return the half-open line range of the top-level ``services`` mapping."""

    for index, line in enumerate(lines):
        if line != SERVICES_KEY:
            continue
        end = index + 1
        while end < len(lines) and _is_services_continuation(lines[end]):
            end += 1
        return index + 1, end
    raise PyArchError(f"No top-level {SERVICES_KEY!r} mapping found in {path}")


def _is_services_continuation(text: str) -> bool:
    return not text.strip() or _is_comment(text) or bool(text[:1] and text[0] in " \t")


def _is_mapping_content(text: str) -> bool:
    return bool(text.strip()) and not _is_comment(text)


def _is_comment(text: str) -> bool:
    return text.lstrip().startswith("#")


def _find_marker(lines: Sequence[str], start: int, end: int, marker: str) -> int | None:
    for index in range(start, end):
        if lines[index].strip() == marker:
            return index
    return None


def _content_end(lines: Sequence[str], start: int, end: int) -> int:
    index = end
    while index > start and not _is_mapping_content(lines[index - 1]):
        index -= 1
    return index


def _find_service(
    lines: Sequence[str], start: int, end: int, service: str
) -> int | None:
    prefix = f"{' ' * SERVICE_INDENT}{service}:"
    for index in range(start, end):
        if lines[index].startswith(prefix):
            return index
    return None


def _service_body(lines: Sequence[str], service: int, end: int) -> tuple[int, int]:
    index = service + 1
    while index < end:
        text = lines[index]
        if not text.strip() or _is_comment(text) or _starts_indented(text):
            index += 1
        else:
            break
    return service + 1, index


def _find_key(
    lines: Sequence[str],
    start: int,
    end: int,
    key: str,
    *,
    service_name: str,
    compose_path: Path,
) -> int | None:
    """Find a service-level block key, tolerating a trailing comment.

    Raises ``ValueError`` for inline values (``key: {A: b}``, ``key: [a]``).
    """

    for index in range(start, end):
        text = lines[index]
        if _indent(text) != SERVICE_BODY_INDENT or not text.strip().startswith(key):
            continue
        rest = text.strip()[len(key) :].strip()
        if rest and not rest.startswith("#"):
            raise PyArchError(
                f"Inline {key!r} of service {service_name!r} in "
                f"{compose_path} is not supported; use a block form"
            )
        return index
    return None


def _list_item(text: str) -> str:
    """Return the scalar of a ``- item`` line without comment or quotes."""

    item = text.strip().removeprefix("-").partition(" #")[0]
    return item.strip().strip("\"'")


def _environment_entries(
    lines: Sequence[str], environment: int, end: int
) -> tuple[int, int]:
    """Return the lines owned by a block key, including an indentless list."""

    index = environment + 1
    while index < end:
        text = lines[index]
        if (
            not text.strip()
            or _is_comment(text)
            or _indent(text) > ENVIRONMENT_INDENT
            or _is_indentless_item(text)
        ):
            index += 1
        else:
            break
    return environment + 1, index


def _is_indentless_item(text: str) -> bool:
    return _indent(text) == ENVIRONMENT_INDENT and text.lstrip().startswith("- ")


def _environment_is_list(lines: Sequence[str], start: int, end: int) -> bool:
    for text in lines[start:end]:
        if _is_mapping_content(text):
            return text.strip().startswith("-")
    return False


def _environment_contains(lines: Sequence[str], start: int, end: int, key: str) -> bool:
    for text in lines[start:end]:
        stripped = text.strip()
        if not _is_mapping_content(text):
            continue
        if stripped.startswith("-"):
            head = stripped[1:].partition("=")[0]
        else:
            head = stripped.partition(":")[0]
        if head.strip() == key:
            return True
    return False


def _starts_indented(text: str) -> bool:
    return _indent(text) > SERVICE_INDENT


def _indent(text: str) -> int:
    return len(text) - len(text.lstrip())


def _leading_whitespace(text: str) -> str:
    return text[: len(text) - len(text.lstrip())]
