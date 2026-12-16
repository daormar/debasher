import io

import pytest

# The router under test imports fastapi, which the system Python used by
# `make check` may not have (the API's own requirements live in the
# project's virtualenv, see api/README.md). Skip this module in that case
# instead of failing the collection of the whole test directory.
pytest.importorskip("fastapi")

from fastapi import HTTPException, UploadFile  # noqa: E402

from api import persistence, run_guard  # noqa: E402
from api.file_inspection import MAX_INSPECT_LINES  # noqa: E402
from api.routers.program_files import (  # noqa: E402
    DeleteRequest,
    FileContentRequest,
    FileTreeRequest,
    MoveRequest,
    WriteContentRequest,
    delete_entry,
    get_file_content,
    get_file_tree,
    get_file_version,
    move_entry,
    upload_files,
    write_file_content,
)


def _write(home, path, content, create=False, expected_version=None):
    return write_file_content(
        WriteContentRequest(
            homeDir=str(home), programName="prog", path=path, content=content, create=create,
            expectedVersion=expected_version,
        )
    )


def _version(home, path):
    return get_file_version(FileContentRequest(homeDir=str(home), path=path)).version


def _refused(home, path, create=False):
    with pytest.raises(HTTPException) as excinfo:
        _write(home, path, "x", create)
    return excinfo.value.status_code


def test_without_create_only_an_existing_file_is_written(tmp_path):
    (tmp_path / "notes.txt").write_text("old")

    _write(tmp_path, "notes.txt", "new")

    assert (tmp_path / "notes.txt").read_text() == "new"
    assert _refused(tmp_path, "missing.txt") == 404
    assert not (tmp_path / "missing.txt").exists()


def test_create_writes_a_new_file_with_the_directories_above_it(tmp_path):
    response = _write(tmp_path, "test/data/input.txt", "1 2 3\n", create=True)

    assert (tmp_path / "test" / "data" / "input.txt").read_text() == "1 2 3\n"
    assert [entry.name for entry in response.entries] == ["test"]


def test_create_replaces_a_file_that_exists(tmp_path):
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "greet.bats").write_text("old")

    _write(tmp_path, "test/greet.bats", "new", create=True)

    assert (tmp_path / "test" / "greet.bats").read_text() == "new"


@pytest.mark.parametrize("path", [".debasher/program.json", "test/.hidden", "__exec__/x", "../outside.txt"])
def test_create_keeps_the_guarantees_of_the_panel(tmp_path, path):
    assert _refused(tmp_path / "home", path, create=True) == 400
    assert not (tmp_path / "outside.txt").exists()


def test_create_never_writes_the_generated_script(tmp_path):
    assert _refused(tmp_path, "prog.sh", create=True) == 400
    assert not (tmp_path / "prog.sh").exists()


def test_a_directory_is_never_written(tmp_path):
    (tmp_path / "test").mkdir()

    assert _refused(tmp_path, "test", create=True) == 400


# --- deleting and moving ------------------------------------------------------


@pytest.fixture
def layout(tmp_path):
    """A home directory with a test file, a link to a directory inside it and
    a link to a directory outside it, which holds a file of its own."""
    home = tmp_path / "home"
    (home / "test" / "data").mkdir(parents=True)
    (home / "test" / "data" / "in.txt").write_text("data")
    (home / ".debasher").mkdir()
    (home / ".debasher" / "program.json").write_text("{}")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "victim.txt").write_text("not the program's")
    (home / "link_in").symlink_to("test/data")
    (home / "link_out").symlink_to(outside)
    return home, outside


def _delete(home, path):
    return delete_entry(DeleteRequest(homeDir=str(home), programName="prog", path=path))


def _move(home, src, dst):
    return move_entry(MoveRequest(homeDir=str(home), programName="prog", srcPath=src, dstPath=dst))


def _status(call):
    with pytest.raises(HTTPException) as excinfo:
        call()
    return excinfo.value.status_code


