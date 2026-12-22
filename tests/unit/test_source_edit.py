import ast
import subprocess
import sys
from pathlib import Path

import pytest

from pyarch.errors import PyArchError
from pyarch.generators.common.source_edit import (
    insert_class_body_line,
    insert_import,
    insert_list_item,
    insert_statement,
)

# PyArch 0.2.1 rendered core/config.py without any markers.
LEGACY_CORE_CONFIG = """from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


class PaginationSettings(BaseModel):
    default_limit: int = 50
    max_limit: int = 100


class Settings(BaseSettings):
    database_url: str
    pagination: PaginationSettings = PaginationSettings()

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
    )


settings = Settings()  # type: ignore[call-arg]
"""


@pytest.fixture()
def file(tmp_path: Path) -> Path:
    return tmp_path / "target.py"


def assert_parses(path: Path) -> None:
    ast.parse(path.read_text(encoding="utf-8"))


def assert_ruff_formatted(source: str) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "format",
            "--check",
            "--stdin-filename",
            "target.py",
            "-",
        ],
        input=source,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# --- insert_import -----------------------------------------------------------


def test_insert_import_uses_marker(file: Path) -> None:
    file.write_text(
        "from pydantic import BaseModel\n"
        "\n"
        "# pyarch:settings-imports\n"
        "\n"
        "\n"
        "class Settings:\n"
        "    pass\n",
        encoding="utf-8",
    )

    assert (
        insert_import(
            file,
            "from app.auth.config import AuthJWTSettings",
            marker="# pyarch:settings-imports",
        )
        is True
    )
    assert (
        file.read_text(encoding="utf-8") == "from pydantic import BaseModel\n"
        "\n"
        "from app.auth.config import AuthJWTSettings\n"
        "# pyarch:settings-imports\n"
        "\n"
        "\n"
        "class Settings:\n"
        "    pass\n"
    )
    assert (
        insert_import(
            file,
            "from app.auth.config import AuthJWTSettings",
            marker="# pyarch:settings-imports",
        )
        is False
    )


def test_insert_import_falls_back_after_last_import(file: Path) -> None:
    file.write_text(LEGACY_CORE_CONFIG, encoding="utf-8")

    assert (
        insert_import(
            file,
            "from app.auth.config import AuthJWTSettings",
            marker="# pyarch:settings-imports",
        )
        is True
    )
    lines = file.read_text(encoding="utf-8").splitlines()
    assert lines[:3] == [
        "from pydantic import BaseModel",
        "from pydantic_settings import BaseSettings, SettingsConfigDict",
        "from app.auth.config import AuthJWTSettings",
    ]
    assert_parses(file)
    assert_ruff_formatted(file.read_text(encoding="utf-8"))


def test_insert_import_with_multiline_import_block(file: Path) -> None:
    file.write_text(
        "from app.repositories.notes import (\n"
        "    NoteRepository,\n"
        "    read_note,\n"
        ")\n"
        "\n"
        "\n"
        "def build() -> None:\n"
        "    pass\n",
        encoding="utf-8",
    )

    assert insert_import(file, "from x import y", marker="# none") is True
    assert file.read_text(encoding="utf-8") == (
        "from app.repositories.notes import (\n"
        "    NoteRepository,\n"
        "    read_note,\n"
        ")\n"
        "from x import y\n"
        "\n"
        "\n"
        "def build() -> None:\n"
        "    pass\n"
    )
    assert_ruff_formatted(file.read_text(encoding="utf-8"))


def test_insert_import_after_module_docstring(file: Path) -> None:
    file.write_text('"""Config."""\n\n\nclass Settings:\n    pass\n', encoding="utf-8")

    assert insert_import(file, "from x import y", marker="# none") is True
    assert file.read_text(encoding="utf-8") == (
        '"""Config."""\n\nfrom x import y\n\n\nclass Settings:\n    pass\n'
    )
    assert_ruff_formatted(file.read_text(encoding="utf-8"))


def test_insert_import_into_empty_file(file: Path) -> None:
    file.write_text("", encoding="utf-8")

    assert insert_import(file, "from x import y", marker="# none") is True
    assert file.read_text(encoding="utf-8") == "from x import y\n"


# --- insert_class_body_line --------------------------------------------------


