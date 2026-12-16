"""
The program on disk: its artifact in the home directory (see "The artifact:
the topology file and the process files" in doc/design_doc_webui.md), the
topology file program.yaml and the files it names, with the generated script
beside them; the local state of the editor under .debasher/; and the
program metadata of before the artifact, .debasher/program.json, which is
read when a home directory holds no topology file and replaced by the
artifact at the next save.
"""

import fcntl
import hashlib
import json
import os
import shutil
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import script_generation, topology
from .models import Program
from .topology import TOPOLOGY_FILENAME, Artifact, Topology, TopologyError, is_outside_home

# Directory (inside the home directory) of what belongs to the editor on
# this machine and not to the program: the lock and the local state. Hidden,
# following the convention of tool directories like .git.
METADATA_DIRNAME = ".debasher"

# The program metadata of before the artifact: version 0 of the artifact,
# read when there is no topology file and removed by the save that writes
# one.
PROGRAM_FILENAME = "program.json"

# The local state: the output directory of the program on this machine.
LOCAL_FILENAME = "local.json"

# The lock file that a save holds while it compares and writes the artifact
# (see save).
LOCK_FILENAME = "program.lock"


def is_reserved_name(name: str) -> bool:
    """
    Takes one component of a path, a file or directory name; returns True
    when DeBasher manages it inside a home directory, so that the user
    files never include it.
    """
    # A rule, not a list, so that a file the engine adds later under the
    # same conventions is covered too. The topology file is not reserved:
    # the program files panel shows it, read-only
    return (
        # .debasher, and the engine's .conda, .sched_opts, ...
        name.startswith(".")
        # __exec__, __fifos__, __graphs__, ...
        or (name.startswith("__") and name.endswith("__"))
        # The one name of the engine that follows neither convention
        or name == "command_line.sh"
    )


_WAY_OUT = "rename the process, or give the file another path"


def check_artifact_path(program_name: str, path: str, what: str) -> None:
    """Takes the program name, the path of a file of the artifact (a process
    file, a tasks file, a method file or a script copied beside the module)
    and what names the file for the error; returns nothing. Raises
    ValueError for a path where saving writes something else: the
    generated module `<program>.sh`, the topology file, or a reserved name
    (see is_reserved_name)."""
    if is_outside_home(path):
        # Where saving writes nothing else
        return
    normalized = Path(os.path.normpath(path))
    if normalized.as_posix() == f"{program_name}.sh":
        raise ValueError(f"{what} is written at {path}, which is the generated module of the program: {_WAY_OUT}")
    if normalized.as_posix() == TOPOLOGY_FILENAME:
        raise ValueError(f"{what} is written at {path}, which is the topology file of the program: {_WAY_OUT}")
    if any(is_reserved_name(part) for part in normalized.parts):
        raise ValueError(f"{what} is written at {path}, a name that DeBasher manages: {_WAY_OUT}")


def is_same_dir(a: str, b: str) -> bool:
    """Takes two paths; returns True when both are not blank and resolve to
    the same directory."""
    # Two directories not set yet are not the same one
    if not a.strip() or not b.strip():
        return False

    return Path(a).expanduser().resolve() == Path(b).expanduser().resolve()


def is_home_in_output_dir(home_dir: str, output_dir: str) -> bool:
    """Takes a home directory and an output directory; returns True when
    both are not blank and the home directory, resolved, is the output
    directory or lies inside it."""
    # The output directory may lie inside the home directory: a reset deletes
    # that subdirectory alone
    if not home_dir.strip() or not output_dir.strip():
        return False

    home = Path(home_dir).expanduser().resolve()
    return home.is_relative_to(Path(output_dir).expanduser().resolve())


def _expand_home_dir(home_dir: str) -> Path:
    """Takes a home directory as the user gave it; returns it as a Path, with
    a leading "~" expanded."""
    return Path(home_dir).expanduser()


def read_raw_metadata(home_dir: str) -> dict | None:
    """Takes a home directory; returns its program metadata of before the
    artifact as plain JSON, a dict that the program model has not
    validated, or None when the file is absent or holds no JSON object."""
    # Plain JSON, so that metadata the program model would refuse can still
    # be read
    metadata_path = _expand_home_dir(home_dir) / METADATA_DIRNAME / PROGRAM_FILENAME
    try:
        metadata = json.loads(metadata_path.read_text())
    except (OSError, ValueError):
        return None
    return metadata if isinstance(metadata, dict) else None


def is_program_saved(home_dir: str) -> bool:
    """Takes a home directory; returns True when it holds a saved program,
    its topology file or the program metadata of before the artifact."""
    home = _expand_home_dir(home_dir)
    return (home / TOPOLOGY_FILENAME).is_file() or (
        home / METADATA_DIRNAME / PROGRAM_FILENAME
    ).is_file()