@pytest.mark.parametrize(
    "path",
    ["../outside/victim.txt", "link_out/victim.txt", ".debasher", ".debasher/program.json", ".", "test/..", ""],
)
def test_nothing_outside_the_home_directory_or_reserved_is_deleted(layout, path):
    home, outside = layout

    assert _status(lambda: _delete(home, path)) == 400

    assert (outside / "victim.txt").exists()
    assert (home / ".debasher" / "program.json").exists()
    assert (home / "test" / "data" / "in.txt").exists()


def test_an_absolute_path_is_never_deleted(layout):
    home, outside = layout

    assert _status(lambda: _delete(home, str(outside / "victim.txt"))) == 400
    assert (outside / "victim.txt").exists()


def test_deleting_a_link_removes_the_link_not_what_it_points_to(layout):
    home, outside = layout

    _delete(home, "link_in")
    _delete(home, "link_out")

    assert not (home / "link_in").is_symlink()
    assert not (home / "link_out").is_symlink()
    assert (home / "test" / "data" / "in.txt").read_text() == "data"
    assert (outside / "victim.txt").exists()


def test_a_link_that_points_nowhere_can_be_deleted(layout):
    home, _ = layout
    (home / "dangling").symlink_to("nowhere")

    _delete(home, "dangling")

    assert not (home / "dangling").is_symlink()


def test_a_directory_is_deleted_with_what_it_holds(layout):
    home, _ = layout

    _delete(home, "test")

    assert not (home / "test").exists()


@pytest.mark.parametrize(
    "src, dst",
    [
        ("test/data/in.txt", "../outside/stolen.txt"),
        ("../outside/victim.txt", "test/victim.txt"),
        ("link_out/victim.txt", "test/victim.txt"),
        ("test/data/in.txt", ".debasher/in.txt"),
        (".", "elsewhere"),
    ],
)
def test_nothing_is_moved_out_of_or_into_the_home_directory(layout, src, dst):
    home, outside = layout

    assert _status(lambda: _move(home, src, dst)) == 400

    assert sorted(p.name for p in outside.iterdir()) == ["victim.txt"]
    assert (home / "test" / "data" / "in.txt").exists()


def test_moving_a_link_moves_the_link_not_what_it_points_to(layout):
    home, _ = layout

    _move(home, "link_in", "test/link")

    assert (home / "test" / "link").is_symlink()
    assert not (home / "link_in").is_symlink()
    assert (home / "test" / "data" / "in.txt").read_text() == "data"


def test_a_move_never_replaces_an_entry_not_even_a_link(layout):
    home, _ = layout
    (home / "test" / "other.txt").write_text("other")

    assert _status(lambda: _move(home, "test/other.txt", "link_in")) == 400
    assert (home / "test" / "other.txt").read_text() == "other"


def test_reading_a_file_gives_its_version_and_writing_it_changes_it(tmp_path):
    (tmp_path / "notes.txt").write_text("old")

    read = get_file_content(FileContentRequest(homeDir=str(tmp_path), path="notes.txt"))
    assert read.version is not None
    assert read.version == _version(tmp_path, "notes.txt")

    written = _write(tmp_path, "notes.txt", "newer", expected_version=read.version)

    assert written.version == _version(tmp_path, "notes.txt")
    assert written.version != read.version


def test_reading_a_file_says_whether_it_has_more_lines_than_it_gives(tmp_path):
    lines = [f"{i}\n" for i in range(MAX_INSPECT_LINES + 1)]
    (tmp_path / "whole.txt").write_text("".join(lines[:-1]))
    (tmp_path / "long.txt").write_text("".join(lines))

    whole = get_file_content(FileContentRequest(homeDir=str(tmp_path), path="whole.txt"))
    long = get_file_content(FileContentRequest(homeDir=str(tmp_path), path="long.txt"))

    assert (whole.content, whole.truncated) == ("".join(lines[:-1]), False)
    assert (long.content, long.truncated) == ("".join(lines[:-1]), True)


