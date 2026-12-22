import difflib
import os
import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from tempfile import TemporaryDirectory

from pyarch.config.manifest import find_project_root
from pyarch.errors import PyArchError
from pyarch.generators.common.commands import record_commands

IGNORED_NAMES = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
    }
)
TRANSLATED_ERRORS = (PyArchError, OSError)


class ChangeKind(StrEnum):
    CREATE = "create"
    MODIFY = "modify"
    DELETE = "delete"


@dataclass(frozen=True)
class FileChange:
    kind: ChangeKind
    path: Path
    before: bytes | None
    after: bytes | None

    def unified_diff(self) -> str | None:
        try:
            before = (self.before or b"").decode("utf-8").splitlines(keepends=True)
            after = (self.after or b"").decode("utf-8").splitlines(keepends=True)
        except UnicodeDecodeError:
            return None

        name = self.path.as_posix()
        return "".join(
            difflib.unified_diff(
                before,
                after,
                fromfile="/dev/null" if self.before is None else f"a/{name}",
                tofile="/dev/null" if self.after is None else f"b/{name}",
            )
        )


@dataclass(frozen=True)
class DryRunReport:
    project_root: Path
    changes: tuple[FileChange, ...]
    commands: tuple[tuple[str, ...], ...]


def dry_run(
    action: Callable[[Path], object],
    start: Path | None = None,
) -> DryRunReport:
    """Run a generation action on a throwaway copy of the project and diff it."""

    project_root = find_project_root(start)

    with TemporaryDirectory(prefix="pyarch-dry-run-") as temporary_dir:
        sandbox = Path(temporary_dir).resolve() / project_root.name
        shutil.copytree(project_root, sandbox, symlinks=True, ignore=_ignore_names)

        try:
            with record_commands() as commands:
                action(sandbox)
        except TRANSLATED_ERRORS as error:
            sandbox_path, real_path = str(sandbox), str(project_root)
            translated = type(error)(str(error).replace(sandbox_path, real_path))
            for note in getattr(error, "__notes__", ()):
                translated.add_note(note.replace(sandbox_path, real_path))
            raise translated from None

        changes = _diff_trees(_snapshot(project_root), _snapshot(sandbox))

    return DryRunReport(
        project_root=project_root,
        changes=changes,
        commands=tuple(commands),
    )


def _ignore_names(directory: str, names: Iterable[str]) -> set[str]:
    return {name for name in names if name in IGNORED_NAMES}


def _snapshot(root: Path) -> dict[Path, bytes]:
    files: dict[Path, bytes] = {}
    for directory, dir_names, file_names in os.walk(root):
        dir_names[:] = sorted(name for name in dir_names if name not in IGNORED_NAMES)
        for file_name in file_names:
            file_path = Path(directory) / file_name
            files[file_path.relative_to(root)] = file_path.read_bytes()
    return files


def _diff_trees(
    before: dict[Path, bytes], after: dict[Path, bytes]
) -> tuple[FileChange, ...]:
    changes: list[FileChange] = []
    for path in sorted(before.keys() | after.keys()):
        old = before.get(path)
        new = after.get(path)
        if old == new:
            continue
        if old is None:
            kind = ChangeKind.CREATE
        elif new is None:
            kind = ChangeKind.DELETE
        else:
            kind = ChangeKind.MODIFY
        changes.append(FileChange(kind=kind, path=path, before=old, after=new))
    return tuple(changes)
