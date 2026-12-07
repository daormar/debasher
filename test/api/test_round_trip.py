"""
Round-trip tests for the translation between the web UI's program model
and a DeBasher module, run against the real engine tools that ship in
engine/ (debasher_doc_mod, debasher_get_proc_info,
debasher_get_verbatim_func_source), like test_program_import.py.

Two properties are checked:

- From a module to the model and back: importing each example module
  of data/programs/, generating its script and importing that script
  again gives back the same model. Import is therefore a fixed point
  of the round trip: nothing is lost, added or changed by it (a header
  line added to the preamble, an extra level of indentation in a body,
  a description run by Bash, ...).

- From the model to a module and back: a program built here, covering
  the shapes script generation writes (every options handler mode,
  option channel and kind of connection), comes back from generation
  and import as it was, apart from what lives only in the program
  metadata (see _canonicalize_program).
"""

import subprocess
import tempfile
from pathlib import Path

import pytest

# The API reads and writes programs with pydantic 2 (api/requirements.txt).
# A pytest whose Python has an older one, such as that of the system, skips
# this module instead of failing it.
import pydantic  # noqa: E402

if int(pydantic.VERSION.split(".")[0]) < 2:
    pytest.skip(
        f"the API needs pydantic 2, and the Python of this pytest has {pydantic.VERSION}: "
        "create the virtual environment of api/README.md, install pytest into it, and "
        "run ./configure PYTEST=<venv>/bin/pytest",
        allow_module_level=True,
    )

from api import paths, persistence, script_generation, topology
from api.models import (
    AdditionalMethods,
    AliasOptMapping,
    AdditionalSpecs,
    ComputationalSpecs,
    CondaEnv,
    ExecutionOptions,
    NodeCode,
    OptionsHandler,
    Position,
    Program,
    ProgramEdge,
    ProgramOption,
    ProgramProcess,
    SeqAdditionalSpecs,
    SeqComputationalSpecs,
    SeqProcess,
)
from api.doc_mod import parse_module_markdown, run_doc_mod
from api.markdown_parsing import parse_proc_info_markdown
from api.program_import import import_program_from_script

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PROGRAMS_DIR = _REPO_ROOT / "data" / "programs"
_EXAMPLE_MODULES = sorted(_PROGRAMS_DIR.glob("*.sh"))


def _list_option_exclusions(process, option, connected) -> set[str]:
    """The fields of an option left out of the comparison (see
    _canonicalize_program): a shared_dir option keeps its directory as its
    value, connected or not."""
    excluded = {"id", "countSourceOptionId"}
    if (process.id, option.id) in connected and option.channel != "shared_dir":
        excluded.add("value")
    return excluded


def _get_option_label(processes_by_id: dict, process_id: str, option_id: str) -> str:
    """Takes the processes by id, the id of a process and that of one of its
    options; returns the label of that option."""
    process = processes_by_id[process_id]
    return next(option.label for option in process.options if option.id == option_id)


def _canonicalize_processes(program: Program, connected: set) -> dict:
    """Takes a program and its connected inputs, as (process id, option
    id); returns its processes keyed by name, each with its options keyed by
    label."""
    processes = {}
    for process in program.processes:
        labels_by_id = {option.id: option.label for option in process.options}
        options = {}
        for option in process.options:
            # The count source of a family is named by its label, ids being
            # given anew on import
            options[option.label] = option.model_dump(exclude=_list_option_exclusions(process, option, connected)) | {
                "countSource": labels_by_id.get(option.countSourceOptionId)
            }
        # Ids, positions, groups and the paths of the files live only in the
        # artifact
        processes[process.name] = process.model_dump(
            exclude={"id", "position", "options", "groupSource", "files"}
        ) | {"options": options}
    return processes


def _canonicalize_edges(program: Program) -> list:
    """Takes a program; returns its edges, sorted, each named by the process
    and the option at either end."""
    processes_by_id = {process.id: process for process in program.processes}
    edges = []
    for edge in program.edges:
        edges.append((
            processes_by_id[edge.sourceProcessId].name,
            _get_option_label(processes_by_id, edge.sourceProcessId, edge.sourceOptionId),
            processes_by_id[edge.targetProcessId].name,
            _get_option_label(processes_by_id, edge.targetProcessId, edge.targetOptionId),
        ))
    return sorted(edges)


def _canonicalize_program(program: Program) -> dict:
    """Takes a program; returns the part of it that a module carries, keyed
    by names, so that two programs can be compared."""
    # A process of another language with code of its own is taken as the
    # module writes it, an external alias of its process file, which is how
    # import gives it back
    program = script_generation.refer_to_process_files(program)
    # The value of a connected input, its connection sentinel, is derived
    # from the edges (see _list_option_exclusions)
    connected = {(edge.targetProcessId, edge.targetOptionId) for edge in program.edges}
    seq_processes = {
        seq_process.name: seq_process.model_dump(exclude={"id", "groupSource"})
        for seq_process in program.seqProcesses
    }
    # The environment variables, the execution and program options, the
    # three directories and the shared directories that only import fills
    # live only in the artifact
    top = program.model_dump(include={"name", "description", "preamble", "sharedDirs"})
    return {
        "program": top,
        "processes": _canonicalize_processes(program, connected),
        "seqProcesses": seq_processes,
        "edges": _canonicalize_edges(program),
    }


