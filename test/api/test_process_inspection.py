"""
Inspecting a process and talking to its FIFOs from the web UI (see
"Inspecting a process" and "FIFOs" in doc/design_doc_webui.md): the tasks
of a process, taken from the names of the files that the engine leaves; the
options of a task, from its ".opts" file; "Watch FIFO", which reads the
mirror log and never the FIFO; and the write and the read of "Talk to
FIFOs", each bounded, a read with nothing written being no error.
"""

import os
import subprocess
import threading
from pathlib import Path

import pytest

# The router under test imports fastapi, which the system Python used by
# `make check` may not have (the API's own requirements live in the
# project's virtualenv, see api/README.md).
pytest.importorskip("fastapi")

# The API reads and writes programs with pydantic 2 (api/requirements.txt).
import pydantic  # noqa: E402

if int(pydantic.VERSION.split(".")[0]) < 2:
    pytest.skip(
        f"the API needs pydantic 2, and the Python of this pytest has {pydantic.VERSION}: "
        "create the virtual environment of api/README.md, install pytest into it, and "
        "run ./configure PYTEST=<venv>/bin/pytest",
        allow_module_level=True,
    )

from api import paths, persistence  # noqa: E402
from api.models import (  # noqa: E402
    AdditionalMethods,
    AdditionalSpecs,
    ComputationalSpecs,
    ExecutionOptions,
    OptionsHandler,
    Position,
    Program,
    ProgramEdge,
    ProgramOption,
    ProgramProcess,
)
from api.routers import execution  # noqa: E402


def _program(tmp_path):
    return Program(
        id="prg",
        name="prg",
        preamble="",
        envVars={},
        homeDir=str(tmp_path / "home"),
        outputDir=str(tmp_path / "out"),
        executionOptions=ExecutionOptions(scheduler="BUILTIN"),
        programOptions={},
        processes=[],
        edges=[],
    )


def _exec_dir(tmp_path, process, *names):
    """Creates the directory of `process` under __exec__ with the files
    `names`; returns it."""
    exec_dir = tmp_path / "out" / "__exec__" / process
    exec_dir.mkdir(parents=True)
    for name in names:
        (exec_dir / name).write_text("")
    return exec_dir


def _call_within(function, secs):
    """Takes a function and a number of seconds; calls the function in a
    thread and returns what it returned, or fails the test when it has not
    returned within `secs`."""
    result = []
    thread = threading.Thread(target=lambda: result.append(function()), daemon=True)
    thread.start()
    thread.join(secs)
    assert result, f"no answer within {secs} seconds"
    return result[0]


def _release(fifo):
    """Opens the other ends of `fifo` without blocking, so that a process
    left waiting on it by a failed test goes on."""
    try:
        os.close(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK))
    except OSError:
        pass


# --- the tasks of a process -----------------------------------------------------


def test_the_tasks_of_a_process_come_from_the_names_of_its_files(tmp_path):
    # The files of each task carry its index; another extension, or an index
    # that is not a number, do not make a task
    _exec_dir(
        tmp_path, "worker",
        "worker_10.stdout", "worker_2.opts", "worker_0.sched_out", "worker_2.stdout",
        "worker_3.log", "worker_x.stdout",
    )

    assert execution._list_task_indices(str(tmp_path / "out"), "worker") == [0, 2, 10]


def test_a_process_that_ran_as_one_task_has_no_task_index(tmp_path):
    _exec_dir(tmp_path, "step", "step.stdout", "step.opts", "step.sched_out")

    assert execution._list_task_indices(str(tmp_path / "out"), "step") == []


def test_a_process_that_has_not_run_has_no_task_index(tmp_path):
    assert execution._list_task_indices(str(tmp_path / "out"), "step") == []


# --- the options of a task --------------------------------------------------------


def test_the_options_of_a_task_come_from_its_own_opts_file(tmp_path):
    exec_dir = _exec_dir(tmp_path, "worker")
    (exec_dir / "worker_0.opts").write_text("-n 0\n")
    (exec_dir / "worker_1.opts").write_text("-n 1\n-f input\\ file\n--flag\n")
    program = _program(tmp_path)
    request = execution.ProcessOutputRequest(program=program, processName="worker", taskIndex=1)

    assert execution.get_process_opts(request).output == "-n 1\n-f input\\ file\n--flag\n"
    assert execution.get_process_resolved_options(request).values == {
        "-n": "1", "-f": "input file", "--flag": "",
    }


