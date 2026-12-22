"""Journal of project writes, so a failed command can undo exactly what it did.

Every low-level writer calls :func:`record_write` / :func:`record_mkdir` before
touching the disk.  Inside :func:`project_changes` those calls fill a
:class:`ChangeJournal`; if the block raises, the journal restores every written
file and removes every directory the block created.  Outside a journal the
hooks do nothing.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

_active_journal: ContextVar["ChangeJournal | None"] = ContextVar(
    "active_journal", default=None
)


class ChangeJournal:
    """Original state of every path written and every directory created."""

    def __init__(self) -> None:
        # path -> original bytes, or None when the file did not exist.
        self._snapshots: dict[Path, bytes | None] = {}
        self._created_directories: dict[Path, None] = {}

    def record_write(self, path: Path) -> None:
        path = path.absolute()
        if path in self._snapshots:
            return
        self._snapshots[path] = path.read_bytes() if path.is_file() else None

    def record_mkdir(self, path: Path) -> None:
        missing: list[Path] = []
        current = path.absolute()
        while not current.exists():
            missing.append(current)
            if current.parent == current:
                break
            current = current.parent
        for directory in missing:
            self._created_directories.setdefault(directory)

    def rollback(self, error: BaseException) -> None:
        """Undo recorded changes; failures are attached to ``error`` as notes."""

        for file_path, content in reversed(self._snapshots.items()):
            try:
                _restore_file(file_path, content)
            except OSError as restore_error:
                error.add_note(f"Could not restore {file_path}: {restore_error}")

        for directory in sorted(
            self._created_directories, key=lambda path: len(path.parts), reverse=True
        ):
            try:
                directory.rmdir()
            except FileNotFoundError:
                pass
            except OSError as remove_error:
                error.add_note(f"Could not remove {directory}: {remove_error}")


@contextmanager
def project_changes() -> Iterator[ChangeJournal]:
    """Undo every file write and directory creation made inside the block if it raises."""

    outer = _active_journal.get()
    if outer is not None:
        yield outer
        return

    journal = ChangeJournal()
    token = _active_journal.set(journal)
    try:
        yield journal
    except BaseException as error:
        journal.rollback(error)
        raise
    finally:
        _active_journal.reset(token)


def record_write(path: Path) -> None:
    """Snapshot ``path`` (bytes or 'absent') before its first write in the active journal; no-op without one."""

    journal = _active_journal.get()
    if journal is not None:
        journal.record_write(path)


def record_mkdir(path: Path) -> None:
    """Remember the directories of ``path`` that do not exist yet, so rollback removes them."""

    journal = _active_journal.get()
    if journal is not None:
        journal.record_mkdir(path)


def _restore_file(file_path: Path, content: bytes | None) -> None:
    """Bring ``file_path`` back to its snapshot, touching it only if it changed."""

    if content is None:
        file_path.unlink(missing_ok=True)
        return
    if file_path.is_file() and file_path.read_bytes() == content:
        return
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(content)
