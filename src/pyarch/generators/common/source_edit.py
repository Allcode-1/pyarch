"""Marker-first insertion of generated lines with AST fallbacks.

Generated projects contain explicit ``# pyarch:*`` comment markers that give
the generators stable insertion points. Projects from older PyArch versions,
or projects whose markers were deleted by hand, have no markers, so every
helper here falls back to ``ast`` to find the semantically correct position.
Edits are applied by line number so all other lines stay byte-identical, the
file's newline style is preserved, and every helper is idempotent: a line that
already exists (compared stripped) is never inserted twice.
"""

import ast
from collections.abc import Sequence
from pathlib import Path

from pyarch.errors import PyArchError
from pyarch.generators.common.changes import record_write
from pyarch.generators.common.filesystem import read_utf8

SETTINGS_IMPORTS_MARKER = "# pyarch:settings-imports"
SETTINGS_FIELDS_MARKER = "# pyarch:settings-fields"
MODEL_IMPORTS_MARKER = "# pyarch:model-imports"
MODEL_EXPORTS_MARKER = "# pyarch:model-exports"
ROUTER_IMPORTS_MARKER = "# pyarch:router-imports"
ROUTER_INCLUDES_MARKER = "# pyarch:router-includes"
SETTINGS_CLASS_NAME = "Settings"


def insert_import(path: Path, line: str, *, marker: str) -> bool:
    """Insert an import line before ``marker`` or after the last top-level import.

    Without markers the import goes after the last top-level ``import`` /
    ``from ... import`` statement; when the module has no imports at all it
    goes after the module docstring or at the very top.
    """
    lines, newline = _read_lines(path)
    entry = line.strip()
    if not entry or _contains_lines(lines, [entry]):
        return False

    if not _insert_at_marker(lines, marker, [entry]):
        tree = ast.parse("\n".join(lines))
        imports = [
            node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))
        ]
        docstring = _module_docstring(tree)
        if imports:
            _insert_block(lines, _end_line(imports[-1]), [entry])
        elif docstring is not None:
            end = _end_line(docstring)
            j = end
            while j < len(lines) and not lines[j].strip():
                j += 1
            lines[end:j] = ["", entry, *_gap_after(tree, end)]
        else:
            _insert_block(lines, 0, [entry, *_gap_after(tree, 0)])

    _write_lines(path, lines, newline)
    return True


def insert_class_body_line(
    path: Path,
    line: str,
    *,
    class_name: str,
    marker: str,
) -> bool:
    """Insert a line into the body of the top-level class ``class_name``.

    Without markers the line is appended after the last statement of the class
    body, reusing the indentation of the body's first statement.
    """
    lines, newline = _read_lines(path)
    entry = line.strip()
    if not entry or _contains_lines(lines, [entry]):
        return False

    if not _insert_at_marker(lines, marker, [entry]):
        tree = ast.parse("\n".join(lines))
        class_node = _top_level_class(tree, class_name, path)
        body = class_node.body
        first = body[0]
        if _before(lines[first.lineno - 1], first.col_offset).strip():
            raise PyArchError(
                f"Class {class_name!r} in {path} has a single-line body; "
                "add a marker or reformat the class before inserting a line"
            )
        indent = _leading_whitespace(lines[first.lineno - 1])
        body_end = max(_end_line(statement) for statement in body)
        last = body[-1]
        needs_gap = isinstance(
            last, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        )
        block = [f"{indent}{entry}"]
        if needs_gap:
            block.insert(0, "")
        _insert_block(lines, body_end, block)

    _write_lines(path, lines, newline)
    return True


def insert_list_item(path: Path, item: str, *, variable: str, marker: str) -> bool:
    """Insert an item into a top-level list variable such as ``__all__``.

    Without markers the item is added before the closing bracket, keeping the
    one-item-per-line style with a trailing comma; a single-line list is
    exploded into that style. A missing variable (or a non-list binding) is a
    no-op that returns ``False``.
    """
    lines, newline = _read_lines(path)
    entry = item.strip()
    if not entry or _contains_lines(lines, [entry]):
        return False

    if not _insert_at_marker(lines, marker, [entry]):
        tree = ast.parse("\n".join(lines))
        assign = _list_assignment(tree, variable)
        if assign is None or _list_contains(assign, entry):
            return False
        _add_list_item(lines, assign, entry)

    _write_lines(path, lines, newline)
    return True


