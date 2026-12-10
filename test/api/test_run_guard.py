"""
The backend refuses to change a program under a run in progress (see "Saving
a program" and "The output directory" in doc/design_doc_webui.md):
saving, which writes the generated script that the processes of a run read
each time one starts, running, validating or checking the options of a
program, which save it first, and resetting the output directory, whose
files the processes of a run may still use. A save that changes the output
directory is refused too while a run is in progress in the old one, and so
are they all while a debasher_exec only validates the program, holding the
lock of the output directory, which debasher_status does not count as a run.
"""

import fcntl
import os
import stat
from pathlib import Path

import pytest

# The routers under test import fastapi, which the system Python used by
# `make check` may not have (see api/README.md).
pytest.importorskip("fastapi")

import pydantic  # noqa: E402

if int(pydantic.VERSION.split(".")[0]) < 2:
    pytest.skip("the API needs pydantic 2", allow_module_level=True)

from api import paths, persistence  # noqa: E402
from api.models import (  # noqa: E402
    AdditionalSpecs,
    ComputationalSpecs,
    ExecutionOptions,
    OptionsHandler,
    Position,
    Program,
    ProgramProcess,
)
from api.routers import execution, programs  # noqa: E402


def _program(tmp_path: Path, output_dir: str = "out") -> Program:
    step = ProgramProcess(
        id="step",
        name="step",
        description="",
        position=Position(x=0, y=0),
        options=[],
        optionsHandler=OptionsHandler(mode="standard"),
        language="bash",
        code="step()\n{\n    :\n}",
        computationalSpecs=ComputationalSpecs(),
        additionalSpecs=AdditionalSpecs(force=False),
    )
    return Program(
        id="p",
        name="guarded",
        preamble="",
        envVars={},
        homeDir=str(tmp_path / "home"),
        outputDir=str(tmp_path / output_dir),
        executionOptions=ExecutionOptions(scheduler="BUILTIN"),
        programOptions={},
        processes=[step],
        edges=[],
    )


@pytest.fixture
def running_in(tmp_path, monkeypatch):
    """
    A fake debasher_status that reports a run in progress in the directories
    added to the returned set, and none elsewhere; the other tools are not
    found.
    """
    running: set[str] = set()
    tool = tmp_path / "debasher_status"
    listing = tmp_path / "running"

    def write_listing():
        listing.write_text("".join(f"{d}\n" for d in running))

    tool.write_text(f'#!/bin/sh\ngrep -qxF -- "$2" "{listing}" && exit 2\nexit 3\n')
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    write_listing()
    monkeypatch.setattr(paths, "find_bin_tool", lambda name: tool if name == "debasher_status" else None)

    class Running:
        def add(self, directory):
            running.add(str(directory))
            write_listing()

    return Running()


def _save(program: Program):
    return programs.save_program_to_dir(programs.SaveProgramRequest(homeDir=program.homeDir, program=program))


def _refused(call):
    with pytest.raises(execution.HTTPException) as refused:
        call()
    assert refused.value.status_code == 409
    return refused.value.detail


def test_a_save_goes_through_with_no_run_in_progress(tmp_path, running_in):
    program = _program(tmp_path)

    _save(program)

    assert persistence.load_program(program.homeDir).name == "guarded"


def test_a_save_is_refused_while_a_run_is_in_progress_in_the_output_directory(tmp_path, running_in):
    program = _program(tmp_path)
    _save(program)
    script = Path(program.homeDir) / "guarded.sh"
    before = script.read_text()
    running_in.add(program.outputDir)

    changed = program.model_copy(update={"description": "changed"})

    assert "a run or a validation is in progress" in _refused(lambda: _save(changed))
    assert script.read_text() == before
    assert persistence.load_program(program.homeDir).description == ""


def test_a_save_that_changes_the_output_directory_is_refused_while_the_old_one_runs(tmp_path, running_in):
    program = _program(tmp_path)
    _save(program)
    running_in.add(program.outputDir)

    moved = program.model_copy(update={"outputDir": str(tmp_path / "elsewhere")})

    assert str(tmp_path / "out") in _refused(lambda: _save(moved))


@pytest.mark.parametrize(
    "call",
    [execution.validate_program, execution.check_program_options, execution.run_program, execution.run_tests],
    ids=["validate", "check-options", "run", "run-tests"],
)
def test_what_saves_before_running_is_refused_while_a_run_is_in_progress(tmp_path, running_in, call):
    program = _program(tmp_path)
    running_in.add(program.outputDir)

    _refused(lambda: call(program))

    assert not (Path(program.homeDir) / "guarded.sh").exists()


def test_a_reset_of_the_output_directory_is_refused_while_a_run_is_in_progress(tmp_path, running_in):
    program = _program(tmp_path)
    left = Path(program.outputDir) / "left_by_a_run"
    left.parent.mkdir(parents=True)
    left.write_text("still in use")
    running_in.add(program.outputDir)

    _refused(lambda: execution.reset_output_dir(program))

    assert left.read_text() == "still in use"


def _hold_validation_lock(output_dir: str):
    """Holds the lock of `output_dir` as debasher_exec --validate does, with
    its process id and the mark of a validation in the lock file; returns
    the open lock file, which holds the lock until it is closed."""
    os.makedirs(output_dir, exist_ok=True)
    lock_file = open(os.path.join(output_dir, "lock"), "a")
    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with open(os.path.join(output_dir, "lock"), "w") as contents:
        contents.write(f"{os.getpid()}\nvalidate\n")
    return lock_file