def test_a_file_is_read_and_written_back_with_its_line_ends(tmp_path):
    data = b"a\r\nb\nc\r"
    (tmp_path / "notes.txt").write_bytes(data)

    read = get_file_content(FileContentRequest(homeDir=str(tmp_path), path="notes.txt"))
    _write(tmp_path, "notes.txt", read.content)

    assert (read.content, read.replaced) == ("a\r\nb\nc\r", False)
    assert (tmp_path / "notes.txt").read_bytes() == data


def test_reading_a_file_says_whether_it_has_bytes_that_are_not_utf_8(tmp_path):
    # Past the sample that tells a binary file
    start = "x" * 9000
    (tmp_path / "latin.txt").write_bytes(start.encode() + "caf\u00e9".encode("latin-1"))
    (tmp_path / "utf.txt").write_text(f"{start}caf\u00e9 \ufffd", encoding="utf-8")

    latin = get_file_content(FileContentRequest(homeDir=str(tmp_path), path="latin.txt"))
    utf = get_file_content(FileContentRequest(homeDir=str(tmp_path), path="utf.txt"))

    assert (latin.content, latin.replaced) == (f"{start}caf\ufffd", True)
    # One that holds the replacement character itself loses nothing
    assert (utf.content, utf.replaced) == (f"{start}caf\u00e9 \ufffd", False)


def test_a_text_whose_sample_ends_inside_a_character_is_not_binary(tmp_path):
    (tmp_path / "long.txt").write_text("x" * 8191 + "\u00e9 and more", encoding="utf-8")

    assert get_file_content(FileContentRequest(homeDir=str(tmp_path), path="long.txt")).kind == "file"


def test_a_write_on_a_stale_version_is_refused_and_writes_nothing(tmp_path):
    (tmp_path / "notes.txt").write_text("old")
    stale = _version(tmp_path, "notes.txt")
    _write(tmp_path, "notes.txt", "theirs, longer")

    with pytest.raises(HTTPException) as refused:
        _write(tmp_path, "notes.txt", "mine", expected_version=stale)

    assert refused.value.status_code == 409
    assert refused.value.detail["code"] == "file-version"
    assert refused.value.detail["version"] == _version(tmp_path, "notes.txt")
    assert (tmp_path / "notes.txt").read_text() == "theirs, longer"


def test_a_missing_file_or_a_directory_has_no_version(tmp_path):
    (tmp_path / "data").mkdir()

    assert _version(tmp_path, "missing.txt") is None
    assert _version(tmp_path, "data") is None
    assert get_file_content(FileContentRequest(homeDir=str(tmp_path), path="missing.txt")).version is None


def test_the_version_of_a_reserved_or_outside_path_is_refused(tmp_path):
    for path in (".debasher/program.json", "../outside.txt"):
        with pytest.raises(HTTPException) as refused:
            _version(tmp_path, path)
        assert refused.value.status_code == 400


# --- uploads ---------------------------------------------------------------------


def _upload(home, *names, path=""):
    """Takes a home directory, the names of the files and the directory to
    upload them into; uploads them, each with the text "uploaded"."""
    files = [UploadFile(io.BytesIO(b"uploaded"), filename=name) for name in names]
    return upload_files(homeDir=str(home), programName="prog", path=path, files=files)


def test_an_upload_writes_the_files_and_replaces_a_user_file(layout):
    home, _ = layout

    _upload(home, "in.txt", "new.bin", path="test/data")

    assert (home / "test" / "data" / "in.txt").read_text() == "uploaded"
    assert (home / "test" / "data" / "new.bin").read_text() == "uploaded"


