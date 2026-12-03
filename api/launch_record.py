"""
The launch record of a resident program (see "The directories of a resident
program" in doc/design_doc_webui.md): what every launch from the web UI that
ends well leaves in the output directory, against which the next launch
compares the program before resuming the program state.

The record holds the generated script of the program with every description
left out (of the program, of its processes and of their options), so that a
change of a description asks nothing, and the program options as they were
given on the command line. The positions on the canvas are not in the
script. A change in a module that the preamble loads goes unseen.
"""

import json
import os
import re
import tempfile
from pathlib import Path

from .models import Program
from .script_generation import generate_script

RECORD_NAME = ".debasher_webui_launch_record.json"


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


def _make_record(program: Program, option_args: list[str]) -> dict:
    return {"script": make_compared_script(program), "programOptions": option_args}


def _get_record_path(output_dir: str) -> Path:
    return Path(output_dir).expanduser() / RECORD_NAME


def read(output_dir: str) -> dict | None:
    """Takes an output directory; returns its launch record, or None when there
    is none or it cannot be read."""
    try:
        record = json.loads(_get_record_path(output_dir).read_text())
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def differs(record: dict, program: Program, option_args: list[str]) -> bool:
    """Takes a launch record, a program and its program options as debasher_exec
    is given them; returns whether the program differs from the one that left
    the record."""
    return record != _make_record(program, option_args)


_PROGRAM_TYPE_RE = re.compile(r'^\s*debasher::program_type "resident"(?: "(?P<mode>[^"]*)")?\s*$', re.MULTILINE)


def get_script_durability(script: str) -> str:
    """Takes a generated script; returns the durability mode that it declares,
    the second argument of debasher::program_type, or "durable" without one."""
    match = _PROGRAM_TYPE_RE.search(script)
    if match is None or match.group("mode") is None:
        return "durable"
    return match.group("mode")


def has_durability_changed(record: dict, program: Program) -> bool:
    """Takes a launch record and a program; returns whether the program declares
    a durability mode other than that of the program that left the record."""
    script = record.get("script")
    if not isinstance(script, str):
        return False
    return get_script_durability(script) != program.durability


def write(output_dir: str, program: Program, option_args: list[str]) -> None:
    """Takes an output directory, a program and its program options as
    debasher_exec is given them; writes the launch record. Returns nothing."""
    # Replaced at once, so that a reader never sees half of it
    path = _get_record_path(output_dir)
    fd, tmp_name = tempfile.mkstemp(prefix=f"{RECORD_NAME}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as tmp:
            json.dump(_make_record(program, option_args), tmp)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
