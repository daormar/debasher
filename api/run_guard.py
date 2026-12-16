"""
The guard against changing a program under a run in progress, shared by
every endpoint that writes the artifact and the generated script or
deletes what a run left.

The engine reads the generated script again each time it starts a process,
so writing it during a run would leave the processes already started on one
version and the rest on another, and deleting the output directory during a
run would take files from processes that still use them. The frontend
refuses these actions too, but a request may come from another tab or from
another client of the backend, so the backend checks again, with
debasher_status, which sees a run whoever launched it, and with the lock of
the output directory, which a debasher_exec also holds while it only
validates the program, reading the script and writing into the directory,
and which debasher_status does not count as a run.
"""

import fcntl
import os
import subprocess

from fastapi import HTTPException

from . import paths, persistence
from .debasher_constants import OUTDIR_LOCK_BASENAME
from .models import Program

# The exit code with which debasher_status reports a run in progress.
STATUS_IN_PROGRESS = 2


def debasher_exec_holds_lock(output_dir: str) -> bool:
    """Takes an output directory; returns whether a debasher_exec holds its
    lock, to validate, prepare or run a program there."""
    lock_path = os.path.join(output_dir, OUTDIR_LOCK_BASENAME)
    # Opened for reading, so that no lock file is created where there is none
    try:
        lock_file = open(lock_path, "r")
    except OSError:
        return False
    # Taken for an instant, as debasher_status does: a debasher_exec that
    # comes meanwhile waits for it
    with lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(lock_file, fcntl.LOCK_UN)
    return False


def is_run_or_validation_in_progress(output_dir: str, debasher_mod_dir: str) -> bool:
    """Takes an output directory and the DEBASHER_MOD_DIR of its program;
    returns whether a run, or a validation, is in progress there. A blank
    directory holds none."""
    if not output_dir.strip():
        return False

    # debasher_status does not count a validation as a run; the lock does
    if debasher_exec_holds_lock(output_dir):
        return True

    # Without the tool only the lock tells
    tool = paths.find_bin_tool("debasher_status")
    if tool is None:
        return False

    env = os.environ.copy()
    env["DEBASHER_MOD_DIR"] = debasher_mod_dir
    result = subprocess.run(
        [str(tool), "-d", output_dir], env=env, capture_output=True, text=True
    )
    return result.returncode == STATUS_IN_PROGRESS


def refuse_while_dir_in_use(output_dir: str, debasher_mod_dir: str, action: str) -> None:
    """Takes an output directory, the DEBASHER_MOD_DIR of its program and an
    action in words ("save the program"); returns nothing. Raises
    HTTPException 409 when a run or a validation is in progress there."""
    if is_run_or_validation_in_progress(output_dir, debasher_mod_dir):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot {action} while a run or a validation is in progress for "
                f"this output directory. Wait for it to finish, or stop the run "
                f"first (a validation cannot be stopped)."
            ),
        )


def refuse_while_running(program: Program, action: str, home_dir: str | None = None) -> None:
    """
    Takes a program, an action in words ("save the program") and, for a
    caller that writes the script of a home directory, that `home_dir`.
    Returns nothing; raises HTTPException 409 when a run or a validation is
    in progress in the program's output directory or, with `home_dir`, in
    the output directory last saved there.
    """
    debasher_mod_dir = program.envVars.get("DEBASHER_MOD_DIR", "")

    refuse_while_dir_in_use(program.outputDir, debasher_mod_dir, action)

    # Only a caller that writes the script of a home directory has a second
    # directory to ask about
    if home_dir is None:
        return

    # A save that changes the output directory still writes the script that
    # a run in the old one reads. A directory never saved, or the same one
    # (already asked above), needs no second check
    saved = persistence.read_saved_output_dir(home_dir)
    if (
        saved.strip()
        and not persistence.is_same_dir(saved, program.outputDir)
        and is_run_or_validation_in_progress(saved, debasher_mod_dir)
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot {action} while a run or a validation is in progress in "
                f"{saved}, the output directory that the saved program names: it "
                f"reads the script that this would write. Wait for it to finish, "
                f"or stop the run first (a validation cannot be stopped)."
            ),
        )