def test_an_upload_never_writes_outside_the_home_directory_nor_through_a_link_there(layout):
    home, outside = layout
    (home / "link_file").symlink_to(outside / "victim.txt")

    # A good file beside the refused one is not written either
    assert _status(lambda: _upload(home, "good.txt", "link_file")) == 400
    assert _status(lambda: _upload(home, "victim.txt", path="link_out")) == 400

    assert (outside / "victim.txt").read_text() == "not the program's"
    assert not (home / "good.txt").exists()


@pytest.mark.parametrize("name", ["program.yaml", "prog.sh", "link_to_it", ".hidden", "command_line.sh"])
def test_an_upload_never_writes_what_the_web_ui_or_the_engine_writes(layout, name):
    home, _ = layout
    (home / "program.yaml").write_text("the topology")
    (home / "link_to_it").symlink_to("program.yaml")

    assert _status(lambda: _upload(home, name)) == 400

    assert (home / "program.yaml").read_text() == "the topology"
    assert not (home / name).exists() or name in ("program.yaml", "link_to_it")


# --- the tree --------------------------------------------------------------------


def _list_tree(entries):
    """Takes entries of the tree; returns their paths with those below them,
    each mapped to whether the tree lists what it holds."""
    listed = {}
    for entry in entries:
        listed[entry.path] = entry.children is not None
        listed |= _list_tree(entry.children or [])
    return listed


def test_the_tree_shows_no_reserved_name_at_any_depth_and_enters_no_link(layout):
    home, _ = layout
    (home / "command_line.sh").write_text("# the engine's\n")
    (home / "test" / "__exec__").mkdir()
    (home / "test" / ".hidden").write_text("reserved\n")

    tree = get_file_tree(FileTreeRequest(homeDir=str(home), programName="prog"))

    assert _list_tree(tree.entries) == {
        "test": True,
        "test/data": True,
        "test/data/in.txt": False,
        "link_in": False,
        "link_out": False,
    }


# --- the topology file ----------------------------------------------------------


def test_the_topology_file_is_shown_read_only_and_never_written_by_the_panel(tmp_path):
    (tmp_path / "program.yaml").write_text("schema_version: 1\nname: prog\n")
    (tmp_path / "prog.sh").write_text("# generated\n")
    (tmp_path / "notes.txt").write_text("mine\n")

    tree = get_file_tree(FileTreeRequest(homeDir=str(tmp_path), programName="prog"))

    readonly = {entry.name: entry.readonly for entry in tree.entries}
    assert readonly == {"program.yaml": True, "prog.sh": True, "notes.txt": False}
    assert _refused(tmp_path, "program.yaml") == 400
    assert (tmp_path / "program.yaml").read_text() == "schema_version: 1\nname: prog\n"
    assert _status(lambda: delete_entry(DeleteRequest(homeDir=str(tmp_path), programName="prog", path="program.yaml"))) == 400
    assert _status(
        lambda: move_entry(MoveRequest(homeDir=str(tmp_path), programName="prog", srcPath="program.yaml", dstPath="p.yaml"))
    ) == 400
    assert (tmp_path / "program.yaml").exists()


# --- the files of the program ------------------------------------------------------

_TOPOLOGY = """\
schema_version: 1
name: saved
processes:
  step:
    code: code/step.py
    options: {}
"""


@pytest.fixture
def program_home(tmp_path):
    """A home directory with a saved program: its topology file, the process
    file that it names, its generated script and a user file."""
    (tmp_path / "program.yaml").write_text(_TOPOLOGY)
    (tmp_path / "code").mkdir()
    (tmp_path / "code" / "step.py").write_text("print(1)\n")
    (tmp_path / "saved.sh").write_text("script\n")
    (tmp_path / "notes.txt").write_text("notes\n")
    return tmp_path


def test_the_generated_script_stays_protected_when_the_program_is_renamed_and_not_saved(program_home):
    # Every helper here names the program "prog", as a tab that renamed it
    assert _refused(program_home, "saved.sh") == 400
    assert _status(lambda: _delete(program_home, "saved.sh")) == 400
    assert _status(lambda: _move(program_home, "saved.sh", "copy.sh")) == 400
    tree = get_file_tree(FileTreeRequest(homeDir=str(program_home), programName="prog")).entries
    assert {entry.name: entry.readonly for entry in tree if entry.type == "file"} == {
        "program.yaml": True, "saved.sh": True, "notes.txt": False,
    }