def _write_script(directory: str, program: Program) -> None:
    """Write the generated script of `program` into `directory`, with the
    process files it refers to, as a save does."""
    (Path(directory) / f"{program.name}.sh").write_text(script_generation.generate_script(program))
    topology.write_code_files(program, directory)


def _generate_and_import(program: Program, debasher_mod_dir: str) -> Program:
    with tempfile.TemporaryDirectory() as tmp_dir:
        _write_script(tmp_dir, program)
        persistence.copy_ext_alias_files(program, tmp_dir)
        return import_program_from_script(Path(tmp_dir) / f"{program.name}.sh", debasher_mod_dir)


# --- From a module to the model and back ---------------------------------


@pytest.mark.parametrize("module", _EXAMPLE_MODULES, ids=lambda module: module.name)
def test_import_is_a_fixed_point_of_the_round_trip(module):
    debasher_mod_dir = str(_PROGRAMS_DIR)

    imported = import_program_from_script(module, debasher_mod_dir)
    reimported = _generate_and_import(imported, debasher_mod_dir)

    assert _canonicalize_program(reimported) == _canonicalize_program(imported)


# The specifications that the model does not hold, lost by the round trip
# (see "What the round trip preserves")
_SPECS_NOT_IN_THE_MODEL = {"throttle", "nodes", "account", "partition"}


def _describe_processes(module: Path, debasher_mod_dir: str) -> dict:
    """Takes a module and the DEBASHER_MOD_DIR to read it with; returns,
    by process, the options and the specifications that the engine says
    of it, those that the model does not hold left out."""
    _, _, _, chunks = parse_module_markdown(run_doc_mod(module, debasher_mod_dir))
    described = {}
    for name, chunk in chunks:
        info = parse_proc_info_markdown(chunk)
        options = sorted((o.label, o.dataType, o.commandLine, o.mandatory, o.taskShaping) for o in info.options)
        specs = {key: value for key, value in info.computationalSpecs.items() if key not in _SPECS_NOT_IN_THE_MODEL}
        described[name] = (options, specs)
    return described


@pytest.mark.parametrize("module", _EXAMPLE_MODULES, ids=lambda module: module.name)
def test_the_engine_describes_a_generated_module_as_the_module_it_comes_from(module):
    # The fixed point compares two imports, which would agree on code that
    # both broke; the engine has to load the generated module and say the
    # same of its processes
    debasher_mod_dir = str(_PROGRAMS_DIR)
    imported = import_program_from_script(module, debasher_mod_dir)

    with tempfile.TemporaryDirectory() as tmp_dir:
        _write_script(tmp_dir, imported)
        persistence.copy_ext_alias_files(imported, tmp_dir)
        generated = Path(tmp_dir) / f"{imported.name}.sh"
        subprocess.run(["bash", "-n", str(generated)], check=True)
        assert _describe_processes(generated, debasher_mod_dir) == _describe_processes(module, debasher_mod_dir)


def test_a_manual_function_that_fits_the_grammar_comes_back_in_standard_mode(tmp_path):
    # Import takes the shape of the function, not the mode it was written in
    manual_code = "\n".join([
        "work_define_opts()", "{",
        "    local cmdline=$1", "    local process_spec=$2", "    local process_name=$3",
        "    local process_outdir=$4", '    local optlist=""',
        '    debasher::define_opt "-n" "3" optlist || return 1',
        "    save_opt_list optlist", "}",
    ])
    work = _process("work", [_option("-n")], optionsHandler=OptionsHandler(mode="manual", manualCode=manual_code))

    [reimported] = _generate_and_import(_program("rt_manual_std", [work], []), str(tmp_path)).processes

    assert reimported.optionsHandler.mode == "standard"
    assert [(o.label, o.value) for o in reimported.options] == [("-n", "3")]


def test_the_sequential_process_of_a_module_is_imported():
    # A fixed point alone would not catch a sequential process lost on
    # every import
    module = _PROGRAMS_DIR / "debasher_cycle_dyn_sched.sh"

    imported = import_program_from_script(module, str(_PROGRAMS_DIR))

    seq_processes = {seq_process.name: seq_process for seq_process in imported.seqProcesses}
    assert list(seq_processes) == ["transformation_b"]
    assert seq_processes["transformation_b"].language == "python"
    assert "f.write(str(value + 2))" in seq_processes["transformation_b"].code
    assert seq_processes["transformation_b"].computationalSpecs == SeqComputationalSpecs(
        cpus=1, mem=32, time="00:01:00"
    )
    assert seq_processes["transformation_b"].additionalSpecs.sched == "SLURM"
    # Its code is that of the sequential process only, never also in the
    # code of the process that runs it
    worker = next(process for process in imported.processes if process.name == "worker")
    assert "transformation_b" not in worker.code.replace("seq_execute transformation_b", "")


def test_the_task_shaping_option_of_a_module_is_imported():
    module = _PROGRAMS_DIR / "debasher_dynamic_fanout.sh"

    imported = import_program_from_script(module, str(_PROGRAMS_DIR))

    processes = {process.name: process for process in imported.processes}
    worker_options = {option.label: option for option in processes["worker"].options}
    assert worker_options["-w"].taskShaping
    assert worker_options["-w"].commandLine and worker_options["-w"].mandatory
    assert not worker_options["-inf"].taskShaping
    # dispatch reads -w in its process function too, so it is an option of
    # its task
    dispatch_options = {option.label: option for option in processes["dispatch"].options}
    assert not dispatch_options["-w"].taskShaping


