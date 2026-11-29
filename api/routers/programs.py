import pydantic
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import persistence, program_import, run_guard, saving, script_generation
from ..models import Program
from ..topology import TopologyError

router = APIRouter(prefix="/api/programs", tags=["programs"])


class SaveProgramRequest(BaseModel):
    outputDir: str
    program: Program


class SaveProgramResponse(BaseModel):
    path: str
    scriptPath: str
    # The digest of the artifact just written.
    digest: str


class LoadProgramRequest(BaseModel):
    inputDir: str


class ProgramDigestRequest(BaseModel):
    homeDir: str


class ProgramDigestResponse(BaseModel):
    # The digest of the artifact in the home directory, None when there is
    # no program saved there.
    digest: str | None


class ImportProgramRequest(BaseModel):
    scriptPath: str
    debasherModDir: str = ""


class GetAllEnvVarsRequest(BaseModel):
    program: Program


class GetAllEnvVarsResponse(BaseModel):
    envVars: dict[str, str]


@router.post("/save", response_model=SaveProgramResponse)
def save_program_to_dir(request: SaveProgramRequest) -> SaveProgramResponse:
    """
    Takes the program and the directory to save it into, `outputDir`;
    saves it there (see persistence.save) and returns the paths of its
    topology file and of its generated script with the digest written.
    Answers 400 for a blank directory, the output directory of the program
    or a program that script generation refuses, 409 while a run is in
    progress (see run_guard) or for an artifact that changed since the
    program was loaded, and 501 for what script generation does not
    handle yet.
    """
    if not request.outputDir.strip():
        raise HTTPException(status_code=400, detail="outputDir must not be empty")

    if persistence.is_same_dir(request.outputDir, request.program.outputDir):
        raise HTTPException(
            status_code=400,
            detail=(
                "outputDir (where the program is saved) must not be the same "
                "directory as the program's execution output directory: "
                "running the program would then mix engine-internal files "
                "into the saved program, and resetting the execution "
                "directory would delete the saved program along with them."
            ),
        )

    run_guard.refuse_while_running(request.program, "save the program", request.outputDir)

    saved = saving.save_or_refuse(request.outputDir, request.program)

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
    """Takes a home directory, `inputDir`; returns the program saved there
    (see persistence.load_program). Answers 400 for a blank directory or an
    artifact that cannot be read, and 404 when it holds no program."""
    if not request.inputDir.strip():
        raise HTTPException(status_code=400, detail="inputDir must not be empty")

    try:
        return persistence.load_program(request.inputDir)
    except FileNotFoundError as err:
        raise HTTPException(status_code=404, detail=str(err))
    except TopologyError as err:
        raise HTTPException(status_code=400, detail=f"Cannot load the program in {request.inputDir!r}: {err}")
    except pydantic.ValidationError as err:
        raise HTTPException(
            status_code=400, detail=f"Invalid program data in {request.inputDir!r}: {err}"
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