_CHANGES_OF_THE_PROGRAM = {
    "write": lambda home: _write(home, "code/step.py", "print(2)"),
    "delete": lambda home: _delete(home, "code/step.py"),
    "delete its directory": lambda home: _delete(home, "code"),
    "move": lambda home: _move(home, "code/step.py", "step.py"),
    "move its directory": lambda home: _move(home, "code", "src"),
    "upload": lambda home: _upload(home, "step.py", path="code"),
}


@pytest.mark.parametrize("change", _CHANGES_OF_THE_PROGRAM.values(), ids=_CHANGES_OF_THE_PROGRAM)
def test_a_file_of_the_program_is_not_changed_during_a_run(program_home, monkeypatch, change):
    monkeypatch.setattr(run_guard, "is_run_or_validation_in_progress", lambda *args: True)

    assert _status(lambda: change(program_home)) == 409
    assert (program_home / "code" / "step.py").read_text() == "print(1)\n"


@pytest.mark.parametrize("change", _CHANGES_OF_THE_PROGRAM.values(), ids=_CHANGES_OF_THE_PROGRAM)
def test_a_file_of_the_program_is_changed_with_no_run(program_home, monkeypatch, change):
    monkeypatch.setattr(run_guard, "is_run_or_validation_in_progress", lambda *args: False)

    change(program_home)


def test_a_process_file_behind_a_link_is_not_changed_during_a_run(program_home, monkeypatch):
    monkeypatch.setattr(run_guard, "is_run_or_validation_in_progress", lambda *args: True)
    (program_home / "shared.py").write_text("print(1)\n")
    (program_home / "code" / "step.py").unlink()
    (program_home / "code" / "step.py").symlink_to(program_home / "shared.py")

    assert _status(lambda: _delete(program_home, "code/step.py")) == 409
    assert _status(lambda: _write(program_home, "shared.py", "print(2)")) == 409


def test_a_directory_behind_a_link_that_holds_a_process_file_is_not_changed_during_a_run(program_home, monkeypatch):
    monkeypatch.setattr(run_guard, "is_run_or_validation_in_progress", lambda *args: True)
    (program_home / "code").rename(program_home / "lib")
    (program_home / "code").symlink_to("lib")

    for path in ("code", "lib"):
        assert _status(lambda: _delete(program_home, path)) == 409
    assert _status(lambda: _write(program_home, "lib/step.py", "print(2)")) == 409


def test_a_program_that_cannot_be_loaded_is_repaired_from_the_panel(program_home):
    (program_home / "code" / "step.py").unlink()
    with pytest.raises(ValueError):
        persistence.load_program(str(program_home))

    _write(program_home, "code/step.py", "print(1)\n", create=True)

    assert persistence.load_program(str(program_home)).processes[0].code == "print(1)"


def test_a_topology_file_that_is_not_text_hides_no_file(program_home):
    (program_home / "program.yaml").write_bytes(b"\xff\xfe")

    _write(program_home, "code/step.py", "print(2)")

    tree = get_file_tree(FileTreeRequest(homeDir=str(program_home), programName="prog")).entries
    assert "notes.txt" in {entry.name for entry in tree}


def test_the_other_files_are_changed_during_a_run(program_home, monkeypatch):
    monkeypatch.setattr(run_guard, "is_run_or_validation_in_progress", lambda *args: pytest.fail("asked"))

    _write(program_home, "notes.txt", "more")
    _write(program_home, "code/data.txt", "1", create=True)
    _move(program_home, "notes.txt", "old.txt")
    _upload(program_home, "other.txt", path="code")
    _delete(program_home, "old.txt")