# --- From the model to a module and back ---------------------------------


def _option(label: str, **fields) -> ProgramOption:
    defaults = dict(
        id=f"opt{label}",
        label=label,
        direction="output" if label.startswith("-out") else "input",
        dataType="string",
        description=f"description of {label}",
        value="",
        commandLine=False,
    )
    return ProgramOption(**(defaults | fields))


def _process(name: str, options: list[ProgramOption], **fields) -> ProgramProcess:
    for option in options:
        option.id = f"{name}{option.id}"
    defaults = dict(
        id=name,
        name=name,
        description=f"description of {name}",
        position=Position(x=0, y=0),
        options=options,
        optionsHandler=OptionsHandler(mode="standard"),
        language="bash",
        code=f"{name}()\n{{\n    echo {name}\n}}",
        computationalSpecs=ComputationalSpecs(cpus=1, mem=64, time="00:05:00"),
        additionalSpecs=AdditionalSpecs(force=False),
    )
    return ProgramProcess(**(defaults | fields))


def _edge(source: str, source_label: str, target: str, target_label: str) -> ProgramEdge:
    return ProgramEdge(
        id=f"{source}{source_label}-{target}{target_label}",
        sourceProcessId=source,
        sourceOptionId=f"{source}opt{source_label}",
        targetProcessId=target,
        targetOptionId=f"{target}opt{target_label}",
    )


def _program(name: str, processes: list[ProgramProcess], edges: list[ProgramEdge], **fields) -> Program:
    defaults = dict(
        id=name,
        name=name,
        description=f"description of {name}",
        preamble="",
        envVars={},
        outputDir="",
        executionOptions=ExecutionOptions(scheduler="BUILTIN"),
        programOptions={},
        processes=processes,
        edges=edges,
    )
    return Program(**(defaults | fields))


def _assert_model_round_trip(program: Program, tmp_path: Path) -> None:
    reimported = _generate_and_import(program, str(tmp_path))
    assert _canonicalize_program(reimported) == _canonicalize_program(program)


def test_standard_mode_options_survive_the_round_trip(tmp_path):
    (tmp_path / "data.txt").write_text("x\n")
    (tmp_path / "refdir").mkdir()
    writer = _process(
        "writer",
        [
            _option("-n", value="3"),
            _option("-c", dataType="int", commandLine=True, mandatory=True),
            _option("-opt", commandLine=True),
            _option("-inf", dataType="file", commandLine=True, mandatory=True),
            _option("-data", dataType="file", value="data.txt"),
            _option("-ind", dataType="dir", commandLine=True),
            _option("-ref", dataType="dir", value="refdir"),
            _option("-v", dataType="None"),
            _option("-verbose", dataType="None", commandLine=True),
            _option("-cpus", value="cpus", fromProcessSpec=True),
            _option("-outf", channel="fifo", value="writer_fifo", mirror=True),
            _option("-outv", channel="value_desc"),
        ],
    )
    reader = _process(
        "reader",
        [
            _option("-inf", value="[writer;-outf]"),
            _option("-inv", value="[writer;-outv]"),
            _option("-ctl", channel="fifo", value="reader_ctl"),
        ],
    )
    program = _program(
        "rt_standard",
        [writer, reader],
        [_edge("writer", "-outf", "reader", "-inf"), _edge("writer", "-outv", "reader", "-inv")],
    )

    _assert_model_round_trip(program, tmp_path)


def test_every_options_handler_mode_survives_the_round_trip(tmp_path):
    arrayproc = _process(
        "arrayproc",
        [_option("-id", value="${array[$task_idx]}"), _option("-outf", value="${process_outdir}/out_${task_idx}")],
        optionsHandler=OptionsHandler(mode="array", arrayCode="# One task per id\narray=(a b c)"),
    )
    genproc = _process(
        "genproc",
        [
            _option("-inf", value="[arrayproc;-outf]"),
            _option("-outf", value="${process_outdir}/out_${task_idx}"),
        ],
        optionsHandler=OptionsHandler(mode="generator", generatorSizeCode="echo 3"),
    )
    manualproc = _process(
        "manualproc",
        [_option("-x")],
        optionsHandler=OptionsHandler(
            mode="manual",
            manualCode=(
                "manualproc_define_opts()\n"
                "{\n"
                "    local cmdline=$1\n"
                "    local process_spec=$2\n"
                "    local process_name=$3\n"
                "    local process_outdir=$4\n"
                "    local optlist=\"\"\n"
                "\n"
                "    if true; then\n"
                "        define_opt \"-x\" \"1\" optlist || return 1\n"
                "    fi\n"
                "\n"
                "    save_opt_list optlist\n"
                "}"
            ),
        ),
    )
    program = _program(
        "rt_modes",
        [arrayproc, genproc, manualproc],
        [_edge("arrayproc", "-outf", "genproc", "-inf")],
    )

    _assert_model_round_trip(program, tmp_path)


