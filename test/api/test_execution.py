"""
Launching and stopping a program from the web UI (see "Launching a run", and
the sections from "Launching a resident program" to "Snapshots of a resident
program" in doc/design_doc_webui.md): the debasher_exec
command of a general and of a resident program; the launch of a resident
program, which /run waits for, in a session of its own and with its output
in the run log, and whose failure it reports at once; the program state
that tells a program never launched from one stopped, and "Reset program
state", which takes it away; the launch record, against which a launch on
program state compares the program; the stop in order and
the hard kill of a resident program; "Restart node", a crash of the node
that the Supervisor relaunches, or the backend without a Supervisor, as
"Relaunch node" does under the relaunch lock; and the snapshots, one round
at a time or periodically from the launch.
"""

import fcntl
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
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

from api import launch_record, node_relaunch, paths, persistence, program_state, run_guard, tool_sessions  # noqa: E402
from api.models import (  # noqa: E402
    AdditionalSpecs,
    ComputationalSpecs,
    ExecutionOptions,
    NodeCode,
    OptionsHandler,
    Position,
    Program,
    ProgramEdge,
    ProgramOption,
    ProgramProcess,
)
from api.routers import execution  # noqa: E402

_ALL_EXECUTION_OPTIONS = ExecutionOptions(
    scheduler="SLURM",
    builtinSchedCpus="4",
    builtinSchedMem="2G",
    dfltNodes="node01",
    dfltThrottle="2",
    rerunOutdatedProcs=True,
    condaSupport=True,
    dockerSupport=True,
)

_NODE_CODE = NodeCode(
    processData=(
        "for line in data.splitlines():\n"
        "    self.send(\"-outf\", line)"
    ),
    captureNodeState="return {}",
    restoreNodeState="pass",
    initializeRuntime="pass",
)


def _option(option_id, label, direction, **fields):
    defaults = {
        "id": option_id,
        "label": label,
        "direction": direction,
        "dataType": "string",
        "description": label,
        "value": "",
        "commandLine": False,
    }
    return ProgramOption(**{**defaults, **fields})


def _process(name, kind, options=(), **fields):
    defaults = {
        "id": name,
        "name": name,
        "description": f"the {name} node",
        "position": Position(x=0, y=0),
        "options": list(options),
        "optionsHandler": OptionsHandler(mode="standard"),
        "language": "python",
        "code": "",
        "computationalSpecs": ComputationalSpecs(cpus=1, mem=32, time="00:10:00"),
        "additionalSpecs": AdditionalSpecs(force=False),
        "nodeKind": kind,
        "nodeCode": None if kind == "Supervisor" else _NODE_CODE.model_copy(),
    }
    return ProgramProcess(**{**defaults, **fields})


def _relay(tmp_path, *, with_supervisor=True, unreached_node=False, **program_fields):
    """Relay, an initiator with an external input, feeds Sink; with
    `unreached_node`, Lone is a node that no initiator reaches, which the
    engine refuses when it loads the program."""
    relay = _process(
        "Relay",
        "FBPProcess",
        [
            _option("r-ext", "-ext", "input", channel="fifo", fifoTag="external", value="relay_ext"),
            _option("r-outf", "-outf", "output", channel="fifo", value="relay_out"),
        ],
        initiator=True,
    )
    sink = _process("Sink", "FBPProcess", [_option("s-in", "-inf", "input", value="[Relay;-outf]")])
    processes = [relay, sink]
    if unreached_node:
        processes.append(_process("Lone", "FBPProcess"))
    if with_supervisor:
        processes.append(_process("Sup", "Supervisor"))
    defaults = {
        "id": "relay",
        "name": "relay",
        "programType": "resident",
        "preamble": "",
        "envVars": {},
        "homeDir": str(tmp_path / "home"),
        "outputDir": str(tmp_path / "out"),
        "executionOptions": ExecutionOptions(scheduler="BUILTIN"),
        "programOptions": {},
        "processes": processes,
        "edges": [
            ProgramEdge(
                id="r-outf->s-in",
                sourceProcessId="Relay",
                sourceOptionId="r-outf",
                targetProcessId="Sink",
                targetOptionId="s-in",
            )
        ],
    }
    return Program(**{**defaults, **program_fields})


def _general(tmp_path, **program_fields):
    process = _process(
        "Step",
        None,
        [_option("s-n", "-n", "input", dataType="int", commandLine=True)],
        language="bash",
        code="echo hello",
        nodeCode=None,
    )
    defaults = {
        "id": "gen",
        "name": "gen",
        "preamble": "",
        "envVars": {},
        "homeDir": str(tmp_path / "home"),
        "outputDir": str(tmp_path / "out"),
        "executionOptions": ExecutionOptions(scheduler="BUILTIN"),
        "programOptions": {},
        "processes": [process],
        "edges": [],
    }
    return Program(**{**defaults, **program_fields})


def _launched(program, **kwargs):
    """
    Run `program` and return it at the digest that the launch saved, as
    the tab that launched it goes on editing it.
    """
    response = execution.run_program(program, **kwargs)
    assert response.exitCode == 0
    return program.model_copy(update={"digest": response.digest})


def _flags(command):
    """The command after `--pfile <script> --outdir <dir>`."""
    return command[5:]


def _command(program):
    """The debasher_exec command of `program`, with no mode flag."""
    return execution._make_debasher_exec_command(
        program, Path("debasher_exec"), Path(program.homeDir) / f"{program.name}.sh", None
    )


# --- the command --------------------------------------------------------------


def test_a_general_program_is_given_every_execution_option(tmp_path):
    program = _general(tmp_path, executionOptions=_ALL_EXECUTION_OPTIONS, programOptions={"-n": "3"})

    command = _command(program)

    assert _flags(command) == [
        "--sched", "SLURM",
        "--builtinsched-cpus", "4",
        "--builtinsched-mem", "2G",
        "--dflt-nodes", "node01",
        "--dflt-throttle", "2",
        "--rerun-outdated-procs",
        "--conda-support",
        "--docker-support",
        "-n", "3",
    ]


def test_a_resident_program_gets_the_built_in_scheduler_and_its_limits_only(tmp_path):
    program = _relay(tmp_path, executionOptions=_ALL_EXECUTION_OPTIONS)

    command = _command(program)

    assert _flags(command) == [
        "--sched", "BUILTIN",
        "--builtinsched-cpus", "4",
        "--builtinsched-mem", "2G",
    ]


def test_the_flag_of_the_supervisor_is_given_alone_when_set(tmp_path):
    program = _relay(tmp_path, programOptions={"-no-hold-fifos": "true"})

    command = _command(program)

    assert _flags(command) == ["--sched", "BUILTIN", "-no-hold-fifos"]


def test_the_flag_of_the_supervisor_is_left_out_when_not_set(tmp_path):
    program = _relay(tmp_path, programOptions={"-no-hold-fifos": ""})

    command = _command(program)

    assert _flags(command) == ["--sched", "BUILTIN"]


def test_an_option_left_blank_is_not_given(tmp_path):
    # The engine takes an option given with the empty string as given with
    # that value, so a blank field has to leave the option out
    program = _general(tmp_path, programOptions={"-n": "", "-m": "2"})

    command = _command(program)

    assert "-n" not in command
    assert command[-2:] == ["-m", "2"]


def test_an_output_directory_with_a_tilde_reaches_every_part_expanded(tmp_path, monkeypatch):
    # The tools of the engine get the path with no shell to expand it, while
    # the backend reads the files of the run in the home of the user
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    request = _general(tmp_path).model_dump()
    request["outputDir"] = "~/runs/out"
    program = Program.model_validate(request)

    command = _command(program)

    expanded = str(tmp_path / "user" / "runs" / "out")
    assert command[command.index("--outdir") + 1] == expanded
    assert execution._get_process_opts_path(program.outputDir, "Step", None) == (
        tmp_path / "user" / "runs" / "out" / "__exec__" / "Step" / "Step.opts"
    )


def test_a_flag_of_a_general_program_is_given_alone(tmp_path):
    program = _general(tmp_path, programOptions={"-v": "true", "-n": "3"})
    program.processes[0].options.append(
        _option("s-v", "-v", "input", dataType="None", commandLine=True)
    )

    command = _command(program)

    assert _flags(command)[-3:] == ["-v", "-n", "3"]


# --- the schedulers offered ----------------------------------------------------


def test_slurm_is_offered_only_where_sbatch_is_found(monkeypatch):
    # As the engine chooses when no scheduler is given
    monkeypatch.setattr(execution.shutil, "which", lambda name: None)
    assert execution.list_schedulers().schedulers == ["BUILTIN"]

    monkeypatch.setattr(execution.shutil, "which", lambda name: "/usr/bin/sbatch" if name == "sbatch" else None)
    assert execution.list_schedulers().schedulers == ["SLURM", "BUILTIN"]


# --- the session and the output of a tool -------------------------------------

_REPORT_SESSION_AND_OUTPUT = (
    "import os, stat, sys\n"
    "print(os.getsid(0))\n"
    "print(stat.S_ISFIFO(os.fstat(1).st_mode))\n"
    "print('to stderr', file=sys.stderr)\n"
    "sys.exit(3)\n"
)