def test_insert_class_body_line_uses_marker(file: Path) -> None:
    file.write_text(
        "class Settings(BaseSettings):\n"
        "    database_url: str\n"
        "    # pyarch:settings-fields\n",
        encoding="utf-8",
    )

    assert (
        insert_class_body_line(
            file,
            "auth_jwt: AuthJWTSettings = AuthJWTSettings()",
            class_name="Settings",
            marker="    # pyarch:settings-fields",
        )
        is True
    )
    assert file.read_text(encoding="utf-8") == (
        "class Settings(BaseSettings):\n"
        "    database_url: str\n"
        "    auth_jwt: AuthJWTSettings = AuthJWTSettings()\n"
        "    # pyarch:settings-fields\n"
    )
    assert (
        insert_class_body_line(
            file,
            "auth_jwt: AuthJWTSettings = AuthJWTSettings()",
            class_name="Settings",
            marker="    # pyarch:settings-fields",
        )
        is False
    )


def test_insert_class_body_line_appends_after_last_statement(file: Path) -> None:
    file.write_text(LEGACY_CORE_CONFIG, encoding="utf-8")

    assert (
        insert_class_body_line(
            file,
            "auth_jwt: AuthJWTSettings = AuthJWTSettings()",
            class_name="Settings",
            marker="# pyarch:settings-fields",
        )
        is True
    )
    text = file.read_text(encoding="utf-8")
    assert (
        "    model_config = SettingsConfigDict(\n"
        '        env_file=".env",\n'
        '        env_file_encoding="utf-8",\n'
        '        env_nested_delimiter="__",\n'
        '        extra="ignore",\n'
        "    )\n"
        "    auth_jwt: AuthJWTSettings = AuthJWTSettings()\n"
    ) in text
    assert_parses(file)
    assert_ruff_formatted(text)


def test_insert_class_body_line_adds_gap_after_method(file: Path) -> None:
    file.write_text(
        "class Settings(BaseSettings):\n"
        "    database_url: str\n"
        "\n"
        "    def resolve(self) -> None:\n"
        "        pass\n"
        "\n"
        "\n"
        "settings = Settings()\n",
        encoding="utf-8",
    )

    assert (
        insert_class_body_line(
            file,
            "auth_jwt: AuthJWTSettings = AuthJWTSettings()",
            class_name="Settings",
            marker="# none",
        )
        is True
    )
    assert file.read_text(encoding="utf-8") == (
        "class Settings(BaseSettings):\n"
        "    database_url: str\n"
        "\n"
        "    def resolve(self) -> None:\n"
        "        pass\n"
        "\n"
        "    auth_jwt: AuthJWTSettings = AuthJWTSettings()\n"
        "\n"
        "\n"
        "settings = Settings()\n"
    )
    assert_ruff_formatted(file.read_text(encoding="utf-8"))


def test_insert_class_body_line_requires_existing_class(file: Path) -> None:
    file.write_text("x = 1\n", encoding="utf-8")

    with pytest.raises(PyArchError, match="Class 'Settings' was not found"):
        insert_class_body_line(
            file,
            "auth_jwt: int = 1",
            class_name="Settings",
            marker="# none",
        )


def test_insert_class_body_line_rejects_single_line_body(file: Path) -> None:
    file.write_text("class Settings: pass\n", encoding="utf-8")

    with pytest.raises(PyArchError, match="single-line body"):
        insert_class_body_line(
            file,
            "auth_jwt: int = 1",
            class_name="Settings",
            marker="# none",
        )


# --- insert_list_item --------------------------------------------------------


def test_insert_list_item_uses_marker(file: Path) -> None:
    file.write_text(
        "# pyarch:model-imports\n\n__all__ = [\n    # pyarch:model-exports\n]\n",
        encoding="utf-8",
    )

    assert (
        insert_list_item(
            file, '"User",', variable="__all__", marker="    # pyarch:model-exports"
        )
        is True
    )
    assert file.read_text(encoding="utf-8") == (
        "# pyarch:model-imports\n"
        "\n"
        "__all__ = [\n"
        '    "User",\n'
        "    # pyarch:model-exports\n"
        "]\n"
    )
    assert (
        insert_list_item(
            file, '"User",', variable="__all__", marker="    # pyarch:model-exports"
        )
        is False
    )