def test_python_tasks_files_a_python_skip_file_and_environments_as_data_survive_the_round_trip(tmp_path):
    arrayproc = _process(
        "arrayproc",
        [_option("-id", value="${array[$task_idx]}")],
        optionsHandler=OptionsHandler(
            mode="array", arrayCode="def tasks(run):\n    return ['a', 'b']", language="python"
        ),
        additionalMethods=AdditionalMethods(
            skipCode="def skip(task):\n    return task.value('-id') == 'b'",
            skipLanguage="python",
            condaEnvs=[CondaEnv(name="py27", file="py27.yml")],
            dockerImgs=["library/hello-world"],
        ),
    )
    genproc = _process(
        "genproc",
        [_option("-n", value="${task_idx}")],
        optionsHandler=OptionsHandler(
            mode="generator", generatorSizeCode="def tasks(run):\n    return 3", language="python"
        ),
    )
    program = _program("rt_pyfuncs", [arrayproc, genproc], [])

    _assert_model_round_trip(program, tmp_path)


def test_a_hand_written_call_of_a_python_file_that_is_missing_is_imported_as_bash(tmp_path):
    process = _process(
        "arrayproc",
        [_option("-id", value="${array[$task_idx]}")],
        optionsHandler=OptionsHandler(mode="array", arrayCode="def tasks(run):\n    return ['a']", language="python"),
    )
    program = _program("rt_missing", [process], [])
    with tempfile.TemporaryDirectory() as tmp_dir:
        _write_script(tmp_dir, program)
        (Path(tmp_dir) / "arrayproc_tasks.py").unlink()
        imported = import_program_from_script(Path(tmp_dir) / "rt_missing.sh", str(tmp_path))

    handler = imported.processes[0].optionsHandler
    assert (handler.mode, handler.language) == ("array", "bash")
    assert "tasks_from_file array" in handler.arrayCode


def test_a_call_of_a_python_file_that_is_not_utf8_is_imported_as_bash(tmp_path):
    # A file that cannot be read as text leaves the body as it is, as a
    # missing one does, instead of failing the import
    process = _process(
        "arrayproc",
        [_option("-id", value="${array[$task_idx]}")],
        optionsHandler=OptionsHandler(mode="array", arrayCode="def tasks(run):\n    return ['a']", language="python"),
    )
    program = _program("rt_not_utf8", [process], [])
    with tempfile.TemporaryDirectory() as tmp_dir:
        _write_script(tmp_dir, program)
        (Path(tmp_dir) / "arrayproc_tasks.py").write_bytes(b"def tasks(run):\n    return ['\xff']\n")
        imported = import_program_from_script(Path(tmp_dir) / "rt_not_utf8.sh", str(tmp_path))

    handler = imported.processes[0].optionsHandler
    assert (handler.mode, handler.language) == ("array", "bash")
    assert "tasks_from_file array" in handler.arrayCode


@pytest.mark.parametrize("absolute", [False, True], ids=["relative", "absolute"])
def test_a_call_of_a_python_file_outside_the_module_directory_is_imported_as_bash_and_saved(tmp_path, absolute):
    # A save refuses to write a file outside the home directory, so as a
    # Python file the imported program could not be saved
    process = _process(
        "arrayproc",
        [_option("-id", value="${array[$task_idx]}")],
        optionsHandler=OptionsHandler(mode="array", arrayCode="def tasks(run):\n    return ['a']", language="python"),
    )
    module_dir = tmp_path / "module"
    module_dir.mkdir()
    _write_script(str(module_dir), _program("rt_outside", [process], []))
    outside = tmp_path / "arrayproc_tasks.py"
    (module_dir / "arrayproc_tasks.py").rename(outside)
    module = module_dir / "rt_outside.sh"
    path = str(outside) if absolute else "../arrayproc_tasks.py"
    module.write_text(module.read_text().replace("arrayproc_tasks.py", path))

    imported = import_program_from_script(module, str(tmp_path))

    handler = imported.processes[0].optionsHandler
    assert (handler.mode, handler.language) == ("array", "bash")
    assert path in handler.arrayCode
    persistence.save(str(tmp_path / "home"), imported)


def test_hand_written_conda_and_docker_methods_are_imported_as_data():
    imported = {
        name: import_program_from_script(_PROGRAMS_DIR / f"debasher_{name}_example.sh", str(_PROGRAMS_DIR))
        for name in ("conda", "docker")
    }

    conda_methods = imported["conda"].processes[0].additionalMethods
    assert conda_methods.condaEnvs == [CondaEnv(name="py27", file="py27.yml")]
    assert conda_methods.condaEnvsCode is None
    docker_methods = imported["docker"].processes[0].additionalMethods
    assert docker_methods.dockerImgs == ["library/hello-world"]
    assert docker_methods.dockerImgsCode is None


def test_a_fanout_family_survives_the_round_trip(tmp_path):
    dispatch = _process(
        "dispatch",
        [
            _option("-w", dataType="int", commandLine=True, mandatory=True),
            _option("-outf-ith", value="${process_outdir}/part_${i}"),
        ],
    )
    dispatch.options[1].countSourceOptionId = dispatch.options[0].id
    worker = _process(
        "worker",
        [_option("-inf", value="[dispatch;-outf-ith]"), _option("-outf", value="${process_outdir}/out_${task_idx}")],
        optionsHandler=OptionsHandler(mode="array", arrayCode="array=(0 1)"),
    )
    program = _program("rt_fanout", [dispatch, worker], [_edge("dispatch", "-outf-ith", "worker", "-inf")])

    _assert_model_round_trip(program, tmp_path)