def test_the_options_of_a_process_that_ran_as_one_task_come_from_its_opts_file(tmp_path):
    exec_dir = _exec_dir(tmp_path, "step")
    (exec_dir / "step.opts").write_text("-n 7\n")
    request = execution.ProcessOutputRequest(program=_program(tmp_path), processName="step")

    assert execution.get_process_resolved_options(request).values == {"-n": "7"}


def test_a_process_that_has_not_run_has_no_options(tmp_path):
    request = execution.ProcessOutputRequest(program=_program(tmp_path), processName="step")

    assert execution.get_process_resolved_options(request).values == {}
    assert execution.get_process_opts(request).output.startswith("Error:")


# --- Watch FIFO -------------------------------------------------------------------

_GET_FIFO_MIRROR = paths.find_bin_tool("debasher_get_fifo_mirror")


def _defined_fifo(tmp_path, process, label, name, task=None):
    """Creates the FIFO `name` of `process` under __fifos__ and the .opts file
    of the task `task` (None for a process that ran as one task), which gives
    the option `label` the path of the FIFO, as define_fifo_opt does; returns
    the path of the FIFO."""
    fifo_dir = tmp_path / "out" / "__fifos__" / process
    fifo_dir.mkdir(parents=True, exist_ok=True)
    fifo = fifo_dir / name
    os.mkfifo(fifo)
    exec_dir = tmp_path / "out" / "__exec__" / process
    exec_dir.mkdir(parents=True, exist_ok=True)
    opts = exec_dir / (f"{process}.opts" if task is None else f"{process}_{task}.opts")
    with opts.open("a") as f:
        f.write(f"{label} {fifo}\n")
    return fifo


@pytest.mark.skipif(_GET_FIFO_MIRROR is None, reason="debasher_get_fifo_mirror not installed: run make install")
def test_watching_a_fifo_reads_its_mirror_log_and_never_the_fifo(tmp_path):
    # A FIFO with no writer would block a read for ever: the answer comes at
    # once, with what the mirror log holds
    out = tmp_path / "out"
    (out / "__fifos__" / ".mirror" / "Step").mkdir(parents=True)
    (out / "command_line.sh").write_text("")
    fifo = _defined_fifo(tmp_path, "Step", "-outf", "numbers")
    (out / "__fifos__" / ".mirror" / "Step" / "numbers.log").write_text("1\n2\n")
    request = execution.FifoRequest(program=_program(tmp_path), processName="Step", optionLabel="-outf")

    try:
        response = _call_within(lambda: execution.get_fifo_mirror(request), 20)
    finally:
        _release(fifo)

    assert response.output == "1\n2\n"


@pytest.mark.skipif(_GET_FIFO_MIRROR is None, reason="debasher_get_fifo_mirror not installed: run make install")
def test_watching_a_fifo_of_a_task_reads_the_mirror_log_of_the_name_that_the_task_gave_it(tmp_path):
    # The name of a FIFO of an array differs by task, from an expression of
    # its value that only the task expands
    out = tmp_path / "out"
    (out / "__fifos__" / ".mirror" / "worker").mkdir(parents=True)
    (out / "command_line.sh").write_text("")
    for task in (0, 1):
        _defined_fifo(tmp_path, "worker", "-outf", f"part_{task}", task)
        (out / "__fifos__" / ".mirror" / "worker" / f"part_{task}.log").write_text(f"from task {task}\n")
    request = execution.FifoRequest(program=_program(tmp_path), processName="worker", optionLabel="-outf", taskIndex=1)

    response = _call_within(lambda: execution.get_fifo_mirror(request), 20)

    assert response.output == "from task 1\n"


def test_a_fifo_that_the_run_has_not_defined_yet_is_said_so(tmp_path):
    request = execution.FifoRequest(program=_program(tmp_path), processName="Step", optionLabel="-outf")

    assert "has not defined" in execution.get_fifo_mirror(request).output
    assert "has not defined" in execution.read_fifo(request).error
    write = execution.FifoWriteRequest(program=_program(tmp_path), processName="Step", optionLabel="-inf", text="hi")
    assert "has not defined" in execution.write_fifo(write).error


# --- Talk to FIFOs ----------------------------------------------------------------


