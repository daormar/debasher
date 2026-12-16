from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from .. import file_inspection, persistence, run_guard
from ..topology import Topology, parse_topology_text

router = APIRouter(prefix="/api/program-files", tags=["program-files"])

# The code of the conflict with which a write answers when the file changed
# since the version the writer read (see write_file_content).
FILE_VERSION_CONFLICT = "file-version"


def read_file_version(path: Path) -> str | None:
    """Takes a path; returns the version of the file there, its modification
    time and its size, or None when there is no file there."""
    # A write that changes the file changes one of the two; one that keeps
    # both, on a file system whose clock is coarse, goes unseen
    try:
        status = path.stat()
    except OSError:
        return None
    if not stat.S_ISREG(status.st_mode):
        return None
    return f"{status.st_mtime_ns}-{status.st_size}"


def resolve_user_path(home_dir: str, rel_path: str) -> Path:
    """
    Takes a home directory and a relative path; returns the resolved path
    of the user file there, following symbolic links, the home directory
    itself for an empty path. For reading and writing: deleting, renaming
    or moving goes through resolve_user_path_nofollow. Answers 400 for a
    path that leaves the home directory or touches a reserved name.
    """
    if not home_dir.strip():
        raise HTTPException(status_code=400, detail="homeDir must not be empty")

    resolved_home = Path(home_dir).expanduser().resolve()

    if not rel_path:
        return resolved_home

    if Path(rel_path).is_absolute():
        raise HTTPException(status_code=400, detail=f"{rel_path!r} must be a relative path")

    # resolve() follows the symbolic links, so a link that leads out of the
    # home directory is refused below
    candidate = (resolved_home / rel_path).resolve()

    try:
        parts = candidate.relative_to(resolved_home).parts
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{rel_path!r} escapes the program's home directory")

    if any(persistence.is_reserved_name(part) for part in parts):
        raise HTTPException(status_code=400, detail=f"{rel_path!r} refers to a reserved DeBasher file or directory")

    return candidate


def resolve_user_path_nofollow(home_dir: str, rel_path: str) -> Path:
    """
    Takes a home directory and a relative path; returns the path of the
    entry it names as resolve_user_path does, but without following the
    entry itself when it is a symbolic link. For deleting, renaming or
    moving it. Answers 400 as resolve_user_path does, and for a path that
    names no entry (empty, ".", "..").
    """
    # Following a link would delete what it points to: a link "data" to
    # "test/data" would take that directory away with its files, and a link
    # that points outside the home directory could never be deleted
    if not rel_path:
        raise HTTPException(status_code=400, detail="path must not be empty")

    relative = Path(rel_path)
    if relative.is_absolute():
        raise HTTPException(status_code=400, detail=f"{rel_path!r} must be a relative path")
    if relative.name in ("", ".."):
        raise HTTPException(status_code=400, detail=f"{rel_path!r} does not name an entry of the program's home directory")
    if persistence.is_reserved_name(relative.name):
        raise HTTPException(status_code=400, detail=f"{rel_path!r} refers to a reserved DeBasher file or directory")

    return resolve_user_path(home_dir, str(relative.parent)) / relative.name


def _entry_exists(path: Path) -> bool:
    """Takes a path; returns True when an entry is there, a symbolic link
    counting even when it points nowhere."""
    return path.exists() or path.is_symlink()


def _get_owned_names(home_dir: str, program_name: str) -> set[str]:
    """Takes a home directory and the program name; returns the names of the
    files that the web UI writes at the top of the home directory, the
    generated script and the topology file."""
    # The script is named as the saved program, and a client may have renamed
    # the program since without saving it
    names = {program_name, persistence.read_saved_name(home_dir) or program_name}
    return {f"{name}.sh" for name in names} | {persistence.TOPOLOGY_FILENAME}


def _refuse_owned_file(target: Path, home_dir: str, program_name: str, message: str) -> None:
    """Takes a resolved path, the home directory, the program name and a
    message; returns nothing. Answers 400 with the message when the path is
    the generated script or the topology file."""
    # Every save writes both from the program, over what is written here
    if target.parent == Path(home_dir).expanduser().resolve() and target.name in _get_owned_names(home_dir, program_name):
        raise HTTPException(status_code=400, detail=message)


def _read_topology(home: Path) -> Topology | None:
    """Takes a resolved home directory; returns the topology of the program
    saved there, or None when no topology file can be read."""
    try:
        return parse_topology_text((home / persistence.TOPOLOGY_FILENAME).read_text())
    except (OSError, ValueError):
        return None


def _list_places_of(home: Path, path: str) -> list[Path]:
    """Takes a resolved home directory and a path that its topology file
    names; returns the path as it is written, as the entry of its directory and
    as the file that it leads to, which differ when there are links on the
    way."""
    entry = Path(os.path.normpath(home / path))
    return [entry, entry.parent.resolve() / entry.name, entry.resolve()]


