import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import (
    bash_text,
    file_inspection,
    launch_record,
    node_relaunch,
    paths,
    persistence,
    program_state,
    resident_fifos,
    run_guard,
    saving,
    tool_sessions,
)
from ..models import Program
from ..option_handler_generation import is_fanout_member
from ..resident_supervisor_wiring import NO_HOLD_FIFOS_LABEL

router = APIRouter(prefix="/api/execution", tags=["execution"])

# What the exit code of debasher_status says: 0 once every process has
# finished, 2 while there is a run in progress, and anything else that some
# process did not finish.
ProgramState = Literal["finished", "in-progress", "unfinished"]

# What "Run tests" reports (see "Running the tests" in doc/design_doc_webui.md)
TestOutcome = Literal["passed", "failed", "noTests", "notRun", "timedOut"]

_STATE_BY_EXIT_CODE: dict[int, ProgramState] = {
    0: "finished",
    run_guard.STATUS_IN_PROGRESS: "in-progress",
}


def _cap_tail_lines(text: str) -> str:
    """Takes the output of a tool; returns it, cut to its last
    MAX_INSPECT_LINES lines after a warning when it has more."""
    max_lines = file_inspection.MAX_INSPECT_LINES
    # The end is what matters in the output of a tool: the error of a process,
    # the last lines of a FIFO, the summary of a test report
    lines = text.splitlines(keepends=True)
    if len(lines) <= max_lines:
        return text

    return (
        f"Warning: output has more than {max_lines} lines, "
        f"showing only the last {max_lines}.\n\n"
    ) + "".join(lines[-max_lines:])


def _make_debasher_env(program: Program) -> dict[str, str]:
    """Takes a program; returns the environment of the server with the
    DEBASHER_MOD_DIR of the program (empty when the program sets none)."""
    env = os.environ.copy()
    env["DEBASHER_MOD_DIR"] = program.envVars.get("DEBASHER_MOD_DIR", "")
    return env


def _is_resident(program: Program) -> bool:
    """Takes a program; returns True when the program is resident."""
    return program.programType == "resident"


def _get_command_line_option_types(program: Program) -> dict[str, str]:
    """Takes a program; returns the data type of each of its command line
    options, by label."""
    types: dict[str, str] = {}
    for process in program.processes:
        for option in process.options:
            if option.commandLine and option.label not in types:
                types[option.label] = option.dataType
    # The flag of the Supervisor is not in the program model: script
    # generation writes it with the rest of the Supervisor.
    if _is_resident(program) and any(p.nodeKind == "Supervisor" for p in program.processes):
        types.setdefault(NO_HOLD_FIFOS_LABEL, "None")
    return types


def _make_execution_option_flags(program: Program) -> list[str]:
    """Takes a program; returns the flags that debasher_exec gets from its
    execution options: for a resident program, only `--sched BUILTIN` and the
    limits of the built-in scheduler."""
    exec_opts = program.executionOptions

    # The engine refuses any other scheduler for a resident program
    if _is_resident(program):
        flags = ["--sched", "BUILTIN"]
    else:
        flags = ["--sched", exec_opts.scheduler]

    if exec_opts.builtinSchedCpus:
        flags += ["--builtinsched-cpus", exec_opts.builtinSchedCpus]
    if exec_opts.builtinSchedMem:
        flags += ["--builtinsched-mem", exec_opts.builtinSchedMem]

    # The rest is meant for the Slurm scheduler or for general programs, or
    # would keep some task of a node from running at once
    if _is_resident(program):
        return flags

    if exec_opts.dfltNodes:
        flags += ["--dflt-nodes", exec_opts.dfltNodes]
    if exec_opts.dfltThrottle:
        flags += ["--dflt-throttle", exec_opts.dfltThrottle]
    if exec_opts.rerunOutdatedProcs:
        flags.append("--rerun-outdated-procs")
    if exec_opts.condaSupport:
        flags.append("--conda-support")
    if exec_opts.dockerSupport:
        flags.append("--docker-support")

    return flags


def _prepare_exec(program: Program) -> tuple[Path, persistence.SavedProgram]:
    """Takes a program; saves it into its home directory, as "Save" does, and
    returns the path of debasher_exec and what the save returned. Raises
    HTTPException: 500 when debasher_exec is not found, with nothing written,
    and what saving.save_or_refuse raises."""
    # Looked for before the save, so that nothing is written without it
    tool = paths.find_bin_tool("debasher_exec")
    if tool is None:
        raise HTTPException(status_code=500, detail="debasher_exec tool not found.")
    return tool, saving.save_or_refuse(program.homeDir, program)


def _make_debasher_exec_command(
    program: Program, tool: Path, script_path: Path, mode_flag: str | None
) -> list[str]:
    """Takes a program, the path of debasher_exec, that of the generated script
    and a flag such as `--validate`, or None to run the program; returns the
    command line, with the execution options and the program options."""
    command = [
        str(tool),
        "--pfile", str(script_path),
        "--outdir", program.outputDir,
        *_make_execution_option_flags(program),
    ]

    if mode_flag is not None:
        command.append(mode_flag)

    return command + _make_program_option_args(program)


def _make_program_option_args(program: Program) -> list[str]:
    """Takes a program; returns its program options as debasher_exec is given
    them: each label followed by its value, or alone for a flag. An option whose
    value is empty is left out."""
    args: list[str] = []
    option_types = _get_command_line_option_types(program)
    for label, value in program.programOptions.items():
        # A field left blank means that the option is not given, whereas the
        # engine would take an empty string for its value
        if not value:
            continue
        if option_types.get(label) == "None":
            args.append(label)
        else:
            args += [label, value]
    return args


def _run_debasher_dir_tool(program: Program, tool_name: str, outdir: str | None = None) -> tuple[str, int]:
    """Takes a program and the name of a tool whose only argument is "-d <dir>"
    (debasher_status); runs it on the output directory of the program, or on
    `outdir`. Returns what it printed, or that it was not found, and its exit
    code."""
    tool = paths.find_bin_tool(tool_name)
    if tool is None:
        return f"Error: {tool_name} tool not found.", 1

    command = [str(tool), "-d", outdir if outdir is not None else program.outputDir]

    result = subprocess.run(command, env=_make_debasher_env(program), capture_output=True, text=True)

    return result.stdout + result.stderr, result.returncode


def _run_debasher_dir_tool_in_own_session(
    program: Program, tool_name: str, extra_args: list[str] | None = None
) -> tuple[str, int]:
    """Takes a program and the name of a tool that takes "-d <dir>" and acts on
    a run (debasher_stop, for example), with `extra_args` to follow; runs it to
    its end. Returns what it printed, cut to its last lines, or that it was not
    found, and its exit code."""
    tool = paths.find_bin_tool(tool_name)
    if tool is None:
        return f"Error: {tool_name} tool not found.", 1

    # A session of its own and a file for its output, so that the backend
    # going away cannot cut the tool in the middle
    output, exit_code = tool_sessions.run_with_temp_output(
        [str(tool), "-d", program.outputDir, *(extra_args or [])], _make_debasher_env(program)
    )
    return _cap_tail_lines(output), exit_code


def _get_program_state(program: Program) -> tuple[ProgramState, str]:
    """Takes a program; returns the state of the run in its output directory and
    what debasher_status printed."""
    output, returncode = _run_debasher_dir_tool(program, "debasher_status")
    return _STATE_BY_EXIT_CODE.get(returncode, "unfinished"), output