def test_a_write_with_no_reader_ends_within_its_bound(tmp_path, monkeypatch):
    monkeypatch.setattr(execution, "_FIFO_WRITE_TIMEOUT_SECS", 0.5)
    fifo = _defined_fifo(tmp_path, "Step", "-inf", "in")
    request = execution.FifoWriteRequest(program=_program(tmp_path), processName="Step", optionLabel="-inf", text="hi")

    try:
        response = _call_within(lambda: execution.write_fifo(request), 10)
    finally:
        _release(fifo)

    assert response.ok is False
    assert "Timed out waiting for a reader" in response.error
    # A process that read the line before in one loop ended when the write
    # closed the FIFO: the error says so, and what the process has to do
    assert "open it again for each" in response.error


def test_a_read_with_nothing_written_ends_within_its_bound_and_is_no_error(tmp_path, monkeypatch):
    monkeypatch.setattr(execution, "_FIFO_READ_TIMEOUT_SECS", 0.5)
    fifo = _defined_fifo(tmp_path, "Step", "-outf", "out")
    request = execution.FifoRequest(program=_program(tmp_path), processName="Step", optionLabel="-outf")

    try:
        response = _call_within(lambda: execution.read_fifo(request), 10)
    finally:
        _release(fifo)

    assert response.timedOut is True
    assert response.error is None
    assert response.line is None


def test_a_line_written_by_the_process_is_read(tmp_path):
    fifo = _defined_fifo(tmp_path, "Step", "-outf", "out")
    writer = subprocess.Popen(["bash", "-c", 'printf "first line\\nsecond\\n" > "$1"', "_", str(fifo)])
    request = execution.FifoRequest(program=_program(tmp_path), processName="Step", optionLabel="-outf")

    try:
        response = _call_within(lambda: execution.read_fifo(request), 20)
    finally:
        writer.wait(timeout=20)

    assert response.line == "first line"
    assert response.timedOut is False


def test_a_line_is_written_into_the_fifo_that_the_task_gave_the_option(tmp_path):
    for task in (0, 1):
        _defined_fifo(tmp_path, "worker", "-inf", f"in_{task}", task)
    fifo = tmp_path / "out" / "__fifos__" / "worker" / "in_1"
    reader = subprocess.Popen(["bash", "-c", 'IFS= read -r line < "$1" && printf "%s" "$line"', "_", str(fifo)],
                              stdout=subprocess.PIPE, text=True)
    request = execution.FifoWriteRequest(
        program=_program(tmp_path), processName="worker", optionLabel="-inf", taskIndex=1, text="to task 1"
    )

    try:
        response = _call_within(lambda: execution.write_fifo(request), 20)
    finally:
        _release(tmp_path / "out" / "__fifos__" / "worker" / "in_0")

    assert response.ok is True
    assert reader.communicate(timeout=20)[0] == "to task 1"


# --- the cut of a long output ----------------------------------------------------


def test_a_long_output_of_a_tool_keeps_its_end(tmp_path, monkeypatch):
    # The error of a process, and the last lines of a FIFO, are at the end
    tool = tmp_path / "debasher_get_stdout"
    tool.write_text("#!/bin/sh\nseq 0 10004\n")
    tool.chmod(0o755)
    monkeypatch.setattr(paths, "find_bin_tool", lambda name: tool if name == "debasher_get_stdout" else None)
    request = execution.ProcessOutputRequest(program=_program(tmp_path), processName="Step")

    lines = execution.get_process_stdout(request).output.splitlines()

    assert lines[0].startswith("Warning: output has more than 10000 lines, showing only the last 10000.")
    assert lines[2] == "5"
    assert lines[-1] == "10004"


# --- the values of an .opts file, as Bash wrote them -----------------------------

_VALUES = {
    "-tab": "tab\there",
    "-newline": "two\nlines",
    "-quote": "it's \"quoted\"",
    "-backslash": "back\\slash",
    "-control": "ctl\x01x",
    "-escape": "esc\x1bx",
    "-letter": "ñandú",
    "-blank": "with blank",
    "-dollar": "$'not ansi'",
}


@pytest.mark.parametrize("locale", ["C.UTF-8", "C"])
def test_the_values_of_an_opts_file_come_back_as_bash_wrote_them(tmp_path, locale):
    # The engine writes each value with printf '%q', which quotes a value
    # with a control character as $'...', and, in the C locale, a letter
    # that is not ASCII as its bytes in octal
    script = "".join(f"printf '%s %q\\n' {label} \"${{V{i}}}\"\n" for i, label in enumerate(_VALUES))
    env = {"LC_ALL": locale, "PATH": os.environ["PATH"]}
    env.update({f"V{i}": value for i, value in enumerate(_VALUES.values())})
    opts = tmp_path / "step.opts"
    opts.write_text(subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=True).stdout)

    assert execution._parse_opts_file(opts) == _VALUES


