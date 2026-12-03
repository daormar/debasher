import pydantic
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import persistence, program_import, run_guard, saving, script_generation
from ..models import Program
from ..topology import TopologyError

router = APIRouter(prefix="/api/programs", tags=["programs"])


class SaveProgramRequest(BaseModel):
    # The directory to save the program into, which becomes its home directory;
    # program.homeDir is the one that the program was loaded from.
    homeDir: str
    program: Program


class SaveProgramResponse(BaseModel):
    path: str
    scriptPath: str
    # The digest of the artifact just written.
    digest: str


class LoadProgramRequest(BaseModel):
    homeDir: str


class ProgramDigestRequest(BaseModel):
    homeDir: str


class ProgramDigestResponse(BaseModel):
    # The digest of the artifact in the home directory, None when there is
    # no program saved there.
    digest: str | None


class ImportProgramRequest(BaseModel):
    scriptPath: str
    debasherModDir: str = ""


class GetReachableSharedDirsRequest(BaseModel):
    program: Program


class GetReachableSharedDirsResponse(BaseModel):
    sharedDirs: list[str]


class GetAllEnvVarsRequest(BaseModel):
    program: Program


class GetAllEnvVarsResponse(BaseModel):
    envVars: dict[str, str]


@router.post("/save", response_model=SaveProgramResponse)
def save_program_to_dir(request: SaveProgramRequest) -> SaveProgramResponse:
    """
    Takes the program and the directory to save it into, `homeDir`;
    saves it there (see persistence.save) and returns the paths of its
    topology file and of its generated script with the digest written.
    Answers 400 for a blank directory, 409 while a run is in progress (see
    run_guard), and what saving.save_or_refuse refuses.
    """
    if not request.homeDir.strip():
        raise HTTPException(status_code=400, detail="homeDir must not be empty")

    run_guard.refuse_while_running(request.program, "save the program", request.homeDir)

    saved = saving.save_or_refuse(request.homeDir, request.program)

    return SaveProgramResponse(
        path=str(saved.program_path), scriptPath=str(saved.script_path), digest=saved.digest
    )


@router.post("/digest", response_model=ProgramDigestResponse)
def get_program_digest(request: ProgramDigestRequest) -> ProgramDigestResponse:
    """Takes a home directory; returns the digest of the artifact saved
    there (see persistence.read_saved_digest), None when it holds no program,
    without building the program. Answers 400 for a blank directory."""
    # Read without the lock: a save writes each file it takes from the
    # program whole, through a file beside it
    if not request.homeDir.strip():
        raise HTTPException(status_code=400, detail="homeDir must not be empty")

    return ProgramDigestResponse(digest=persistence.read_saved_digest(request.homeDir))


@router.post("/load", response_model=Program)
def load_program_from_dir(request: LoadProgramRequest) -> Program:
    """Takes a home directory, `homeDir`; returns the program saved there
    (see persistence.load_program). Answers 400 for a blank directory or an
    artifact that cannot be read, and 404 when it holds no program."""
    if not request.homeDir.strip():
        raise HTTPException(status_code=400, detail="homeDir must not be empty")

    try:
        return persistence.load_program(request.homeDir)
    except FileNotFoundError as err:
        raise HTTPException(status_code=404, detail=str(err))
    except TopologyError as err:
        raise HTTPException(status_code=400, detail=f"Cannot load the program in {request.homeDir!r}: {err}")
    except pydantic.ValidationError as err:
        raise HTTPException(
            status_code=400, detail=f"Invalid program data in {request.homeDir!r}: {err}"
        )


@router.post("/import", response_model=Program)
def import_program(request: ImportProgramRequest) -> Program:
    """Takes the path of a module and the `DEBASHER_MOD_DIR` to load it
    with; returns its program model, which nothing has saved yet (see
    program_import.py). Answers 400 for a blank path or a module that the
    engine cannot read, and 404 when no file is there."""
    if not request.scriptPath.strip():
        raise HTTPException(status_code=400, detail="scriptPath must not be empty")

    try:
        resolved_script_path = persistence.resolve_script_path(request.scriptPath)
    except FileNotFoundError as err:
        raise HTTPException(status_code=404, detail=str(err))

    try:
        return program_import.import_program_from_script(
            resolved_script_path, request.debasherModDir
        )
    except RuntimeError as err:
        raise HTTPException(status_code=400, detail=str(err))


@router.post("/reachable-shared-dirs", response_model=GetReachableSharedDirsResponse)
def get_reachable_shared_dirs(request: GetReachableSharedDirsRequest) -> GetReachableSharedDirsResponse:
    """Takes a program; returns the names of the shared directories it
    reaches (see script_generation.get_reachable_shared_dirs). Answers 400
    for a program that script generation refuses, or whose module, with the
    modules it loads, the engine cannot read."""
    try:
        shared_dirs = script_generation.get_reachable_shared_dirs(request.program)
    except (ValueError, NotImplementedError, RuntimeError) as err:
        raise HTTPException(status_code=400, detail=str(err))
    return GetReachableSharedDirsResponse(sharedDirs=shared_dirs)


@router.post("/all-envvars", response_model=GetAllEnvVarsResponse)
def get_all_envvars(request: GetAllEnvVarsRequest) -> GetAllEnvVarsResponse:
    """Takes a program; returns every variable newly bound while its module
    is sourced (see script_generation.get_all_envvars). Answers 400 for a
    program that script generation refuses."""
    try:
        envvars = script_generation.get_all_envvars(request.program)
    except (ValueError, NotImplementedError) as err:
        raise HTTPException(status_code=400, detail=str(err))
    return GetAllEnvVarsResponse(envVars=envvars)