def _run_debasher_process_tool(
    program: Program,
    tool_name: str,
    process_name: str,
    task_index: int | None = None,
    extra_args: list[str] | None = None,
) -> str:
    """Takes a program, the name of a tool that takes "-d <dir> -p <process> [-t
    <task>]" and a process name, with `task_index` for one task of a process
    that ran as several, and `extra_args` to follow; runs it. Returns what it
    printed, its error included when there is no file to show, cut to its last
    lines."""
    tool = paths.find_bin_tool(tool_name)
    if tool is None:
        return f"Error: {tool_name} tool not found."

    command = [str(tool), "-d", program.outputDir, "-p", process_name]
    if task_index is not None:
        command += ["-t", str(task_index)]
    if extra_args:
        command += extra_args

    result = subprocess.run(command, env=_make_debasher_env(program), capture_output=True, text=True)

    return _cap_tail_lines(result.stdout + result.stderr)


def _list_task_indices(outdir: str, process_name: str) -> list[int]:
    """Takes an output directory and a process name; returns, sorted, the
    indices of the tasks of the process that left some file, or an empty list
    for a process that ran as a single task or has not run."""
    exec_dir = Path(outdir) / "__exec__" / process_name

    if not exec_dir.is_dir():
        return []

    # The names that the engine gives to the files of a process that runs as
    # several tasks are <process>_<idx>.stdout, .sched_out and .opts; one that
    # runs as a single task has no index in them
    prefix = f"{process_name}_"
    indices: set[int] = set()

    # One listing stays cheap for the thousands of files of a large array,
    # where a tool run for each task would not
    for entry in exec_dir.iterdir():
        name = entry.name
        if not name.startswith(prefix):
            continue

        suffix = name[len(prefix):]
        for ext in (".stdout", ".sched_out", ".opts"):
            if suffix.endswith(ext):
                idx_str = suffix[: -len(ext)]
                if idx_str.isdigit():
                    indices.add(int(idx_str))
                break

    return sorted(indices)


# The line that debasher_status prints for each process, "PROCESS: <name> ;
# STATUS: <status>", whatever follows.
_PROCESS_STATUS_LINE_RE = re.compile(r"^PROCESS:\s*(\S+)\s*;\s*STATUS:\s*(\S+)")


def _parse_process_statuses(output: str) -> dict[str, str]:
    """Takes what debasher_status printed; returns the status of each process,
    by name."""
    statuses: dict[str, str] = {}
    for line in output.splitlines():
        match = _PROCESS_STATUS_LINE_RE.match(line.strip())
        if match:
            statuses[match.group(1)] = match.group(2)
    return statuses


class ListSchedulersResponse(BaseModel):
    schedulers: list[str]


@router.get("/schedulers", response_model=ListSchedulersResponse)
def list_schedulers() -> ListSchedulersResponse:
    """Takes nothing; returns the schedulers that a program can be run with on
    this machine: Slurm when sbatch is found, and the built-in scheduler
    always."""
    # As debasher::_determine_scheduler chooses when no scheduler is given
    schedulers = ["SLURM"] if shutil.which("sbatch") else []
    return ListSchedulersResponse(schedulers=[*schedulers, "BUILTIN"])


class RunProgramResponse(BaseModel):
    started: bool
    # The exit code of debasher_exec and what it printed, cut to its last
    # lines, when /run waited for it: a resident program, one run by Slurm, or
    # a validation that failed.
    exitCode: int | None = None
    output: str | None = None
    # The digest of the artifact that the launch wrote, when it got as far
    # as saving the program (see persistence.save).
    digest: str | None = None


_RUN_LOG_NAME = ".debasher_webui_run.log"

_SNAPSHOT_LOG_NAME = ".debasher_webui_snapshots.log"


def _prepare_run_log_path(program: Program) -> Path:
    """Takes a program; returns the path of its run log, whose directory is
    created when missing."""
    log_path = Path(program.outputDir) / _RUN_LOG_NAME
    log_path.parent.mkdir(parents=True, exist_ok=True)
    return log_path


def _read_snapshot_period(program: Program) -> str | None:
    """Takes a program; returns the period of its periodic snapshots, or None
    for none. Raises HTTPException 400 for one that is not a positive number of
    seconds."""
    period = program.executionOptions.snapshotEverySecs.strip()
    if not period:
        return None
    if not period.isdigit() or int(period) == 0:
        raise HTTPException(
            status_code=400,
            detail=f"The snapshot period must be a positive number of seconds, not '{period}'.",
        )
    return period


def _start_periodic_snapshots(program: Program, period: str) -> None:
    """Takes a program and a period in seconds; starts, detached,
    debasher_snapshot_resident --every on its output directory, with its output
    in the snapshot log. Returns nothing; raises HTTPException 500 when the tool
    is not found."""
    # Nothing has to stop the tool: it ends by itself once no node of the
    # program runs, whatever stopped the program
    tool = paths.find_bin_tool("debasher_snapshot_resident")
    if tool is None:
        raise HTTPException(status_code=500, detail="debasher_snapshot_resident tool not found.")

    tool_sessions.start_detached(
        [str(tool), "-d", program.outputDir, "--every", period],
        _make_debasher_env(program),
        Path(program.outputDir) / _SNAPSHOT_LOG_NAME,
    )


def _launch_and_wait(command: list[str], program: Program) -> RunProgramResponse:
    """Takes a command of debasher_exec and its program; runs the command to its
    end, in a session of its own. Returns whether it ended with 0, its exit code
    and what it printed, cut to its last lines."""
    # A file, read once debasher_exec ends: a pipe would be inherited by the
    # processes it launches, and waiting for its end would mean waiting for
    # theirs
    log_path = _prepare_run_log_path(program)
    exit_code = tool_sessions.run_in_own_session(command, _make_debasher_env(program), log_path)
    output = _cap_tail_lines(log_path.read_text(errors="replace"))
    return RunProgramResponse(started=exit_code == 0, exitCode=exit_code, output=output)


def _launch_resident_program(command: list[str], program: Program) -> RunProgramResponse:
    """Takes the command that launches a resident program, and the program; runs
    it to its end and, when it ends with 0, writes the launch record and starts
    the periodic snapshots. Returns what _launch_and_wait returns. Raises
    HTTPException 400, before launching, for a wrong snapshot period."""
    # A wrong period is refused before anything is launched
    period = _read_snapshot_period(program)

    response = _launch_and_wait(command, program)

    if response.exitCode == 0:
        # Only a launch that ended well leaves its record: after a failed
        # one, the program state may still be that of the previous record,
        # which has to stay so that the next launch asks again.
        launch_record.write(program.outputDir, program)
        # A non-durable program takes no snapshots: a period it kept from
        # its durable days is left alone
        if period is not None and program.durability != "non-durable":
            _start_periodic_snapshots(program, period)

    return response


class LaunchCheckResponse(BaseModel):
    hasProgramState: bool
    hasLaunchRecord: bool
    # Whether the launch has to ask first: there is program state, and no
    # launch record or one that differs from the program.
    needsConfirmation: bool
    # Whether the program declares a durability mode other than the one of
    # the launch that left the state: the engine refuses to resume it, so
    # only a reset is offered (see "The non-durable mode" in
    # doc/design_doc_resident.md).
    durabilityChanged: bool = False


def _check_launch(program: Program) -> LaunchCheckResponse:
    """Takes a resident program; returns whether its output directory holds
    program state and a launch record, and whether launching has to ask
    first."""
    # Without a record, the state comes from a run launched outside the web UI
    has_state = program_state.has_program_state(program.outputDir)
    record = launch_record.read(program.outputDir)
    # The program options and the durability mode of the last launch, from
    # the command line that the engine saved, as the engine reads the mode
    command_line = launch_record.read_last_command_line(program.outputDir)
    return LaunchCheckResponse(
        hasProgramState=has_state,
        hasLaunchRecord=record is not None,
        needsConfirmation=has_state and _differs_from_last_launch(program, record, command_line),
        durabilityChanged=(
            has_state
            and command_line is not None
            and launch_record.get_durability(command_line) != program.durability
        ),
    )