def test_task_shaping_options_survive_the_round_trip(tmp_path):
    # A task shaping option is read only by the options handler: by the code
    # that builds the array or by the code that counts the tasks. The count
    # of a fanout family, which its task reads, is an option of the task
    dispatch = _process(
        "dispatch",
        [
            _option("-w", dataType="int", commandLine=True, mandatory=True),
            _option("-outf-ith", value="${process_outdir}/part_${i}"),
        ],
    )
    dispatch.options[1].countSourceOptionId = dispatch.options[0].id
    worker = _process(
        "worker",
        [
            _option("-w", dataType="int", commandLine=True, mandatory=True, taskShaping=True),
            _option("-inf", value="[dispatch;-outf-ith]"),
            _option("-outf", value="${process_outdir}/out_${task_idx}"),
        ],
        optionsHandler=OptionsHandler(
            mode="array",
            arrayCode='local w=$(get_cmdline_opt "${cmdline}" "-w")\narray=($(seq 0 $((w - 1))))',
        ),
    )
    counter = _process(
        "counter",
        [
            _option("-n", dataType="int", commandLine=True, mandatory=True, taskShaping=True),
            _option("-outf", value="${process_outdir}/out_${task_idx}"),
        ],
        optionsHandler=OptionsHandler(mode="generator", generatorSizeCode='get_cmdline_opt "${cmdline}" "-n"'),
    )
    program = _program(
        "rt_shaping", [dispatch, worker, counter], [_edge("dispatch", "-outf-ith", "worker", "-inf")]
    )

    _assert_model_round_trip(program, tmp_path)


def _fanout_counted_by_tasks(worker_mode="generator") -> Program:
    """dispatch scatters to the tasks of worker, a generator or an array
    with `worker_mode`, and collect gathers from them: neither family has a
    count source option, so both count the tasks of worker."""
    dispatch = _process("dispatch", [_option("-outf-ith", value="${process_outdir}/part_${i}")])
    worker_handler = (
        OptionsHandler(mode="generator", generatorSizeCode='get_cmdline_opt "${cmdline}" "-n"')
        if worker_mode == "generator"
        else OptionsHandler(
            mode="array",
            arrayCode='local n=$(get_cmdline_opt "${cmdline}" "-n")\nlocal -a array=()\nfor ((j=0; j<n; j++)); do array+=("$j"); done',
        )
    )
    worker = _process(
        "worker",
        [
            _option("-n", dataType="int", commandLine=True, mandatory=True, taskShaping=True),
            _option("-inf", value="[dispatch;-outf-ith]"),
            _option("-outf", value="${process_outdir}/out_${task_idx}"),
        ],
        optionsHandler=worker_handler,
    )
    other = _process(
        "other",
        [
            _option("-n", dataType="int", commandLine=True, mandatory=True, taskShaping=True),
            _option("-outf", value="${process_outdir}/out_${task_idx}"),
        ],
        optionsHandler=OptionsHandler(mode="generator", generatorSizeCode='get_cmdline_opt "${cmdline}" "-n"'),
    )
    collect = _process("collect", [_option("-ind-ith", value="[worker;-outf]")])
    return _program(
        "rt_tasks",
        [dispatch, worker, other, collect],
        [_edge("dispatch", "-outf-ith", "worker", "-inf"), _edge("worker", "-outf", "collect", "-ind-ith")],
    )


@pytest.mark.parametrize("worker_mode", ["generator", "array"])
def test_fanout_families_counted_by_the_tasks_of_a_process_survive_the_round_trip(tmp_path, worker_mode):
    program = _fanout_counted_by_tasks(worker_mode)

    script = script_generation.generate_script(program)
    assert "n_outf=$(debasher::get_process_num_tasks \"worker\") || return 1" in script
    assert "n_ind=$(debasher::get_process_num_tasks \"worker\") || return 1" in script
    _assert_model_round_trip(program, tmp_path)


def _import_edited_script(program: Program, tmp_path: Path, old: str, new: str) -> Program:
    """Imports the generated script of `program` with `old` replaced by `new`."""
    script = script_generation.generate_script(program)
    assert old in script
    script_path = tmp_path / f"{program.name}.sh"
    script_path.write_text(script.replace(old, new))
    return import_program_from_script(script_path, str(tmp_path))


def test_a_hand_written_count_by_tasks_is_imported_as_a_family_without_count_source(tmp_path):
    # The form of the rtdocs pattern: the loop variable declared with the
    # count, and get_process_num_tasks without its namespace
    imported = _import_edited_script(
        _fanout_counted_by_tasks(),
        tmp_path,
        "    local n_ind\n    n_ind=$(debasher::get_process_num_tasks \"worker\") || return 1\n"
        "    for ((i=0; i<n_ind; i++)); do",
        "    local n i\n    n=$(get_process_num_tasks \"worker\") || return 1\n    for ((i=0; i<n; i++)); do",
    )

    collect = next(process for process in imported.processes if process.name == "collect")
    assert collect.optionsHandler.mode == "standard"
    [family] = collect.options
    assert family.countSourceOptionId is None


@pytest.mark.parametrize("family", ["outf", "ind"])
def test_a_family_that_counts_the_tasks_of_a_process_it_is_not_connected_to_is_imported_as_manual(
    tmp_path, family
):
    imported = _import_edited_script(
        _fanout_counted_by_tasks(),
        tmp_path,
        f'n_{family}=$(debasher::get_process_num_tasks "worker")',
        f'n_{family}=$(debasher::get_process_num_tasks "other")',
    )

    process_name = "dispatch" if family == "outf" else "collect"
    process = next(process for process in imported.processes if process.name == process_name)
    assert process.optionsHandler.mode == "manual"
    assert 'get_process_num_tasks "other"' in process.optionsHandler.manualCode