def insert_statement(path: Path, lines: Sequence[str], *, marker: str) -> bool:
    """Insert a (possibly multi-line) statement before ``marker`` or at the end.

    Without markers the statement is appended after the last top-level
    statement, separated by the blank lines ruff expects (two after a class or
    function definition, one otherwise), and the file ends with exactly one
    newline.
    """
    block = [line.rstrip() for line in lines]
    meaningful = [line.strip() for line in block if line.strip()]
    file_lines, newline = _read_lines(path)
    if not meaningful or _contains_lines(file_lines, meaningful):
        return False

    if not _insert_at_marker(file_lines, marker, block):
        while file_lines and not file_lines[-1].strip():
            file_lines.pop()
        if file_lines:
            tree = ast.parse("\n".join(file_lines))
            gap = (
                2
                if tree.body
                and isinstance(
                    tree.body[-1], (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
                )
                else 1
            )
            file_lines.extend([""] * gap)
        file_lines.extend(block)

    _write_lines(path, file_lines, newline)
    return True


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


def _insert_block(lines: list[str], after_lineno: int, block: Sequence[str]) -> None:
    lines[after_lineno:after_lineno] = block


def _end_line(node: ast.stmt | ast.expr) -> int:
    end = node.end_lineno
    assert end is not None, "Parsed AST nodes have end positions"
    return end


def _char_offset(line: str, byte_offset: int | None) -> int:
    # AST column offsets count UTF-8 bytes, while ``str`` slicing counts characters.
    assert byte_offset is not None, "Parsed AST nodes have end positions"
    return len(line.encode("utf-8")[:byte_offset].decode("utf-8"))


def _before(line: str, byte_offset: int) -> str:
    return line[: _char_offset(line, byte_offset)]


def _after(line: str, byte_offset: int | None) -> str:
    return line[_char_offset(line, byte_offset) :]


def _insert_at_marker(lines: list[str], marker: str, block: Sequence[str]) -> bool:
    for index, text in enumerate(lines):
        if marker in text:
            indent = _leading_whitespace(text)
            head = f"{indent}{block[0].strip()}"
            rest = [f"{indent}{line}" if line.strip() else "" for line in block[1:]]
            lines[index:index] = [head, *rest]
            return True
    return False


def _contains_lines(lines: Sequence[str], entries: Sequence[str]) -> bool:
    existing = {line.strip() for line in lines}
    return all(entry in existing for entry in entries)


def _leading_whitespace(text: str) -> str:
    return text[: len(text) - len(text.lstrip())]


def _module_docstring(tree: ast.Module) -> ast.Expr | None:
    head = tree.body[0] if tree.body else None
    if (
        isinstance(head, ast.Expr)
        and isinstance(head.value, ast.Constant)
        and isinstance(head.value.value, str)
    ):
        return head
    return None


def _blanks_before(node: ast.stmt) -> int:
    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        return 2
    return 2 if getattr(node, "decorator_list", None) else 1


def _gap_after(tree: ast.Module, after_lineno: int) -> list[str]:
    for node in tree.body:
        if node.lineno > after_lineno:
            return [""] * _blanks_before(node)
    return []


def _top_level_class(tree: ast.Module, class_name: str, path: Path) -> ast.ClassDef:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return node
    raise PyArchError(f"Class {class_name!r} was not found in {path}")


def _list_assignment(tree: ast.Module, variable: str) -> ast.stmt | None:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets: list[ast.expr] = list(node.targets)
            value = node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
            value = node.value
        else:
            continue
        if any(isinstance(t, ast.Name) and t.id == variable for t in targets):
            return node if isinstance(value, ast.List) else None
    return None


def _list_contains(assign: ast.stmt, entry: str) -> bool:
    assert isinstance(assign, (ast.Assign, ast.AnnAssign))
    list_node = assign.value
    assert isinstance(list_node, ast.List)
    try:
        wanted = ast.literal_eval(entry.rstrip(",").strip())
    except (ValueError, SyntaxError):
        return False
    return any(
        isinstance(element, ast.Constant) and element.value == wanted
        for element in list_node.elts
    )


def _add_list_item(lines: list[str], assign: ast.stmt, entry: str) -> None:
    assert isinstance(assign, (ast.Assign, ast.AnnAssign))
    list_node = assign.value
    assert isinstance(list_node, ast.List)
    element = entry if entry.endswith(",") else f"{entry},"

    list_end = _end_line(list_node)
    last = list_node.elts[-1] if list_node.elts else None
    end = _end_line(last) if last is not None else 0
    if list_node.lineno == list_end or end >= list_end:
        _explode_list(lines, assign, list_node, element)
    elif last is not None:
        if _needs_comma(lines, last, list_node):
            text = lines[end - 1]
            cut = _char_offset(text, last.end_col_offset)
            lines[end - 1] = f"{text[:cut]},{text[cut:]}"
        indent = _leading_whitespace(lines[end - 1])
        _insert_block(lines, end, [f"{indent}{element}"])
    else:
        indent = _leading_whitespace(lines[list_node.lineno - 1]) + "    "
        _insert_block(lines, list_node.lineno, [f"{indent}{element}"])


def _needs_comma(lines: Sequence[str], last: ast.expr, list_node: ast.List) -> bool:
    # Between the final element and the closing bracket only whitespace,
    # commas and comments can appear; without a comma the new item would
    # silently concatenate with the last string element.
    end = _end_line(last)
    segment = [_after(lines[end - 1], last.end_col_offset)]
    segment.extend(lines[end : _end_line(list_node) - 1])
    code = "".join(text.split("#", 1)[0] for text in segment)
    return "," not in code


def _explode_list(
    lines: list[str],
    assign: ast.Assign | ast.AnnAssign,
    list_node: ast.List,
    element: str,
) -> None:
    source = "\n".join(lines)
    first = lines[assign.lineno - 1]
    bracket_line = lines[_end_line(list_node) - 1]
    suffix = _after(bracket_line, list_node.end_col_offset)
    indent = _leading_whitespace(first)
    item_indent = f"{indent}    "

    items: list[str] = []
    for element_node in list_node.elts:
        text = ast.get_source_segment(source, element_node)
        if text is None:  # pragma: no cover - positional data is always present
            continue
        items.append(f"{text.strip()},")
    items.append(element)

    lines[assign.lineno - 1 : _end_line(assign)] = [
        f"{_before(first, list_node.col_offset)}[",
        *(f"{item_indent}{item}" for item in items),
        f"{indent}]{suffix}",
    ]