def test_a_path_that_is_not_a_fifo_is_never_written_nor_read(tmp_path):
    # Any option of a task has a path in its .opts file, a file it writes
    # included: talking to it would empty that file
    exec_dir = tmp_path / "out" / "__exec__" / "Step"
    exec_dir.mkdir(parents=True)
    result = tmp_path / "out" / "Step" / "result.txt"
    result.parent.mkdir(parents=True)
    result.write_text("kept\n")
    (exec_dir / "Step.opts").write_text(f"-outfile {result}\n")
    write = execution.FifoWriteRequest(program=_program(tmp_path), processName="Step", optionLabel="-outfile", text="x")
    read = execution.FifoRequest(program=_program(tmp_path), processName="Step", optionLabel="-outfile")

    assert "not a FIFO" in execution.write_fifo(write).error
    assert "not a FIFO" in execution.read_fifo(read).error
    assert result.read_text() == "kept\n"


def test_a_fifo_of_a_process_with_several_tasks_asked_with_no_task_says_to_name_one(tmp_path):
    for task in (0, 1):
        _defined_fifo(tmp_path, "worker", "-inf", f"in_{task}", task)
    request = execution.FifoRequest(program=_program(tmp_path), processName="worker", optionLabel="-inf")

    assert "runs as several tasks" in execution.read_fifo(request).error


@pytest.mark.skipif(_GET_FIFO_MIRROR is None, reason="debasher_get_fifo_mirror not installed: run make install")
def test_watching_a_fifo_in_a_directory_of_its_own_reads_its_mirror_log(tmp_path):
    out = tmp_path / "out"
    (out / "__fifos__" / "Step" / "sub").mkdir(parents=True)
    (out / "__fifos__" / ".mirror" / "Step" / "sub").mkdir(parents=True)
    (out / "command_line.sh").write_text("")
    _defined_fifo(tmp_path, "Step", "-outf", "sub/numbers")
    (out / "__fifos__" / ".mirror" / "Step" / "sub" / "numbers.log").write_text("1\n")
    request = execution.FifoRequest(program=_program(tmp_path), processName="Step", optionLabel="-outf")

    assert _call_within(lambda: execution.get_fifo_mirror(request), 20).output == "1\n"


# --- stopping a process ----------------------------------------------------------


def test_stopping_a_process_answers_with_what_debasher_stop_printed_and_its_exit_code(tmp_path, monkeypatch):
    tool = tmp_path / "debasher_stop"
    tool.write_text('#!/bin/sh\necho "nosuch is not a process of the program"\nexit 1\n')
    tool.chmod(0o755)
    monkeypatch.setattr(paths, "find_bin_tool", lambda name: tool if name == "debasher_stop" else None)

    response = execution.stop_process(execution.StopProcessRequest(program=_program(tmp_path), processName="nosuch"))

    assert response.exitCode == 1
    assert response.output == "nosuch is not a process of the program\n"


# --- opening a path of the run ---------------------------------------------------


def _inspect(path):
    return execution.inspect_path(execution.InspectPathRequest(path=str(path)))


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_a_directory_or_a_file_that_the_server_cannot_read_is_answered_with_its_error(tmp_path):
    closed_dir = tmp_path / "closed"
    closed_dir.mkdir()
    closed_file = tmp_path / "closed.txt"
    closed_file.write_text("secret\n")
    closed_dir.chmod(0)
    closed_file.chmod(0)

    try:
        answers = [_inspect(closed_dir), _inspect(closed_file)]
    finally:
        closed_dir.chmod(0o755)
        closed_file.chmod(0o644)

    assert [answer.kind for answer in answers] == ["unreadable", "unreadable"]
    assert all("Permission denied" in answer.content for answer in answers)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_a_file_in_a_directory_that_the_server_cannot_search_is_unreadable_and_not_missing(tmp_path):
    closed_dir = tmp_path / "closed"
    closed_dir.mkdir()
    (closed_dir / "result.txt").write_text("kept\n")
    closed_dir.chmod(0)

    try:
        answer = _inspect(closed_dir / "result.txt")
    finally:
        closed_dir.chmod(0o755)

    assert answer.kind == "unreadable"


