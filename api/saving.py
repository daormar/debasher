"""
Saving a program from an endpoint: persistence.save, with its refusals
answered as HTTP errors, for "Save" and for the requests that save the
program before they run it.
"""

from fastapi import HTTPException

from . import persistence
from .models import Program

# The code of the conflict with which a request that writes the program
# answers when the artifact in the home directory holds another digest
# than the one the program names (see persistence.save).
DIGEST_CONFLICT = "digest"


def save_or_refuse(home_dir: str, program: Program) -> persistence.SavedProgram:
    """
    Takes a home directory and a program; saves it there (see
    persistence.save) and returns what the save wrote. Raises
    HTTPException 409, with the code "digest", the digest held and the
    message, for an artifact that changed since the program was loaded,
    400 for a home directory that is the output directory of the program
    or lies inside it, and for a program that script generation or the
    paths of the artifact refuse, and 501 for what script generation does
    not handle yet; either way nothing is written.
    """
    if persistence.is_home_in_output_dir(home_dir, program.outputDir):
        raise HTTPException(
            status_code=400,
            detail=(
                f"The program cannot be saved in {home_dir}: it is the output directory of the "
                f"program, {program.outputDir}, or lies inside it, where a run writes its files among "
                'those of the program, and which "Reset output directory" refuses to empty. Change its output directory ("Set output '
                'directory" in the Run menu, the MCP tool set_program_settings with outputDir), or save '
                "the program into another directory."
            ),
        )

    try:
        return persistence.save(home_dir, program)
    except persistence.DigestConflict as conflict:
        raise HTTPException(
            status_code=409,
            detail={"code": DIGEST_CONFLICT, "digest": conflict.digest, "message": str(conflict)},
        )
    except NotImplementedError as err:
        raise HTTPException(status_code=501, detail=str(err))
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
