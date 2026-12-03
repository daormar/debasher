from __future__ import annotations

import shutil
import stat
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from .. import file_inspection, persistence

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


def resolve_within(home_dir: str, rel_path: str) -> Path:
    """Takes a home directory and a relative path; returns the path resolved
    inside the home directory, following symbolic links, the home
    directory itself for an empty path. Raises ValueError for a path that
    leaves the home directory or touches a reserved name."""
    if not home_dir.strip():
        raise ValueError("homeDir must not be empty")

    resolved_home = Path(home_dir).expanduser().resolve()

    if not rel_path:
        return resolved_home

    if Path(rel_path).is_absolute():
        raise ValueError(f"{rel_path!r} must be a relative path")

    # resolve() follows the symbolic links, so a link that leads out of the
    # home directory is refused below
    candidate = (resolved_home / rel_path).resolve()

    try:
        parts = candidate.relative_to(resolved_home).parts
    except ValueError:
        raise ValueError(f"{rel_path!r} escapes the program's home directory")

    if any(persistence.is_reserved_name(part) for part in parts):
        raise ValueError(f"{rel_path!r} refers to a reserved DeBasher file or directory")

    return candidate


def resolve_entry_within(home_dir: str, rel_path: str) -> Path:
    """
    Takes a home directory and a relative path; returns the path of the
    entry it names, everything above the entry resolved as resolve_within
    does and the entry itself not followed. Raises ValueError as
    resolve_within does, and for a path that names no entry (empty, ".",
    "..").
    """
    # The entry is left as it is so that deleting, renaming or moving a
    # symbolic link acts on the link, never on what it points to; what is
    # above it has to stay inside the home directory, so a link is only
    # reached from inside it
    if not rel_path:
        raise ValueError("path must not be empty")

    relative = Path(rel_path)
    if relative.is_absolute():
        raise ValueError(f"{rel_path!r} must be a relative path")
    if relative.name in ("", ".."):
        raise ValueError(f"{rel_path!r} does not name an entry of the program's home directory")
    if persistence.is_reserved_name(relative.name):
        raise ValueError(f"{rel_path!r} refers to a reserved DeBasher file or directory")

    return resolve_within(home_dir, str(relative.parent)) / relative.name


def _entry_exists(path: Path) -> bool:
    """Takes a path; returns True when an entry is there, a symbolic link
    counting even when it points nowhere."""
    return path.exists() or path.is_symlink()


def _get_owned_names(program_name: str) -> set[str]:
    """Takes the program name; returns the names of the files that the web UI
    writes at the top of the home directory, the generated script and the
    topology file."""
    return {f"{program_name}.sh", persistence.TOPOLOGY_FILENAME}


def _is_protected_script(target: Path, home: Path, program_name: str) -> bool:
    """Takes a resolved path, the home directory and the program name;
    returns True when the path is the generated script or the topology
    file at the top of the home directory."""
    # The editor writes both from the program, so the panel shows them and
    # never lets the user change them
    try:
        parts = target.relative_to(home).parts
    except ValueError:
        return False

    return len(parts) == 1 and parts[0] in _get_owned_names(program_name)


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
    home = Path(home_dir).expanduser().resolve()
    if not home.is_dir():
        return FileTreeResponse(entries=[])
    return FileTreeResponse(entries=_build_tree(home, "", _get_owned_names(program_name)))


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
    # The version of the file read (see read_file_version), None when missing.
    version: str | None = None


@router.post("/content", response_model=FileContentResponse)
def get_file_content(request: FileContentRequest) -> FileContentResponse:
    """Takes a home directory and a relative path; returns the text of the
    file there, up to a fixed number of lines, with its version, or only
    the kind "binary" or "missing". Answers 400 for a path that
    resolve_within refuses, and 500 for a file that cannot be read."""
    try:
        resolved = resolve_within(request.homeDir, request.path)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    if not resolved.is_file():
        return FileContentResponse(kind="missing")

    # Before reading, so that a write between the two shows as a newer
    # version than the one read, never as the same one.
    version = read_file_version(resolved)

    if file_inspection.looks_binary(resolved):
        return FileContentResponse(kind="binary", version=version)

    try:
        content = file_inspection.read_text_capped(resolved)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Could not read {request.path!r}: {e}")

    return FileContentResponse(kind="file", content=content, version=version)


class FileVersionResponse(BaseModel):
    version: str | None


@router.post("/version", response_model=FileVersionResponse)
def get_file_version(request: FileContentRequest) -> FileVersionResponse:
    """Takes a home directory and a relative path; returns the version of
    the file there (see read_file_version), without reading it. Answers
    400 for a path that resolve_within refuses."""
    try:
        resolved = resolve_within(request.homeDir, request.path)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    return FileVersionResponse(version=read_file_version(resolved))


class MkdirRequest(BaseModel):
    homeDir: str
    programName: str
    path: str


@router.post("/mkdir", response_model=FileTreeResponse)
def make_directory(request: MkdirRequest) -> FileTreeResponse:
    """Takes a home directory, the program name and a relative path;
    creates the directory there, with those above it, and returns the
    tree. Answers 400 for an empty path, one that resolve_within refuses or
    one that already exists, and 500 when it cannot be created."""
    if not request.path:
        raise HTTPException(status_code=400, detail="path must not be empty")

    try:
        target = resolve_within(request.homeDir, request.path)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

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