def test_insert_list_item_appends_to_multiline_list(file: Path) -> None:
    file.write_text('__all__ = [\n    "User",\n]\n', encoding="utf-8")

    assert (
        insert_list_item(file, '"Note",', variable="__all__", marker="# none") is True
    )
    assert (
        file.read_text(encoding="utf-8") == '__all__ = [\n    "User",\n    "Note",\n]\n'
    )
    assert (
        insert_list_item(file, '"Note",', variable="__all__", marker="# none") is False
    )
    assert_ruff_formatted(file.read_text(encoding="utf-8"))


def test_insert_list_item_completes_missing_trailing_comma(file: Path) -> None:
    file.write_text(
        '__all__ = [\n    "User"  # exported\n]\n',
        encoding="utf-8",
    )

    assert (
        insert_list_item(file, '"Note",', variable="__all__", marker="# none") is True
    )
    lines = file.read_text(encoding="utf-8").splitlines()
    assert lines[1] == '    "User",  # exported'
    assert lines[2] == '    "Note",'
    assert_ruff_formatted(file.read_text(encoding="utf-8"))


def test_insert_list_item_into_empty_multiline_list(file: Path) -> None:
    file.write_text("__all__ = [\n]\n", encoding="utf-8")

    assert (
        insert_list_item(file, '"User",', variable="__all__", marker="# none") is True
    )
    assert file.read_text(encoding="utf-8") == '__all__ = [\n    "User",\n]\n'
    assert_ruff_formatted(file.read_text(encoding="utf-8"))


def test_insert_list_item_explodes_single_line_list(file: Path) -> None:
    file.write_text(
        'from app.models.user import User\n\n__all__ = ["User"]\n', encoding="utf-8"
    )

    assert (
        insert_list_item(file, '"Note",', variable="__all__", marker="# none") is True
    )
    assert file.read_text(encoding="utf-8") == (
        'from app.models.user import User\n\n__all__ = [\n    "User",\n    "Note",\n]\n'
    )
    assert (
        insert_list_item(file, '"Note",', variable="__all__", marker="# none") is False
    )
    assert_ruff_formatted(file.read_text(encoding="utf-8"))


def test_insert_list_item_handles_non_ascii_before_multiline_target(
    file: Path,
) -> None:
    file.write_text(
        '__all__ = [\n    "Пользователь"  # экспорт\n]\n',
        encoding="utf-8",
    )

    assert (
        insert_list_item(file, '"Note",', variable="__all__", marker="# none") is True
    )
    assert file.read_text(encoding="utf-8") == (
        '__all__ = [\n    "Пользователь",  # экспорт\n    "Note",\n]\n'
    )
    assert_parses(file)


def test_insert_list_item_handles_non_ascii_before_single_line_target(
    file: Path,
) -> None:
    file.write_text('__all__ = ["Юзер", "Ё"]  # список\n', encoding="utf-8")

    assert (
        insert_list_item(file, '"Note",', variable="__all__", marker="# none") is True
    )
    assert file.read_text(encoding="utf-8") == (
        '__all__ = [\n    "Юзер",\n    "Ё",\n    "Note",\n]  # список\n'
    )
    assert_parses(file)


def test_insert_list_item_keeps_single_line_list_without_items(file: Path) -> None:
    file.write_text("__all__ = []\n", encoding="utf-8")

    assert insert_list_item(file, "User", variable="__all__", marker="# none") is True
    assert file.read_text(encoding="utf-8") == "__all__ = [\n    User,\n]\n"


def test_insert_list_item_detects_existing_string_item(file: Path) -> None:
    file.write_text("__all__ = ['User']\n", encoding="utf-8")

    assert (
        insert_list_item(file, '"User",', variable="__all__", marker="# none") is False
    )
    assert file.read_text(encoding="utf-8") == "__all__ = ['User']\n"


def test_insert_list_item_without_variable_is_noop(file: Path) -> None:
    file.write_text("x: list[str] = ['a']\n", encoding="utf-8")

    assert (
        insert_list_item(file, '"User",', variable="__all__", marker="# none") is False
    )
    assert file.read_text(encoding="utf-8") == "x: list[str] = ['a']\n"


# --- insert_statement --------------------------------------------------------