def _refuse_program_files_while_running(home_dir: str, targets: list[Path], action: str) -> None:
    """Takes a home directory, the resolved paths that a request changes and
    the action in words ("write 'step.py'"); returns nothing. Raises
    HTTPException 409 when one of them is a file that the topology file names,
    or a directory that holds one, and a run or a validation of the program is
    in progress."""
    home = Path(home_dir).expanduser().resolve()
    # Not the program: one that cannot be loaded, for a fault in the code of a
    # process, is repaired by writing these files
    topology = _read_topology(home)
    if topology is None:
        return
    places = [place for path in persistence.list_named_files(topology) for place in _list_places_of(home, path)]
    if not any(target == place or target in place.parents for target in targets for place in places):
        return
    # The engine runs the code in another language than Bash, and the script of
    # an external alias, from its file when it starts each task: a change would
    # leave the tasks of a run on two versions of the program
    run_guard.refuse_while_dir_in_use(
        persistence.read_saved_output_dir(str(home)), topology.env.get("DEBASHER_MOD_DIR", ""),
        f"{action}, part of the program,",
    )


class FileEntry(BaseModel):
    name: str
    # Relative to homeDir, posix-style ("/" separators regardless of
    # server OS: this app only targets Linux, but slashes are cheap to
    # be explicit about since the frontend round-trips this value back
    # as a request path).
    path: str
    type: Literal["file", "dir"]
    readonly: bool
    children: list[FileEntry] | None = None


