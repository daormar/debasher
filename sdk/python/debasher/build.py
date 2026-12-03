"""
The tool `debasher_build`: loads a Python file that defines a program with
the SDK, finds the one Program it defines, and writes the program where
`debasher_exec` runs it, which is what Save does in the editor. The file
is named after its program, as a module is named after the program it
defines (`align_all.py` defines `Program("align_all")`), and the program
goes by default to the directory of the file, beside the files of its
processes.

Given a home directory instead, or its topology file, or nothing in a
home directory, the tool writes the generated module again from the
artifact there (see "The doors and the regeneration tool" in
doc/design_doc_webui.md), so that a program kept in a repository as its
artifact is built without the editor. With `--schema` it prints the JSON
Schema of the topology file.

The installed `debasher_build` is a launcher (sdk/python/debasher_build.sh)
that chooses the Python to run this module with, as `debasher_webui`
does, and runs it as `python -m debasher.build` does, without the current
directory at the front of `sys.path`.
"""

import argparse
import importlib.util
import json
import sys
from pathlib import Path

from .errors import DefinitionError
from .process import check_program_name
from .program import Program


def load_program_description(path: str | Path) -> Program:
    """
    Takes the path of a Python description; runs it as a Python module, with
    its directory on `sys.path` so that it can import files beside it, and
    returns the one Program among its global names. Raises DefinitionError
    for a path that is no Python file, and for a file that defines no
    Program or several, or one whose name is not the name of the file.
    """
    path = Path(path).resolve()
    if not path.is_file():
        raise DefinitionError(f"{path} does not exist.")
    if path.suffix != ".py":
        raise DefinitionError(f"{path.name} is not a Python file.")
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
    programs = [value for value in vars(module).values() if isinstance(value, Program)]
    if not programs:
        raise DefinitionError(f"{path.name} defines no Program.")
    if len(programs) > 1:
        names = ", ".join(program.name for program in programs)
        raise DefinitionError(f"{path.name} defines more than one Program ({names}): a file defines one.")
    program = programs[0]
    if program.name != path.stem:
        try:
            check_program_name(path.stem)
            way_out = f'rename one of them ({program.name}.py, or Program("{path.stem}"))'
        except DefinitionError:
            # The name of the file cannot name a program
            way_out = f"rename the file to {program.name}.py"
        raise DefinitionError(
            f'{path.name} defines Program("{program.name}"): the file is named after its program, so {way_out}.'
        )
    return program


def rebuild(home_dir: str | Path) -> Path:
    """
    Takes a home directory; writes the generated module of the program saved
    there again from its artifact, which stays as it was but for its form,
    and returns the path of the module. Raises DefinitionError when the
    directory holds no program, or one that cannot be read or that script
    generation refuses, and when it holds the Python description of its
    program, which a rebuild would ignore.
    """
    from api import persistence
    from api.topology import TopologyError

    home = Path(home_dir).resolve()
    try:
        program = persistence.load_program(str(home))
    except FileNotFoundError as error:
        raise DefinitionError(str(error)) from error
    except TopologyError as error:
        raise DefinitionError(f"cannot read the program in {home}: {error}") from error
    # The Python description is where the program is defined: built from
    # the artifact beside it, a change to it would be ignored in silence.
    # A file of the artifact with that name is no Python description, and
    # a program still saved as program metadata has no artifact
    description = f"{program.name}.py"
    saved = persistence.read_artifact(str(home))
    artifact_files = persistence.list_named_files(saved[1].topology) if saved else []
    if (home / description).is_file() and description not in artifact_files:
        raise DefinitionError(
            f"{home} holds {description}, the Python description of its program, which a build from the artifact "
            f"would ignore: build it with debasher_build {home / description}."
        )
    # Loaded and saved back, as the editor does. The form of the artifact that
    # this changes: the newlines that end a file, an empty process file or
    # method file, which the topology file no longer names, and the comments
    # of the topology file (see "The doors and the regeneration tool" in
    # doc/design_doc_webui.md)
    try:
        return persistence.save(str(home), program).script_path
    except (ValueError, NotImplementedError) as error:
        raise DefinitionError(str(error)) from error


def _find_home_dir(target: str | None) -> Path | None:
    """Takes the target of the tool; returns the home directory to rebuild (a
    directory, that of a topology file, or the current one without a
    target), or None for a Python description. Raises DefinitionError for
    anything else."""
    from api.topology import TOPOLOGY_FILENAME

    if target is None:
        return Path.cwd()
    path = Path(target)
    if path.is_dir():
        return path
    if path.name == TOPOLOGY_FILENAME:
        return path.parent
    if path.suffix == ".py":
        return None
    raise DefinitionError(
        f"{target} is nothing to build: give a Python file that describes a program, a home directory "
        f"or its {TOPOLOGY_FILENAME}."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="debasher_build",
        description="Writes a program described in Python with the SDK of DeBasher: the program as "
        "the web interface saves it (the topology file program.yaml, beside the files of the "
        "processes) and its generated module (<name>.sh), which debasher_exec runs and the web "
        "interface opens. Given a home directory, its program.yaml, or nothing in a home "
        "directory, writes the module again from the program saved there.",
    )
    parser.add_argument(
        "target",
        nargs="?",
        help="the Python file that defines the program, named after it; or a home directory, or "
        "its program.yaml, to write the module again from the program saved there (default: the "
        "current directory)",
    )
    parser.add_argument(
        "-o", "--outdir", help="the directory to write the program into (default: that of the file)"
    )
    parser.add_argument(
        "--schema", action="store_true", help="print the JSON Schema of the topology file and exit"
    )
    args = parser.parse_args(argv)
    if args.schema:
        from api.topology import get_json_schema

        print(json.dumps(get_json_schema(), indent=2))
        return 0
    try:
        home = _find_home_dir(args.target)
        if home is not None:
            if args.outdir:
                raise DefinitionError("-o goes with a Python file: a program saved in a directory is built there.")
            script = rebuild(home)
        else:
            program = load_program_description(args.target)
            home = Path(args.outdir) if args.outdir else Path(args.target).resolve().parent
            script = program.write(home)
    except DefinitionError as error:
        print(f"debasher_build: {error}", file=sys.stderr)
        return 1
    print(script)
    return 0


if __name__ == "__main__":
    sys.exit(main())