def test_a_save_and_a_reset_are_refused_while_a_debasher_exec_validates_the_program(tmp_path, running_in):
    program = _program(tmp_path)
    program = program.model_copy(update={"digest": _save(program).digest})
    script = Path(program.homeDir) / "guarded.sh"
    before = script.read_text()

    # debasher_status reports no run, as for a validation
    with _hold_validation_lock(program.outputDir):
        changed = program.model_copy(update={"description": "changed"})
        assert "a run or a validation is in progress" in _refused(lambda: _save(changed))
        _refused(lambda: execution.reset_output_dir(program))
        _refused(lambda: execution.run_program(program))

    assert script.read_text() == before
    _save(program.model_copy(update={"description": "changed"}))
    assert persistence.load_program(program.homeDir).description == "changed"


def test_a_reset_of_the_program_state_is_refused_while_a_debasher_exec_validates_it(tmp_path, running_in, monkeypatch):
    program = _program(tmp_path).model_copy(update={"programType": "resident"})
    monkeypatch.setattr(
        execution, "_run_debasher_dir_tool_in_own_session", lambda *args, **kwargs: pytest.fail("the tool ran")
    )

    # debasher_status reports no run, as for a validation
    with _hold_validation_lock(program.outputDir):
        detail = _refused(lambda: execution.reset_program_state(execution.ResetProgramStateRequest(program=program)))

    assert "reset the program state" in detail
    assert "a run or a validation is in progress" in detail


def test_the_lock_is_looked_at_without_creating_it(tmp_path):
    from api import run_guard

    output_dir = tmp_path / "out"
    output_dir.mkdir()

    assert not run_guard.debasher_exec_holds_lock(str(output_dir))
    assert not (output_dir / "lock").exists()


# --- the home directory and the output directory kept apart ----------------------


@pytest.fixture
def idle_tools(tmp_path, monkeypatch):
    """Every tool of the engine found, and doing nothing but fail."""
    tool = tmp_path / "idle_tool"
    tool.write_text("#!/bin/sh\nexit 1\n")
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(paths, "find_bin_tool", lambda name: tool)


def _program_in(home_dir: Path, output_dir) -> Program:
    """Takes a home directory and an output directory, as a path or a text;
    returns a program with both."""
    return _program(home_dir.parent).model_copy(update={"homeDir": str(home_dir), "outputDir": str(output_dir)})


@pytest.mark.parametrize(
    "call",
    [_save, execution.validate_program, execution.check_program_options, execution.run_program, execution.run_tests],
    ids=["save", "validate", "check-options", "run", "run-tests"],
)
def test_no_request_saves_a_program_into_its_output_directory(tmp_path, idle_tools, call):
    home = tmp_path / "prog"
    home.mkdir()
    (tmp_path / "link").symlink_to(home)

    # The directory itself under another text, through a link, and one above
    for output_dir in (f"{home}/", tmp_path / "link", tmp_path):
        with pytest.raises(execution.HTTPException) as refused:
            call(_program_in(home, output_dir))
        assert refused.value.status_code == 400
        assert "cannot be saved" in refused.value.detail

    assert list(home.iterdir()) == []


def test_an_output_directory_inside_the_home_directory_is_allowed(tmp_path, idle_tools):
    program = _program_in(tmp_path / "prog", tmp_path / "prog" / "out")

    _save(program)

    assert persistence.load_program(program.homeDir).outputDir == program.outputDir


# --- what the reset deletes ------------------------------------------------------


def test_the_directory_to_reset_is_never_one_that_must_not_be_emptied(tmp_path, monkeypatch):
    # Asked of the function that decides and deletes nothing: the endpoint,
    # with one of its checks missing, would empty the directory for real
    user_home = tmp_path / "users" / "me"
    home = tmp_path / "out" / "prog"
    for directory in (user_home, home):
        directory.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(user_home))
    monkeypatch.chdir(tmp_path / "out")

    def find(output_dir):
        return execution._find_dir_to_reset(_program_in(home, output_dir))

    assert find("") is None
    assert find("  ") is None
    assert find(tmp_path / "missing") is None
    assert find("/") is None
    assert find("~") is None
    assert find(user_home.parent) is None
    assert find(home) is None
    assert find(home.parent) is None

    (home / "results").mkdir()
    assert find(home / "results") == (home / "results").resolve()
    # A run in "results " writes there, not in "results"
    assert find(f"{home / 'results'} ") is None


def test_a_reset_removes_a_link_as_a_link_and_keeps_what_it_points_to(tmp_path, idle_tools):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "kept.txt").write_text("kept")
    out = tmp_path / "out"
    (out / "results").mkdir(parents=True)
    (out / "results" / "left.txt").write_text("left by a run")
    (out / "link").symlink_to(outside)

    assert execution.reset_output_dir(_program_in(tmp_path / "prog", out)).cleared

    assert out.is_dir()
    assert list(out.iterdir()) == []
    assert (outside / "kept.txt").read_text() == "kept"


def test_a_reset_never_deletes_a_program_inside_the_output_directory(tmp_path, idle_tools):
    program = _program_in(tmp_path / "out" / "prog", tmp_path / "out")
    persistence.save(program.homeDir, program)

    assert not execution.reset_output_dir(program).cleared

    assert persistence.load_program(program.homeDir).name == "guarded"