def test_a_self_loop_survives_the_round_trip(tmp_path):
    counter = _process(
        "counter",
        [
            _option("-self", value="[counter;-outself]"),
            _option("-outself", channel="fifo", value="counter_self"),
            _option("-outsink", channel="fifo", value="counter_sink"),
        ],
    )
    sink = _process("sink", [_option("-in", value="[counter;-outsink]")])
    program = _program(
        "rt_selfloop",
        [counter, sink],
        [_edge("counter", "-outself", "counter", "-self"), _edge("counter", "-outsink", "sink", "-in")],
    )

    _assert_model_round_trip(program, tmp_path)


def test_a_label_edge_generates_the_same_script_as_a_line(tmp_path):
    writer = _process("writer", [_option("-outf", channel="fifo", value="writer_fifo")])
    reader = _process("reader", [_option("-inf", value="[writer;-outf]")])
    edge = _edge("writer", "-outf", "reader", "-inf")

    def program_with(display: str) -> Program:
        return _program("rt_label", [writer, reader], [edge.model_copy(update={"display": display})])

    label_program = program_with("label")

    assert script_generation.generate_script(label_program) == script_generation.generate_script(
        program_with("line")
    )
    _assert_model_round_trip(label_program, tmp_path)


def test_code_of_a_namespaced_process_in_another_language_survives_the_round_trip(tmp_path):
    # A Bash variable name cannot contain the "." of a namespace, so the
    # code has to be written as a heredoc function, not as a variable.
    pyproc = _process(
        "mymodule.pyproc",
        [_option("-s", value="hi")],
        language="python",
        code="import sys\nprint(sys.argv)",
    )
    rproc = _process(
        "mymodule.rproc",
        [_option("-s", value="hi")],
        language="r",
        code="print(commandArgs())",
    )
    program = _program("rt_namespaced_heredoc", [pyproc, rproc], [])

    _assert_model_round_trip(program, tmp_path)


def test_shared_directories_survive_the_round_trip(tmp_path):
    writer = _process("writer", [_option("-outd", channel="shared_dir", value="shared")])
    reader = _process("reader", [_option("-ind", channel="shared_dir", value="shared")])
    program = _program(
        "rt_shared",
        [writer, reader],
        [_edge("writer", "-outd", "reader", "-ind")],
        sharedDirs=["shared"],
    )

    reimported = _generate_and_import(program, str(tmp_path))
    canonical = _canonicalize_program(reimported)
    assert canonical == _canonicalize_program(program)


def test_shared_and_task_subdirectories_survive_the_round_trip(tmp_path):
    split = _process(
        "split",
        [
            _option("-outd", channel="shared_dir", value="shared", subpath="${task_idx}"),
            _option("-outp", channel="process_outdir", subpath="${array[$task_idx]}"),
        ],
        optionsHandler=OptionsHandler(mode="array", arrayCode="array=(a b)"),
    )
    gen = _process(
        "gen",
        [_option("-outp", channel="process_outdir", subpath="part_${task_idx}")],
        optionsHandler=OptionsHandler(mode="generator", generatorSizeCode="echo 2"),
    )
    merge = _process(
        "merge",
        [
            _option("-ind", channel="shared_dir", value="shared"),
            _option("-outdir", channel="process_outdir"),
        ],
    )
    program = _program(
        "rt_subdirs",
        [split, gen, merge],
        [_edge("split", "-outd", "merge", "-ind")],
        sharedDirs=["shared"],
    )

    _assert_model_round_trip(program, tmp_path)


def test_code_methods_specs_and_texts_survive_the_round_trip(tmp_path):
    pyproc = _process(
        "pyproc",
        [_option("-s", description='a "quoted" $value with `backquotes` and a \\ backslash')],
        description="Writes `out.txt` for $USER",
        language="python",
        code="import sys\nprint(sys.argv)",
        computationalSpecs=ComputationalSpecs(cpus=2, mem=512, time="01:00:00"),
        additionalSpecs=AdditionalSpecs(force=True, processdeps="afterok:other"),
        additionalMethods=AdditionalMethods(
            postCode='echo "post"\nif true; then\n    echo nested\nfi',
            skipCode="return 1",
        ),
    )
    other = _process("other", [])
    program = _program(
        "rt_texts",
        [pyproc, other],
        [],
        description="A program whose texts hold `backquotes` and $dollars",
        preamble="# Preamble comment\nMY_CONSTANT=1",
    )

    _assert_model_round_trip(program, tmp_path)


def test_a_description_of_several_lines_survives_the_round_trip(tmp_path):
    # The engine prints the description of the program and of a process as
    # it was given; that of an option goes on in the lines after its item,
    # before its flags, which import joins with a blank
    work = _process(
        "work",
        [_option("-x", dataType="int", commandLine=True, mandatory=True, description="first line\nsecond line")],
        description="first  line *.txt\nsecond line",
    )
    program = _program("rt_newlines", [work], [], description="first line\nsecond line")

    reimported = _generate_and_import(program, str(tmp_path))

    assert reimported.description == "first line\nsecond line"
    [process] = reimported.processes
    assert process.description == "first  line *.txt\nsecond line"
    [option] = process.options
    assert option.description == "first line second line"
    assert option.commandLine and option.mandatory


