"""
The shared directories that a program reaches (see "Shared directories of a
program" in doc/design_doc_webui.md): its own and those of the modules that its
preamble loads, as the engine says, whatever the state of its processes.
"""

import subprocess

import pytest

# The router under test imports fastapi, which the system Python used by
# `make check` may not have (see api/README.md).
pytest.importorskip("fastapi")

import pydantic  # noqa: E402

if int(pydantic.VERSION.split(".")[0]) < 2:
    pytest.skip("the API needs pydantic 2", allow_module_level=True)

from fastapi import HTTPException  # noqa: E402

from api import paths, script_generation  # noqa: E402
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

needs_doc_mod = pytest.mark.skipif(
    paths.find_bin_tool("debasher_doc_mod") is None, reason="debasher_doc_mod not built: run make"
)


def _program(**fields) -> Program:
    defaults = {
        "id": "prg",
        "name": "prg",
        "preamble": "",
        "envVars": {},
        "outputDir": "",
        "executionOptions": ExecutionOptions(scheduler="BUILTIN"),
        "programOptions": {},
        "processes": [],
        "edges": [],
    }
    return Program(**(defaults | fields))


def _half_written_process() -> ProgramProcess:
    """A process that script generation refuses for the label of its option,
    as one being edited may have."""
    option = ProgramOption(
        id="a", label="bad label", direction="input", dataType="string", description="", value="", commandLine=False, mandatory=False
    )
    return ProgramProcess(
        id="p", name="p", description="", position=Position(x=0, y=0),
        options=[option],
        optionsHandler=OptionsHandler(mode="standard"), language="bash", code="p()\n{\n    :\n}",
        computationalSpecs=ComputationalSpecs(), additionalSpecs=AdditionalSpecs(force=False),
    )


@pytest.fixture
def library(tmp_path) -> str:
    """The directory of a module "inner" that declares a shared directory, and
    of a module "outer" that loads it and declares another."""
    for name, load, shared_dir in (("inner", "", "inner_data"), ("outer", 'debasher::load_debasher_module "inner"\n', "outer_data")):
        (tmp_path / f"{name}.sh").write_text(
            f'{load}{name}_document()\n{{\n    debasher::document_module "A library."\n}}\n\n'
            f'{name}_shared_dirs()\n{{\n    debasher::define_shared_dir "{shared_dir}"\n}}\n\n'
            f"{name}_program()\n{{\n    :\n}}\n"
        )
    return str(tmp_path)


def _ask(program: Program) -> set[str]:
    request = programs.GetReachableSharedDirsRequest(program=program)
    return set(programs.get_reachable_shared_dirs(request).sharedDirs)


@needs_doc_mod
def test_a_program_reaches_its_own_shared_directories_and_those_of_the_modules_it_loads(library):
    program = _program(
        sharedDirs=["own"], preamble='debasher::load_debasher_module "outer"', envVars={"DEBASHER_MOD_DIR": library}
    )

    assert _ask(program) == {"own", "outer_data", "inner_data"}


@needs_doc_mod
def test_the_processes_play_no_part_not_even_one_that_script_generation_refuses():
    program = _program(sharedDirs=["own"], processes=[_half_written_process()])
    with pytest.raises(ValueError):
        script_generation.generate_script(program)

    assert _ask(program) == {"own"}


@needs_doc_mod
def test_a_module_that_cannot_be_loaded_is_an_error_and_not_an_empty_list():
    with pytest.raises(HTTPException) as refused:
        _ask(_program(preamble='debasher::load_debasher_module "missing_module"'))

    assert refused.value.status_code == 400
    assert "missing_module" in refused.value.detail


def test_program_metadata_with_the_old_field_still_loads():
    old = _program().model_dump() | {"availableSharedDirs": ["data"]}

    assert "availableSharedDirs" not in Program.model_validate(old).model_dump()


def test_the_module_of_a_program_without_processes_is_valid_bash(tmp_path):
    script = tmp_path / "prg.sh"
    script.write_text(script_generation.generate_script(_program()))

    assert subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True).stderr == ""
