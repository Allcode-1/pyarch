from pathlib import Path

from pyarch.config.models import ProjectPaths
from pyarch.errors import PyArchError
from pyarch.generators.common.changes import record_mkdir, record_write

DEFAULT_PROJECT_PATHS = ProjectPaths()


def create_empty_dir(directory: Path) -> Path:
    record_mkdir(directory)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def create_empty_file(file: Path) -> Path:
    record_mkdir(file.parent)
    record_write(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.touch(exist_ok=True)
    return file


def init_py_module(directory: Path) -> Path:
    init = directory / "__init__.py"
    record_mkdir(directory)
    record_write(init)
    directory.mkdir(parents=True, exist_ok=True)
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


def write_text_file(file_path: Path, content: str) -> Path:
    """Write UTF-8 ``content``, creating parent directories; journaled for rollback."""

    record_mkdir(file_path.parent)
    record_write(file_path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(content, encoding="utf-8")
    return file_path


def append_text_once(file_path: Path, marker: str, text: str) -> bool:
    content = read_utf8(file_path).replace("\r\n", "\n") if file_path.exists() else ""

    if marker in content:
        return False

    separator = "" if not content or content.endswith("\n") else "\n"
    write_text_file(file_path, f"{content}{separator}{text}")
    return True
