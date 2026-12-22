from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pyarch.config.models import ProjectPaths
from pyarch.errors import PyArchError

DEFAULT_PROJECT_PATHS = ProjectPaths()


def create_empty_dir(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def create_empty_file(file: Path) -> Path:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.touch(exist_ok=True)
    return file


def init_py_module(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    init = directory / "__init__.py"
    init.touch(exist_ok=True)
    return init


def create_module_path(directory: Path) -> Path:
    create_empty_dir(directory)
    init_py_module(directory)
    return directory


def read_utf8(file_path: Path) -> str:
    """Read ``file_path`` as UTF-8 without translating line endings."""

    try:
        return file_path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise PyArchError(f"{file_path} is not valid UTF-8 text: {error}") from error


def append_text_once(file_path: Path, marker: str, text: str) -> bool:
    content = read_utf8(file_path).replace("\r\n", "\n") if file_path.exists() else ""

    if marker in content:
        return False

    separator = "" if not content or content.endswith("\n") else "\n"
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(f"{content}{separator}{text}", encoding="utf-8")
    return True


@contextmanager
def rollback_file_changes(
    files: tuple[Path, ...],
    directories: tuple[Path, ...] = (),
) -> Iterator[None]:
    """Restore tracked files if a generation step fails."""

    snapshots = {
        file_path: file_path.read_bytes() if file_path.is_file() else None
        for file_path in files
    }
    created_directories = tuple(
        directory for directory in directories if not directory.exists()
    )

    try:
        yield
    except BaseException as error:
        for file_path, content in snapshots.items():
            try:
                _restore_file(file_path, content)
            except OSError as restore_error:
                error.add_note(f"Could not restore {file_path}: {restore_error}")

        for directory in sorted(
            created_directories, key=lambda path: len(path.parts), reverse=True
        ):
            try:
                directory.rmdir()
            except OSError:
                pass

        raise


def _restore_file(file_path: Path, content: bytes | None) -> None:
    """Bring ``file_path`` back to its snapshot, touching it only if it changed."""

    if content is None:
        file_path.unlink(missing_ok=True)
        return
    if file_path.is_file() and file_path.read_bytes() == content:
        return
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(content)