@router.post("/write-content", response_model=WriteContentResponse)
def write_file_content(request: WriteContentRequest) -> WriteContentResponse:
    """
    Takes a home directory, the program name, a relative path, the text,
    `create` and `expectedVersion`; writes the text into the file there,
    creating it with the directories above it when `create` is given, and
    returns the tree with the version written. Answers 400 for a path that
    resolve_within refuses, the generated script, the topology file or a
    directory, 404 for a file that does not exist without `create`, 409,
    with the code "file-version", for a file that holds another version
    than `expectedVersion`, and 500 when it cannot be written.
    """
    if not request.path:
        raise HTTPException(status_code=400, detail="path must not be empty")

    try:
        target = resolve_within(request.homeDir, request.path)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    home = Path(request.homeDir).expanduser().resolve()
    if _is_protected_script(target, home, request.programName):
        raise HTTPException(
            status_code=400, detail="Cannot edit the program's generated script or its topology file: change the program in the editor or with the MCP tools, which write both"
        )

    if target.is_dir():
        raise HTTPException(status_code=400, detail=f"{request.path!r} is a directory")
    if not target.is_file() and not request.create:
        raise HTTPException(status_code=404, detail=f"{request.path!r} does not exist")

    # Compared just before the write, with no lock: a write by someone else
    # in between goes unseen
    if request.expectedVersion is not None:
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

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(request.content)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Could not write {request.path!r}: {e}")

    tree = _build_tree_response(request.homeDir, request.programName)
    return WriteContentResponse(entries=tree.entries, version=read_file_version(target))


class DeleteRequest(BaseModel):
    homeDir: str
    programName: str
    path: str


@router.post("/delete", response_model=FileTreeResponse)
def delete_entry(request: DeleteRequest) -> FileTreeResponse:
    """Takes a home directory, the program name and a relative path;
    deletes the entry it names (see resolve_entry_within), a directory with
    its contents and a link as a link, and returns the tree. Answers 400
    for a path refused or for the generated script or the topology file,
    404 when nothing is there, and 500 when it cannot be deleted."""
    try:
        target = resolve_entry_within(request.homeDir, request.path)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    home = Path(request.homeDir).expanduser().resolve()
    if _is_protected_script(target, home, request.programName):
        raise HTTPException(
            status_code=400, detail="Cannot delete the program's generated script or its topology file: both are written by every save"
        )

    if not _entry_exists(target):
        raise HTTPException(status_code=404, detail=f"{request.path!r} does not exist")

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
    resolve_entry_within), creating the directories above it, and returns
    the tree. Answers 400 for a path refused, the generated script or the
    topology file at either end, or a destination that exists, 404 when
    nothing is at the source, and 500 when it cannot be moved."""
    if not request.srcPath or not request.dstPath:
        raise HTTPException(status_code=400, detail="srcPath and dstPath must not be empty")

    try:
        src = resolve_entry_within(request.homeDir, request.srcPath)
        dst = resolve_entry_within(request.homeDir, request.dstPath)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    home = Path(request.homeDir).expanduser().resolve()
    if _is_protected_script(src, home, request.programName) or _is_protected_script(
        dst, home, request.programName
    ):
        raise HTTPException(
            status_code=400, detail="Cannot move the program's generated script or its topology file: both are written by every save"
        )

    if not _entry_exists(src):
        raise HTTPException(status_code=404, detail=f"{request.srcPath!r} does not exist")

    if _entry_exists(dst):
        raise HTTPException(status_code=400, detail=f"{request.dstPath!r} already exists")

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Could not move {request.srcPath!r}: {e}")

    return _build_tree_response(request.homeDir, request.programName)


@router.post("/upload", response_model=FileTreeResponse)
async def upload_files(
    homeDir: str = Form(...),
    programName: str = Form(...),
    path: str = Form(""),
    files: list[UploadFile] = File(...),
) -> FileTreeResponse:
    """Takes a home directory, the program name, a relative directory ("",
    the home directory) and the files; writes them there, over a user file
    of the same name and creating the directory, and returns the tree.
    Answers 400 for a directory refused, a file without a name or whose
    path resolve_within refuses, and the generated script or the topology
    file, with nothing written, and 500 when a file cannot be written."""
    # Any type of file: this is also how the script of an external alias
    # added in the editor reaches the home directory
    try:
        target_dir = resolve_within(homeDir, path)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    home = Path(homeDir).expanduser().resolve()

    destinations: list[tuple[Path, UploadFile]] = []
    for upload in files:
        filename = Path(upload.filename or "").name
        if not filename:
            raise HTTPException(status_code=400, detail="Uploaded file is missing a filename")

        # The file too, not only its directory: writing follows a link there,
        # which may lead outside the home directory or to the topology file
        try:
            dest = resolve_within(homeDir, str(Path(path) / filename))
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))

        if _is_protected_script(dest, home, programName):
            raise HTTPException(
                status_code=400,
                detail=f"{filename!r} would overwrite the program's generated script or its topology file",
            )

        destinations.append((dest, upload))

    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        for dest, upload in destinations:
            with dest.open("wb") as f:
                shutil.copyfileobj(upload.file, f)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Could not save uploaded file: {e}")

    return _build_tree_response(homeDir, programName)