def test_a_tool_runs_in_a_session_of_its_own_and_writes_into_a_file(tmp_path):
    output_path = tmp_path / "tool.log"

    exit_code = tool_sessions.run_in_own_session(
        [sys.executable, "-u", "-c", _REPORT_SESSION_AND_OUTPUT], dict(os.environ), output_path
    )

    session, is_pipe, stderr_line = output_path.read_text().splitlines()
    assert exit_code == 3
    assert int(session) != os.getsid(0)
    assert is_pipe == "False"
    assert stderr_line == "to stderr"


def _make_reporting_tool(tmp_path):
    """Takes a directory; writes there a tool that says which session it runs
    in, whether it writes into a pipe, and its arguments, and that ends with 3.
    Returns its path."""
    tool = tmp_path / "reporting_tool"
    tool.write_text(f"#!{sys.executable}\n{_REPORT_SESSION_AND_OUTPUT}".replace(
        "print('to stderr', file=sys.stderr)", "print(*sys.argv[1:])"
    ))
    tool.chmod(0o755)
    return tool


@pytest.mark.parametrize("act, resident, extra_args", [
    (lambda program: execution.stop_program(program), False, ""),
    (lambda program: execution.stop_program(program), True, ""),
    (lambda program: execution.kill_program(program), True, ""),
    (lambda program: execution.stop_process(_node_request(program, "Sink")), False, " -p Sink"),
    (lambda program: execution.restart_node(_node_request(program, "Sink")), True, " -p Sink"),
    (lambda program: execution.take_snapshot(program), True, ""),
    (lambda program: execution.reset_program_state(execution.ResetProgramStateRequest(program=program)), True, ""),
], ids=["stop", "stop in order", "kill", "stop process", "restart node", "snapshot", "reset state"])
def test_what_acts_on_a_run_goes_on_when_the_backend_ends(tmp_path, monkeypatch, act, resident, extra_args):
    # In a session of its own no signal meant for the backend reaches it, and a
    # file takes what it prints once nobody would read a pipe
    tool = _make_reporting_tool(tmp_path)
    monkeypatch.setattr(execution.paths, "find_bin_tool", lambda name: tool)
    monkeypatch.setattr(execution, "_refuse_unless_live", lambda *args: None)
    program = _relay(tmp_path) if resident else _general(tmp_path)
    Path(program.outputDir).mkdir(exist_ok=True)

    response = act(program)

    session, is_pipe, args = response.output.splitlines()
    assert int(session) != os.getsid(0)
    assert is_pipe == "False"
    assert args == f"-d {program.outputDir}{extra_args}"
    assert response.exitCode == 3


def test_a_launch_with_slurm_goes_on_when_the_backend_ends(tmp_path, monkeypatch):
    # debasher_exec ends once it has submitted the jobs: cut in the middle, it
    # would leave a run half submitted
    tool = _make_reporting_tool(tmp_path)
    monkeypatch.setattr(execution.paths, "find_bin_tool", lambda name: tool)
    program = _general(tmp_path)
    program.executionOptions.scheduler = "SLURM"

    response = execution.run_program(program)

    session, is_pipe, args = response.output.splitlines()
    assert int(session) != os.getsid(0)
    assert is_pipe == "False"
    assert "--sched SLURM" in args
    assert response.started is False and response.exitCode == 3


def test_a_stop_that_ended_in_a_hard_kill_is_told_from_one_in_order(tmp_path, monkeypatch):
    # 2 is the only sign of it (see debasher_stop_resident)
    monkeypatch.setattr(
        execution, "_run_debasher_dir_tool_in_own_session",
        lambda program, tool: (f"{tool}: forced\n", 2),
    )

    response = execution.stop_program(_relay(tmp_path))

    assert (response.output, response.exitCode) == ("debasher_stop_resident: forced\n", 2)


def test_a_tool_with_a_temporary_output_file_leaves_no_file_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(tool_sessions.tempfile, "tempdir", str(tmp_path))

    output, exit_code = tool_sessions.run_with_temp_output(
        [sys.executable, "-u", "-c", _REPORT_SESSION_AND_OUTPUT], dict(os.environ)
    )

    assert exit_code == 3
    assert output.splitlines()[2] == "to stderr"
    assert list(tmp_path.iterdir()) == []


def test_a_tool_that_does_not_end_in_time_is_killed_with_what_it_started(tmp_path, monkeypatch):
    monkeypatch.setattr(tool_sessions.tempfile, "tempdir", str(tmp_path))
    child_pid = tmp_path / "child.pid"
    script = (
        f"sleep 300 & echo $! > {child_pid}\n"
        "echo started\n"
        "wait\n"
    )

    with pytest.raises(tool_sessions.ToolTimedOut) as excinfo:
        tool_sessions.run_with_temp_output(["sh", "-c", script], dict(os.environ), timeout=1)

    assert excinfo.value.output == "started\n"
    pid = int(child_pid.read_text())
    deadline = time.monotonic() + 5
    while _is_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _is_alive(pid)
    assert [p for p in tmp_path.iterdir() if p.name.startswith("debasher_webui_")] == []


def _is_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A zombie is dead too: what matters is that it no longer runs
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split()[2] != "Z"
    except ProcessLookupError:
        # The process ended between the kill above and the read
        return False
    except FileNotFoundError:
        return True


# --- /process-statuses ------------------------------------------------------------


def _fake_debasher_status(tmp_path, monkeypatch, body):
    tool = tmp_path / "debasher_status"
    tool.write_text(f"#!/bin/sh\n{body}\n")
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(paths, "find_bin_tool", lambda name: tool if name == "debasher_status" else None)


def test_a_run_whose_debasher_exec_prepares_it_is_in_progress_with_no_process_in_progress(tmp_path, monkeypatch):
    # debasher_exec holds the lock while it prepares the run, and the
    # processes still show the statuses of the run before
    _fake_debasher_status(tmp_path, monkeypatch, 'echo "PROCESS: Step ; STATUS: TO-DO"\nexit 2')

    statuses = execution.get_process_statuses(_general(tmp_path))

    assert statuses.statuses == {"Step": "TO-DO"}
    assert statuses.runInProgress


def test_a_run_that_did_not_finish_is_not_in_progress(tmp_path, monkeypatch):
    _fake_debasher_status(tmp_path, monkeypatch, 'echo "PROCESS: Step ; STATUS: UNFINISHED"\nexit 3')

    assert not execution.get_process_statuses(_general(tmp_path)).runInProgress


# --- /run-tests -------------------------------------------------------------------


def _fake_debasher_test(tmp_path, monkeypatch, body):
    tool = tmp_path / "debasher_test"
    tool.write_text(f"#!/bin/sh\n{body}\n")
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(paths, "find_bin_tool", lambda name: tool if name == "debasher_test" else None)
    monkeypatch.setattr(execution.run_guard, "refuse_while_running", lambda *args: None)


@pytest.mark.parametrize(
    "exit_code, outcome",
    [(0, "passed"), (1, "failed"), (77, "noTests"), (2, "notRun"), (127, "notRun")],
)
def test_the_outcome_of_the_tests_comes_from_the_exit_status(tmp_path, monkeypatch, exit_code, outcome):
    _fake_debasher_test(tmp_path, monkeypatch, f'echo "tests of $1"\nexit {exit_code}')
    program = _general(tmp_path)

    response = execution.run_tests(program)

    assert response.outcome == outcome
    assert response.output == f"tests of {Path(program.homeDir).resolve()}\n"


def test_the_tests_run_the_program_as_it_is_saved_first(tmp_path, monkeypatch):
    _fake_debasher_test(tmp_path, monkeypatch, 'cat "$1/gen.sh" > /dev/null && echo saved')
    program = _general(tmp_path)

    response = execution.run_tests(program)

    assert response.output == "saved\n"
    assert response.digest
    assert persistence.load_program(program.homeDir).digest == response.digest


@pytest.mark.parametrize(
    "conda, docker, flags",
    [(False, False, ""), (True, False, "--conda-support "), (True, True, "--conda-support --docker-support ")],
)
def test_the_tests_prepare_the_environments_that_a_run_would(tmp_path, monkeypatch, conda, docker, flags):
    _fake_debasher_test(tmp_path, monkeypatch, 'echo "$*"')
    program = _general(
        tmp_path, executionOptions=ExecutionOptions(scheduler="BUILTIN", condaSupport=conda, dockerSupport=docker)
    )

    response = execution.run_tests(program)

    assert response.output == f"{flags}{Path(program.homeDir).resolve()}\n"


def test_a_backend_without_the_test_runner_refuses_before_saving(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "find_bin_tool", lambda name: None)
    monkeypatch.setattr(execution.run_guard, "refuse_while_running", lambda *args: None)
    program = _general(tmp_path)

    with pytest.raises(execution.HTTPException) as refused:
        execution.run_tests(program)

    assert refused.value.status_code == 500
    # Nothing is written into the home directory
    assert not Path(program.homeDir).exists() or not any(Path(program.homeDir).iterdir())


def test_the_tests_get_the_mod_dir_of_the_program(tmp_path, monkeypatch):
    _fake_debasher_test(tmp_path, monkeypatch, 'echo "mods: $DEBASHER_MOD_DIR"')
    monkeypatch.setenv("DEBASHER_MOD_DIR", "/the/server/one")

    with_mod_dir = _general(tmp_path, envVars={"DEBASHER_MOD_DIR": "/mods/a"})
    assert execution.run_tests(with_mod_dir).output == "mods: /mods/a\n"

    # A program without one does not get the one of the backend
    other = tmp_path / "other"
    other.mkdir()
    assert execution.run_tests(_general(other)).output == "mods: \n"


