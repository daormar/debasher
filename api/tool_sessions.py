"""
Running an engine tool that launches or stops a run, or acts on a live
resident program (see "A run that outlives the tab" and, for a resident
program, "A program that outlives the tab" in doc/design_doc_webui.md), so
that nothing that happens to the backend stops the run or cuts the tool in
the middle; and the test runner, whose tests may start processes of their
own, which a bounded wait kills with its process group (see "Running the tests" in
doc/design_doc_webui.md).

The tool runs in a session of its own: a signal meant for the server, such
as the interrupt of its terminal, reaches neither the tool nor what the tool
launches, which inherits its session. And it writes into a file, never into
a pipe: a tool whose output goes into a pipe read by the backend dies of
SIGPIPE at its next line once the backend is gone, and a pipe would also be
inherited by the processes that the tool launches, so that waiting for its
end would mean waiting for theirs.
"""

import os
import signal
import subprocess
import tempfile
from pathlib import Path


class ToolTimedOut(Exception):
    """A tool that did not end within its bounded wait, killed with its process
    group; `output` is what it had printed."""

    def __init__(self, output: str):
        super().__init__("the tool did not end in time")
        self.output = output


def run_in_own_session(
    command: list[str], env: dict[str, str], output_path: Path, timeout: float | None = None
) -> int:
    """Takes a command, its environment, the file for its output and an
    optional limit in seconds; runs the command in a session of its own and
    waits for its end. Returns its exit code, leaving what it printed in
    `output_path`. Raises subprocess.TimeoutExpired when the limit passes,
    after the command and its process group have been killed."""
    with open(output_path, "w") as output:
        # A session of its own: a signal meant for the server reaches neither
        # the tool nor what the tool launches
        process = subprocess.Popen(
            command,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            # The tool leads a process group, which holds what it started but
            # for what made a group of its own, such as the processes that a
            # debasher_exec in a test launches
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise


def start_detached(command: list[str], env: dict[str, str], output_path: Path) -> None:
    """Takes a command, its environment and the file for its output; starts
    the command in a session of its own and returns at once. Returns nothing:
    the backend keeps nothing of it."""
    with open(output_path, "w") as output:
        subprocess.Popen(
            command,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )


def run_with_temp_output(
    command: list[str], env: dict[str, str], timeout: float | None = None
) -> tuple[str, int]:
    """Takes a command, its environment and an optional limit in seconds;
    runs the command to its end as run_in_own_session does. Returns what it
    printed and its exit code. Raises ToolTimedOut, with what it had printed,
    when the limit passes, after the command and its process group have been
    killed: what it started in a group of its own, as debasher_exec does with
    the processes of a run, goes on."""
    # A temporary file of its own, since two tabs may run the same tool at
    # the same time
    fd, name = tempfile.mkstemp(prefix="debasher_webui_", suffix=".log")
    os.close(fd)
    output_path = Path(name)

    try:
        try:
            exit_code = run_in_own_session(command, env, output_path, timeout)
        except subprocess.TimeoutExpired:
            raise ToolTimedOut(output_path.read_text(errors="replace")) from None
        return output_path.read_text(errors="replace"), exit_code
    finally:
        # A file left behind, by a backend that went away before the tool
        # ended, stays in the temporary directory of the system, with no other
        # effect
        output_path.unlink(missing_ok=True)