def test_a_binary_file_is_not_shown(tmp_path):
    binary = tmp_path / "data.bin"
    binary.write_bytes(b"\x00\x01\x02")

    assert _inspect(binary).kind == "binary"


def test_a_fifo_is_never_opened(tmp_path):
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)

    assert _call_within(lambda: _inspect(fifo), 10).kind == "missing"


def test_a_long_listing_keeps_its_first_entries_after_a_warning(tmp_path, monkeypatch):
    monkeypatch.setattr(execution.file_inspection, "MAX_INSPECT_LINES", 3)
    for name in ("a", "b", "c", "d", "e"):
        (tmp_path / name).write_text("")
    (tmp_path / "sub").mkdir()

    entries = _inspect(tmp_path).entries

    assert entries == ["Warning: directory has 6 entries, showing only the first 3.", "a", "b", "c"]


# --- the FIFOs that the endpoints of a general program refuse ---------------------


def _connected_program(tmp_path):
    """writer writes -outf, a FIFO that reader reads, and -outg, a FIFO that
    nobody reads."""
    def make_process(name, *options):
        return ProgramProcess(
            id=name, name=name, description="", position=Position(x=0, y=0), options=list(options),
            optionsHandler=OptionsHandler(mode="standard"), language="bash", code=f"{name}()\n{{\n    :\n}}",
            computationalSpecs=ComputationalSpecs(), additionalSpecs=AdditionalSpecs(force=False),
            additionalMethods=AdditionalMethods(),
        )

    def make_option(label, channel, value=""):
        return ProgramOption(
            id=label, label=label, direction="output" if label.startswith("-out") else "input",
            dataType="string", channel=channel, description="", value=value, commandLine=False,
        )

    edge = ProgramEdge(id="e", sourceProcessId="writer", sourceOptionId="-outf",
                       targetProcessId="reader", targetOptionId="-inf")
    return _program(tmp_path).model_copy(update={
        "processes": [
            make_process("writer", make_option("-outf", "fifo", "data"), make_option("-outg", "fifo", "free")),
            make_process("reader", make_option("-inf", "none")),
        ],
        "edges": [edge],
    })


@pytest.mark.parametrize("edited", [False, True])
def test_a_fifo_connected_in_the_saved_program_is_never_written_or_read(tmp_path, monkeypatch, edited):
    monkeypatch.setattr(execution, "_find_existing_fifo", lambda request: pytest.fail("the FIFO was looked for"))
    program = _connected_program(tmp_path)
    persistence.save(program.homeDir, program)
    if edited:
        # The connection removed in a tab, and not saved
        program = program.model_copy(update={"edges": []})

    read = execution.read_fifo(execution.FifoRequest(program=program, processName="writer", optionLabel="-outf"))
    write = execution.write_fifo(
        execution.FifoWriteRequest(program=program, processName="reader", optionLabel="-inf", text="x")
    )

    assert "connected inside the program" in read.error
    assert not write.ok and "connected inside the program" in write.error


def test_a_member_of_a_connected_fanout_family_is_never_read(tmp_path, monkeypatch):
    monkeypatch.setattr(execution, "_find_existing_fifo", lambda request: pytest.fail("the FIFO was looked for"))
    program = _connected_program(tmp_path)
    program.processes[0].options[0].label = "-outf-ith"

    read = execution.read_fifo(execution.FifoRequest(program=program, processName="writer", optionLabel="-outf12"))

    assert "connected inside the program" in read.error


def test_a_fifo_that_nobody_reads_in_the_program_is_looked_for(tmp_path):
    program = _connected_program(tmp_path)
    persistence.save(program.homeDir, program)

    read = execution.read_fifo(execution.FifoRequest(program=program, processName="writer", optionLabel="-outg"))

    assert "has not defined" in read.error


def test_the_fifo_endpoints_of_a_general_program_refuse_a_resident_one(tmp_path):
    program = _program(tmp_path).model_copy(update={"programType": "resident"})
    read = execution.FifoRequest(program=program, processName="Relay", optionLabel="-outf")
    write = execution.FifoWriteRequest(program=program, processName="Relay", optionLabel="-outf", text="x")

    for request in (lambda: execution.read_fifo(read), lambda: execution.write_fifo(write)):
        with pytest.raises(execution.HTTPException) as refused:
            request()
        assert refused.value.status_code == 400
        assert "/resident-fifo-" in refused.value.detail