def test_a_long_test_report_keeps_its_end(tmp_path, monkeypatch):
    _fake_debasher_test(tmp_path, monkeypatch, "seq 1 20\necho summary\nexit 1")
    monkeypatch.setattr(execution.file_inspection, "MAX_INSPECT_LINES", 5)
    program = _general(tmp_path)

    output = execution.run_tests(program).output

    assert output.splitlines()[-5:] == ["17", "18", "19", "20", "summary"]
    assert "showing only the last 5" in output


def test_tests_that_do_not_end_in_time_are_reported(tmp_path, monkeypatch):
    _fake_debasher_test(tmp_path, monkeypatch, "echo running\nsleep 300")
    monkeypatch.setattr(execution, "RUN_TESTS_TIMEOUT_SECS", 1)
    program = _general(tmp_path)

    response = execution.run_tests(program)

    assert response.outcome == "timedOut"
    assert response.output == "running\n"


# --- program state --------------------------------------------------------------


def _exec_dir(outdir, process, *entries):
    exec_dir = outdir / "__exec__" / process
    exec_dir.mkdir(parents=True)
    for entry in entries:
        (exec_dir / entry).write_text("")


def test_a_resident_program_gives_an_array_partly_down_as_unfinished(tmp_path, monkeypatch):
    printed = "PROCESS: Relay ; STATUS: IN-PROGRESS\nPROCESS: Sink ; STATUS: UNFINISHED_BUT_RUNNABLE\n"
    monkeypatch.setattr(execution, "_run_debasher_dir_tool", lambda program, tool, outdir=None: (printed, 2))
    monkeypatch.setattr(execution, "_read_node_notices", lambda program: [])

    resident = execution.get_process_statuses(_relay(tmp_path))
    general = execution.get_process_statuses(_general(tmp_path))

    assert resident.statuses == {"Relay": "IN-PROGRESS", "Sink": "UNFINISHED"}
    assert resident.output == printed
    assert general.statuses["Sink"] == "UNFINISHED_BUT_RUNNABLE"


def test_an_output_directory_never_launched_has_no_program_state(tmp_path):
    assert not program_state.has_program_state(str(tmp_path / "missing"))
    assert not program_state.has_program_state(str(tmp_path))


def test_the_files_of_the_engine_alone_are_no_program_state(tmp_path):
    _exec_dir(tmp_path, "Relay", "Relay.opts", "Relay.stdout", "Relay.finished", "node_info")

    assert not program_state.has_program_state(str(tmp_path))


@pytest.mark.parametrize("entry", ["checkpoints", "log", "halted", "notice", "checkpoints_3", "log_0", "notice_2"])
def test_what_a_node_keeps_in_its_exec_directory_is_program_state(tmp_path, entry):
    _exec_dir(tmp_path, "Relay", "Relay.opts", entry)

    assert program_state.has_program_state(str(tmp_path))


def test_the_program_state_is_what_the_engine_resets():
    # The entries of the exec directory of a node that
    # debasher::_resident_tool_list_state_paths_of_process lists, which
    # debasher_reset_resident takes away
    tools = (Path(__file__).resolve().parents[2] / "engine" / "debasher_lib_resident_tools.sh").read_text()
    names = re.search(r"for name in ([a-z_ ]+); do\n\s+path=\$\(debasher::_resident_tool_get_node_execdir_entry", tools)

    assert names is not None
    for name in names.group(1).split():
        assert program_state._STATE_ENTRY_RE.match(name), name
        assert program_state._STATE_ENTRY_RE.match(f"{name}_4"), name


def test_what_a_process_left_in_its_output_directory_is_program_state(tmp_path):
    _exec_dir(tmp_path, "Relay", "Relay.opts")
    (tmp_path / "Relay").mkdir()
    (tmp_path / "Relay" / "result").write_text("")

    assert program_state.has_program_state(str(tmp_path))


def test_an_empty_output_directory_of_a_process_is_no_program_state(tmp_path):
    _exec_dir(tmp_path, "Relay", "Relay.opts")
    (tmp_path / "Relay").mkdir()

    assert not program_state.has_program_state(str(tmp_path))


# --- /run of a resident program -------------------------------------------------


# What debasher_exec saves of a launch before it launches anything: the
# command line, with the durability mode of a resident program added from its
# module (not for a validation, which launches nothing)
_SAVE_COMMAND_LINE = (
    'case " $* " in *" --validate "*|*" --check-proc-opts "*) ;; *)\n'
    '  prev=""; for word in "$@"; do\n'
    '    [ "$prev" = --outdir ] && outdir=$word; [ "$prev" = --pfile ] && pfile=$word; prev=$word\n'
    '  done\n'
    '  mode=durable; grep -q \'program_type "resident" "non-durable"\' "$pfile" && mode=non-durable\n'
    '  mkdir -p "$outdir"\n'
    '  { echo "cd /"; echo "$0 $* --durability $mode"; } > "$outdir/command_line.sh";;\n'
    "esac\n"
)


def _fake_debasher_exec(tmp_path, monkeypatch, body):
    tool = tmp_path / "debasher_exec"
    tool.write_text(f"#!/bin/sh\n{_SAVE_COMMAND_LINE}{body}\n")
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(paths, "find_bin_tool", lambda name: tool if name == "debasher_exec" else None)
    monkeypatch.setattr(execution, "_get_program_state", lambda program: ("unfinished", ""))


def test_a_resident_launch_answers_with_the_exit_code_and_output(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, 'echo "refused: $*"\nexit 1')
    program = _relay(tmp_path)

    response = execution.run_program(program)

    assert response.started is False
    assert response.exitCode == 1
    assert response.output.startswith("refused: --pfile")
    assert "--wait" not in response.output
    assert (tmp_path / "out" / ".debasher_webui_run.log").read_text() == response.output