def test_insert_statement_uses_marker(file: Path) -> None:
    file.write_text(
        "v1_router = APIRouter(prefix='/api/v1')\n\n# pyarch:router-includes\n",
        encoding="utf-8",
    )

    assert (
        insert_statement(
            file,
            ["v1_router.include_router(auth_router)"],
            marker="# pyarch:router-includes",
        )
        is True
    )
    assert file.read_text(encoding="utf-8") == (
        "v1_router = APIRouter(prefix='/api/v1')\n"
        "\n"
        "v1_router.include_router(auth_router)\n"
        "# pyarch:router-includes\n"
    )
    assert (
        insert_statement(
            file,
            ["v1_router.include_router(auth_router)"],
            marker="# pyarch:router-includes",
        )
        is False
    )


def test_insert_statement_appends_multiline_block_at_end(file: Path) -> None:
    file.write_text(
        'from fastapi import APIRouter\n\nv1_router = APIRouter(prefix="/api/v1")',
        encoding="utf-8",
    )

    assert (
        insert_statement(
            file,
            (
                "v1_router.include_router(",
                "    tasks.router,",
                '    prefix="/tasks",',
                '    tags=["tasks"],',
                ")",
            ),
            marker="# pyarch:router-includes",
        )
        is True
    )
    assert file.read_text(encoding="utf-8") == (
        "from fastapi import APIRouter\n"
        "\n"
        'v1_router = APIRouter(prefix="/api/v1")\n'
        "\n"
        "v1_router.include_router(\n"
        "    tasks.router,\n"
        '    prefix="/tasks",\n'
        '    tags=["tasks"],\n'
        ")\n"
    )
    assert (
        insert_statement(
            file,
            (
                "v1_router.include_router(",
                "    tasks.router,",
                '    prefix="/tasks",',
                '    tags=["tasks"],',
                ")",
            ),
            marker="# pyarch:router-includes",
        )
        is False
    )
    assert_parses(file)
    assert_ruff_formatted(file.read_text(encoding="utf-8"))


def test_insert_statement_after_class_uses_two_blank_lines(file: Path) -> None:
    file.write_text("v1_router = None\n\n\nclass Marker:\n    pass\n", encoding="utf-8")

    assert insert_statement(file, ["v1_router = 1"], marker="# none") is True
    assert file.read_text(encoding="utf-8") == (
        "v1_router = None\n\n\nclass Marker:\n    pass\n\n\nv1_router = 1\n"
    )
    assert_ruff_formatted(file.read_text(encoding="utf-8"))


# --- newline handling --------------------------------------------------------


def test_helpers_preserve_crlf_newlines(tmp_path: Path) -> None:
    crlf = tmp_path / "crlf.py"
    crlf.write_bytes(b"__all__ = [\r\n]\r\n")

    assert (
        insert_list_item(crlf, '"User",', variable="__all__", marker="# none") is True
    )
    assert crlf.read_bytes() == b'__all__ = [\r\n    "User",\r\n]\r\n'

    lf = tmp_path / "lf.py"
    lf.write_bytes(b"__all__ = [\n]\n")
    assert insert_list_item(lf, '"User",', variable="__all__", marker="# none") is True
    assert lf.read_bytes() == b'__all__ = [\n    "User",\n]\n'


# --- the 0.2.1 config.py end to end -----------------------------------------


def test_legacy_core_config_gets_auth_settings_registered(file: Path) -> None:
    file.write_text(LEGACY_CORE_CONFIG, encoding="utf-8")

    assert (
        insert_import(
            file,
            "from app.auth.config import AuthJWTSettings",
            marker="# pyarch:settings-imports",
        )
        is True
    )
    assert (
        insert_class_body_line(
            file,
            "auth_jwt: AuthJWTSettings = AuthJWTSettings()",
            class_name="Settings",
            marker="# pyarch:settings-fields",
        )
        is True
    )

    text = file.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[2] == "from app.auth.config import AuthJWTSettings"
    field_index = lines.index("    auth_jwt: AuthJWTSettings = AuthJWTSettings()")
    config_index = lines.index("settings = Settings()  # type: ignore[call-arg]")
    assert lines[field_index - 1] == "    )"
    assert field_index < config_index
    assert_parses(file)
    assert_ruff_formatted(text)
