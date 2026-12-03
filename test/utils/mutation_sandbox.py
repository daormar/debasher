#!/usr/bin/env python3
"""Runs a command that may do anything, such as the tests of a mutant,
without letting it reach beyond a directory.

A mutant is broken code: it may turn the removal of a subdirectory into
that of another one, or signal a process that is not its own. Landlock, a
mechanism of the Linux kernel by which a process gives up rights without
privileges, limits the command and all that it starts: it can write only
under WORK_DIR and /dev, and signal only its own processes. The network is
not limited, and neither is reading.

Usage: mutation_sandbox.py [--no-landlock] [--stop-at PREFIX] --timeout SECS
           WORK_DIR -- COMMAND ...

The output of the command goes to standard output when it ends. The exit
status is that of the command, 124 when it ran out of time, 1 when a line
of its output started with PREFIX, which stops it, and 125 when the sandbox
cannot be set up. No process that the command started outlives it.
"""

import argparse
import ctypes
import os
import resource
import signal
import struct
import subprocess
import sys
import tempfile
import time

EXIT_TIMEOUT = 124
EXIT_NO_SANDBOX = 125
MAX_FILE_SIZE = 512 * 1024 * 1024  # a mutant may write without end

# Numbers of linux/landlock.h, the same on every architecture
SYS_CREATE_RULESET, SYS_ADD_RULE, SYS_RESTRICT_SELF = 444, 445, 446
CREATE_RULESET_VERSION = 1
RULE_PATH_BENEATH = 1
SCOPE_SIGNAL = 2
MIN_ABI = 6  # the first one that limits signals
# Every right but to execute (bit 0), read a file (2), list a directory (3)
# and use the ioctls of a device (15)
WRITE_RIGHTS = 0x7FFF & ~0b1101

PR_SET_NO_NEW_PRIVS = 38
PR_SET_CHILD_SUBREAPER = 36


def get_landlock_abi(libc):
    """Takes the C library; returns the version of Landlock of the kernel,
    negative when it has none."""
    return libc.syscall(SYS_CREATE_RULESET, None, 0, CREATE_RULESET_VERSION)


def can_restrict():
    """Returns True when this machine has the Landlock that the sandbox
    needs."""
    if not sys.platform.startswith("linux"):
        return False
    return get_landlock_abi(ctypes.CDLL(None)) >= MIN_ABI


def check_call(result):
    """Takes the result of a call to the C library; returns it. Raises
    OSError when it is negative, an error."""
    if result < 0:
        raise OSError(ctypes.get_errno(), "Landlock failed")
    return result


def restrict_self(writable_dirs):
    """Takes the directories that this process, and those it starts, may
    write to from now on; returns nothing. Raises OSError when the kernel
    refuses."""
    libc = ctypes.CDLL(None, use_errno=True)
    # struct landlock_ruleset_attr: rights on files, on the network, scopes
    ruleset_attr = struct.pack("QQQ", WRITE_RIGHTS, 0, SCOPE_SIGNAL)
    ruleset = check_call(libc.syscall(SYS_CREATE_RULESET, ruleset_attr,
                                 len(ruleset_attr), 0))
    for path in writable_dirs:
        directory = os.open(path, os.O_PATH)
        rule = struct.pack("=Qi", WRITE_RIGHTS, directory)
        check_call(libc.syscall(SYS_ADD_RULE, ruleset, RULE_PATH_BENEATH, rule, 0))
        os.close(directory)
    check_call(libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
    check_call(libc.syscall(SYS_RESTRICT_SELF, ruleset, 0))
    os.close(ruleset)


def list_children(pid):
    """Takes a process id; returns those of its children, started by any of
    its threads."""
    children = []
    try:
        for thread in os.listdir(f"/proc/{pid}/task"):
            with open(f"/proc/{pid}/task/{thread}/children") as f:
                children += [int(word) for word in f.read().split()]
    except OSError:
        pass  # it ended meanwhile
    return children


def list_descendants(pid):
    """Takes a process id; returns those of all that descend from it."""
    found = list_children(pid)
    for descendant in found:  # grows as it is walked
        found += list_children(descendant)
    return found


def reap_children():
    """Reaps the children of this process that have ended; returns their
    wait status by process id, or None when it had no child to reap."""
    ended = {}
    while True:
        try:
            pid, status = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return ended or None
        if pid == 0:
            return ended
        ended[pid] = status


def kill_descendants():
    """Kills every process that descends from this one, and reaps them;
    returns nothing. As the subreaper, this process inherits those whose
    parent ended, even in another session."""
    while reap_children() is not None:
        for pid in list_descendants(os.getpid()):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        time.sleep(0.01)


def has_line_starting_with(path, prefix):
    """Takes the file of the output so far and a prefix; returns True when
    one of its lines starts with it."""
    with open(path, errors="replace") as f:
        return any(line.startswith(prefix) for line in f)


def run_command(command, work_dir, timeout, stop_at, landlock):
    """Takes the command, the directory it may write to, its time limit in
    seconds, the prefix of the line that stops it (or None) and whether to
    restrict it; returns its exit status, as the module says, and the path
    of the file with its output, under work_dir."""
    def prepare():
        resource.setrlimit(resource.RLIMIT_FSIZE,
                           (MAX_FILE_SIZE, MAX_FILE_SIZE))
        if landlock:
            restrict_self([work_dir, "/dev"])

    # A file, not a pipe, which a process left behind could hold open
    handle, output_path = tempfile.mkstemp(dir=work_dir, prefix="output.")
    with os.fdopen(handle, "w") as output:
        try:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=output,
                stderr=subprocess.STDOUT, start_new_session=True,
                preexec_fn=prepare)
        except (OSError, subprocess.SubprocessError) as error:
            output.write(f"mutation_sandbox.py: {error}\n")
            return EXIT_NO_SANDBOX, output_path
    deadline = time.monotonic() + timeout
    try:
        while True:
            # Those whose parent ended are children of this process now: one
            # not reaped would look alive to a test that asks for it
            status = (reap_children() or {}).get(process.pid)
            if status is not None:
                break
            if time.monotonic() > deadline:
                return EXIT_TIMEOUT, output_path
            if stop_at and has_line_starting_with(output_path, stop_at):
                return 1, output_path
            time.sleep(0.02)
    finally:
        # All there is to kill where kill_descendants finds nothing, for
        # want of /proc
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    # A command killed by a signal failed, whatever its number
    exit_status = os.waitstatus_to_exitcode(status)
    return (exit_status if exit_status >= 0 else 1), output_path


def exit_on_signal(*_):
    """Handler of a signal: ends the script, through its cleanup."""
    sys.exit(1)


def main():
    parser = argparse.ArgumentParser(
        description="Runs a command that can only write under a directory.")
    parser.add_argument("--no-landlock", action="store_true",
                        help="do not restrict the command")
    parser.add_argument("--stop-at", metavar="PREFIX",
                        help="stop at a line of output that starts with it")
    parser.add_argument("--timeout", type=float, required=True)
    parser.add_argument("work_dir")
    parser.add_argument("command", nargs="+")
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, exit_on_signal)
    if sys.platform.startswith("linux"):
        ctypes.CDLL(None).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)
    try:
        status, output_path = run_command(
            args.command, os.path.realpath(args.work_dir), args.timeout,
            args.stop_at, not args.no_landlock)
    finally:
        kill_descendants()
    with open(output_path, errors="replace") as f:
        sys.stdout.write(f.read())
    os.unlink(output_path)
    sys.exit(status)


if __name__ == "__main__":
    main()