def _differs_from_last_launch(program: Program, record: dict | None, command_line: list[str] | None) -> bool:
    """Takes a resident program, its launch record and the words of the command
    line of its last launch, either None when there is none; returns whether
    the program may differ from the one that left the program state."""
    if record is None or command_line is None:
        return True
    # A launch since the record that did not end well, or that came from
    # outside the web UI, may have left state of another program: it errs on
    # the side of asking
    if launch_record.is_command_line_newer(program.outputDir):
        return True
    if launch_record.differs(record, program):
        return True
    # In the order in which the web UI gives them, as at the last launch
    return launch_record.get_program_option_words(command_line) != _make_program_option_args(program)


@router.post("/launch-check", response_model=LaunchCheckResponse)
def check_launch(program: Program) -> LaunchCheckResponse:
    """Takes a resident program; returns whether "Run program" has to ask before
    it launches (see _check_launch)."""
    return _check_launch(program)


# The code of the conflict with which /run answers when a resident program
# would resume program state that a different program produced.
LAUNCH_RECORD_CONFLICT = "launch-record"


@router.post("/run", response_model=RunProgramResponse)
def run_program(program: Program, resumeChangedProgram: bool = False) -> RunProgramResponse:
    """Takes a program; saves it and launches a run of it. Returns whether the
    run started, the digest of the save and, for a launch that this waits for,
    the exit code and the output of debasher_exec (see _launch). Raises
    HTTPException 409 while a run or a validation is in progress, 409 with the
    code "launch-record" for a resident program that would resume the program
    state of another one, unless `resumeChangedProgram`, and what _prepare_exec
    raises."""
    # Launching saves the program first (see _prepare_exec)
    run_guard.refuse_while_running(program, "run the program", program.homeDir)

    # The frontend has asked already, but another tab may have launched the
    # program in between
    if _is_resident(program) and not resumeChangedProgram:
        check = _check_launch(program)
        if check.needsConfirmation:
            raise HTTPException(
                status_code=409,
                detail={"code": LAUNCH_RECORD_CONFLICT, "hasLaunchRecord": check.hasLaunchRecord},
            )

    tool, saved = _prepare_exec(program)
    response = _launch(program, tool, saved.script_path)
    return response.model_copy(update={"digest": saved.digest})


def _launch(program: Program, tool: Path, script_path: Path) -> RunProgramResponse:
    """Takes a program just saved, the path of debasher_exec and that of the
    generated script; launches the run. Returns at once for the built-in
    scheduler, after a validation that passed; otherwise, and for a validation
    that failed, returns the exit code and the output of debasher_exec. The
    digest is left for run_program to add."""
    # No --wait: with the built-in scheduler it changes nothing, and with
    # Slurm it would keep debasher_exec alive for the whole run, only to wait.
    command = _make_debasher_exec_command(program, tool, script_path, None)

    if _is_resident(program):
        return _launch_resident_program(command, program)
    if program.executionOptions.scheduler != "BUILTIN":
        return _launch_and_wait(command, program)
    return _launch_with_built_in_scheduler(program, tool, script_path, command)


def _launch_with_built_in_scheduler(
    program: Program, tool: Path, script_path: Path, command: list[str]
) -> RunProgramResponse:
    """Takes a general program just saved, the path of debasher_exec, that of
    the generated script and the command of the run; validates the program,
    waiting for it, and then starts the run detached. Returns as soon as the
    run has started, or the exit code and the output of a validation that
    failed."""
    # debasher_exec lives as long as the run, so it cannot be waited for. The
    # validation reports at once a program that the engine refuses, which
    # would leave the output directory as it was, and the run phase would take
    # that for the end of a run
    validation = _make_debasher_exec_command(program, tool, script_path, "--validate")
    response = _launch_and_wait(validation, program)
    if response.exitCode != 0:
        return response

    # Detached, in a session of its own, so that a signal that stops the
    # server does not cut the run
    tool_sessions.start_detached(command, _make_debasher_env(program), _prepare_run_log_path(program))

    return RunProgramResponse(started=True)


class SavedOutputResponse(BaseModel):
    output: str
    # The digest of the artifact written before debasher_exec ran.
    digest: str


def _save_and_check(program: Program, action: str, mode_flag: str) -> SavedOutputResponse:
    """Takes a program, an action in words ("validate the program") and a flag
    such as `--validate`; saves the program, runs debasher_exec with the flag
    and waits for it. Returns what it printed and the digest of the save. Raises
    HTTPException 409 while a run or a validation is in progress, and what
    _prepare_exec raises."""
    run_guard.refuse_while_running(program, action, program.homeDir)
    tool, saved = _prepare_exec(program)
    command = _make_debasher_exec_command(program, tool, saved.script_path, mode_flag)

    result = subprocess.run(command, env=_make_debasher_env(program), capture_output=True, text=True)

    return SavedOutputResponse(output=result.stdout + result.stderr, digest=saved.digest)


@router.post("/validate", response_model=SavedOutputResponse)
def validate_program(program: Program) -> SavedOutputResponse:
    """Takes a program; saves it and runs debasher_exec --validate (see
    _save_and_check)."""
    return _save_and_check(program, "validate the program", "--validate")


@router.post("/check-program-options", response_model=SavedOutputResponse)
def check_program_options(program: Program) -> SavedOutputResponse:
    """Takes a program; saves it and runs debasher_exec --check-proc-opts (see
    _save_and_check)."""
    return _save_and_check(program, "check the program options", "--check-proc-opts")


# How long /run-tests waits for the test runner: business tests are meant
# to be quick, and a wait without end would hold the request for ever.
RUN_TESTS_TIMEOUT_SECS = 600

# The test outcome of each exit status of debasher_test; any other status
# means that the tests could not be run.
_TEST_OUTCOMES: dict[int, TestOutcome] = {0: "passed", 1: "failed", 77: "noTests"}


class RunTestsResponse(BaseModel):
    """The answer of /run-tests: the test outcome, the last lines of what the
    test runner printed, and the digest of the save."""

    outcome: TestOutcome
    output: str
    # The digest of the artifact written before running the tests.
    digest: str


@router.post("/run-tests", response_model=RunTestsResponse)
def run_tests(program: Program) -> RunTestsResponse:
    """Takes a program; saves it and runs its business tests with debasher_test.
    Returns their outcome, the last lines of what they printed and the digest of
    the save. Raises HTTPException 409 while a run or a validation is in
    progress, 500 when debasher_test is not found, and what
    saving.save_or_refuse raises."""
    # A save is refused during a run or a validation, and the tests run what
    # is saved
    run_guard.refuse_while_running(program, "run the tests", program.homeDir)
    # Looked for before the save, so that a refusal writes nothing
    tool = paths.find_bin_tool("debasher_test")
    if tool is None:
        raise HTTPException(status_code=500, detail="debasher_test tool not found.")
    # The tests run the program as it is in the editor, so it is saved first
    saved = saving.save_or_refuse(program.homeDir, program)

    command = [str(tool), *_make_environment_flags(program), str(saved.script_path.parent)]
    # Run within a bound: business tests are meant to be quick
    try:
        output, exit_code = tool_sessions.run_with_temp_output(
            command, _make_debasher_env(program), timeout=RUN_TESTS_TIMEOUT_SECS
        )
        # Any status but those of debasher_test means that the tests could
        # not be run
        outcome: TestOutcome = _TEST_OUTCOMES.get(exit_code, "notRun")
    except tool_sessions.ToolTimedOut as timed_out:
        # A timeout is an outcome to show, not an error of the request
        output = timed_out.output
        outcome = "timedOut"

    return RunTestsResponse(outcome=outcome, output=_cap_tail_lines(output), digest=saved.digest)