def test_sequential_processes_survive_the_round_trip(tmp_path):
    caller = _process(
        "caller",
        [],
        code='caller()\n{\n    seq_execute bashstep "$@"\n    seq_execute pystep 1\n}',
    )
    program = _program(
        "rt_seq",
        [caller],
        [],
        seqProcesses=[
            SeqProcess(
                id="bashstep",
                name="bashstep",
                description="A step in Bash",
                language="bash",
                code="bashstep()\n{\n    echo bash step\n}",
            ),
            SeqProcess(
                id="pystep",
                name="pystep",
                description="A step in Python",
                language="python",
                code="import sys\nprint(sys.argv)",
                computationalSpecs=SeqComputationalSpecs(cpus=2, mem=128, time="00:02:00"),
                additionalSpecs=SeqAdditionalSpecs(sched="SLURM"),
            ),
        ],
    )

    _assert_model_round_trip(program, tmp_path)


def test_the_alias_of_a_sequential_process_survives_the_round_trip(tmp_path):
    source = tmp_path / "source"
    (source / "tools").mkdir(parents=True)
    (source / "tools" / "step.py").write_text("import sys\nprint(sys.argv)\n")
    caller = _process(
        "caller",
        [],
        code='caller()\n{\n    seq_execute extstep -a 1\n}',
    )
    program = _program(
        "rt_seq_alias",
        [caller],
        [],
        importDir=str(source),
        seqProcesses=[
            SeqProcess(
                id="extstep",
                name="extstep",
                description="A step whose code is a script beside the module",
                # Import reads the code from the script, and its language
                # from the extension
                language="python",
                code="import sys\nprint(sys.argv)",
                additionalSpecs=SeqAdditionalSpecs(
                    externalAlias="tools/step.py",
                    aliasOptMap=[AliasOptMapping(fromLabel="-a", toLabel="--alpha")],
                ),
            ),
        ],
    )

    _assert_model_round_trip(program, tmp_path)


# A module whose aliases run plain functions of its own, which are neither
# processes nor sequential processes: a process alias of "greet" and a
# sequential alias of "increment", which "calc" runs as a step.
_ALIAS_TARGET_MODULE = r"""
greet()
{
    echo "hello from greet"
}

increment()
{
    echo $(( $1 + 1 )) > "$2"
}

greeter_document()
{
    debasher::document_process "Greets."
}

greeter_explain_opts()
{
    :
}

greeter_define_opts()
{
    local optlist=""
    save_opt_list optlist
}

calc_document()
{
    debasher::document_process "Adds one with a step."
}

calc_explain_opts()
{
    explain_opt "-outd" "<file>" "output directory"
}

calc_define_opts()
{
    local process_outdir=$4
    local optlist=""
    define_opt "-outd" "${process_outdir}" optlist || return 1
    save_opt_list optlist
}

calc()
{
    local outd=$(read_opt_value_from_func_args "-outd" "$@")
    seq_execute add_one 4 "${outd}/result.txt"
}

rt_alias_target_program()
{
    add_debasher_process "greeter" "cpus=1 mem=32 time=00:01:00" "alias=greet"
    add_debasher_process "calc" "cpus=1 mem=32 time=00:01:00"
    add_debasher_seq_process "add_one" "" "alias=increment"
}
"""


