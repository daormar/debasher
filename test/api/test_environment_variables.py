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
from api import paths, script_generation  # noqa: E402
from api.routers import programs  # noqa: E402


def _process(name: str, option_label: str = "-x", **fields) -> ProgramProcess:
    defaults = dict(
        id=name,
        name=name,
        description="",
        position=Position(x=0, y=0),
        options=[
            ProgramOption(id="x", label=option_label, direction="input", dataType="string",
                          description="", value="1", commandLine=False),
        ],
        optionsHandler=OptionsHandler(mode="standard"),
        language="bash",
        code=f"{name}()\n{{\n    :\n}}",
        computationalSpecs=ComputationalSpecs(),
        additionalSpecs=AdditionalSpecs(force=False),
    )
    return ProgramProcess(**(defaults | fields))


def _program(option_label: str = "-x", processes=None, **fields) -> Program:
    defaults = dict(id="p", name="p", preamble="", envVars={}, outputDir="",
                    executionOptions=ExecutionOptions(scheduler="BUILTIN"), programOptions={},
                    processes=processes if processes is not None else [_process("work", option_label)],
                    seqProcesses=[], edges=[])
    return Program(**(defaults | fields))


def test_the_route_answers_400_with_the_reason_for_a_program_that_script_generation_refuses():
    # The editor shows the reason in place of the list
    with pytest.raises(HTTPException) as refused:
        programs.get_all_envvars(programs.GetAllEnvVarsRequest(program=_program("bad label")))

    assert refused.value.status_code == 400
    assert '"bad label"' in refused.value.detail


_DOC_MOD = paths.find_bin_tool("debasher_doc_mod")
needs_doc_mod = pytest.mark.skipif(_DOC_MOD is None, reason="debasher_doc_mod not built: run make")


def _library(tmp_path) -> str:
    """Writes the module libvars, which binds LIB_VAR, into tmp_path;
    returns the directory, for DEBASHER_MOD_DIR."""
    (tmp_path / "libvars.sh").write_text("LIB_VAR=from_library\n")
    return str(tmp_path)


@needs_doc_mod
def test_the_variables_of_the_preamble_and_of_the_modules_it_loads_come_back(tmp_path):
    program = _program(preamble='PREAMBLE_VAR=42\nload_debasher_module "libvars"',
                       envVars={"DEBASHER_MOD_DIR": _library(tmp_path)})

    envvars = script_generation.get_all_envvars(program)

    assert envvars["PREAMBLE_VAR"] == "42"
    assert envvars["LIB_VAR"] == "from_library"


def test_a_process_without_code_gets_a_stub_and_one_with_an_alias_none():
    # The engine refuses to load a module with a process without code,
    # while an alias takes its code from its target
    bare = _process("bare", code="")
    aliased = _process("aliased", code="", additionalSpecs=AdditionalSpecs(force=False, alias="bare"))

    stubbed = script_generation._add_stubs_to_processes_without_code(_program(processes=[bare, aliased]))

    assert [p.code for p in stubbed.processes] == ["bare()\n{\n    :\n}", ""]


@needs_doc_mod
def test_a_program_with_a_process_still_without_code_gives_its_variables():
    program = _program(preamble="PREAMBLE_VAR=42", processes=[_process("work", code="")])

    assert script_generation.get_all_envvars(program)["PREAMBLE_VAR"] == "42"


@needs_doc_mod
@pytest.mark.parametrize("field", ["sourceDir", "homeDir"], ids=["imported", "loaded"])
def test_the_files_that_the_module_refers_to_are_written_beside_it(tmp_path, field):
    # The engine resolves a process file and a relative external alias
    # against the directory of the module, and refuses to load it without
    # them
    source_dir = tmp_path / "source"
    (source_dir / "scripts").mkdir(parents=True)
    (source_dir / "scripts" / "ext.sh").write_text("echo ext\n")
    pyproc = _process("pyproc", language="python", code="print('hi')")
    ext = _process("ext", code="", additionalSpecs=AdditionalSpecs(force=False, externalAlias="scripts/ext.sh"))
    program = _program(preamble="PREAMBLE_VAR=42", processes=[pyproc, ext], **{field: str(source_dir)})

    assert script_generation.get_all_envvars(program)["PREAMBLE_VAR"] == "42"


@needs_doc_mod
def test_a_failure_of_the_tool_gives_no_variables(tmp_path):
    program = _program(preamble='PREAMBLE_VAR=42\nload_debasher_module "missing"',
                       envVars={"DEBASHER_MOD_DIR": str(tmp_path)})

    assert script_generation.get_all_envvars(program) == {}


@needs_doc_mod
def test_the_module_never_reaches_the_home_directory(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    program = _program(preamble="PREAMBLE_VAR=42", homeDir=str(home))

    script_generation.get_all_envvars(program)

    assert list(home.iterdir()) == []