def _make_environment_flags(program: Program) -> list[str]:
    """Takes a program; returns the options with which debasher_test prepares,
    before the tests, the conda environments and docker images that a run of the
    program would."""
    flags = []
    if program.executionOptions.condaSupport:
        flags.append("--conda-support")
    if program.executionOptions.dockerSupport:
        flags.append("--docker-support")
    return flags


class ProgramStatusResponse(BaseModel):
    output: str
    state: ProgramState


@router.post("/status", response_model=ProgramStatusResponse)
def get_program_status(program: Program) -> ProgramStatusResponse:
    """Takes a program; returns the state of the run in its output directory and
    what debasher_status printed."""
    state, output = _get_program_state(program)
    return ProgramStatusResponse(output=output, state=state)


class NodeNotice(BaseModel):
    """The notice that a node of a resident program leaves for whoever
    watches the program."""

    process: str
    # The task of an array process, None for a process of one node.
    task: int | None = None
    level: str
    text: str
    set_at: float | None = None


class ProcessStatusesResponse(BaseModel):
    statuses: dict[str, str]
    # Whether debasher_status reports the run in progress: some process is
    # in progress, or a debasher_exec holds the lock of the output
    # directory, preparing the run or launching its processes, when every
    # process may still show the statuses of the run before.
    runInProgress: bool = False
    # What debasher_status printed, shown when a run did not finish.
    output: str = ""
    # Only for a resident program: whether its output directory holds
    # program state, which the next launch resumes; false otherwise.
    hasProgramState: bool = False
    # Only for a resident program: the notices of its nodes.
    notices: list[NodeNotice] = []


