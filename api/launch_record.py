"""
The launch record of a resident program (see "The directories of a resident
program" in doc/design_doc_webui.md): what every launch from the web UI that
ends well leaves in the output directory, against which the next launch
compares the program before resuming the program state.

The record holds the generated script of the program with every description
left out (of the program, of its processes and of their options), so that a
change of a description asks nothing. The positions on the canvas are not in
the script. A change in a module that the preamble loads goes unseen.

The program options and the durability mode of the last launch are read
from the command line that debasher_exec saves in the output directory,
`command_line.sh`, which the engine itself reads them from, and which a
launch from outside the web UI writes too.
"""

import json
import os
import tempfile
from pathlib import Path

from .bash_text import split_bash_words
from .models import Program
from .script_generation import generate_script

RECORD_NAME = ".debasher_webui_launch_record.json"

# DEBASHER_PRG_COMMAND_LINE_BASENAME of engine/debasher_lib.sh
COMMAND_LINE_NAME = "command_line.sh"

# The options of debasher_exec itself, as its parser takes them, with
# whether each takes a value: every other word of its command line is a
# program option or the value of one
DEBASHER_EXEC_OPTIONS = {
    "--help": False,
    "--version": False,
    "--pfile": True,
    "--outdir": True,
    "--sched": True,
    "--durability": True,
    "--builtinsched-cpus": True,
    "--builtinsched-mem": True,
    "--builtinsched-oneshot": False,
    "--dflt-nodes": True,
    "--dflt-throttle": True,
    "--rerun-outdated-procs": False,
    "--conda-support": False,
    "--docker-support": False,
    "--gen-proc-graph": False,
    "--show-cmdline-opts": False,
    "--check-proc-opts": False,
    "--validate": False,
    "--debug": False,
    "--wait": False,
    "--builtinsched-debug": False,
}


def make_compared_script(program: Program) -> str:
    """Takes a program; returns its generated script with every description left
    out."""
    stripped = program.model_copy(deep=True)
    stripped.description = ""
    for process in stripped.processes:
        process.description = ""
        for option in process.options:
            option.description = ""
    return generate_script(stripped)


def _list_tasks_codes(program: Program) -> dict[str, str]:
    """Takes a program; returns the code of each process that gives its tasks
    with a tasks file in Python, by process name."""
    # The generated script names that file and does not hold its text
    codes = {}
    for process in program.processes:
        handler = process.optionsHandler
        if handler.language == "python" and handler.mode in ("array", "generator"):
            code = handler.arrayCode if handler.mode == "array" else handler.generatorSizeCode
            # A save and a load leave out the newlines at its end
            codes[process.name] = (code or "").rstrip("\n")
    return codes


def _make_launch_record(program: Program) -> dict:
    """Takes a program; returns the launch record of a launch of it: its
    compared script and the code of its tasks files in Python."""
    return {"script": make_compared_script(program), "tasksCodes": _list_tasks_codes(program)}


def _get_record_path(output_dir: str) -> Path:
    """Takes an output directory; returns the path of its launch record."""
    return Path(output_dir) / RECORD_NAME


def read(output_dir: str) -> dict | None:
    """Takes an output directory; returns its launch record, or None when there
    is none or it cannot be read."""
    try:
        record = json.loads(_get_record_path(output_dir).read_text())
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def differs(record: dict, program: Program) -> bool:
    """Takes a launch record and a program; returns whether the program differs
    from the one that left the record."""
    # A record written by an older version may also hold the program options,
    # which are now read from the command line of the last launch, or lack the
    # codes, which then counts as having none
    now = _make_launch_record(program)
    return record.get("script") != now["script"] or record.get("tasksCodes", {}) != now["tasksCodes"]


def write(output_dir: str, program: Program) -> None:
    """Takes an output directory and a program; writes the launch record.
    Returns nothing."""
    # Replaced at once, so that a reader never sees half of it
    path = _get_record_path(output_dir)
    fd, tmp_name = tempfile.mkstemp(prefix=f"{RECORD_NAME}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as tmp:
            json.dump(_make_launch_record(program), tmp)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def read_last_command_line(output_dir: str) -> list[str] | None:
    """Takes an output directory; returns the words of the command of
    debasher_exec that its last launch saved, the tool left out, or None
    when there is none or it cannot be read."""
    # A line that changes to the directory of the launch, then the command
    # written with printf '%q' (print_command_line in debasher_exec)
    try:
        lines = (Path(output_dir) / COMMAND_LINE_NAME).read_text().splitlines()
        words = split_bash_words(lines[-1])
    except (OSError, IndexError, ValueError):
        return None
    return words[1:]


def get_durability(command_line: list[str]) -> str:
    """Takes the words of a command of debasher_exec; returns the durability
    mode that it gives, "durable" without one, as the engine reads it."""
    for i, word in enumerate(command_line[:-1]):
        if word == "--durability":
            return command_line[i + 1]
    return "durable"


def get_program_option_words(command_line: list[str]) -> list[str]:
    """Takes the words of a command of debasher_exec; returns its program
    options, in their order: the words that are not an option of
    debasher_exec or its value."""
    words: list[str] = []
    i = 0
    while i < len(command_line):
        word = command_line[i]
        if word in DEBASHER_EXEC_OPTIONS:
            i += 2 if DEBASHER_EXEC_OPTIONS[word] else 1
            continue
        words.append(word)
        i += 1
    return words


def is_command_line_newer(output_dir: str) -> bool:
    """Takes an output directory with a launch record; returns whether its
    saved command line is newer than the record, or the record or the
    command line is missing."""
    # debasher_exec writes the command line before it launches anything, and
    # the record follows a launch that ended well: a newer command line is
    # that of a launch that failed after it started nodes, or of a launch
    # from outside the web UI
    try:
        record_time = _get_record_path(output_dir).stat().st_mtime_ns
        command_line_time = (Path(output_dir) / COMMAND_LINE_NAME).stat().st_mtime_ns
    except OSError:
        return True
    return command_line_time > record_time