def _build_tree(dir_path: Path, rel_prefix: str, owned_names: set[str]) -> list[FileEntry]:
    """Takes a directory, the relative path it lies at (ending with "/",
    or "") and the names the web UI writes at the top; returns its entries
    and theirs, directories first, without the reserved names, the owned
    names marked read-only, and nothing below a symbolic link to a
    directory. A directory that cannot be read gives no entries."""
    entries: list[FileEntry] = []

    try:
        children = sorted(dir_path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    except OSError:
        return entries

    for child in children:
        if persistence.is_reserved_name(child.name):
            continue

        rel_path = f"{rel_prefix}{child.name}"
        is_dir = child.is_dir()
        is_symlink = child.is_symlink()

        entries.append(
            FileEntry(
                name=child.name,
                path=rel_path,
                type="dir" if is_dir else "file",
                readonly=(not is_dir and rel_prefix == "" and child.name in owned_names),
                # Never descend into a symlinked directory: it could
                # point anywhere, including outside homeDir.
                children=(
                    _build_tree(child, f"{rel_path}/", owned_names)
                    if is_dir and not is_symlink
                    else None
                ),
            )
        )

    return entries


class FileTreeResponse(BaseModel):
    entries: list[FileEntry]


def _build_tree_response(home_dir: str, program_name: str) -> FileTreeResponse:
    """Takes a home directory and the program name; returns the file tree of
    the home directory (see _build_tree), with no entry when the home
    directory does not exist."""
    home = Path(home_dir).expanduser().resolve()
    if not home.is_dir():
        return FileTreeResponse(entries=[])
    return FileTreeResponse(entries=_build_tree(home, "", _get_owned_names(home_dir, program_name)))


class FileTreeRequest(BaseModel):
    homeDir: str
    programName: str


@router.post("/tree", response_model=FileTreeResponse)
def get_file_tree(request: FileTreeRequest) -> FileTreeResponse:
    """Takes a home directory and the program name; returns the tree of
    the user files with the generated script and the topology file, read
    only (see _build_tree). Answers 400 for a blank directory."""
    if not request.homeDir.strip():
        raise HTTPException(status_code=400, detail="homeDir must not be empty")

    return _build_tree_response(request.homeDir, request.programName)


class FileContentRequest(BaseModel):
    homeDir: str
    path: str


class FileContentResponse(BaseModel):
    kind: Literal["file", "binary", "missing"]
    content: str | None = None
    # Whether the file has more lines than `content` holds: a client that wrote
    # `content` back would lose the rest.
    truncated: bool = False
    # Whether `content` has a replacement character for each byte of the file
    # that is not UTF-8, which writing it back would lose too.
    replaced: bool = False
    # The version of the file read (see read_file_version), None when missing.
    version: str | None = None


@router.post("/content", response_model=FileContentResponse)
def get_file_content(request: FileContentRequest) -> FileContentResponse:
    """Takes a home directory and a relative path; returns the text of the
    file there, up to a fixed number of lines, with its version and whether
    the file holds what the text does not, or only the kind "binary" or "missing". Answers
    400 for a path that resolve_user_path refuses, and 500 for a file that
    cannot be read."""
    resolved = resolve_user_path(request.homeDir, request.path)

    if not resolved.is_file():
        return FileContentResponse(kind="missing")

    # Before reading, so that a write between the two shows as a newer
    # version than the one read, never as the same one.
    version = read_file_version(resolved)

    if file_inspection.looks_binary(resolved):
        return FileContentResponse(kind="binary", version=version)

    try:
        text = file_inspection.read_user_text(resolved)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Could not read {request.path!r}: {e}")

    return FileContentResponse(
        kind="file", content=text.content, truncated=text.truncated, replaced=text.replaced, version=version
    )


class FileVersionResponse(BaseModel):
    version: str | None


@router.post("/version", response_model=FileVersionResponse)
def get_file_version(request: FileContentRequest) -> FileVersionResponse:
    """Takes a home directory and a relative path; returns the version of
    the file there (see read_file_version), without reading it. Answers
    400 for a path that resolve_user_path refuses."""
    resolved = resolve_user_path(request.homeDir, request.path)

    return FileVersionResponse(version=read_file_version(resolved))


class MkdirRequest(BaseModel):
    homeDir: str
    programName: str
    path: str


@router.post("/mkdir", response_model=FileTreeResponse)
def make_directory(request: MkdirRequest) -> FileTreeResponse:
    """Takes a home directory, the program name and a relative path;
    creates the directory there, with those above it, and returns the
    tree. Answers 400 for an empty path, one that resolve_user_path refuses
    or one that already exists, and 500 when it cannot be created."""
    if not request.path:
        raise HTTPException(status_code=400, detail="path must not be empty")

    target = resolve_user_path(request.homeDir, request.path)

    try:
        target.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise HTTPException(status_code=400, detail=f"{request.path!r} already exists")
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Could not create {request.path!r}: {e}")

    return _build_tree_response(request.homeDir, request.programName)


class WriteContentRequest(BaseModel):
    homeDir: str
    programName: str
    path: str
    content: str
    # Whether a file that does not exist is created, with the directories
    # above it, as "Add test" and the MCP server need; without it, only an
    # existing file is written, as the panel's editor does.
    create: bool = False
    # The version of the file that the writer read (see read_file_version): the
    # write is refused when the file holds another one, so that it never
    # overwrites what someone else wrote since. Without it, the file is
    # written whatever it holds.
    expectedVersion: str | None = None


class WriteContentResponse(FileTreeResponse):
    # The version of the file just written.
    version: str | None = None


def _refuse_stale_version(target: Path, request: WriteContentRequest) -> None:
    """Takes a resolved path and the request that writes it; returns nothing.
    Answers 409, with the code "file-version", when the request names a
    version and the file holds another one."""
    if request.expectedVersion is None:
        return

    current = read_file_version(target)
    if current != request.expectedVersion:
        raise HTTPException(
            status_code=409,
            detail={
                "code": FILE_VERSION_CONFLICT,
                "version": current,
                "message": (
                    f"{request.path!r} changed on disk since it was opened "
                    "(another client of the backend wrote it). Open it again "
                    "to see those changes: saving now would discard them."
                ),
            },
        )


@router.post("/write-content", response_model=WriteContentResponse)
def write_file_content(request: WriteContentRequest) -> WriteContentResponse:
    """
    Takes a home directory, the program name, a relative path, the text,
    `create` and `expectedVersion`; writes the text into the file there,
    creating it with the directories above it when `create` is given, and
    returns the tree with the version written. Answers 400 for a path that
    resolve_user_path refuses, the generated script, the topology file or a
    directory, 404 for a file that does not exist without `create`, 409 for a
    file of the program during a run (see _refuse_program_files_while_running)
    and, with the code "file-version", for a file that holds another version
    than `expectedVersion`, and 500 when it cannot be written.
    """
    if not request.path:
        raise HTTPException(status_code=400, detail="path must not be empty")

    target = resolve_user_path(request.homeDir, request.path)

    _refuse_owned_file(
        target, request.homeDir, request.programName,
        "Cannot edit the program's generated script or its topology file: change the program in the editor "
        "or with the MCP tools, which write both",
    )

    if target.is_dir():
        raise HTTPException(status_code=400, detail=f"{request.path!r} is a directory")
    # The panel writes only a file it opened, so a missing one was deleted
    # meanwhile; "Add test" and the MCP server create theirs
    if not target.is_file() and not request.create:
        raise HTTPException(status_code=404, detail=f"{request.path!r} does not exist")

    _refuse_program_files_while_running(request.homeDir, [target], f"write {request.path!r}")

    # Compared just before the write, with no lock: a write by someone else
    # in between goes unseen
    _refuse_stale_version(target, request)

    try:
        # Only a file that is created may lack them
        target.parent.mkdir(parents=True, exist_ok=True)
        # As it comes, with the line ends that the client gives
        with target.open("w", encoding="utf-8", newline="") as f:
            f.write(request.content)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Could not write {request.path!r}: {e}")

    tree = _build_tree_response(request.homeDir, request.programName)
    # The version goes back for the next write to name
    return WriteContentResponse(entries=tree.entries, version=read_file_version(target))


class DeleteRequest(BaseModel):
    homeDir: str
    programName: str
    path: str


@router.post("/delete", response_model=FileTreeResponse)
def delete_entry(request: DeleteRequest) -> FileTreeResponse:
    """Takes a home directory, the program name and a relative path;
    deletes the entry it names (see resolve_user_path_nofollow), a
    directory with its contents and a link as a link, and returns the tree.
    Answers 400 for a path refused or for the generated script or the
    topology file, 404 when nothing is there, 409 for a file of the program
    during a run (see _refuse_program_files_while_running), and 500 when it
    cannot be deleted."""
    target = resolve_user_path_nofollow(request.homeDir, request.path)

    _refuse_owned_file(
        target, request.homeDir, request.programName,
        "Cannot delete the program's generated script or its topology file: both are written by every save",
    )

    if not _entry_exists(target):
        raise HTTPException(status_code=404, detail=f"{request.path!r} does not exist")

    _refuse_program_files_while_running(request.homeDir, [target], f"delete {request.path!r}")

    try:
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink()
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Could not delete {request.path!r}: {e}")

    return _build_tree_response(request.homeDir, request.programName)


class MoveRequest(BaseModel):
    homeDir: str
    programName: str
    srcPath: str
    dstPath: str


@router.post("/move", response_model=FileTreeResponse)
def move_entry(request: MoveRequest) -> FileTreeResponse:
    """Takes a home directory, the program name and two relative paths;
    renames or moves the entry of the first to the second (see
    resolve_user_path_nofollow), creating the directories above it, and
    returns the tree. Answers 400 for a path refused, the generated script
    or the topology file at either end, or a destination that exists, 404
    when nothing is at the source, 409 for a file of the program during a run
    (see _refuse_program_files_while_running), and 500 when it cannot be
    moved."""
    if not request.srcPath or not request.dstPath:
        raise HTTPException(status_code=400, detail="srcPath and dstPath must not be empty")

    src = resolve_user_path_nofollow(request.homeDir, request.srcPath)
    dst = resolve_user_path_nofollow(request.homeDir, request.dstPath)

    for end in (src, dst):
        _refuse_owned_file(
            end, request.homeDir, request.programName,
            "Cannot move the program's generated script or its topology file: both are written by every save",
        )

    if not _entry_exists(src):
        raise HTTPException(status_code=404, detail=f"{request.srcPath!r} does not exist")

    if _entry_exists(dst):
        raise HTTPException(status_code=400, detail=f"{request.dstPath!r} already exists")

    _refuse_program_files_while_running(request.homeDir, [src], f"move {request.srcPath!r}")

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Could not move {request.srcPath!r}: {e}")

    return _build_tree_response(request.homeDir, request.programName)


@router.post("/upload", response_model=FileTreeResponse)
def upload_files(
    homeDir: str = Form(...),
    programName: str = Form(...),
    path: str = Form(""),
    files: list[UploadFile] = File(...),
) -> FileTreeResponse:
    """Takes a home directory, the program name, a relative directory ("",
    the home directory) and the files; writes them there, over a user file
    of the same name and creating the directory, and returns the tree.
    Answers 400 for a directory refused, a file without a name or whose
    path resolve_user_path refuses, and the generated script or the
    topology file, and 409 for a file of the program during a run (see
    _refuse_program_files_while_running), with nothing written, and 500 when a file cannot be
    written."""
    # Any type of file: this is also how the script of an external alias
    # added in the editor reaches the home directory
    target_dir = resolve_user_path(homeDir, path)

    destinations: list[tuple[Path, UploadFile]] = []
    for upload in files:
        filename = Path(upload.filename or "").name
        if not filename:
            raise HTTPException(status_code=400, detail="Uploaded file is missing a filename")

        # The file too, not only its directory: writing follows a link there,
        # which may lead outside the home directory or to the topology file
        dest = resolve_user_path(homeDir, str(Path(path) / filename))
        _refuse_owned_file(
            dest, homeDir, programName, f"{filename!r} would overwrite the program's generated script or its topology file"
        )

        destinations.append((dest, upload))

    names = ", ".join(repr(dest.name) for dest, _ in destinations)
    _refuse_program_files_while_running(homeDir, [dest for dest, _ in destinations], f"upload {names}")

    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        for dest, upload in destinations:
            with dest.open("wb") as f:
                shutil.copyfileobj(upload.file, f)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Could not save uploaded file: {e}")

    return _build_tree_response(homeDir, programName)