def read_local_state(home_dir: str) -> dict:
    """Takes a home directory; returns the local state of the editor there,
    the dict of `.debasher/local.json`, or {} when there is none or it
    cannot be read."""
    try:
        state = json.loads((_expand_home_dir(home_dir) / METADATA_DIRNAME / LOCAL_FILENAME).read_text())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def read_saved_output_dir(home_dir: str) -> str:
    """Takes a home directory; returns the output directory of the program
    saved there, from its local state or its program metadata, "" when it
    has none."""
    state = read_local_state(home_dir)
    if "outputDir" in state:
        saved = str(state.get("outputDir") or "")
    else:
        saved = str((read_raw_metadata(home_dir) or {}).get("outputDir", "") or "")
    # Expanded as the output directory of a request is (see Program)
    return os.path.expanduser(saved)


def read_saved_name(home_dir: str) -> str | None:
    """Takes a home directory; returns the name of the program saved there,
    from its topology file or its program metadata, or None when there is none
    or it cannot be read."""
    topology_path = _expand_home_dir(home_dir) / TOPOLOGY_FILENAME
    if not topology_path.is_file():
        return (read_raw_metadata(home_dir) or {}).get("name")
    try:
        return topology.parse_topology_text(topology_path.read_text()).name
    except (OSError, ValueError):
        return None


# --- the artifact on disk ------------------------------------------------------


def list_named_files(topology: Topology) -> list[str]:
    """Takes a topology; returns the paths of every file it names, the
    process files, the scripts, the tasks files and the method files, in
    their order."""
    paths = []
    for process in [*topology.processes.values(), *topology.seq_processes.values()]:
        for path in (process.code, process.script, getattr(process, "tasks", None)):
            if path:
                paths.append(path)
        paths.extend(getattr(process, "methods", {}).values())
    return paths


def read_artifact(home_dir: str) -> tuple[str, Artifact] | None:
    """Takes a home directory; returns the text of its topology file and its
    artifact, with every file it names that exists, or None when the
    directory has no topology file. Raises TopologyError when the topology
    file cannot be read."""
    home = _expand_home_dir(home_dir)
    topology_path = home / TOPOLOGY_FILENAME
    if not topology_path.is_file():
        return None
    text = topology_path.read_text()
    loaded = topology.parse_topology_text(text)
    # A missing file is left out: make_program refuses a missing process
    # file, and a missing script only leaves the editor nothing to show
    files = {}
    for path in list_named_files(loaded):
        file_path = home / path
        if file_path.is_file():
            files[path] = file_path.read_text()
    # The text as it is on disk, for the digest: the backend would write the
    # topology of a file edited by hand in another form
    return text, Artifact(topology=loaded, files=files)


def compute_digest(topology_text: str, files: dict[str, str], output_dir: str) -> str:
    """Takes the text of a topology file, the texts of the files it names, by
    path, and the output directory of the local state; returns their digest, a
    SHA-256 in hexadecimal."""
    # The output directory is no part of the artifact, but a save writes it
    # too, and it says where a run leaves its results
    digest = hashlib.sha256()
    for path, text in [(TOPOLOGY_FILENAME, topology_text), *sorted(files.items()), (LOCAL_FILENAME, output_dir)]:
        digest.update(path.encode())
        digest.update(b"\0")
        digest.update(text.encode())
        digest.update(b"\0")
    return digest.hexdigest()


def read_saved_digest(home_dir: str) -> str | None:
    """Takes a home directory; returns the digest of the program saved there
    (see compute_digest), without the files that the topology file names when
    it cannot be read, or that of the program metadata of before the artifact;
    None when the directory holds neither."""
    home = _expand_home_dir(home_dir)
    topology_path = home / TOPOLOGY_FILENAME
    if topology_path.is_file():
        output_dir = read_saved_output_dir(home_dir)
        try:
            topology_text, artifact = read_artifact(home_dir)
        except TopologyError:
            return compute_digest(topology_path.read_text(), {}, output_dir)
        return compute_digest(topology_text, artifact.files, output_dir)
    metadata_path = home / METADATA_DIRNAME / PROGRAM_FILENAME
    if metadata_path.is_file():
        return hashlib.sha256(metadata_path.read_bytes()).hexdigest()
    return None


