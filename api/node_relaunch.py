"""
Relaunching a node of a resident program without a Supervisor (see
"Restarting and relaunching a node" in doc/design_doc_webui.md): each task of
the process that is down, and only those, is launched again with
debasher_launch_process, as the Supervisor would do, under the relaunch lock, so
that two tabs never relaunch the same task.

A task is down when it has no .finished file, the mark of a clean end, and
the PID in its .id file no longer exists: the test of the Supervisor, which
never relaunches a node that ended cleanly, as the nodes do after a stop
in order. The files are read by the names that the engine gives to them, as the
Supervisor does: <process>.id and <process>.finished for a process that runs
as one task, <process>_<idx>.id and <process>_<idx>.finished for each task
of an array.
"""

import fcntl
import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import paths, tool_sessions

RELAUNCH_LOCK_NAME = ".debasher_webui_relaunch.lock"

# How long to wait, after debasher_stop, for every task of a restarted
# process to be gone before relaunching it.
_DOWN_TIMEOUT_SECS = 10


@dataclass
class Task:
    # The file stem of the task, as the engine names its files: <process> or
    # <process>_<idx>.
    stem: str
    # The task index to give debasher_launch_process, None for a process
    # that runs as one task.
    index: int | None
    pid_file: Path


@dataclass
class RelaunchResult:
    # The tasks relaunched, as <process> or <process>:<idx>.
    relaunched: list[str]
    output: str
    # 0 when every relaunch succeeded, the first exit code that was not 0
    # otherwise.
    exit_code: int


def _list_tasks(output_dir: str, process_name: str) -> list[Task]:
    """Takes an output directory and the name of a process; returns its tasks,
    one for each .id file in its execdir, or none when it has no execdir."""
    exec_dir = Path(output_dir) / "__exec__" / process_name
    if not exec_dir.is_dir():
        return []

    index_re = re.compile(rf"^{re.escape(process_name)}_(\d+)\.id$")
    tasks = []
    for entry in sorted(exec_dir.iterdir()):
        if entry.name == f"{process_name}.id":
            tasks.append(Task(process_name, None, entry))
        else:
            match = index_re.match(entry.name)
            if match:
                tasks.append(Task(entry.name[: -len(".id")], int(match.group(1)), entry))
    return tasks


def _pid_exists(task: Task) -> bool | None:
    """Takes a task; returns True when its PID exists, False when it does not,
    and None when its .id file gives no PID."""
    # The file holds "<pid>@<start time>" (see
    # debasher::_builtin_sched_launch_id_info in the engine), of which only
    # the PID is read, as the Supervisor does: a PID that another process got
    # since only keeps the task from being taken for down
    try:
        pid = int(task.pid_file.read_text().strip().split("@", 1)[0])
    except (OSError, ValueError):
        return None

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _ended_cleanly(task: Task) -> bool:
    """Returns True when the task left its .finished file, the mark of a clean
    end."""
    return (task.pid_file.parent / f"{task.stem}.finished").exists()


def _is_down(task: Task) -> bool:
    """Returns True when the task did not end cleanly and its PID is known and
    no longer exists."""
    return not _ended_cleanly(task) and _pid_exists(task) is False


def _format_task_label(process_name: str, task: Task) -> str:
    """Takes a process name and one of its tasks; returns the label of the
    task: the process name, followed by ":<index>" for a task of an array."""
    return process_name if task.index is None else f"{process_name}:{task.index}"


@contextmanager
def hold_relaunch_lock(output_dir: str) -> Iterator[None]:
    """Takes an output directory; holds its relaunch lock while the block of
    the with statement runs."""
    lock_path = Path(output_dir) / RELAUNCH_LOCK_NAME
    with open(lock_path, "a") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def relaunch_down_tasks(output_dir: str, process_name: str, env: dict[str, str]) -> RelaunchResult:
    """
    Takes an output directory, the name of a process and the environment of
    the tool; returns what was relaunched, what the tool printed and the first
    exit code that was not 0. Relaunches each task of the process that is
    down with debasher_launch_process. The caller holds the relaunch lock.
    """
    tool = paths.find_libexec_tool("debasher_launch_process")
    if tool is None:
        return RelaunchResult([], "Error: debasher_launch_process tool not found.", 1)

    relaunched: list[str] = []
    outputs: list[str] = []
    exit_code = 0

    for task in _list_tasks(output_dir, process_name):
        # A task that runs would get a second incarnation reading the same
        # FIFOs, and one that ended cleanly was stopped on purpose
        if not _is_down(task):
            continue
        command = [str(tool), "-d", output_dir, "-p", process_name]
        if task.index is not None:
            command += ["-t", str(task.index)]
        # In a session of its own and into a file, so that the backend going
        # away does not cut the relaunch
        output, task_exit_code = tool_sessions.run_with_temp_output(command, env)
        outputs.append(output)
        # A task that fails does not keep the others down: the loop goes on
        # and keeps the first exit code that was not 0
        if task_exit_code == 0:
            relaunched.append(_format_task_label(process_name, task))
        elif exit_code == 0:
            exit_code = task_exit_code

    return RelaunchResult(relaunched, "".join(outputs), exit_code)


def wait_until_down(output_dir: str, process_name: str, timeout_secs: float = _DOWN_TIMEOUT_SECS) -> bool:
    """Takes an output directory, the name of a process and a timeout;
    returns True once no task of the process runs, or False if some task still
    runs when the timeout has passed."""
    deadline = time.monotonic() + timeout_secs
    while True:
        tasks = _list_tasks(output_dir, process_name)
        if not any(_pid_exists(task) for task in tasks):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)
