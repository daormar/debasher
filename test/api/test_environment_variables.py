"""
Tests for the environment variables of a program that the editor shows
besides its own: script_generation.get_all_envvars and the route
/all-envvars that serves it.
"""

import pytest

# The router under test imports fastapi, which the system Python used by
# make check may lack
pytest.importorskip("fastapi")

import pydantic  # noqa: E402

if int(pydantic.VERSION.split(".")[0]) < 2:
    pytest.skip("the API needs pydantic 2", allow_module_level=True)

from fastapi import HTTPException  # noqa: E402

from api.models import (  # noqa: E402
    AdditionalSpecs,
    ComputationalSpecs,
    ExecutionOptions,
    OptionsHandler,
    Position,
    Program,
    ProgramOption,
    ProgramProcess,
)
from api.routers import programs  # noqa: E402


def _program(option_label: str) -> Program:
    work = ProgramProcess(
        id="work",
        name="work",
        description="",
        position=Position(x=0, y=0),
        options=[
            ProgramOption(id="x", label=option_label, direction="input", dataType="string",
                          description="", value="1", commandLine=False),
        ],
        optionsHandler=OptionsHandler(mode="standard"),
        language="bash",
        code="work()\n{\n    :\n}",
        computationalSpecs=ComputationalSpecs(),
        additionalSpecs=AdditionalSpecs(force=False),
    )
    return Program(id="p", name="p", preamble="", envVars={}, outputDir="",
                   executionOptions=ExecutionOptions(scheduler="BUILTIN"), programOptions={},
                   processes=[work], seqProcesses=[], edges=[])


def test_the_route_answers_400_with_the_reason_for_a_program_that_script_generation_refuses():
    # The editor shows the reason in place of the list
    with pytest.raises(HTTPException) as refused:
        programs.get_all_envvars(programs.GetAllEnvVarsRequest(program=_program("bad label")))

    assert refused.value.status_code == 400
    assert '"bad label"' in refused.value.detail