def load_program(home_dir: str) -> Program:
    """
    Takes a home directory; returns the program saved there, from its
    artifact or else from its program metadata, with `homeDir` the
    absolute path of the directory and the digest of what was read.
    Raises FileNotFoundError when the directory holds neither, and
    TopologyError when the artifact cannot be read.
    """
    # The home directory is where the program is loaded from, whatever was
    # recorded at the save, so that a copied, moved or example program is
    # saved and run where it now is
    home = _expand_home_dir(home_dir).resolve()
    saved = read_artifact(str(home))
    if saved is not None:
        topology_text, artifact = saved
        program = topology.make_program(artifact)
        program.homeDir = str(home)
        # From the local state: the artifact does not carry it
        program.outputDir = read_saved_output_dir(str(home))
        # For the next write to name
        program.digest = compute_digest(topology_text, artifact.files, program.outputDir)
        return program

    program_path = home / METADATA_DIRNAME / PROGRAM_FILENAME
    if not program_path.is_file():
        raise FileNotFoundError(
            f"No program found at {home} "
            f"(expected a {TOPOLOGY_FILENAME} file, or a {METADATA_DIRNAME}/{PROGRAM_FILENAME} "
            "file, in the given directory)"
        )
    text = program_path.read_text()
    program = Program.model_validate_json(text)
    program.homeDir = str(home)
    program.digest = hashlib.sha256(text.encode()).hexdigest()
    return program


def resolve_script_path(script_path: str) -> Path:
    """Takes the path of a script; returns it as a Path, with `~`
    expanded. Raises FileNotFoundError when no file is there."""
    resolved_script_path = Path(script_path).expanduser()

    if not resolved_script_path.is_file():
        raise FileNotFoundError(f"No such file: {resolved_script_path}")

    return resolved_script_path


# --- saving --------------------------------------------------------------------


def delete_stale_script(home_dir: str, new_name: str) -> None:
    """
    Takes a home directory and the name the program is saved under; when
    the program saved there has another name, deletes the generated
    script of that name, so that a renamed program leaves no stale
    script beside the new one. Returns nothing and raises nothing.
    """
    # A name that cannot be read means nothing to delete
    old_name = read_saved_name(home_dir)
    if not old_name or old_name == new_name:
        return

    stale_script_path = _expand_home_dir(home_dir) / f"{old_name}.sh"
    if stale_script_path.is_file():
        stale_script_path.unlink()


def copy_ext_alias_files(program: Program, dest_dir: str) -> None:
    """
    Takes a program and the directory it is written into; copies there the
    script of each relative external alias of its processes and sequential
    processes, at the same relative path, from the program's home
    directory, or from `program.importDir` for an imported program not
    saved yet. A script that cannot be copied is skipped: returns nothing
    and raises nothing.
    """
    # The engine resolves a relative ext_alias against the directory of
    # the module that declares it, so a program saved elsewhere would lose
    # its scripts without the copy. Once the program has a home directory,
    # its scripts are the ones there: those of importDir would undo what was
    # edited since
    source_dir = program.homeDir or program.importDir
    if not source_dir:
        return

    source_root = Path(source_dir).expanduser()
    dest_root = Path(dest_dir).expanduser()

    # A sequential process may have an external alias too
    for process in [*program.processes, *program.seqProcesses]:
        external_alias = process.additionalSpecs.externalAlias
        # An absolute path is already fixed; one with ".." would be copied
        # outside the home directory, over whatever is there
        if not external_alias or Path(external_alias).is_absolute() or ".." in Path(external_alias).parts:
            continue

        source_file = source_root / external_alias
        dest_file = dest_root / external_alias

        # A save never fails for a script it cannot copy; one saved back
        # into its own directory is already there
        try:
            if not source_file.is_file() or source_file.resolve() == dest_file.resolve():
                continue
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_file, dest_file)
        except OSError:
            continue


class DigestConflict(Exception):
    """
    A write that names another digest than the one of the program saved in
    the home directory: someone else wrote the program since it was
    loaded, through the backend, by hand or through git. `digest` is the
    one it holds.
    """

    def __init__(self, digest: str):
        super().__init__(
            "The program changed on disk since it was loaded (another tab, another "
            "client of the backend, or an edit of its files). Load it again to see "
            "those changes: saving now would discard them."
        )
        self.digest = digest


@contextmanager
def _hold_home_dir_lock(home_dir: Path):
    """Takes a home directory; holds its lock, `.debasher/program.lock`,
    exclusively while the `with` block runs, waiting for it when another
    save holds it."""
    metadata_dir = home_dir / METADATA_DIRNAME
    metadata_dir.mkdir(parents=True, exist_ok=True)
    with open(metadata_dir / LOCK_FILENAME, "a") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _holds_text(path: Path, text: str) -> bool:
    """Takes a path and a text; returns True when the path is a file that
    holds exactly that text, False too when the file cannot be read."""
    try:
        return path.is_file() and path.read_text() == text
    except OSError:
        return False