def test_a_resident_launch_that_ends_with_0_has_started(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    program = _relay(tmp_path)

    response = execution.run_program(program)

    assert response.started is True
    assert response.exitCode == 0
    assert response.output == "launched\n"


def test_debasher_exec_gets_the_module_directories_of_the_program(tmp_path, monkeypatch):
    # The preamble loads the modules of the program from DEBASHER_MOD_DIR,
    # whatever the environment of the server holds
    monkeypatch.setenv("DEBASHER_MOD_DIR", "/the/server/one")
    _fake_debasher_exec(tmp_path, monkeypatch, 'echo "modules: $DEBASHER_MOD_DIR"')
    program = _general(
        tmp_path,
        envVars={"DEBASHER_MOD_DIR": "/mods/a:/mods/b"},
        executionOptions=ExecutionOptions(scheduler="SLURM"),
    )

    response = execution.run_program(program)

    assert response.output == "modules: /mods/a:/mods/b\n"


# --- a launch with the engine ---------------------------------------------------

_DEBASHER_EXEC = paths.find_bin_tool("debasher_exec")
_needs_engine = pytest.mark.skipif(_DEBASHER_EXEC is None, reason="debasher_exec not installed: run make install")


@_needs_engine
def test_a_launch_that_the_engine_refuses_is_reported_at_once(tmp_path):
    program = _relay(tmp_path, unreached_node=True)

    response = execution.run_program(program)

    assert response.started is False
    assert response.exitCode != 0
    assert "no round can reach Lone" in response.output


# A stand-in for the server: a process that leads its own process group, as
# the server does in its terminal, launches the program given as JSON, says
# that it did, and waits to be stopped
_SERVER = (
    "import sys, time\n"
    "from api.models import Program\n"
    "from api.routers import execution\n"
    "program = Program.model_validate_json(open(sys.argv[1]).read())\n"
    "print('answered', execution.run_program(program).started, flush=True)\n"
    "time.sleep(120)\n"
)


def _start_server(tmp_path):
    """Takes a directory; saves in it webui_hello_world with a process that
    lasts some seconds, and starts the stand-in of the server on it. Returns
    the program and the server."""
    shutil.copytree(_WEBUI_PROGRAMS_DIR / "webui_hello_world", tmp_path / "home")
    program = persistence.load_program(str(tmp_path / "home"))
    program.outputDir = str(tmp_path / "out")
    program.processes[0].code = program.processes[0].code.replace("    echo", "    sleep 3\n    echo")
    program.digest = persistence.save(program.homeDir, program).digest
    program_file = tmp_path / "program.json"
    program_file.write_text(program.model_dump_json())
    server = subprocess.Popen(
        [sys.executable, "-c", _SERVER, str(program_file)],
        cwd=Path(__file__).resolve().parents[2],
        start_new_session=True,
        stdout=subprocess.PIPE,
        text=True,
    )
    return program, server


def _stop_server(server):
    """Sends the interrupt of a terminal to the whole group of the server, as
    a Ctrl-C does, and waits for it to end."""
    os.killpg(server.pid, signal.SIGINT)
    server.wait(timeout=30)


def _wait_while_held(program, timeout_secs=60):
    deadline = time.monotonic() + timeout_secs
    while run_guard.debasher_exec_holds_lock(program.outputDir):
        assert time.monotonic() < deadline, "debasher_exec still holds the lock"
        time.sleep(0.2)


@_needs_engine
def test_a_run_goes_on_when_the_server_dies(tmp_path):
    program, server = _start_server(tmp_path)
    assert server.stdout.readline().strip() == "answered True"

    _stop_server(server)
    _wait_while_held(program)

    assert execution.get_process_statuses(program).statuses == {"hello_world": "FINISHED"}


@_needs_engine
def test_a_launch_whose_server_dies_during_the_validation_is_never_started(tmp_path):
    program, server = _start_server(tmp_path)
    # The validation holds the lock before /run answers
    deadline = time.monotonic() + 30
    while not run_guard.debasher_exec_holds_lock(program.outputDir):
        assert time.monotonic() < deadline, "the validation never took the lock"
        time.sleep(0.005)

    _stop_server(server)
    _wait_while_held(program)
    time.sleep(2)

    assert execution.get_process_statuses(program).statuses == {}


def _wait_for_statuses(program, expected, timeout_secs=30):
    deadline = time.monotonic() + timeout_secs
    while True:
        output, _ = execution._run_debasher_dir_tool(program, "debasher_status")
        statuses = execution._parse_process_statuses(output)
        if set(statuses.values()) == {expected} or time.monotonic() > deadline:
            return statuses
        time.sleep(0.5)


def _hard_kill(program):
    subprocess.run(
        [str(paths.find_bin_tool("debasher_stop")), "-d", program.outputDir],
        capture_output=True,
        timeout=60,
    )


@_needs_engine
def test_a_resident_program_is_launched_and_the_launch_ends(tmp_path):
    program = _relay(tmp_path)

    response = execution.run_program(program)

    try:
        assert response.exitCode == 0, response.output
        statuses = _wait_for_statuses(program, "IN-PROGRESS")
        assert statuses == {"Relay": "IN-PROGRESS", "Sink": "IN-PROGRESS", "Sup": "IN-PROGRESS"}
    finally:
        _hard_kill(program)


@_needs_engine
def test_a_resident_program_is_stopped_in_order_and_keeps_its_state(tmp_path):
    program = _relay(tmp_path)
    assert not execution.get_process_statuses(program).hasProgramState

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")

        response = execution.stop_program(program)

        assert response.exitCode == 0, response.output
        assert "stopped cleanly" in response.output
        statuses = execution.get_process_statuses(program)
        assert set(statuses.statuses.values()) == {"FINISHED"}
        assert statuses.hasProgramState
    finally:
        _hard_kill(program)


@_needs_engine
def test_a_resident_program_is_killed_at_once(tmp_path):
    program = _relay(tmp_path)

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")
        # A round leaves checkpoints: program state, which the next launch
        # resumes.
        assert execution.take_snapshot(program).exitCode == 0

        response = execution.kill_program(program)

        assert response.exitCode == 0, response.output
        statuses = execution.get_process_statuses(program)
        assert "IN-PROGRESS" not in statuses.statuses.values()
        assert set(statuses.statuses.values()) != {"FINISHED"}
        assert statuses.hasProgramState
    finally:
        _hard_kill(program)


def _node_pid(program, process):
    pid_file = Path(program.outputDir) / "__exec__" / process / f"{process}.id"
    try:
        return pid_file.read_text().strip()
    except FileNotFoundError:
        return None


@_needs_engine
def test_a_restarted_node_is_relaunched_by_the_supervisor(tmp_path):
    program = _relay(tmp_path)

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")
        first_pid = _node_pid(program, "Sink")

        response = execution.restart_node(execution.StopProcessRequest(program=program, processName="Sink"))

        assert response.exitCode == 0, response.output
        deadline = time.monotonic() + 60
        while _node_pid(program, "Sink") in (first_pid, None) and time.monotonic() < deadline:
            time.sleep(0.5)
        assert _node_pid(program, "Sink") not in (first_pid, None)
        statuses = _wait_for_statuses(program, "IN-PROGRESS")
        assert statuses == {"Relay": "IN-PROGRESS", "Sink": "IN-PROGRESS", "Sup": "IN-PROGRESS"}
    finally:
        _hard_kill(program)


@_needs_engine
@pytest.mark.parametrize("flag_value, expected", [("true", True), ("", False)])
def test_the_launch_says_whether_the_supervisor_holds_the_fifos(tmp_path, flag_value, expected):
    program = _relay(tmp_path, programOptions={"-no-hold-fifos": flag_value})

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")

        # The tab may hold other program options than those of the launch.
        edited = program.model_copy(update={"programOptions": {}})
        response = execution.was_launched_with_no_hold_fifos(edited)

        assert response.launchedWithNoHoldFifos is expected
    finally:
        _hard_kill(program)


def test_a_program_never_launched_or_without_a_supervisor_holds_its_fifos(tmp_path):
    assert not execution.was_launched_with_no_hold_fifos(_relay(tmp_path)).launchedWithNoHoldFifos
    assert not execution.was_launched_with_no_hold_fifos(
        _relay(tmp_path, with_supervisor=False)
    ).launchedWithNoHoldFifos


# --- snapshots ------------------------------------------------------------------


def _wait_for_text(path, text, timeout_secs=60):
    deadline = time.monotonic() + timeout_secs
    while time.monotonic() < deadline:
        if path.exists() and text in path.read_text():
            return True
        time.sleep(0.5)
    return False


@_needs_engine
def test_a_snapshot_closes_a_round_at_every_node(tmp_path):
    program = _relay(tmp_path)

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")

        response = execution.take_snapshot(program)

        assert response.exitCode == 0, response.output
        assert response.epoch is not None
        assert f"Round {response.epoch} closed at every node" in response.output
        assert response.pendingNodes == []
    finally:
        _hard_kill(program)


@_needs_engine
def test_the_launch_starts_periodic_snapshots_that_end_with_the_program(tmp_path):
    program = _relay(tmp_path, executionOptions=ExecutionOptions(scheduler="BUILTIN", snapshotEverySecs="2"))
    snapshot_log = tmp_path / "out" / ".debasher_webui_snapshots.log"

    try:
        assert execution.run_program(program).exitCode == 0

        assert _wait_for_text(snapshot_log, "closed at every node"), snapshot_log.read_text()

        assert execution.stop_program(program).exitCode == 0
        assert _wait_for_text(snapshot_log, "is running any more, no more rounds"), snapshot_log.read_text()
    finally:
        _hard_kill(program)


def test_a_snapshot_period_that_is_not_a_positive_number_launches_nothing(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, f"touch {tmp_path / 'launched'}")
    program = _relay(tmp_path, executionOptions=ExecutionOptions(scheduler="BUILTIN", snapshotEverySecs="0"))

    with pytest.raises(execution.HTTPException) as refused:
        execution.run_program(program)

    assert refused.value.status_code == 400
    assert not (tmp_path / "launched").exists()


def test_a_round_that_did_not_close_names_its_nodes(tmp_path, monkeypatch):
    output = (
        "Error: no checkpoint of round 1759000000123 or of a newer one at Sink Relay:1\n"
        "Warning: round 1759000000123 did not close at every node of out\n"
    )
    monkeypatch.setattr(execution, "_run_debasher_dir_tool_in_own_session", lambda program, tool: (output, 2))

    response = execution.take_snapshot(_relay(tmp_path))

    assert response.exitCode == 2
    assert response.epoch == 1759000000123
    assert response.pendingNodes == ["Sink", "Relay:1"]


# --- inspecting a node ----------------------------------------------------------------


def _inspect(program, process, command, **fields):
    return execution.inspect_node(
        execution.InspectNodeRequest(program=program, processName=process, command=command, **fields)
    )


def _write_external(program, fifo, payload):
    path = Path(program.outputDir) / "__fifos__" / "Relay" / fifo
    subprocess.run(
        ["bash", "-c", 'printf "%s\n" "$1" > "$2"', "_", f'{{"type": "DATA", "payload": {payload}}}', str(path)],
        check=True,
        timeout=30,
    )


@_needs_engine
def test_the_state_of_a_node_is_read_by_the_engine_tool(tmp_path):
    program = _relay(tmp_path)
    relay, sink = program.processes[:2]
    relay.nodeCode.processData = 'self.send_data("outf", packet)'
    sink.nodeCode.processData = "pass"

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")
        _write_external(program, "relay_ext", '"a1"')
        epoch = execution.take_snapshot(program).epoch
        assert epoch is not None

        summary = _inspect(program, "Relay", "summary")
        checkpoint = _inspect(program, "Relay", "checkpoint", epoch=epoch)
        every_port = _inspect(program, "Relay", "log")
        one_port = _inspect(program, "Relay", "log", port="ext")

        assert summary.error is None
        assert summary.result["task_state"] == "alive"
        assert [c["epoch"] for c in summary.result["checkpoints"]] == [epoch]
        assert checkpoint.result["readable"]
        assert checkpoint.result["epoch"] == epoch
        assert {r["port"] for r in every_port.result["records"]} == {"ext", "control"}
        assert [(r["port"], r["payload"]) for r in one_port.result["records"]] == [("ext", "a1")]
    finally:
        _hard_kill(program)


@_needs_engine
def test_an_error_of_the_engine_tool_comes_back_without_the_loading_lines(tmp_path):
    program = _relay(tmp_path)

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")

        supervisor = _inspect(program, "Sup", "summary")
        no_checkpoint = _inspect(program, "Relay", "checkpoint", epoch=1)

        assert supervisor.result is None
        assert supervisor.error.startswith("Error: Sup is the Supervisor, which keeps no node state")
        assert "Loading module" not in supervisor.error
        assert "retains no checkpoint of epoch 1" in no_checkpoint.error
    finally:
        _hard_kill(program)


def test_a_checkpoint_is_asked_for_by_its_epoch(tmp_path):
    with pytest.raises(execution.HTTPException) as raised:
        _inspect(_relay(tmp_path), "Relay", "checkpoint")

    assert raised.value.status_code == 422


_WEBUI_PROGRAMS_DIR = Path(__file__).resolve().parents[2] / "data" / "webui_programs"


def _batch_launcher(tmp_path):
    """webui_batch_launcher, with webui_batch_greet, the general program that
    its launcher node runs, saved side by side, as it names it."""
    for name in ("webui_batch_launcher", "webui_batch_greet"):
        shutil.copytree(_WEBUI_PROGRAMS_DIR / name, tmp_path / name)
    program = persistence.load_program(str(tmp_path / "webui_batch_launcher"))
    program.outputDir = str(tmp_path / "out")
    return program


def _request(program, text, run):
    path = Path(program.outputDir) / "__fifos__" / "Launch" / "requests"
    line = json.dumps({"type": "DATA", "payload": {"opts": {"-text": text, "-secs": "0"}, "run": run}})
    subprocess.run(["bash", "-c", 'printf "%s\n" "$1" > "$2"', "_", line, str(path)], check=True, timeout=30)


@_needs_engine
def test_the_batch_runs_of_a_launcher_node_and_the_status_of_one(tmp_path):
    program = _batch_launcher(tmp_path)

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")
        _request(program, "world", "r1")
        _request(program, "fail", "r2")

        def ended():
            runs = _inspect(program, "Launch", "runs").result["runs"]
            return [r["state"] for r in runs] == ["finished", "failed"]

        deadline = time.monotonic() + 60
        while not ended() and time.monotonic() < deadline:
            time.sleep(0.5)

        runs = _inspect(program, "Launch", "runs").result
        finished, failed = runs["runs"]
        status = execution.get_batch_run_status(
            execution.BatchRunStatusRequest(program=program, runDir=finished["run_dir"])
        )
        not_a_launcher = _inspect(program, "Report", "runs")

        assert [(r["run"], r["state"]) for r in runs["runs"]] == [("r1", "finished"), ("r2", "failed")]
        assert failed["exit_code"] != 0
        assert "PROCESS: greet ; STATUS: FINISHED" in status.output
        assert "not a launcher node" in not_a_launcher.error
    finally:
        _hard_kill(program)


# --- the notices of the nodes ------------------------------------------------------


def _wait_for_notices(program, expected, timeout_secs=60):
    deadline = time.monotonic() + timeout_secs
    while True:
        notices = [(n.process, n.level, n.text) for n in execution.get_process_statuses(program).notices]
        if notices == expected or time.monotonic() > deadline:
            return notices
        time.sleep(0.5)


@_needs_engine
def test_the_notices_of_the_nodes_come_with_the_process_statuses(tmp_path):
    program = _batch_launcher(tmp_path)

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")
        assert execution.get_process_statuses(program).notices == []

        _request(program, "fail", "r1")

        assert _wait_for_notices(program, [("Report", "warning", "1 batch run(s) failed")]) == [
            ("Report", "warning", "1 batch run(s) failed")
        ]
    finally:
        _hard_kill(program)


@_needs_engine
def test_a_relaunched_node_sets_again_the_notice_that_follows_from_its_state(tmp_path):
    program = _batch_launcher(tmp_path)
    expected = [("Report", "warning", "1 batch run(s) failed")]

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")
        _request(program, "fail", "r1")
        assert _wait_for_notices(program, expected) == expected
        # The failure is then below the checkpoint, and the relaunched node
        # does not replay it: restore_node_state() sets the notice again.
        assert execution.take_snapshot(program).exitCode == 0
        first_pid = _node_pid(program, "Report")

        assert execution.restart_node(execution.StopProcessRequest(program=program, processName="Report")).exitCode == 0
        deadline = time.monotonic() + 60
        while _node_pid(program, "Report") in (first_pid, None) and time.monotonic() < deadline:
            time.sleep(0.5)

        assert _node_pid(program, "Report") not in (first_pid, None)
        _wait_for_statuses(program, "IN-PROGRESS")
        assert _wait_for_notices(program, expected) == expected
    finally:
        _hard_kill(program)


def test_a_failure_of_the_tool_gives_no_notices(tmp_path, monkeypatch):
    tool = tmp_path / "debasher_inspect_resident"
    tool.write_text("#!/bin/sh\necho 'not json'\n")
    tool.chmod(0o755)
    monkeypatch.setattr(paths, "find_bin_tool", lambda name: tool if name == "debasher_inspect_resident" else None)

    assert execution._read_node_notices(_relay(tmp_path)) == []


# --- talking to the FIFOs of a resident program ---------------------------------------


def _running_sum(tmp_path):
    shutil.copytree(_WEBUI_PROGRAMS_DIR / "webui_running_sum", tmp_path / "webui_running_sum")
    program = persistence.load_program(str(tmp_path / "webui_running_sum"))
    program.outputDir = str(tmp_path / "out")
    return program


def _read_next(program):
    """The next envelope of the output read outside the program, reading
    again while nothing arrives, as the frontend does."""
    request = execution.FifoRequest(program=program, processName="Accumulate", optionLabel="-outsum")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        response = execution.read_resident_fifo(request)
        if not response.timedOut:
            return response
    raise AssertionError("nothing arrived on the output")


@_needs_engine
def test_messages_are_written_into_an_external_input_and_read_from_an_output(tmp_path):
    program = _running_sum(tmp_path)

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")

        written = [
            execution.write_resident_fifo(
                execution.ResidentFifoWriteRequest(
                    program=program, processName="Accumulate", optionLabel="-numbers", text=text
                )
            )
            for text in ("1", "2", "3")
        ]
        sums = [_read_next(program).envelope for _ in range(3)]
        epoch = execution.take_snapshot(program).epoch
        barrier = _read_next(program).envelope

        assert all(w.ok for w in written), written
        assert [(e.type, e.seq, e.payload) for e in sums] == [("DATA", 1, 1), ("DATA", 2, 3), ("DATA", 3, 6)]
        assert (barrier.type, barrier.payload["epoch"]) == ("BARRIER", epoch)
        # Opening and closing the output to read it never brings the node down.
        assert set(_wait_for_statuses(program, "IN-PROGRESS").values()) == {"IN-PROGRESS"}
    finally:
        _hard_kill(program)


@_needs_engine
def test_text_that_is_not_json_is_never_written(tmp_path):
    program = _running_sum(tmp_path)

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")

        response = execution.write_resident_fifo(
            execution.ResidentFifoWriteRequest(
                program=program, processName="Accumulate", optionLabel="-numbers", text="one"
            )
        )
        log = _inspect(program, "Accumulate", "log").result

        assert not response.ok
        assert "Not JSON" in response.error
        assert log["records"] == []
    finally:
        _hard_kill(program)


def test_nothing_but_what_talk_to_fifos_offers_is_written_or_read_from_outside(tmp_path, monkeypatch):
    # The FIFOs exist: only the rule of what is reached from outside refuses
    monkeypatch.setattr(execution, "_find_existing_fifo", lambda request: pytest.fail("the FIFO was looked for"))
    program = _relay(tmp_path)

    # -inf of Sink is fed by Relay inside the program
    written = execution.write_resident_fifo(
        execution.ResidentFifoWriteRequest(program=program, processName="Sink", optionLabel="-inf", text="1")
    )
    # -outf of Relay is read by Sink
    read = execution.read_resident_fifo(
        execution.FifoRequest(program=program, processName="Relay", optionLabel="-outf")
    )

    assert not written.ok and "Only an external input of a node is written from outside" in written.error
    assert "Only a business output that no node reads is read from outside" in read.error


# --- what is decided from the program that runs, not from the request -------------


def test_a_fifo_is_judged_by_the_saved_program_not_by_the_edits_of_a_tab(tmp_path, monkeypatch):
    monkeypatch.setattr(execution, "_find_existing_fifo", lambda request: pytest.fail("the FIFO was looked for"))
    program = _relay(tmp_path)
    persistence.save(program.homeDir, program)
    # The connection removed in the tab: -outf of Relay looks unread
    edited = program.model_copy(update={"edges": []})

    read = execution.read_resident_fifo(
        execution.FifoRequest(program=edited, processName="Relay", optionLabel="-outf")
    )

    assert "Only a business output that no node reads is read from outside" in read.error


def test_a_node_is_not_relaunched_when_the_saved_program_has_a_supervisor(tmp_path, monkeypatch):
    monkeypatch.setattr(execution, "_refuse_unless_live", lambda *args: pytest.fail("the relaunch went on"))
    program = _relay(tmp_path)
    persistence.save(program.homeDir, program)
    # The Supervisor removed in the tab
    edited = program.model_copy(update={"processes": [p for p in program.processes if p.name != "Sup"]})

    with pytest.raises(execution.HTTPException) as refused:
        execution.relaunch_node(_node_request(edited, "Sink"))

    assert refused.value.status_code == 400


def test_a_restarted_node_is_left_to_the_supervisor_of_the_saved_program(tmp_path, monkeypatch):
    monkeypatch.setattr(execution, "_refuse_unless_live", lambda *args: None)
    monkeypatch.setattr(execution, "_run_debasher_dir_tool_in_own_session", lambda *args: ("stopped", 0))
    monkeypatch.setattr(node_relaunch, "relaunch_down_tasks", lambda *args: pytest.fail("a task was relaunched"))
    program = _relay(tmp_path)
    persistence.save(program.homeDir, program)
    edited = program.model_copy(update={"processes": [p for p in program.processes if p.name != "Sup"]})

    assert execution.restart_node(_node_request(edited, "Sink")).relaunched == []


def test_a_snapshot_goes_by_the_durability_mode_of_the_saved_program(tmp_path, monkeypatch):
    monkeypatch.setattr(execution, "_run_debasher_dir_tool_in_own_session", lambda *args: ("", 0))
    program = _relay(tmp_path)
    persistence.save(program.homeDir, program)

    assert execution.take_snapshot(program.model_copy(update={"durability": "non-durable"})).exitCode == 0


def test_the_program_of_a_run_is_the_saved_one_in_the_output_directory_of_the_request(tmp_path):
    program = _relay(tmp_path)
    never_saved = program.model_copy(update={"homeDir": ""})
    assert execution._get_program_of_run(program) is program
    assert execution._get_program_of_run(never_saved) is never_saved

    persistence.save(program.homeDir, program)
    edited = program.model_copy(update={"edges": [], "outputDir": str(tmp_path / "other")})

    of_run = execution._get_program_of_run(edited)
    assert len(of_run.edges) == 1
    assert of_run.outputDir == str(tmp_path / "other")


# --- relaunching a node without a Supervisor ---------------------------------------


def _wait_for_new_pid(program, process, old_pid, timeout_secs=60):
    deadline = time.monotonic() + timeout_secs
    while _node_pid(program, process) in (old_pid, None) and time.monotonic() < deadline:
        time.sleep(0.5)
    return _node_pid(program, process)


def _node_request(program, process):
    return execution.StopProcessRequest(program=program, processName=process)


@_needs_engine
def test_relaunch_node_brings_a_downed_node_back(tmp_path):
    program = _relay(tmp_path, with_supervisor=False)

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")
        relay_pid = _node_pid(program, "Relay")
        sink_pid = _node_pid(program, "Sink")

        nothing_down = execution.relaunch_node(_node_request(program, "Sink"))
        assert nothing_down.exitCode == 0
        assert nothing_down.relaunched == []
        assert _node_pid(program, "Sink") == sink_pid

        subprocess.run(
            [str(paths.find_bin_tool("debasher_stop")), "-d", program.outputDir, "-p", "Sink"],
            capture_output=True,
            timeout=60,
        )
        assert node_relaunch.wait_until_down(program.outputDir, "Sink")

        response = execution.relaunch_node(_node_request(program, "Sink"))

        assert response.exitCode == 0, response.output
        assert response.relaunched == ["Sink"]
        assert _wait_for_new_pid(program, "Sink", sink_pid) not in (sink_pid, None)
        assert _node_pid(program, "Relay") == relay_pid
        assert _wait_for_statuses(program, "IN-PROGRESS") == {"Relay": "IN-PROGRESS", "Sink": "IN-PROGRESS"}
    finally:
        _hard_kill(program)


@_needs_engine
def test_without_a_supervisor_a_restarted_node_is_relaunched_by_the_backend(tmp_path):
    program = _relay(tmp_path, with_supervisor=False)

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")
        sink_pid = _node_pid(program, "Sink")

        response = execution.restart_node(_node_request(program, "Sink"))

        assert response.exitCode == 0, response.output
        assert response.relaunched == ["Sink"]
        assert _wait_for_new_pid(program, "Sink", sink_pid) not in (sink_pid, None)
        assert _wait_for_statuses(program, "IN-PROGRESS") == {"Relay": "IN-PROGRESS", "Sink": "IN-PROGRESS"}
    finally:
        _hard_kill(program)


def test_a_node_is_not_relaunched_by_hand_where_a_supervisor_relaunches_it(tmp_path):
    with pytest.raises(execution.HTTPException) as refused:
        execution.relaunch_node(_node_request(_relay(tmp_path), "Sink"))

    assert refused.value.status_code == 400


# --- the actions on a node act on a live program only -----------------------------


def _with_statuses(monkeypatch, statuses):
    """Makes debasher_status report `statuses`, by process name, and the tools
    that act on a node fail the test if they run."""
    output = "".join(f"PROCESS: {name} ; STATUS: {status}\n" for name, status in statuses.items())
    monkeypatch.setattr(execution, "_run_debasher_dir_tool", lambda program, tool, outdir=None: (output, 0))
    monkeypatch.setattr(
        execution, "_run_debasher_dir_tool_in_own_session", lambda *args, **kwargs: pytest.fail("a tool ran")
    )
    monkeypatch.setattr(node_relaunch, "relaunch_down_tasks", lambda *args: pytest.fail("a task was relaunched"))


def _hold_outdir_lock(output_dir):
    """Holds the lock of `output_dir` as a debasher_exec that launches the
    program does; returns the open lock file, which holds it until closed."""
    os.makedirs(output_dir, exist_ok=True)
    lock_file = open(os.path.join(output_dir, run_guard.OUTDIR_LOCK_BASENAME), "a")
    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return lock_file


@pytest.mark.parametrize("statuses", [{"Relay": "FINISHED", "Sink": "UNFINISHED"}, {}], ids=["stopped", "new"])
def test_a_node_of_a_program_that_is_not_live_is_neither_restarted_nor_relaunched(tmp_path, monkeypatch, statuses):
    _with_statuses(monkeypatch, statuses)
    program = _relay(tmp_path, with_supervisor=False)

    for action in (execution.restart_node, execution.relaunch_node):
        with pytest.raises(execution.HTTPException) as refused:
            action(_node_request(program, "Sink"))
        assert refused.value.status_code == 409
        assert "not live" in refused.value.detail


def test_a_node_is_not_relaunched_while_a_debasher_exec_launches_the_program(tmp_path, monkeypatch):
    # Relay already runs, Sink not yet: its .id of the run before names a PID
    # that is gone, and a relaunch now would give it a second incarnation
    _with_statuses(monkeypatch, {"Relay": "IN-PROGRESS", "Sink": "UNFINISHED"})
    program = _relay(tmp_path, with_supervisor=False)

    with _hold_outdir_lock(program.outputDir):
        for action in (execution.restart_node, execution.relaunch_node):
            with pytest.raises(execution.HTTPException) as refused:
                action(_node_request(program, "Sink"))
            assert refused.value.status_code == 409
            assert "still launching or validating the program" in refused.value.detail


def test_a_node_of_a_live_program_is_relaunched(tmp_path, monkeypatch):
    _with_statuses(monkeypatch, {"Relay": "IN-PROGRESS", "Sink": "UNFINISHED"})
    relaunched = []
    monkeypatch.setattr(
        node_relaunch,
        "relaunch_down_tasks",
        lambda output_dir, process, env: relaunched.append(process) or node_relaunch.RelaunchResult([process], "", 0),
    )

    program = _relay(tmp_path, with_supervisor=False)
    os.makedirs(program.outputDir)

    response = execution.relaunch_node(_node_request(program, "Sink"))

    assert response.relaunched == ["Sink"] and relaunched == ["Sink"]


def test_only_a_node_of_a_resident_program_other_than_the_supervisor_is_restarted(tmp_path, monkeypatch):
    _with_statuses(monkeypatch, {"Relay": "IN-PROGRESS", "Sink": "IN-PROGRESS"})
    resident = _relay(tmp_path)
    supervisor = next(process.name for process in resident.processes if process.nodeKind == "Supervisor")

    for program, process in ((_general(tmp_path), "Step"), (resident, supervisor)):
        with pytest.raises(execution.HTTPException) as refused:
            execution.restart_node(_node_request(program, process))
        assert refused.value.status_code == 400


def test_a_task_still_running_after_the_timeout_is_not_down(tmp_path):
    exec_dir = tmp_path / "__exec__" / "Sink"
    exec_dir.mkdir(parents=True)
    (exec_dir / "Sink.id").write_text(f"{os.getpid()}\n")

    started = time.monotonic()
    assert not node_relaunch.wait_until_down(str(tmp_path), "Sink", timeout_secs=0.5)
    assert time.monotonic() - started < 5


def test_a_restart_whose_stop_leaves_a_task_running_relaunches_nothing(tmp_path, monkeypatch):
    _with_statuses(monkeypatch, {"Relay": "IN-PROGRESS", "Sink": "IN-PROGRESS"})
    # The stop kills nothing: the task of Sink is this test, which runs on
    monkeypatch.setattr(execution, "_run_debasher_dir_tool_in_own_session", lambda *args, **kwargs: ("stopped\n", 0))
    wait = node_relaunch.wait_until_down
    monkeypatch.setattr(node_relaunch, "wait_until_down", lambda output_dir, process: wait(output_dir, process, 0.5))
    program = _relay(tmp_path, with_supervisor=False)
    exec_dir = Path(program.outputDir) / "__exec__" / "Sink"
    exec_dir.mkdir(parents=True)
    (exec_dir / "Sink.id").write_text(f"{os.getpid()}\n")

    response = execution.restart_node(_node_request(program, "Sink"))

    assert response.exitCode == 1
    assert "some task of Sink still runs after the stop" in response.output
    assert response.relaunched == []


def _dead_pid():
    finished = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
    return finished.stdout.strip()


def test_only_the_tasks_that_did_not_end_cleanly_and_whose_pid_is_gone_are_down(tmp_path):
    exec_dir = tmp_path / "__exec__" / "Work"
    exec_dir.mkdir(parents=True)
    (exec_dir / "Work_0.id").write_text(f"{os.getpid()}\n")
    (exec_dir / "Work_1.id").write_text(f"{_dead_pid()}\n")
    (exec_dir / "Work_2.id").write_text("not a pid\n")
    (exec_dir / "Work_3.id").write_text(f"{_dead_pid()}\n")
    (exec_dir / "Work_3.finished").write_text("")
    # With its start time, as the engine writes it
    (exec_dir / "Work_4.id").write_text(f"{_dead_pid()}@Sun_Oct_11_10:00:00_2026\n")
    (exec_dir / "Work_5.id").write_text(f"{os.getpid()}@Sun_Oct_11_10:00:00_2026\n")
    (exec_dir / "Work_10.opts").write_text("")

    tasks = node_relaunch._list_tasks(str(tmp_path), "Work")

    assert [(task.stem, task.index) for task in tasks] == [
        ("Work_0", 0), ("Work_1", 1), ("Work_2", 2), ("Work_3", 3), ("Work_4", 4), ("Work_5", 5)
    ]
    # Work_3 ended cleanly, as a node does after a stop in order.
    assert [node_relaunch._is_down(task) for task in tasks] == [False, True, False, False, True, False]


_TRY_LOCK = (
    "import fcntl, sys\n"
    "f = open(sys.argv[1], 'a')\n"
    "try:\n"
    "    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
    "    print('locked')\n"
    "except BlockingIOError:\n"
    "    print('busy')\n"
)


def test_the_relaunch_lock_keeps_out_a_second_relaunch(tmp_path):
    lock_path = tmp_path / node_relaunch.RELAUNCH_LOCK_NAME

    def try_lock():
        return subprocess.run(
            [sys.executable, "-c", _TRY_LOCK, str(lock_path)], capture_output=True, text=True
        ).stdout.strip()

    with node_relaunch.hold_relaunch_lock(str(tmp_path)):
        assert try_lock() == "busy"
    assert try_lock() == "locked"


# --- resetting the program state ------------------------------------------------


@_needs_engine
@pytest.mark.parametrize("delete", [False, True])
def test_a_reset_takes_the_program_state_away(tmp_path, delete):
    program = _relay(tmp_path)
    out = tmp_path / "out"

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")
        assert execution.take_snapshot(program).exitCode == 0

        with pytest.raises(execution.HTTPException) as refused:
            execution.reset_program_state(execution.ResetProgramStateRequest(program=program))
        assert refused.value.status_code == 409

        assert execution.stop_program(program).exitCode == 0
        assert execution.get_process_statuses(program).hasProgramState

        response = execution.reset_program_state(
            execution.ResetProgramStateRequest(program=program, delete=delete)
        )

        assert response.exitCode == 0, response.output
        assert not execution.get_process_statuses(program).hasProgramState
        set_aside = list((out / "__reset__").glob("*/__exec__/*/checkpoints")) if (out / "__reset__").exists() else []
        assert bool(set_aside) is not delete
    finally:
        _hard_kill(program)


def test_a_general_program_has_no_program_state_to_reset(tmp_path):
    with pytest.raises(execution.HTTPException) as refused:
        execution.reset_program_state(execution.ResetProgramStateRequest(program=_general(tmp_path)))

    assert refused.value.status_code == 400


def test_a_resident_program_is_never_reset_by_emptying_its_output_directory(tmp_path):
    program = _relay(tmp_path)
    _with_program_state(tmp_path)
    checkpoints = tmp_path / "out" / "__exec__" / "Relay" / "checkpoints"

    with pytest.raises(execution.HTTPException) as refused:
        execution.reset_output_dir(program)

    assert refused.value.status_code == 400
    assert "/reset-program-state" in refused.value.detail
    assert checkpoints.exists()


@_needs_engine
def test_a_program_killed_before_it_kept_anything_starts_afresh(tmp_path):
    program = _relay(tmp_path)

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")

        assert execution.kill_program(program).exitCode == 0

        assert not execution.get_process_statuses(program).hasProgramState
    finally:
        _hard_kill(program)


# --- the launch record ------------------------------------------------------------


def _with_program_state(tmp_path):
    _exec_dir(tmp_path / "out", "Relay", "checkpoints")


def _with_code(program, process_data):
    changed = program.model_copy(deep=True)
    changed.processes[1].nodeCode.processData = process_data
    return changed


def test_the_comparison_leaves_out_every_description(tmp_path):
    program = _relay(tmp_path)
    described = program.model_copy(deep=True)
    described.description = "a relay"
    described.processes[0].description = "relays what comes from outside"
    described.processes[0].options[0].description = "what comes from outside"

    assert launch_record.make_compared_script(described) == launch_record.make_compared_script(program)
    assert launch_record.make_compared_script(_with_code(program, "pass")) != launch_record.make_compared_script(program)


def test_a_launch_that_ends_well_leaves_its_record(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    program = _relay(tmp_path)

    assert execution.run_program(program).exitCode == 0

    record = launch_record.read(program.outputDir)
    assert record is not None
    assert not launch_record.differs(record, program)
    assert set(record) == {"script", "tasksCodes"}


def test_a_launch_that_fails_leaves_the_previous_record(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, "exit 1")
    program = _relay(tmp_path)
    (tmp_path / "out").mkdir()
    launch_record.write(program.outputDir, program)
    _with_program_state(tmp_path)
    changed = _with_code(program, "pass")

    assert execution.run_program(changed, resumeChangedProgram=True).exitCode == 1

    assert launch_record.differs(launch_record.read(program.outputDir), changed)


def test_the_same_program_resumes_its_state_without_asking(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    program = _launched(_relay(tmp_path))
    _with_program_state(tmp_path)

    described = program.model_copy(deep=True)
    described.processes[1].description = "a new description"

    assert not execution.check_launch(described).needsConfirmation
    assert execution.run_program(described).exitCode == 0


@pytest.mark.parametrize(
    "change",
    [
        lambda program: _with_code(program, "pass"),
        lambda program: program.model_copy(update={"programOptions": {"-no-hold-fifos": "true"}}),
    ],
    ids=["code", "program-options"],
)
def test_a_changed_program_asks_before_resuming_its_state(tmp_path, monkeypatch, change):
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    program = _launched(_relay(tmp_path))
    _with_program_state(tmp_path)
    changed = change(program)

    check = execution.check_launch(changed)
    assert check.needsConfirmation and check.hasLaunchRecord

    with pytest.raises(execution.HTTPException) as refused:
        execution.run_program(changed)
    assert refused.value.status_code == 409
    assert refused.value.detail == {"code": "launch-record", "hasLaunchRecord": True}

    assert execution.run_program(changed, resumeChangedProgram=True).exitCode == 0
    assert not execution.check_launch(changed).needsConfirmation


def test_program_state_with_no_record_asks_too(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    program = _relay(tmp_path)
    _with_program_state(tmp_path)

    check = execution.check_launch(program)
    assert check.needsConfirmation and not check.hasLaunchRecord

    with pytest.raises(execution.HTTPException) as refused:
        execution.run_program(program)
    assert refused.value.detail == {"code": "launch-record", "hasLaunchRecord": False}


def test_a_program_with_no_state_never_asks(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    program = _launched(_relay(tmp_path))

    changed = _with_code(program, "pass")

    assert not execution.check_launch(changed).needsConfirmation
    assert execution.run_program(changed).exitCode == 0


@_needs_engine
def test_a_resumed_program_is_compared_with_its_launch_record(tmp_path):
    program = _relay(tmp_path)

    try:
        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")
        assert execution.take_snapshot(program).exitCode == 0
        assert execution.stop_program(program).exitCode == 0

        assert execution.run_program(program).exitCode == 0
        _wait_for_statuses(program, "IN-PROGRESS")
        assert execution.stop_program(program).exitCode == 0

        with pytest.raises(execution.HTTPException) as refused:
            execution.run_program(_with_code(program, "pass"))
        assert refused.value.status_code == 409
    finally:
        _hard_kill(program)


# --- a general run that outlives the tab ------------------------------------------

# A stand-in for debasher_exec that validates at once, and otherwise says in
# which session it runs and with which arguments, and then lives a while, as
# the built-in scheduler does.
_REPORT_AND_LIVE = (
    'case "$*" in *--validate*) echo "$*" > "$(dirname "$0")/validated"; exit 0;; esac\n'
    'python3 -c "import os; print(os.getsid(0))" > "$(dirname "$0")/session"\n'
    'echo "$*" > "$(dirname "$0")/args"\n'
    "sleep 30\n"
)


def test_a_general_run_of_the_built_in_scheduler_is_started_detached_in_its_own_session(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, _REPORT_AND_LIVE)
    program = _general(tmp_path)

    started_at = time.monotonic()
    response = execution.run_program(program)

    try:
        assert time.monotonic() - started_at < 10
        assert response.started is True and response.exitCode is None
        assert "--validate" in (tmp_path / "validated").read_text()
        assert _wait_for_text(tmp_path / "args", "--sched BUILTIN")
        assert "--wait" not in (tmp_path / "args").read_text()
        assert "--validate" not in (tmp_path / "args").read_text()
        assert _wait_for_text(tmp_path / "session", "")
        assert int((tmp_path / "session").read_text()) != os.getsid(0)
    finally:
        subprocess.run(["pkill", "-f", str(tmp_path / "debasher_exec")])


def test_each_check_of_a_program_gives_its_flag_and_answers_with_the_output(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, 'echo "given: $*"\necho "an error" >&2\nexit 1')
    program = _general(tmp_path)

    validated = execution.validate_program(program).output
    checked = execution.check_program_options(program).output

    assert "--validate" in validated and "--check-proc-opts" not in validated
    assert "--check-proc-opts" in checked and "--validate" not in checked
    assert "an error" in validated and "an error" in checked


def test_a_general_run_by_slurm_is_waited_for_and_its_failure_reported(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, 'echo "sbatch refused: $*"\nexit 1')
    program = _general(tmp_path, executionOptions=ExecutionOptions(scheduler="SLURM"))

    response = execution.run_program(program)

    assert response.started is False
    assert response.exitCode == 1
    assert response.output.startswith("sbatch refused: --pfile")
    assert "--wait" not in response.output


def test_stopping_a_general_run_reports_the_exit_code_of_the_tool(tmp_path, monkeypatch):
    tool = tmp_path / "debasher_stop"
    tool.write_text('#!/bin/sh\necho "stopped $*"\n')
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(paths, "find_bin_tool", lambda name: tool if name == "debasher_stop" else None)

    response = execution.stop_program(_general(tmp_path))

    assert response.exitCode == 0
    assert response.output == f"stopped -d {tmp_path / 'out'}\n"


def test_a_general_program_that_the_engine_refuses_is_reported_before_anything_is_launched(tmp_path, monkeypatch):
    _fake_debasher_exec(
        tmp_path,
        monkeypatch,
        'case "$*" in *--validate*) echo "Error: option not found for process Step"; exit 1;; esac\n'
        f"touch {tmp_path / 'launched'}",
    )
    program = _general(tmp_path)

    response = execution.run_program(program)

    assert response.started is False
    assert response.exitCode == 1
    assert "option not found for process Step" in response.output
    assert not (tmp_path / "launched").exists()


# --- a non-durable program ----------------------------------------------------------


def test_the_command_line_of_the_last_launch_gives_its_mode_and_program_options(tmp_path):
    (tmp_path / "command_line.sh").write_text(
        "cd /home/user\n"
        "/bin/debasher_exec --pfile /p/prog.sh --outdir /out --sched BUILTIN --builtinsched-cpus 4 "
        "--builtinsched-oneshot -text $'two\\nlines' -n 3 --conda-support -flag --durability non-durable\n"
    )

    command_line = launch_record.read_last_command_line(str(tmp_path))

    assert launch_record.get_durability(command_line) == "non-durable"
    assert launch_record.get_program_option_words(command_line) == ["-text", "two\nlines", "-n", "3", "-flag"]
    assert launch_record.get_durability(["--pfile", "/p/prog.sh"]) == "durable"
    assert launch_record.read_last_command_line(str(tmp_path / "missing")) is None


def test_the_options_of_debasher_exec_are_those_its_parser_takes():
    parser = (Path(__file__).resolve().parents[2] / "engine" / "debasher_exec.sh").read_text()
    labels = set(re.findall(r'^\s+"(--[a-z-]+)"\)', parser, re.MULTILINE))
    with_value = set(re.findall(r'require_opt_value "(--[a-z-]+)"', parser))

    assert labels == set(launch_record.DEBASHER_EXEC_OPTIONS)
    assert with_value == {label for label, takes_value in launch_record.DEBASHER_EXEC_OPTIONS.items() if takes_value}


def test_the_mode_is_read_from_the_command_line_that_the_engine_reads(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    program = _launched(_relay(tmp_path))
    _with_program_state(tmp_path)
    # A launch from outside the web UI in the other mode, after the record
    command_line = tmp_path / "out" / "command_line.sh"
    command_line.write_text(command_line.read_text().replace("--durability durable", "--durability non-durable"))

    check = execution.check_launch(program)

    assert check.needsConfirmation and check.durabilityChanged


def test_a_launch_since_the_record_that_did_not_end_well_asks(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    program = _launched(_relay(tmp_path))
    _with_program_state(tmp_path)
    assert not execution.check_launch(program).needsConfirmation

    # A launch of a changed program that failed after it started nodes: the
    # engine saved its command line, and the web UI left the record as it was
    _fake_debasher_exec(tmp_path, monkeypatch, "exit 1")
    changed = _with_code(program, "pass")
    assert execution.run_program(changed, resumeChangedProgram=True).exitCode == 1

    assert execution.check_launch(changed).needsConfirmation
    assert execution.check_launch(program).needsConfirmation


def _with_tasks_file(program, mode, code):
    """Puts Sink in `mode`, with `code` as its tasks file in Python."""
    changed = program.model_copy(deep=True)
    handler = {"array": "arrayCode", "generator": "generatorSizeCode"}[mode]
    changed.processes[1].optionsHandler = OptionsHandler(mode=mode, language="python", **{handler: code})
    return changed


@pytest.mark.parametrize("mode", ["array", "generator"])
def test_a_changed_tasks_file_in_python_asks_before_resuming(tmp_path, monkeypatch, mode):
    # The generated script names the file alone, and another number of tasks
    # needs a fresh start
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    program = _launched(_with_tasks_file(_relay(tmp_path), mode, "def tasks(run):\n    return [1]\n"))
    _with_program_state(tmp_path)

    assert not execution.check_launch(program).needsConfirmation
    assert not execution.check_launch(persistence.load_program(program.homeDir)).needsConfirmation
    changed = _with_tasks_file(program, mode, "def tasks(run):\n    return [1, 2]\n")
    assert execution.check_launch(changed).needsConfirmation


def test_a_record_with_no_tasks_files_asks_only_where_there_is_one(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    program = _launched(_relay(tmp_path))
    _with_program_state(tmp_path)
    record_path = tmp_path / "out" / launch_record.RECORD_NAME
    old_record = {"script": json.loads(record_path.read_text())["script"]}
    record_path.write_text(json.dumps(old_record))

    assert not execution.check_launch(program).needsConfirmation
    with_file = _with_tasks_file(program, "array", "def tasks(run):\n    return [1]")
    assert launch_record.differs({"script": launch_record.make_compared_script(with_file)}, with_file)


def test_a_record_written_with_the_program_options_still_counts_by_its_script(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    program = _launched(_relay(tmp_path))
    _with_program_state(tmp_path)
    record_path = tmp_path / "out" / launch_record.RECORD_NAME
    record = json.loads(record_path.read_text())
    record_path.write_text(json.dumps({**record, "programOptions": ["-old", "value"]}))

    assert not execution.check_launch(program).needsConfirmation
    assert execution.check_launch(_with_code(program, "pass")).needsConfirmation


def test_a_program_whose_mode_changed_asks_and_says_that_the_mode_changed(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    program = _launched(_relay(tmp_path))
    _with_program_state(tmp_path)

    unchanged = execution.check_launch(program)
    assert not unchanged.needsConfirmation and not unchanged.durabilityChanged

    changed = execution.check_launch(program.model_copy(update={"durability": "non-durable"}))
    assert changed.needsConfirmation and changed.durabilityChanged

    # Another change of the program is not a change of the mode
    assert not execution.check_launch(_with_code(program, "pass")).durabilityChanged

    # The other way round: the record of a non-durable program, and a durable one
    non_durable_home = tmp_path / "non_durable"
    non_durable_home.mkdir()
    non_durable = _launched(_relay(non_durable_home, durability="non-durable"))
    _with_program_state(non_durable_home)
    assert not execution.check_launch(non_durable).durabilityChanged
    back = execution.check_launch(non_durable.model_copy(update={"durability": "durable"}))
    assert back.needsConfirmation and back.durabilityChanged


def test_a_non_durable_program_starts_no_periodic_snapshots(tmp_path, monkeypatch):
    _fake_debasher_exec(tmp_path, monkeypatch, "echo launched")
    started = []
    monkeypatch.setattr(execution, "_start_periodic_snapshots", lambda program, period: started.append(period))
    options = ExecutionOptions(scheduler="BUILTIN", snapshotEverySecs="2")

    assert execution.run_program(_relay(tmp_path, durability="non-durable", executionOptions=options)).exitCode == 0
    assert started == []

    # A durable program with the same period, in a home of its own
    durable_home = tmp_path / "durable"
    durable_home.mkdir()
    assert execution.run_program(_relay(durable_home, executionOptions=options)).exitCode == 0
    assert started == ["2"]


def test_a_snapshot_of_a_non_durable_program_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(
        execution, "_run_debasher_dir_tool_in_own_session", lambda program, tool: pytest.fail("the tool ran")
    )
    with pytest.raises(execution.HTTPException) as refused:
        execution.take_snapshot(_relay(tmp_path, durability="non-durable"))
    assert refused.value.status_code == 400
    assert "non-durable" in refused.value.detail