def test_a_plain_function_that_an_alias_runs_survives_the_round_trip_and_runs(tmp_path):
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    module = source_dir / "rt_alias_target.sh"
    module.write_text(_ALIAS_TARGET_MODULE)

    imported = import_program_from_script(module, "")

    # The generated module defines the targets, so that it loads and runs
    saved_dir = tmp_path / "saved"
    saved_dir.mkdir()
    _write_script(str(saved_dir), imported)
    script = (saved_dir / "rt_alias_target.sh").read_text()
    assert script.count("greet()") == 1
    assert script.count("increment()") == 1

    reimported = import_program_from_script(saved_dir / "rt_alias_target.sh", "")
    assert _canonicalize_program(reimported) == _canonicalize_program(imported)

    debasher_exec = paths.find_bin_tool("debasher_exec")
    assert debasher_exec is not None
    outdir = tmp_path / "out"
    run = subprocess.run(
        [str(debasher_exec), "--pfile", str(saved_dir / "rt_alias_target.sh"),
         "--outdir", str(outdir), "--sched", "BUILTIN"],
        capture_output=True, text=True, timeout=120,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert (outdir / "calc" / "result.txt").read_text().strip() == "5"
    assert "hello from greet" in (outdir / "__exec__" / "greeter" / "greeter.stdout").read_text()


# --- Resident programs -----------------------------------------------------

_ENGINE_TEST_DIR = _REPO_ROOT / "test" / "engine"

# The resident reference modules of test/engine that the web UI can hold:
# the others give their Supervisor code of its own, or write their option
# definitions outside the grammar of import, and import refuses them (see
# test_resident_import.py).
_RESIDENT_MODULES = [_ENGINE_TEST_DIR / "debasher_halt_ref.sh"]


@pytest.mark.parametrize("module", _RESIDENT_MODULES, ids=lambda module: module.name)
def test_a_resident_module_that_the_web_ui_can_hold_is_a_fixed_point_of_the_round_trip(module):
    debasher_mod_dir = str(_ENGINE_TEST_DIR)

    imported = import_program_from_script(module, debasher_mod_dir)
    reimported = _generate_and_import(imported, debasher_mod_dir)

    assert imported.programType == "resident"
    assert _canonicalize_program(reimported) == _canonicalize_program(imported)


def _node(name: str, kind: str, options: list[ProgramOption], **fields) -> ProgramProcess:
    defaults = dict(
        language="python",
        code="",
        nodeKind=kind,
        nodeCode=None if kind == "Supervisor" else NodeCode(),
    )
    return _process(name, options, **(defaults | fields))


def test_a_resident_program_survives_the_round_trip(tmp_path):
    counter = _node(
        "counter",
        "FBPProcess",
        [
            _option("-ext", channel="fifo", fifoTag="external", value="counter_ext"),
            _option("-loop", value="[counter;-outloop]"),
            _option("-limit", value="10"),
            _option("-n", dataType="int", commandLine=True, mandatory=True),
            _option("-outloop", channel="fifo", value="counter_loop"),
            _option("-outf", channel="fifo", value="counter_out"),
        ],
        initiator=True,
        nodeCode=NodeCode(
            preamble="import json\n\n# The step of the count\nSTEP = 1",
            classBody=(
                "HEARTBEAT_INTERVAL_SECS = 1\n\ndef __init__(self):\n    super().__init__()\n"
                "    self.count = 0\n\ndef _limit(self):\n    return int(self.opts[\"limit\"])"
            ),
            processData=(
                "# Every packet counts\nself.count += STEP\nif self.count < self._limit():\n"
                '    self.send_data("outloop", self.count)\nself.send_data("outf", json.dumps(packet))'
            ),
            captureNodeState='return {"count": self.count}',
            restoreNodeState='self.count = node_state["count"]',
            initializeRuntime="pass",
        ),
        computationalSpecs=ComputationalSpecs(
            cpus=1,
            mem=64,
            time="00:05:00",
            input_log_max_mb=50,
            out_backlog_max_mb=4,
            out_backlog_fail_mb=32,
            gil_switch_interval_ms=1,
            startup_timeout_s=30,
        ),
    )
    launch = _node(
        "launch",
        "ProgramLauncher",
        [
            _option("-pfile", value="batch.sh"),
            _option("-requests", value="[counter;-outf]"),
            _option("-outdone", channel="fifo", value="launch_done"),
        ],
        nodeCode=NodeCode(classBody="STATUS_CHECK_INTERVAL_SECS = 1.0"),
        computationalSpecs=ComputationalSpecs(
            cpus=1, mem=64, time="00:05:00", max_concurrent_runs=2, batch_sched="SLURM",
            batch_conda_support=True, batch_docker_support=False,
        ),
    )
    watch = _node(
        "watch",
        "DirectoryWatcher",
        [_option("-watchdir", value="/data/incoming"), _option("-outrequests", channel="fifo", value="watch_req")],
        initiator=True,
        nodeCode=NodeCode(classBody='PATTERN = "*.bam"'),
    )
    sink = _node(
        "sink",
        "FBPProcess",
        [_option("-done", value="[launch;-outdone]"), _option("-req", value="[watch;-outrequests]")],
        nodeCode=NodeCode(processData="pass", captureNodeState="return {}", restoreNodeState="pass", initializeRuntime="pass"),
    )
    sup = _node(
        "sup",
        "Supervisor",
        [],
        computationalSpecs=ComputationalSpecs(cpus=1, mem=64, time="00:05:00", heartbeat_timeout_s=20, startup_timeout_s=60),
    )
    program = _program(
        "rt_resident",
        [counter, launch, watch, sink, sup],
        [
            _edge("counter", "-outloop", "counter", "-loop"),
            _edge("counter", "-outf", "launch", "-requests"),
            _edge("launch", "-outdone", "sink", "-done"),
            _edge("watch", "-outrequests", "sink", "-req"),
        ],
        programType="resident",
    )

    _assert_model_round_trip(program, tmp_path)


@pytest.mark.parametrize(
    "with_supervisor, array_initiator",
    [(True, False), (True, True), (False, False), (False, True)],
    ids=["supervisor", "supervisor-array-initiator", "no-supervisor", "no-supervisor-array-initiator"],
)
def test_the_wiring_of_an_array_survives_the_round_trip(tmp_path, with_supervisor, array_initiator):
    from test_resident_generation import _fanout

    _assert_model_round_trip(_fanout(with_supervisor, array_initiator), tmp_path)


@pytest.mark.parametrize(
    "with_supervisor, generator_initiator",
    [(True, False), (True, True), (False, False), (False, True)],
    ids=["supervisor", "supervisor-generator-initiator", "no-supervisor", "no-supervisor-generator-initiator"],
)
def test_the_wiring_of_a_generator_counted_by_its_tasks_survives_the_round_trip(
    tmp_path, with_supervisor, generator_initiator
):
    from test_resident_generation import _generator_fanout

    _assert_model_round_trip(_generator_fanout(with_supervisor, generator_initiator), tmp_path)


def test_a_non_durable_module_is_imported_in_its_mode_and_generated_in_it():
    debasher_mod_dir = str(_ENGINE_TEST_DIR)

    imported = import_program_from_script(_ENGINE_TEST_DIR / "debasher_non_durable_ref.sh", debasher_mod_dir)

    assert imported.programType == "resident"
    assert imported.durability == "non-durable"
    assert _generate_and_import(imported, debasher_mod_dir).durability == "non-durable"