def _write_text(path: Path, text: str) -> None:
    """Takes a path and a text; writes the text there whole, into a file
    beside the path first, moved over it. Returns nothing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(path.name + ".tmp")
    temp_path.write_text(text)
    os.replace(temp_path, path)


def _holds_artifact(home: Path, topology_text: str, files: dict[str, str], output_dir: str) -> bool:
    """Takes a home directory, the text of a topology file, the texts of the
    files it names and an output directory; returns True when the home
    directory already holds all of them, the output directory in its local
    state."""
    if not _holds_text(home / TOPOLOGY_FILENAME, topology_text):
        return False
    if any(not _holds_text(home / path, text) for path, text in files.items()):
        return False
    return read_saved_output_dir(str(home)) == (output_dir or "")


@dataclass
class SavedProgram:
    program_path: Path
    script_path: Path
    digest: str


def _check_paths(program: Program, artifact: Artifact) -> None:
    """Takes a program and the artifact made from it; returns nothing. Raises
    ValueError for a file of the artifact without a relative path inside the
    home directory, and for the path of one of its files, or of its external
    aliases, that check_artifact_path refuses."""
    for path in artifact.files:
        # A save writes these, over whatever is there; a script, which it only
        # names, may be anywhere
        if is_outside_home(path):
            raise ValueError(
                f"{artifact.owners[path]} is written at {path}, which is not a relative path inside the home directory "
                "of the program, and a save writes this file: move it inside, and give its relative path in "
                f"{TOPOLOGY_FILENAME}"
            )
        check_artifact_path(program.name, path, artifact.owners[path])
    for member in [*program.processes, *program.seqProcesses]:
        if member.additionalSpecs.externalAlias:
            check_artifact_path(program.name, member.additionalSpecs.externalAlias, f'The script of "{member.name}"')


def _write_artifact(home: Path, program: Program, topology_text: str, files: dict[str, str]) -> None:
    """Takes a home directory, a program, the text of its topology file and
    the texts of its files; writes the files that changed, the topology
    file and the local state when the output directory changed, and
    removes the module of an old name and the program metadata of before
    the artifact. Returns nothing."""
    # Before the topology file is replaced, since it is the only record of
    # the old name
    delete_stale_script(str(home), program.name)

    for path, text in files.items():
        if not _holds_text(home / path, text):
            _write_text(home / path, text)
    _write_text(home / TOPOLOGY_FILENAME, topology_text)

    state = read_local_state(str(home))
    if str(state.get("outputDir") or "") != (program.outputDir or ""):
        _write_text(
            home / METADATA_DIRNAME / LOCAL_FILENAME,
            json.dumps(state | {"outputDir": program.outputDir or ""}, indent=2) + "\n",
        )

    # The home directory never holds both forms
    old_metadata = home / METADATA_DIRNAME / PROGRAM_FILENAME
    if old_metadata.is_file():
        old_metadata.unlink()


def save(home_dir: str, program: Program) -> SavedProgram:
    """
    Takes a home directory and a program; writes the program there, its
    artifact, its local state, the scripts of its external aliases and its
    generated script, and returns the paths of the topology file and of
    the script with the digest written. Raises ValueError or
    NotImplementedError for a program that script generation or the paths
    of the artifact refuse, and DigestConflict for a save into the
    program's own home directory over a program that changed since it
    was loaded; either way nothing is written.
    """
    # Everything that can refuse the program comes before the home
    # directory is touched: script generation, taking the program apart and
    # the paths of the artifact
    script = script_generation.generate_script(program)
    artifact = topology.make_artifact(program)
    topology_text = topology.format_topology_text(artifact.topology)
    _check_paths(program, artifact)

    home = _expand_home_dir(home_dir)
    home.mkdir(parents=True, exist_ok=True)

    with _hold_home_dir_lock(home):
        # Compared under the lock, so that two saves arriving together
        # cannot both pass. A save that changes nothing overwrites nobody's
        # work; any other one into the program's own home directory needs
        # the digest the program was loaded with
        current = read_saved_digest(home_dir)

        if current is None or not _holds_artifact(home, topology_text, artifact.files, program.outputDir):
            if current is not None and is_same_dir(home_dir, program.homeDir) and current != program.digest:
                raise DigestConflict(current)
            _write_artifact(home, program, topology_text, artifact.files)

        # The scripts are part of the digest, so they are copied before it
        # is read: a copy that brings a script the artifact lacked changes it
        copy_ext_alias_files(program, home_dir)
        digest = read_saved_digest(home_dir)

        script_path = home / f"{program.name}.sh"
        script_path.write_text(script)

    return SavedProgram(program_path=home / TOPOLOGY_FILENAME, script_path=script_path, digest=digest)