def _read_node_notices(program: Program) -> list[NodeNotice]:
    """Takes a resident program; returns the notices of its nodes, none when
    debasher_inspect_resident is not found or fails."""
    # A failure leaves the canvas without notices, and the statuses as they are
    tool = paths.find_bin_tool("debasher_inspect_resident")
    if tool is None:
        return []
    # One call for every node
    result = subprocess.run(
        [str(tool), "-d", program.outputDir, "notices"],
        env=_make_debasher_env(program),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return []
    try:
        return [NodeNotice(**notice) for notice in json.loads(result.stdout)["notices"]]
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        return []


@router.post("/process-statuses", response_model=ProcessStatusesResponse)
def get_process_statuses(program: Program) -> ProcessStatusesResponse:
    """Takes a program; returns the status of each process, whether there is a
    run in progress, what debasher_status printed and, for a resident program,
    whether there is program state and the notices of its nodes. The status
    UNFINISHED_BUT_RUNNABLE of a resident program is given as UNFINISHED. Without a run
    to report there are no statuses, and nothing is raised."""
    # A tool that fails prints no line of a process, which the frontend, that
    # asks all the time, shows as no color
    output, exit_code = _run_debasher_dir_tool(program, "debasher_status")
    statuses = _parse_process_statuses(output)
    resident = _is_resident(program)
    if resident:
        # No process of a resident program waits to be run later: an array
        # with some tasks ended cleanly and others down is down, as the
        # canvas, its legend and get_status of the MCP server show it. The
        # output is left as the tool printed it
        statuses = {
            name: "UNFINISHED" if status == "UNFINISHED_BUT_RUNNABLE" else status
            for name, status in statuses.items()
        }
    return ProcessStatusesResponse(
        statuses=statuses,
        runInProgress=exit_code == run_guard.STATUS_IN_PROGRESS,
        output=output,
        hasProgramState=resident and program_state.has_program_state(program.outputDir),
        # A program never launched has no node, and so no notice.
        notices=_read_node_notices(program) if resident and statuses else [],
    )


class ProcessTasksRequest(BaseModel):
    program: Program
    processName: str


class ProcessTasksResponse(BaseModel):
    # Empty for a process that ran as a single task; not contiguous when some
    # task has left no file yet.
    taskIndices: list[int]


@router.post("/process-tasks", response_model=ProcessTasksResponse)
def get_process_tasks(request: ProcessTasksRequest) -> ProcessTasksResponse:
    """Takes a program and a process name; returns the indices of the tasks that
    left some file (see _list_task_indices)."""
    return ProcessTasksResponse(
        taskIndices=_list_task_indices(request.program.outputDir, request.processName)
    )


class ProcessOutputRequest(BaseModel):
    program: Program
    processName: str
    # One task of a process that ran as several (see /process-tasks); omit for
    # a process that ran as a single task.
    taskIndex: int | None = None


class ProcessOutputResponse(BaseModel):
    output: str


@router.post("/process-stdout", response_model=ProcessOutputResponse)
def get_process_stdout(request: ProcessOutputRequest) -> ProcessOutputResponse:
    """Takes a program, a process name and, for a process that ran as several
    tasks, a task index; returns what the process wrote into its standard
    output, or that there is no such file."""
    output = _run_debasher_process_tool(
        request.program, "debasher_get_stdout", request.processName, request.taskIndex
    )
    return ProcessOutputResponse(output=output)


@router.post("/process-sched-out", response_model=ProcessOutputResponse)
def get_process_sched_out(request: ProcessOutputRequest) -> ProcessOutputResponse:
    """Takes a program, a process name and, for a process that ran as several
    tasks, a task index; returns the log of the task, or that there is no such
    file."""
    output = _run_debasher_process_tool(
        request.program, "debasher_get_sched_out", request.processName, request.taskIndex
    )
    return ProcessOutputResponse(output=output)


class FifoRequest(BaseModel):
    program: Program
    processName: str
    # The label of the FIFO option, to which the task gave the path of the FIFO.
    optionLabel: str
    # One task of a process that ran as several (see /process-tasks); omit for
    # a process that ran as a single task.
    taskIndex: int | None = None


class FifoUnavailable(Exception):
    """A FIFO that a request names and that cannot be used; the message says
    why."""


def _get_program_of_run(program: Program) -> Program:
    """Takes the program of a request; returns the one saved in its home
    directory, with the output directory of the request, or the program of the
    request when none can be loaded from there."""
    # What a run in progress runs is the saved program: every launch saves it
    # first, and no save goes through during the run. That of a tab may hold
    # edits made since
    if not program.homeDir.strip():
        return program
    try:
        saved = persistence.load_program(program.homeDir)
    except (OSError, ValueError):
        return program
    return saved.model_copy(update={"outputDir": program.outputDir})


def _refuse_resident_program(program: Program, endpoint: str) -> None:
    """Takes a program and the endpoint of a resident program that does what
    was asked for; returns nothing. Raises HTTPException 400 for a resident
    program."""
    if program.programType == "resident":
        raise HTTPException(
            status_code=400,
            detail=f"A resident program exchanges messages through its FIFOs, not lines of text: use {endpoint}.",
        )


def _refuse_connected_fifo(program: Program, process_name: str, option_label: str) -> None:
    """Takes a program, a process name and the label of an option, which may
    be a member of a fanout family; returns nothing. Raises FifoUnavailable
    when a connection of the program reaches the option or leaves it."""
    options = {
        (process.id, option.id)
        for process in program.processes
        for option in process.options
        if process.name == process_name
        and (option.label == option_label or is_fanout_member(option_label, option.label))
    }
    for edge in program.edges:
        if options & {(edge.sourceProcessId, edge.sourceOptionId), (edge.targetProcessId, edge.targetOptionId)}:
            raise FifoUnavailable(
                f"{process_name} {option_label} is connected inside the program, whose processes "
                "would lose the lines read here, or get those written here."
            )


def _find_fifo_path(request: FifoRequest) -> Path:
    """Takes a request that names a FIFO by its process, option and task;
    returns the path that the task gave the option. Raises FifoUnavailable
    when no task is named for a process that runs as several, or when the task
    has not defined the FIFO yet."""
    # The value of the option in the program may be an expression that only
    # the task expands, as the name of a FIFO of an array, which differs by
    # task: the .opts file of the task holds the path as the task gave it
    if request.taskIndex is None and _list_task_indices(request.program.outputDir, request.processName):
        raise FifoUnavailable(
            f"{request.processName} runs as several tasks: name the task whose FIFO {request.optionLabel} to use."
        )
    opts_path = _get_process_opts_path(request.program.outputDir, request.processName, request.taskIndex)
    value = _parse_opts_file(opts_path).get(request.optionLabel, "")
    if not value:
        task = "" if request.taskIndex is None else f" (task {request.taskIndex})"
        raise FifoUnavailable(
            f"The run has not defined the FIFO of {request.processName}{task} {request.optionLabel} yet."
        )
    return Path(value)


def _find_existing_fifo(request: FifoRequest) -> Path:
    """Takes a request that names a FIFO by its process, option and task;
    returns its path, to write or read it. Raises FifoUnavailable as
    _find_fifo_path does, and when there is no FIFO at that path."""
    path = _find_fifo_path(request)
    if not path.exists():
        raise FifoUnavailable(f"Fifo not found: {path} (has the owning process started yet?)")
    # Any option of a task has a value in its .opts file: writing a file that
    # the task writes, or reading it, would take it from the task
    if not stat.S_ISFIFO(path.stat().st_mode):
        raise FifoUnavailable(f"{path} is not a FIFO.")
    return path


@router.post("/fifo-mirror", response_model=ProcessOutputResponse)
def get_fifo_mirror(request: FifoRequest) -> ProcessOutputResponse:
    """Takes a program and a mirrored FIFO, by its process, option and task;
    returns the mirror log, or why there is none."""
    try:
        path = _find_fifo_path(request)
    except FifoUnavailable as exc:
        return ProcessOutputResponse(output=f"Error: {exc}")

    # The tool names a FIFO by its name under the directory of its process,
    # which already tells the tasks apart: no task index
    fifo_dir = Path(request.program.outputDir) / "__fifos__" / request.processName
    fifo_name = str(path.relative_to(fifo_dir)) if path.is_relative_to(fifo_dir) else path.name
    output = _run_debasher_process_tool(
        request.program, "debasher_get_fifo_mirror", request.processName, extra_args=["-f", fifo_name]
    )
    return ProcessOutputResponse(output=output)


# Opening a FIFO blocks until its other end is open, so each attempt is
# bounded, or a request could hang for ever. The frontend reads again after a
# read that timed out, so this bound sets only how often it asks.
_FIFO_WRITE_TIMEOUT_SECS = 8
_FIFO_READ_TIMEOUT_SECS = 8


class FifoWriteRequest(FifoRequest):
    text: str


class FifoWriteResponse(BaseModel):
    ok: bool
    error: str | None = None


@router.post("/fifo-write", response_model=FifoWriteResponse)
def write_fifo(request: FifoWriteRequest) -> FifoWriteResponse:
    """Takes a general program, a FIFO by its process, option and task, and a
    text; writes the text, as one line, into the FIFO. Returns whether it did
    and, if not, the error: a FIFO connected inside the program or that cannot
    be used (see _find_existing_fifo), or no reader within
    _FIFO_WRITE_TIMEOUT_SECS. Raises HTTPException 400 for a resident
    program."""
    program = _get_program_of_run(request.program)
    _refuse_resident_program(program, "/resident-fifo-write")
    try:
        _refuse_connected_fifo(program, request.processName, request.optionLabel)
        path = _find_existing_fifo(request)
    except FifoUnavailable as exc:
        return FifoWriteResponse(ok=False, error=str(exc))

    # A timeout means that no process is reading the FIFO
    try:
        result = subprocess.run(
            ["bash", "-c", 'printf "%s\n" "$1" > "$2"', "_", request.text, str(path)],
            capture_output=True,
            text=True,
            timeout=_FIFO_WRITE_TIMEOUT_SECS,
        )
    except subprocess.TimeoutExpired:
        # Each line opens and closes the FIFO: a process that reads it in one
        # loop gets the end of the file after the first line, and ends
        return FifoWriteResponse(
            ok=False,
            error=(
                "Timed out waiting for a reader on the input FIFO. If an earlier line went through, "
                "the process may have ended when its input was closed: Talk to FIFOs opens and closes "
                "the FIFO for each line, so the process has to open it again for each one."
            ),
        )

    if result.returncode != 0:
        return FifoWriteResponse(ok=False, error=result.stderr.strip() or "Write failed.")

    return FifoWriteResponse(ok=True)


class FifoReadResponse(BaseModel):
    line: str | None = None
    # Nothing written yet, which is no error: the frontend reads again.
    timedOut: bool = False
    error: str | None = None


@router.post("/fifo-read", response_model=FifoReadResponse)
def read_fifo(request: FifoRequest) -> FifoReadResponse:
    """Takes a general program and a FIFO by its process, option and task;
    reads one line from the FIFO. Returns the line, that none came within
    _FIFO_READ_TIMEOUT_SECS, or the error, as for a FIFO connected inside the
    program. Raises HTTPException 400 for a resident program."""
    program = _get_program_of_run(request.program)
    _refuse_resident_program(program, "/resident-fifo-read")
    try:
        _refuse_connected_fifo(program, request.processName, request.optionLabel)
        path = _find_existing_fifo(request)
    except FifoUnavailable as exc:
        return FifoReadResponse(error=str(exc))

    try:
        result = subprocess.run(
            ["bash", "-c", 'IFS= read -r line < "$1" && printf "%s" "$line"', "_", str(path)],
            capture_output=True,
            text=True,
            timeout=_FIFO_READ_TIMEOUT_SECS,
        )
    except subprocess.TimeoutExpired:
        return FifoReadResponse(timedOut=True)

    if result.returncode != 0:
        return FifoReadResponse(error=result.stderr.strip() or "Read failed.")

    return FifoReadResponse(line=result.stdout)


class ResidentFifoWriteRequest(FifoRequest):
    text: str
    # "json": `text` is any JSON value, the payload; "text": `text` is sent
    # as a JSON string.
    mode: Literal["json", "text"] = "json"


class ResidentEnvelope(BaseModel):
    type: str
    seq: int | None = None
    payload: Any = None


class ResidentFifoReadResponse(BaseModel):
    envelope: ResidentEnvelope | None = None
    # A line that does not parse as an envelope, as it was read.
    unparsable: str | None = None
    # Nothing arrived within the bound: the frontend reads again.
    timedOut: bool = False
    error: str | None = None


@router.post("/resident-fifo-write", response_model=FifoWriteResponse)
def write_resident_fifo(request: ResidentFifoWriteRequest) -> FifoWriteResponse:
    """Takes a resident program, a FIFO by its process, option and task, a
    payload and how it is written ("json" or "text"); writes the payload into
    the FIFO as a DATA envelope on one line, whole or not at all. Returns
    whether it did and, if not, the error. Done once the line is in the pipe,
    not once the node has logged it."""
    # A write into a FIFO that a node reads from another node, or into a
    # control port, would mix with the messages of the program
    role = resident_fifos.get_talk_role(_get_program_of_run(request.program), request.processName, request.optionLabel)
    if role != "input":
        return FifoWriteResponse(
            ok=False,
            error=f"Only an external input of a node is written from outside: {request.processName} "
            f"{request.optionLabel} is not one.",
        )
    try:
        path = _find_existing_fifo(request)
    except FifoUnavailable as exc:
        return FifoWriteResponse(ok=False, error=str(exc))
    try:
        resident_fifos.write_line(path, resident_fifos.make_data_line(resident_fifos.parse_payload(request.text, request.mode)))
    except resident_fifos.FifoError as exc:
        return FifoWriteResponse(ok=False, error=str(exc))
    return FifoWriteResponse(ok=True)


@router.post("/resident-fifo-read", response_model=ResidentFifoReadResponse)
def read_resident_fifo(request: FifoRequest) -> ResidentFifoReadResponse:
    """Takes a resident program and a FIFO by its process, option and task;
    takes the next envelope from the FIFO, skipping blank lines and HELLO.
    Returns the envelope, the line as it was when it is not one, that none came
    in time, or the error."""
    # A read from a FIFO that a node reads would take its messages
    role = resident_fifos.get_talk_role(_get_program_of_run(request.program), request.processName, request.optionLabel)
    if role != "output":
        return ResidentFifoReadResponse(
            error=f"Only a business output that no node reads is read from outside: {request.processName} "
            f"{request.optionLabel} is not one."
        )
    try:
        path = _find_existing_fifo(request)
    except FifoUnavailable as exc:
        return ResidentFifoReadResponse(error=str(exc))
    try:
        found = resident_fifos.read_envelope(path)
    except resident_fifos.FifoError as exc:
        return ResidentFifoReadResponse(error=str(exc))
    if found is None:
        return ResidentFifoReadResponse(timedOut=True)
    if found.unparsable is not None:
        return ResidentFifoReadResponse(unparsable=found.unparsable)
    return ResidentFifoReadResponse(envelope=ResidentEnvelope(type=found.type, seq=found.seq, payload=found.payload))


def _get_process_opts_path(outdir: str, process_name: str, task_index: int | None) -> Path:
    """Takes an output directory, a process name and a task index, or None for a
    process that ran as a single task; returns the path of its ".opts" file."""
    # No tool of the engine prints this file, whose name is the one that
    # debasher::_get_process_opts_filename gives
    exec_dir = Path(outdir) / "__exec__" / process_name
    if task_index is None:
        return exec_dir / f"{process_name}.opts"
    return exec_dir / f"{process_name}_{task_index}.opts"


@router.post("/process-opts", response_model=ProcessOutputResponse)
def get_process_opts(request: ProcessOutputRequest) -> ProcessOutputResponse:
    """Takes a program, a process name and, for a process that ran as several
    tasks, a task index; returns the text of its ".opts" file, cut to its first
    lines, or that there is no such file."""
    opts_path = _get_process_opts_path(
        request.program.outputDir, request.processName, request.taskIndex
    )
    try:
        output = file_inspection.read_text_capped(opts_path)
    except OSError:
        output = f"Error: options file for process {request.processName} could not be found!"

    return ProcessOutputResponse(output=output)


def _parse_opts_file(opts_path: Path) -> dict[str, str]:
    """Takes the path of an ".opts" file; returns the value of each option, by
    label, empty for a flag. No options for a missing file; a line that cannot
    be split is left out."""
    if not opts_path.is_file():
        return {}

    values: dict[str, str] = {}
    for line in opts_path.read_text().splitlines():
        if not line.strip():
            continue
        # An option on each line, its label and its value escaped with
        # printf '%q', as in `-i input\ file` or `--flag`
        try:
            tokens = bash_text.split_bash_words(line)
        except ValueError:
            continue
        if tokens:
            values[tokens[0]] = tokens[1] if len(tokens) > 1 else ""

    return values


class ProcessResolvedOptionsResponse(BaseModel):
    # The value of each option by label, empty when the process has not run.
    values: dict[str, str]


@router.post("/process-resolved-options", response_model=ProcessResolvedOptionsResponse)
def get_process_resolved_options(request: ProcessOutputRequest) -> ProcessResolvedOptionsResponse:
    """Takes a program, a process name and, for a process that ran as several
    tasks, a task index; returns the value that the process was given for each
    option, by label, none when it has not run."""
    opts_path = _get_process_opts_path(
        request.program.outputDir, request.processName, request.taskIndex
    )
    return ProcessResolvedOptionsResponse(values=_parse_opts_file(opts_path))


class InspectNodeRequest(BaseModel):
    program: Program
    processName: str
    # One task of an array or generator process (see /process-tasks); omit
    # for a process that runs as one node.
    taskIndex: int | None = None
    command: Literal["summary", "checkpoint", "log", "runs"]
    # The epoch of the checkpoint, for "checkpoint".
    epoch: int | None = None
    # The input port whose records "log" keeps; omit for every port.
    port: str | None = None


class InspectNodeResponse(BaseModel):
    # What debasher_inspect_resident printed, parsed; None on an error.
    result: Any = None
    error: str | None = None


def _make_inspection_args(request: InspectNodeRequest) -> list[str]:
    """Takes a request to inspect a node; returns the command of
    debasher_inspect_resident and its arguments. Raises HTTPException 422 for
    "checkpoint" without an epoch."""
    if request.command == "checkpoint":
        if request.epoch is None:
            raise HTTPException(status_code=422, detail="The checkpoint command needs an epoch.")
        return ["checkpoint", str(request.epoch)]
    if request.command == "log":
        # The latest records, cut at the same number of lines as the other
        # outputs.
        args = ["log", "--last", str(file_inspection.MAX_INSPECT_LINES)]
        if request.port is not None:
            args += ["--port", request.port]
        return args
    # "summary" and "runs" take no argument
    return [request.command]


@router.post("/inspect-node", response_model=InspectNodeResponse)
def inspect_node(request: InspectNodeRequest) -> InspectNodeResponse:
    """Takes a resident program, a process name, a task index for a process of
    several nodes, and what to read of the node; returns what
    debasher_inspect_resident printed, parsed, or the error. Raises what
    _make_inspection_args raises."""
    # The tool reads the files of the node, and the backend none of them
    tool = paths.find_bin_tool("debasher_inspect_resident")
    if tool is None:
        return InspectNodeResponse(error="Error: debasher_inspect_resident tool not found.")

    command = [str(tool), "-d", request.program.outputDir, "-p", request.processName]
    if request.taskIndex is not None:
        command += ["-t", str(request.taskIndex)]
    command += _make_inspection_args(request)

    result = subprocess.run(command, env=_make_debasher_env(request.program), capture_output=True, text=True)

    # The error of the tool, without what the engine says of loading the module
    if result.returncode != 0:
        messages = [line for line in result.stderr.splitlines() if not line.startswith("Loading module ")]
        error = "\n".join(messages).strip() or f"debasher_inspect_resident ended with exit code {result.returncode}."
        return InspectNodeResponse(error=_cap_tail_lines(error))

    try:
        return InspectNodeResponse(result=json.loads(result.stdout))
    except json.JSONDecodeError:
        # The first line says what went wrong, and stays whatever the cut
        return InspectNodeResponse(
            error=f"debasher_inspect_resident printed no JSON:\n{_cap_tail_lines(result.stdout)}"
        )


class BatchRunStatusRequest(BaseModel):
    program: Program
    # The run directory of a batch run, as the "runs" command of
    # /inspect-node gives it.
    runDir: str


@router.post("/batch-run-status", response_model=ProcessOutputResponse)
def get_batch_run_status(request: BatchRunStatusRequest) -> ProcessOutputResponse:
    """Takes a program and the run directory of a batch run that is a whole
    general program; returns what debasher_status prints of that directory."""
    output, _ = _run_debasher_dir_tool(request.program, "debasher_status", outdir=request.runDir)
    return ProcessOutputResponse(output=_cap_tail_lines(output))


class InspectPathRequest(BaseModel):
    path: str


class InspectPathResponse(BaseModel):
    kind: Literal["file", "binary", "directory", "missing", "unreadable"]
    # The text of a file, or why the path could not be read.
    content: str | None = None
    # Directory listing entries, each name suffixed with "/" when it is
    # itself a subdirectory.
    entries: list[str] | None = None


@router.post("/inspect-path", response_model=InspectPathResponse)
def inspect_path(request: InspectPathRequest) -> InspectPathResponse:
    """Takes a path; returns the kind of what is there and, for a text file, its
    content, or, for a directory, its entries, each cut to the first
    MAX_INSPECT_LINES after a warning. For a path that cannot be read, returns
    the error instead."""
    resolved = Path(request.path).expanduser()
    try:
        # One stat for every case: a check of the kind that hid its error
        # would take a path that cannot be read for one that is not there
        try:
            mode = resolved.stat().st_mode
        except (FileNotFoundError, NotADirectoryError):
            return InspectPathResponse(kind="missing")
        # A directory: its entries, each subdirectory marked with "/"
        if stat.S_ISDIR(mode):
            return InspectPathResponse(kind="directory", entries=file_inspection.list_dir_capped(resolved))
        # Not a regular file: reading a FIFO would block
        if not stat.S_ISREG(mode):
            return InspectPathResponse(kind="missing")
        # A binary file is not shown as text
        if file_inspection.looks_binary(resolved):
            return InspectPathResponse(kind="binary")
        return InspectPathResponse(kind="file", content=file_inspection.read_text_capped(resolved))
    except OSError as exc:
        # A path that the server cannot read is answered with its error
        return InspectPathResponse(kind="unreadable", content=f"Could not read {resolved}: {exc.strerror or exc}")


class StopProgramResponse(BaseModel):
    output: str
    # The exit code of the tool, which for a resident program tells a stop in
    # order from one that fell back to the hard kill.
    exitCode: int | None = None


@router.post("/stop", response_model=StopProgramResponse)
def stop_program(program: Program) -> StopProgramResponse:
    """Takes a program; stops it, with debasher_stop, or in order for a resident
    one, and waits for the tool. Returns what it printed and its exit code: 2
    for a stop of debasher_stop_resident that fell back to the hard kill."""
    # debasher_stop_resident halts every node in one round and then stops them,
    # and falls back to debasher_stop when the round does not close in time
    tool = "debasher_stop_resident" if _is_resident(program) else "debasher_stop"
    output, exit_code = _run_debasher_dir_tool_in_own_session(program, tool)
    return StopProgramResponse(output=output, exitCode=exit_code)


@router.post("/kill", response_model=StopProgramResponse)
def kill_program(program: Program) -> StopProgramResponse:
    """Takes a resident program; kills it at once with debasher_stop. Returns
    what the tool printed and its exit code."""
    output, exit_code = _run_debasher_dir_tool_in_own_session(program, "debasher_stop")
    return StopProgramResponse(output=output, exitCode=exit_code)


class StopProcessRequest(BaseModel):
    program: Program
    processName: str


@router.post("/stop-process", response_model=StopProgramResponse)
def stop_process(request: StopProcessRequest) -> StopProgramResponse:
    """Takes a program and a process name; stops every task of the process with
    debasher_stop. Returns what the tool printed and its exit code, which tells
    a stop from an error, such as a process that the program does not have."""
    output, exit_code = _run_debasher_dir_tool_in_own_session(
        request.program, "debasher_stop", ["-p", request.processName]
    )
    return StopProgramResponse(output=output, exitCode=exit_code)


def _has_supervisor(program: Program) -> bool:
    """Takes a program; returns True when one of its processes is a
    Supervisor."""
    return any(p.nodeKind == "Supervisor" for p in program.processes)


def _refuse_unless_live(program: Program, action: str) -> None:
    """Takes a resident program and an action in words ("restart a node");
    returns nothing. Raises HTTPException 409 unless the program is live: some
    process in progress, and no debasher_exec holding the lock of the output
    directory."""
    # A node of a stopped program would be launched alone, outside any
    # debasher_exec, and make the output directory a run in progress
    output, _ = _run_debasher_dir_tool(program, "debasher_status")
    if "IN-PROGRESS" not in _parse_process_statuses(output).values():
        raise HTTPException(
            status_code=409,
            detail=f"Cannot {action}: the program is not live. Wait until it is, or launch it first.",
        )
    # A debasher_exec that launches the program may not have launched the node
    # yet: its .id, left by the run before, names a PID that is gone, and the
    # node would get two incarnations
    if run_guard.debasher_exec_holds_lock(program.outputDir):
        raise HTTPException(
            status_code=409,
            detail=f"Cannot {action}: a debasher_exec is still launching or validating the program. "
            "Wait for it to end, then try again.",
        )


class RelaunchNodeResponse(BaseModel):
    output: str
    exitCode: int
    # The tasks that the web UI relaunched, as <process> or <process>:<idx>;
    # empty when none was down, and for a restart that the Supervisor
    # relaunches.
    relaunched: list[str] = []


@router.post("/restart-node", response_model=RelaunchNodeResponse)
def restart_node(request: StopProcessRequest) -> RelaunchNodeResponse:
    """Takes a resident program and a process name; kills every task of the
    process and, without a Supervisor to do it, relaunches them once all are
    down. Returns what the tools printed, the exit code of the one that failed
    or 0, and the tasks relaunched here. Raises HTTPException 400 for a
    general program and for the Supervisor, and 409 unless the program is
    live."""
    program = _get_program_of_run(request.program)

    if program.programType != "resident":
        raise HTTPException(status_code=400, detail="Only a node of a resident program is restarted.")
    # Nothing supervises the Supervisor: the nodes would go on with no one to
    # relaunch them or to hold their FIFOs
    if any(p.name == request.processName and p.nodeKind == "Supervisor" for p in program.processes):
        raise HTTPException(status_code=400, detail="The Supervisor is not restarted: nothing would relaunch it.")
    _refuse_unless_live(program, "restart a node")

    # The Supervisor relaunches the node, which resumes from its last
    # checkpoint and its input log, or starts with its initial state in a
    # non-durable program
    if _has_supervisor(program):
        output, exit_code = _run_debasher_dir_tool_in_own_session(
            program, "debasher_stop", ["-p", request.processName]
        )
        return RelaunchNodeResponse(output=output, exitCode=exit_code)

    # The lock is held from the stop to the relaunch, so that no other tab
    # relaunches the tasks in between
    with node_relaunch.hold_relaunch_lock(program.outputDir):
        output, exit_code = _run_debasher_dir_tool_in_own_session(
            program, "debasher_stop", ["-p", request.processName]
        )
        if exit_code != 0:
            return RelaunchNodeResponse(output=output, exitCode=exit_code)

        if not node_relaunch.wait_until_down(program.outputDir, request.processName):
            return RelaunchNodeResponse(
                output=output + f"Error: some task of {request.processName} still runs after the stop.\n",
                exitCode=1,
            )

        result = node_relaunch.relaunch_down_tasks(
            program.outputDir, request.processName, _make_debasher_env(program)
        )

    return RelaunchNodeResponse(
        output=_cap_tail_lines(output + result.output),
        exitCode=result.exit_code,
        relaunched=result.relaunched,
    )


@router.post("/relaunch-node", response_model=RelaunchNodeResponse)
def relaunch_node(request: StopProcessRequest) -> RelaunchNodeResponse:
    """Takes a resident program without a Supervisor and a process name;
    relaunches the tasks of the process that are down. Returns what the tool
    printed, its exit code and the tasks relaunched. Raises HTTPException 400
    for any other program, and 409 unless the program is live."""
    program = _get_program_of_run(request.program)

    if program.programType != "resident" or _has_supervisor(program):
        raise HTTPException(
            status_code=400,
            detail="A node is relaunched by hand only in a resident program without a Supervisor.",
        )
    _refuse_unless_live(program, "relaunch a node")

    with node_relaunch.hold_relaunch_lock(program.outputDir):
        result = node_relaunch.relaunch_down_tasks(
            program.outputDir, request.processName, _make_debasher_env(program)
        )

    return RelaunchNodeResponse(
        output=_cap_tail_lines(result.output),
        exitCode=result.exit_code,
        relaunched=result.relaunched,
    )


class SnapshotResponse(BaseModel):
    output: str
    # 0 for a round that closed at every node, 2 for one that did not (the
    # deadline passed, a trigger was not written, or the program stopped),
    # 1 for an error of usage or setup.
    exitCode: int
    # The epoch of the round, when the tool started one.
    epoch: int | None = None
    # With exit code 2, the nodes at which the round did not close, when the
    # tool names them.
    pendingNodes: list[str] = []


# What debasher_snapshot_resident prints of a round: "Round <epoch> closed
# at every node ...", "Warning: round <epoch> did not close ..." or
# "Warning: <dir> stopped before round <epoch> closed ...", and, before
# the first warning when the deadline passed, "Error: no checkpoint of
# round <epoch> or of a newer one at <node> <node> ...".
_ROUND_EPOCH_RE = re.compile(r"\b[Rr]ound (\d+)\b")
_PENDING_NODES_RE = re.compile(r"^Error: no checkpoint of round \d+ or of a newer one at (.+)$", re.MULTILINE)


@router.post("/snapshot", response_model=SnapshotResponse)
def take_snapshot(program: Program) -> SnapshotResponse:
    """Takes a live resident program; starts a round with
    debasher_snapshot_resident and waits for it to close or time out. Returns
    what the tool printed, its exit code, the epoch of the round and the nodes
    at which it did not close. Raises HTTPException 400 for a non-durable
    program."""
    # The tool refuses it too: the nodes keep no checkpoints
    if _get_program_of_run(program).durability == "non-durable":
        raise HTTPException(
            status_code=400,
            detail="A non-durable program takes no snapshots: its nodes keep no checkpoints.",
        )
    output, exit_code = _run_debasher_dir_tool_in_own_session(program, "debasher_snapshot_resident")

    epoch_match = _ROUND_EPOCH_RE.search(output)
    pending_match = _PENDING_NODES_RE.search(output)

    return SnapshotResponse(
        output=output,
        exitCode=exit_code,
        epoch=int(epoch_match.group(1)) if epoch_match else None,
        pendingNodes=pending_match.group(1).split() if pending_match else [],
    )


class NoHoldFifosResponse(BaseModel):
    # Whether the Supervisor of the live program was launched with
    # -no-hold-fifos, as its own ".opts" file says; false when it has none.
    launchedWithNoHoldFifos: bool


@router.post("/launched-with-no-hold-fifos", response_model=NoHoldFifosResponse)
def was_launched_with_no_hold_fifos(program: Program) -> NoHoldFifosResponse:
    """Takes a resident program; returns whether its Supervisor was launched
    with -no-hold-fifos, false for a program without one."""
    supervisor = next((p for p in program.processes if p.nodeKind == "Supervisor"), None)
    if supervisor is None:
        return NoHoldFifosResponse(launchedWithNoHoldFifos=False)

    # The options that the Supervisor was given count, whoever launched it, and
    # not the program options that the tab holds now
    opts = _parse_opts_file(_get_process_opts_path(program.outputDir, supervisor.name, None))
    return NoHoldFifosResponse(launchedWithNoHoldFifos=NO_HOLD_FIFOS_LABEL in opts)


class ResetProgramStateRequest(BaseModel):
    program: Program
    # Delete the program state instead of setting it aside.
    delete: bool = False


class ResetProgramStateResponse(BaseModel):
    output: str
    exitCode: int


@router.post("/reset-program-state", response_model=ResetProgramStateResponse)
def reset_program_state(request: ResetProgramStateRequest) -> ResetProgramStateResponse:
    """Takes a resident program; sets its program state aside with
    debasher_reset_resident, or deletes it with `delete`. Returns what the tool
    printed and its exit code. Raises HTTPException 400 for a general program
    and 409 while a run or a validation is in progress."""
    program = request.program

    if not _is_resident(program):
        raise HTTPException(status_code=400, detail="Only a resident program has program state.")

    # The tool refuses it too, but not while a debasher_exec only validates
    # the program
    run_guard.refuse_while_running(program, "reset the program state")

    output, exit_code = _run_debasher_dir_tool_in_own_session(
        program, "debasher_reset_resident", ["--delete"] if request.delete else []
    )
    return ResetProgramStateResponse(output=output, exitCode=exit_code)


def _find_dir_to_reset(program: Program) -> Path | None:
    """Takes a program; returns its output directory, resolved, or None when
    there is nothing to empty or it must not be emptied: a directory that is
    blank or missing, or that is or holds the home of the user or the home
    directory of the program."""
    # A blank one would resolve to the current directory of the server
    if not program.outputDir.strip():
        return None

    # The path as it is, a blank at its end included, which a run and the run
    # guard take too: any other would empty a directory that neither looked at
    resolved = Path(program.outputDir).resolve()
    if not resolved.is_dir():
        return None

    # The worst that a mistaken output directory could delete, the root of
    # the file system among them
    if Path.home().resolve().is_relative_to(resolved):
        return None

    # The program and the user files are there
    if persistence.is_home_in_output_dir(program.homeDir, program.outputDir):
        return None

    return resolved


class ResetOutputDirResponse(BaseModel):
    # False when nothing was deleted (see _find_dir_to_reset), which the
    # caller tells the user.
    cleared: bool


@router.post("/reset-output-dir", response_model=ResetOutputDirResponse)
def reset_output_dir(program: Program) -> ResetOutputDirResponse:
    """Takes a program; deletes everything inside its output directory and keeps
    the directory itself. Returns whether it did (see _find_dir_to_reset).
    Raises HTTPException 400 for a resident program, 409 while a run or a
    validation is in progress, and 500 when an entry cannot be deleted."""
    # Emptying the directory would delete the checkpoints and input logs
    # with nothing set aside, and the run directory of a batch run of a
    # launcher node that outlives a stop, which the run guard does not see
    if _is_resident(program):
        raise HTTPException(
            status_code=400,
            detail="A resident program keeps its state in its output directory: "
            "reset it with Reset program state (/reset-program-state, the MCP tool "
            "reset_program_state), which sets "
            "the state aside and refuses while a batch run of a launcher node is "
            "still running.",
        )

    # The processes of a run may still use the files
    run_guard.refuse_while_running(program, "reset the output directory")

    dir_to_reset = _find_dir_to_reset(program)
    if dir_to_reset is None:
        return ResetOutputDirResponse(cleared=False)

    try:
        for entry in dir_to_reset.iterdir():
            # A symbolic link is removed as itself and never followed, or this
            # would delete outside the output directory
            if entry.is_symlink() or not entry.is_dir():
                entry.unlink()
            else:
                shutil.rmtree(entry)
    except OSError as e:
        raise HTTPException(
            status_code=500, detail=f"Failed to reset output directory: {e}"
        ) from e

    return ResetOutputDirResponse(cleared=True)
