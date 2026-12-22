from pathlib import Path

import pytest

from pyarch.generators.common.changes import (
    project_changes,
    record_mkdir,
    record_write,
)
from pyarch.generators.common.filesystem import (
    append_text_once,
    create_empty_dir,
    create_empty_file,
    create_module_path,
    init_py_module,
    write_text_file,
)


def test_restores_modified_file_and_deletes_created_file(tmp_path: Path) -> None:
    existing = tmp_path / "existing.txt"
    existing.write_text("before", encoding="utf-8")
    created = tmp_path / "created.txt"

    with pytest.raises(RuntimeError, match="boom"), project_changes():
        record_write(existing)
        existing.write_text("after", encoding="utf-8")
        record_write(created)
        created.write_text("new", encoding="utf-8")
        raise RuntimeError("boom")

    assert existing.read_text(encoding="utf-8") == "before"
    assert not created.exists()


def test_first_snapshot_wins(tmp_path: Path) -> None:
    file = tmp_path / "file.txt"
    file.write_text("original", encoding="utf-8")

    with pytest.raises(RuntimeError), project_changes():
        record_write(file)
        file.write_text("first", encoding="utf-8")
        record_write(file)
        file.write_text("second", encoding="utf-8")
        raise RuntimeError

    assert file.read_text(encoding="utf-8") == "original"


def test_removes_created_nested_directories_but_keeps_existing(
    tmp_path: Path,
) -> None:
    existing = tmp_path / "existing"
    existing.mkdir()
    created_file = existing / "a" / "b" / "c" / "new.txt"

    with pytest.raises(RuntimeError), project_changes():
        write_text_file(created_file, "new")
        raise RuntimeError

    assert existing.is_dir()
    assert not (existing / "a").exists()


def test_keeps_non_empty_created_directory_and_notes_it(tmp_path: Path) -> None:
    created = tmp_path / "created"

    with pytest.raises(RuntimeError, match="boom") as raised, project_changes():
        record_mkdir(created)
        created.mkdir()
        (created / "foreign.txt").write_text("not ours", encoding="utf-8")
        raise RuntimeError("boom")

    assert (created / "foreign.txt").is_file()
    [note] = raised.value.__notes__
    assert note.startswith(f"Could not remove {created}")


def test_success_keeps_all_changes(tmp_path: Path) -> None:
    file = tmp_path / "dir" / "file.txt"

    with project_changes():
        write_text_file(file, "kept")

    assert file.read_text(encoding="utf-8") == "kept"


def test_nested_journals_join_the_outer_one(tmp_path: Path) -> None:
    outer_file = tmp_path / "outer.txt"
    inner_file = tmp_path / "inner.txt"
    outer_file.write_text("before", encoding="utf-8")
    inner_file.write_text("before", encoding="utf-8")

    with pytest.raises(RuntimeError, match="late"), project_changes() as outer:
        write_text_file(outer_file, "after")
        with project_changes() as inner:
            assert inner is outer
            write_text_file(inner_file, "after")
        # The inner block ended cleanly, so only the outer block rolls back.
        assert inner_file.read_text(encoding="utf-8") == "after"
        raise RuntimeError("late")

    assert outer_file.read_text(encoding="utf-8") == "before"
    assert inner_file.read_text(encoding="utf-8") == "before"


def test_inner_failure_rolls_back_once_when_caught_by_outer_caller(
    tmp_path: Path,
) -> None:
    file = tmp_path / "file.txt"
    file.write_text("before", encoding="utf-8")

    with (
        pytest.raises(RuntimeError, match="inner") as raised,
        project_changes(),
        project_changes(),
    ):
        write_text_file(file, "after")
        raise RuntimeError("inner")

    assert file.read_text(encoding="utf-8") == "before"
    assert not hasattr(raised.value, "__notes__")


def test_unchanged_file_is_not_rewritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unchanged = tmp_path / "unchanged.txt"
    unchanged.write_text("same", encoding="utf-8")
    written: list[Path] = []
    original_write_bytes = Path.write_bytes

    def tracking_write_bytes(self: Path, data: bytes) -> int:
        written.append(self)
        return original_write_bytes(self, data)

    with pytest.raises(RuntimeError), project_changes():
        record_write(unchanged)
        monkeypatch.setattr(Path, "write_bytes", tracking_write_bytes)
        raise RuntimeError

    assert written == []


def test_restore_failure_adds_note_and_keeps_original_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("before", encoding="utf-8")
    other = tmp_path / "other.txt"
    other.write_text("before", encoding="utf-8")
    original_write_bytes = Path.write_bytes

    def failing_write_bytes(self: Path, data: bytes) -> int:
        if self.name == "changed.txt":
            raise PermissionError("locked")
        return original_write_bytes(self, data)

    with (
        pytest.raises(RuntimeError, match="generation failed") as raised,
        project_changes(),
    ):
        write_text_file(changed, "after")
        write_text_file(other, "after")
        monkeypatch.setattr(Path, "write_bytes", failing_write_bytes)
        raise RuntimeError("generation failed")

    monkeypatch.setattr(Path, "write_bytes", original_write_bytes)
    assert raised.value.__notes__ == [f"Could not restore {changed.absolute()}: locked"]
    # The other file is still restored despite the failure.
    assert other.read_text(encoding="utf-8") == "before"


def test_hooks_are_noops_outside_a_journal(tmp_path: Path) -> None:
    file = tmp_path / "dir" / "file.txt"

    record_mkdir(file.parent)
    record_write(file)

    assert not file.parent.exists()


def test_journal_ends_with_its_block(tmp_path: Path) -> None:
    file = tmp_path / "file.txt"
    file.write_text("before", encoding="utf-8")

    with project_changes():
        pass
    with pytest.raises(RuntimeError), project_changes():
        raise RuntimeError
    # Writes after a finished block are not part of any journal.
    record_write(file)
    file.write_text("after", encoding="utf-8")

    assert file.read_text(encoding="utf-8") == "after"


def test_filesystem_helpers_are_journaled(tmp_path: Path) -> None:
    notes = tmp_path / "notes.txt"
    notes.write_text("before\n", encoding="utf-8")
    existing_init = tmp_path / "pkg" / "__init__.py"
    existing_init.parent.mkdir()
    existing_init.write_text("# keep\n", encoding="utf-8")

    with pytest.raises(RuntimeError), project_changes():
        append_text_once(notes, "# marker", "# marker\n")
        append_text_once(tmp_path / "fresh" / ".env", "KEY", "KEY=1\n")
        create_empty_dir(tmp_path / "empty" / "nested")
        create_empty_file(tmp_path / "files" / "a" / "marker")
        init_py_module(tmp_path / "pkg")
        create_module_path(tmp_path / "mod" / "sub")
        raise RuntimeError

    assert notes.read_text(encoding="utf-8") == "before\n"
    assert existing_init.read_text(encoding="utf-8") == "# keep\n"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["notes.txt", "pkg"]
