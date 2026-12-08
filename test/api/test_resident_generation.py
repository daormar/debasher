"""
Script generation of a resident program (see
the sections from "Script generation and import of a resident program" to
"Generating and importing the Supervisor wiring" in doc/design_doc_webui.md):
the heredoc of a node assembled from its parts, the fixed class of the
Supervisor, the Supervisor wiring derived from the nodes and the initiators, the
fifo tags, the program type and the specifications of a node, and what script
generation refuses. The modules generated here are also checked by the engine
itself, with debasher_exec --validate, which loads a resident program and
validates it without launching anything.
"""

import ast
import importlib
import subprocess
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

from api import paths, resident_node_code
from api.models import (
    AdditionalSpecs,
    ComputationalSpecs,
    ExecutionOptions,
    NodeCode,
    OptionsHandler,
    Position,
    Program,
    ProgramEdge,
    ProgramOption,
    ProgramProcess,
)
from api.resident_node_code import RUNTIME_CLASSES, get_node_class_name, build_node_heredoc, normalize_part
from api.script_generation import generate_script

_ARRAY_CODE = (
    'local w=$(debasher::read_opt_value_from_line "${cmdline}" "-w")\n'
    "local -a array=()\n"
    'for ((j=0; j<w; j++)); do array+=("$j"); done'
)

_SINK_CODE = NodeCode(
    processData="pass",
    captureNodeState="return {}",
    restoreNodeState="pass",
    initializeRuntime="pass",
)


def _process(name, kind, options=(), mode="standard", **fields):
    defaults = {
        "id": name,
        "name": name,
        "description": f"the {name} node",
        "position": Position(x=0, y=0),
        "options": list(options),
        "optionsHandler": OptionsHandler(mode=mode, arrayCode=_ARRAY_CODE if mode == "array" else None),
        "language": "python",
        "code": "",
        "computationalSpecs": ComputationalSpecs(cpus=1, mem=32, time="00:10:00"),
        "additionalSpecs": AdditionalSpecs(force=False),
        "nodeKind": kind,
        # A copy for every node, so that a test that changes the code of one
        # changes nothing else.
        "nodeCode": None if kind == "Supervisor" else _SINK_CODE.model_copy(),
    }
    return ProgramProcess(**{**defaults, **fields})


def _option(option_id, label, direction, **fields):
    defaults = {
        "id": option_id,
        "label": label,
        "direction": direction,
        "dataType": "string",
        "description": label,
        "value": "",
        "commandLine": False,
    }
    return ProgramOption(**{**defaults, **fields})


def _edge(source, source_option, target, target_option):
    return ProgramEdge(
        id=f"{source_option}->{target_option}",
        sourceProcessId=source,
        sourceOptionId=source_option,
        targetProcessId=target,
        targetOptionId=target_option,
    )


def _program(name, processes, edges=()):
    return Program(
        id=name,
        name=name,
        programType="resident",
        preamble="",
        envVars={},
        outputDir="",
        executionOptions=ExecutionOptions(scheduler="BUILTIN"),
        programOptions={},
        processes=processes,
        edges=list(edges),
    )


def _relay(with_supervisor=True):
    """counter, an initiator with an external input, feeds sink."""
    counter = _process(
        "counter",
        "FBPProcess",
        [
            _option("c-ext", "-ext", "input", channel="fifo", fifoTag="external", value="counter_ext"),
            _option("c-outf", "-outf", "output", channel="fifo", value="counter_out"),
        ],
        initiator=True,
        computationalSpecs=ComputationalSpecs(
            cpus=1, mem=32, time="00:10:00", input_log_max_mb=50, startup_timeout_s=30
        ),
    )
    sink = _process("sink", "FBPProcess", [_option("s-in", "-inf", "input", value="[counter;-outf]")])
    processes = [counter, sink]
    if with_supervisor:
        processes.append(
            _process(
                "sup",
                "Supervisor",
                computationalSpecs=ComputationalSpecs(cpus=1, mem=32, time="00:10:00", heartbeat_timeout_s=20),
            )
        )
    return _program("relay", processes, [_edge("counter", "c-outf", "sink", "s-in")])


def _fanout(with_supervisor=True, array_initiator=False):
    """start scatters to the tasks of worker, as many as -w says, and
    collect gathers from them."""
    start = _process(
        "start",
        "FBPProcess",
        [
            _option("s-w", "-w", "input", dataType="int", commandLine=True, mandatory=True),
            _option("s-ext", "-ext", "input", channel="fifo", fifoTag="external", value="start_ext"),
            _option("s-outf", "-outf-ith", "output", channel="fifo", value="start_out_${i}", countSourceOptionId="s-w"),
        ],
        initiator=True,
    )
    worker = _process(
        "worker",
        "FBPProcess",
        [
            _option("w-in", "-inf", "input", value="[start;-outf-ith]"),
            _option("w-outf", "-outf", "output", channel="fifo", value="worker_out_${task_idx}"),
        ],
        mode="array",
        initiator=array_initiator,
    )
    collect = _process(
        "collect",
        "FBPProcess",
        [
            _option("k-w", "-w", "input", dataType="int", commandLine=True, mandatory=True),
            _option("k-in", "-ind-ith", "input", value="[worker;-outf]", countSourceOptionId="k-w"),
        ],
    )
    processes = [start, worker, collect]
    if with_supervisor:
        processes.append(_process("sup", "Supervisor"))
    edges = [_edge("start", "s-outf", "worker", "w-in"), _edge("worker", "w-outf", "collect", "k-in")]
    return _program("fan", processes, edges)


def _generator_fanout(with_supervisor=True, generator_initiator=False, worker_mode="generator"):
    """As _fanout, with worker a generator, or an array whose code reads
    -w, with `worker_mode`: neither family has a count source option, so
    both count the tasks of worker, and so do the families of the
    Supervisor that face it."""
    start = _process(
        "start",
        "FBPProcess",
        [
            _option("s-ext", "-ext", "input", channel="fifo", fifoTag="external", value="start_ext"),
            _option("s-outf", "-outf-ith", "output", channel="fifo", value="start_out_${i}"),
        ],
        initiator=True,
    )
    worker = _process(
        "worker",
        "FBPProcess",
        [
            _option("w-w", "-w", "input", dataType="int", commandLine=True, mandatory=True, taskShaping=True),
            _option("w-in", "-inf", "input", value="[start;-outf-ith]"),
            _option("w-outf", "-outf", "output", channel="fifo", value="worker_out_${task_idx}"),
        ],
        optionsHandler=OptionsHandler(
            mode=worker_mode,
            generatorSizeCode='debasher::read_opt_value_from_line "${cmdline}" "-w"' if worker_mode == "generator" else None,
            arrayCode=_ARRAY_CODE if worker_mode == "array" else None,
        ),
        initiator=generator_initiator,
    )
    collect = _process("collect", "FBPProcess", [_option("k-in", "-ind-ith", "input", value="[worker;-outf]")])
    processes = [start, worker, collect]
    if with_supervisor:
        processes.append(_process("sup", "Supervisor"))
    edges = [_edge("start", "s-outf", "worker", "w-in"), _edge("worker", "w-outf", "collect", "k-in")]
    return _program("genfan", processes, edges)


def _function(script, name):
    """The body of the Bash function `name` of a generated module."""
    lines = script.splitlines()
    start = lines.index(f"{name}()")
    end = lines.index("}", start)
    return "\n".join(line.strip() for line in lines[start + 2 : end])


# --- the code of a node -------------------------------------------------------


def test_the_class_of_a_node_is_named_after_its_process():
    assert get_node_class_name("counter") == "Counter"
    assert get_node_class_name("org.ns.count_words") == "OrgNsCountWords"


def _node_source_module(monkeypatch):
    """The module of the engine that reads the source of a node, which the API
    never imports and keeps a copy of."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "engine"))
    return importlib.import_module("debasher_node_source")


@pytest.mark.parametrize("name", ["counter", "Counter", "org.ns.count_words", "a__b", "_x", "x_", "a.b_c.d"])
def test_the_engine_and_the_api_name_the_class_of_a_node_alike(name, monkeypatch):
    assert _node_source_module(monkeypatch).get_node_class_name(name) == get_node_class_name(name)


def test_the_editor_knows_every_builtin_that_the_class_of_a_node_would_hide():
    # The editor refuses, as it is typed, a node named after a capitalized
    # builtin from a list kept by hand, which the Python that runs the engine
    # may outgrow
    import builtins
    import re

    node_ts = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "models" / "node.ts").read_text()
    listed = re.search(r"const CAPITALIZED_PYTHON_BUILTINS = \[(.*?)\];", node_ts, re.S).group(1)
    missing = {name for name in dir(builtins) if name[:1].isupper()} - set(re.findall(r'"(\w+)"', listed))
    assert not missing, f"add to CAPITALIZED_PYTHON_BUILTINS in frontend/src/models/node.ts: {sorted(missing)}"


def test_the_engine_and_the_api_know_the_same_classes_of_the_runtime_library(monkeypatch):
    engine = _node_source_module(monkeypatch)
    assert set(engine.RUNTIME_CLASSES) == set(RUNTIME_CLASSES) == set(engine.BASE_ROLES)


_SOURCES_OF_A_NODE = [
    "from debasher_runtime_lib import FBPProcess\n\nclass A(FBPProcess):\n    pass\n\nA().run()\n",
    "from debasher_runtime_lib import FBPProcess as Base\n\nclass A(Base):\n    pass\n\nA().run()\n",
    "import debasher_runtime_lib\n\nclass A(debasher_runtime_lib.DirectoryWatcher):\n    pass\n\nA().run(1)\n",
    "from debasher_runtime_lib import Supervisor as S, ProgramLauncher\n\nclass A(S):\n    pass\n\n"
    "class B(ProgramLauncher, Mixin):\n    pass\n\nB().run()\nA.run()\n",
    "from other import FBPProcess\n\nclass A(Thing[0]):\n    pass\n\nA(1).run()\n",
]


@pytest.mark.parametrize("source", _SOURCES_OF_A_NODE)
def test_the_engine_and_the_api_read_the_source_of_a_node_alike(source, monkeypatch):
    # What the two copies share: the aliases of the runtime library, the
    # base of a class and the line that runs a node
    engine = _node_source_module(monkeypatch)
    tree = ast.parse(source)
    aliases = engine.get_runtime_aliases(tree)
    assert resident_node_code._find_runtime_aliases(tree) == aliases
    for cls in (node for node in tree.body if isinstance(node, ast.ClassDef)):
        for base in cls.bases:
            name = engine.get_base_name(base)
            kind = aliases.get(name, name)
            assert resident_node_code._get_base_kind(base, aliases) == (kind if kind in engine.RUNTIME_CLASSES else None)
        for statement in tree.body:
            assert resident_node_code._is_run_call(statement, cls.name) == engine.is_run_line(statement, {cls.name})


@pytest.mark.parametrize("kind", ["FBPProcess", "DirectoryWatcher"])
def test_the_heredoc_that_the_api_writes_passes_the_engine_and_the_harness(kind, monkeypatch):
    _node_source_module(monkeypatch)
    testing = importlib.import_module("debasher_runtime_testing")
    heredoc = build_node_heredoc(_process("org.ns.count_words", kind))

    assert _node_source_module(monkeypatch).check_class_name("org.ns.count_words", heredoc) is None
    assert testing._load_node_class("org.ns.count_words", heredoc).__name__ == "OrgNsCountWords"


def test_a_process_name_already_in_camel_case_names_its_class_as_it_is():
    assert get_node_class_name("Counter") == "Counter"


def test_a_part_is_kept_without_its_shared_indentation_and_its_blank_ends():
    assert normalize_part("\n\n    a = 1\n\n    if a:\n        b = 2\n\n") == "a = 1\n\nif a:\n    b = 2"


def test_the_heredoc_of_a_node_assembles_its_parts_in_order():
    process = _process(
        "counter",
        "FBPProcess",
        nodeCode=NodeCode(
            preamble="import json\n",
            classBody="    LIMIT = 3\n",
            processData="self.send_data('outf', packet)",
            restoreNodeState="self.n = node_state",
        ),
    )

    assert build_node_heredoc(process) == (
        "from debasher_runtime_lib import FBPProcess\n"
        "\n"
        "import json\n"
        "\n"
        "\n"
        "class Counter(FBPProcess):\n"
        "    LIMIT = 3\n"
        "\n"
        "    def process_data(self, port_name, packet):\n"
        "        self.send_data('outf', packet)\n"
        "\n"
        "    def restore_node_state(self, node_state):\n"
        "        self.n = node_state\n"
        "\n"
        "\n"
        "Counter().run()"
    )


def test_a_node_with_no_code_gets_a_class_with_pass():
    process = _process("watch", "DirectoryWatcher", nodeCode=NodeCode())

    assert "class Watch(DirectoryWatcher):\n    pass\n" in build_node_heredoc(process)


def test_the_supervisor_has_its_fixed_class():
    script = generate_script(_relay())

    heredoc = script[script.index("sup_heredoc_py()") :]
    assert "class Sup(Supervisor):\n    pass\n\n\nSup().run()" in heredoc


# --- the Supervisor wiring ----------------------------------------------------


def test_the_wiring_of_a_program_with_a_supervisor():
    script = generate_script(_relay())

    counter = _function(script, "counter_define_opts")
    assert 'debasher::define_fifo_opt "-ext" "counter_ext" optlist --external || return 1' in counter
    assert 'debasher::define_fifo_opt "-outhb" "counter_hb" optlist || return 1' in counter
    assert 'debasher::define_opt_from_proc_out "-control" "sup" "-outcounter_initiator" optlist || return 1' in counter
    sink = _function(script, "sink_define_opts")
    assert 'debasher::define_fifo_opt "-outhb" "sink_hb" optlist || return 1' in sink
    assert '"-control"' not in sink
    sup = _function(script, "sup_define_opts")
    assert 'debasher::define_opt_from_proc_out "-counter_hb" "counter" "-outhb" optlist || return 1' in sup
    assert 'debasher::define_opt_from_proc_out "-sink_hb" "sink" "-outhb" optlist || return 1' in sup
    assert 'debasher::define_fifo_opt "-outcounter_initiator" "sup_counter_initiator" optlist --control || return 1' in sup
    assert 'debasher::define_fifo_opt "-manual" "sup_manual" optlist --control || return 1' in sup
    assert 'debasher::define_cmdline_flag_if_given "${cmdline}" "-no-hold-fifos" optlist || return 1' in sup
    assert 'debasher::opt_is_non_mandatory_cmdline "-no-hold-fifos"' in _function(script, "sup_identify_cmdline_opts")


def test_without_a_supervisor_an_initiator_has_a_control_port_written_from_outside():
    script = generate_script(_relay(with_supervisor=False))

    counter = _function(script, "counter_define_opts")
    assert 'debasher::define_fifo_opt "-control" "counter_control" optlist --control || return 1' in counter
    assert "-outhb" not in script
    assert "sup_" not in script


def test_the_supervisor_reads_the_heartbeats_of_an_array_as_a_fanout_family():
    script = generate_script(_fanout())

    worker = _function(script, "worker_define_opts")
    assert 'debasher::define_fifo_opt "-outhb" "worker_hb_${task_idx}" optlist || return 1' in worker
    sup = _function(script, "sup_define_opts")
    assert 'local count_w=$(debasher::read_opt_value_from_line "${cmdline}" "-w")' in sup
    assert 'debasher::define_opt_from_proc_task_out "-worker_hb${i}" "worker" "${i}" "-outhb" optlist || return 1' in sup
    assert 'debasher::define_cmdline_opt "${cmdline}" "-w" optlist || return 1' in sup
    assert 'debasher::opt_is_cmdline "-w"' in _function(script, "sup_identify_cmdline_opts")


def test_the_supervisor_counts_an_array_through_another_array_by_the_family_that_counts_both():
    # worker reads the family of start, counted by -w, and polish reads
    # worker task by task: polish has as many tasks as worker
    program = _fanout()
    program.processes = [p for p in program.processes if p.name != "collect"]
    program.edges = [e for e in program.edges if e.targetProcessId != "collect"]
    polish = _process(
        "polish",
        "FBPProcess",
        [_option("p-in", "-inf", "input"), _option("p-outf", "-outf", "output", channel="fifo", value="p_${task_idx}")],
        mode="array",
    )
    program.processes.insert(2, polish)
    program.edges.append(_edge("worker", "w-outf", "polish", "p-in"))

    sup = _function(generate_script(program), "sup_define_opts")

    assert (
        'local count_w=$(debasher::read_opt_value_from_line "${cmdline}" "-w")\n'
        "for ((i=0; i<count_w; i++)); do\n"
        'debasher::define_opt_from_proc_task_out "-polish_hb${i}" "polish" "${i}" "-outhb" optlist || return 1'
    ) in sup


def test_the_wiring_has_the_topology_that_the_canvas_draws_too():
    # The canvas draws the wiring by its own copy of the rule, and its test
    # reads the same case
    import json

    from api.resident_supervisor_wiring import add_supervisor_wiring

    case = json.loads((Path(__file__).parent / "supervisor_wiring_case.json").read_text())
    processes = [
        _process(p["name"], p["kind"], mode=p["mode"], initiator=p["initiator"]) for p in case["processes"]
    ]
    program = _program("case", processes)

    add_supervisor_wiring(program)

    names = {process.id: process.name for process in program.processes}
    labels = {option.id: option.label for process in program.processes for option in process.options}
    wiring = []
    for edge in program.edges:
        source, target = names[edge.sourceProcessId], names[edge.targetProcessId]
        channel = "heartbeat" if target == "sup" else "initiator"
        supervisor_end = edge.targetOptionId if target == "sup" else edge.sourceOptionId
        wiring.append([source, target, channel, labels[supervisor_end].endswith("-ith")])
    assert sorted(wiring) == sorted(case["wiring"])


def test_the_supervisor_sends_to_the_tasks_of_an_array_initiator_as_a_fanout_family():
    script = generate_script(_fanout(array_initiator=True))

    worker = _function(script, "worker_define_opts")
    assert 'debasher::define_opt_from_proc_out "-control" "sup" "-outworker_initiator${task_idx}" optlist || return 1' in worker
    sup = _function(script, "sup_define_opts")
    assert (
        'debasher::define_fifo_opt "-outworker_initiator${i}" "sup_worker_initiator_${i}" optlist --control || return 1'
        in sup
    )


# --- the module ---------------------------------------------------------------


def test_the_module_declares_a_resident_program_and_the_specifications_of_its_nodes():
    script = generate_script(_relay())

    assert 'debasher::program_type "resident"' in _function(script, "relay_program_type")
    program = _function(script, "relay_program")
    assert 'debasher::add_debasher_process "counter" "cpus=1 mem=32 time=00:10:00 input_log_max_mb=50 startup_timeout_s=30" ""' in program
    assert 'debasher::add_debasher_process "sup" "cpus=1 mem=32 time=00:10:00 heartbeat_timeout_s=20" ""' in program


def test_a_general_program_has_no_program_type_function():
    program = _relay()
    program.programType = "general"
    for process in program.processes:
        process.nodeKind = None
        process.language = "bash"
        process.code = f"{process.name}()\n{{\n    :\n}}"

    assert "_program_type()" not in generate_script(program)


# --- what script generation refuses -------------------------------------------


def _refused(program, match):
    with pytest.raises(ValueError, match=match):
        generate_script(program)


@pytest.mark.parametrize("mode", ["array", "generator"])
def test_a_supervisor_of_several_tasks_is_refused(mode):
    program = _relay()
    supervisor = next(p for p in program.processes if p.nodeKind == "Supervisor")
    supervisor.optionsHandler = OptionsHandler(mode=mode, arrayCode=_ARRAY_CODE if mode == "array" else None)
    _refused(program, 'The Supervisor "sup" cannot be an array or a generator')


def test_a_second_supervisor_is_refused():
    program = _relay()
    program.processes.append(_process("monitor", "Supervisor"))
    _refused(program, "at most one Supervisor")


def test_a_process_without_a_node_kind_is_refused():
    program = _relay()
    program.processes[1].nodeKind = None
    _refused(program, 'Process "sink" of a resident program has no node kind')


def test_the_manual_mode_is_refused():
    program = _relay()
    program.processes[1].optionsHandler = OptionsHandler(mode="manual", manualCode=":")
    _refused(program, "manual mode")


@pytest.mark.parametrize(
    "fields, match",
    [
        ({"label": "-outhb"}, 'Option "-outhb" of process "sink" has a label of the Supervisor wiring'),
        ({"channel": "value_desc"}, 'uses the option channel "value_desc", which a resident program'),
        ({"channel": "shared_dir"}, 'uses the option channel "shared_dir", which a resident program'),
        ({"channel": "process_outdir"}, 'uses the option channel "process_outdir", which a resident program'),
        ({"mirror": True}, "is mirrored, and the engine refuses --mirror in a resident program"),
        ({"fifoTag": "control"}, 'has the fifo tag "control", which only the Supervisor wiring takes'),
    ],
    ids=["wiring-label", "value-desc", "shared-dir", "process-outdir", "mirror", "control-tag"],
)
def test_an_option_that_a_node_does_not_offer_is_refused(fields, match):
    program = _relay()
    option = {"option_id": "s-x", "label": "-outx", "direction": "output", "channel": "fifo", "value": "x"}
    program.processes[1].options.append(_option(**{**option, **fields}))
    _refused(program, match)


def _launcher_fed_by_a_writer(label):
    """A ProgramLauncher with the inputs -pfile, -process, -runsdir and
    -requests, the one labelled `label` reached by the business output of a
    writer."""
    writer = _process("writer", "FBPProcess", [_option("w-outf", "-outf", "output", channel="fifo", value="w_f")])
    labels = ["-pfile", "-process", "-runsdir", "-requests"]
    launch = _process("launch", "ProgramLauncher", [_option(f"l{x}", x, "input", value="v") for x in labels])
    return _program("launching", [writer, launch], [_edge("writer", "w-outf", "launch", f"l{label}")])


@pytest.mark.parametrize("label", ["-pfile", "-process", "-runsdir"])
def test_a_connection_into_an_input_that_the_class_reads_by_name_is_refused(label):
    _refused(
        _launcher_fed_by_a_writer(label),
        f'Option "{label}" of process "launch" is one that the class of a ProgramLauncher reads by name',
    )


def test_a_connection_into_another_input_of_a_launcher_is_taken():
    script = generate_script(_launcher_fed_by_a_writer("-requests"))
    assert 'debasher::define_opt_from_proc_out "-requests" "writer" "-outf"' in script


def test_the_inputs_read_by_name_are_those_that_the_runtime_library_names():
    from api.resident_generation import _OPTIONS_READ_BY_NAME

    engine = Path(__file__).resolve().parents[2] / "engine"
    attributes = {}
    for module in ("debasher_runtime_watcher.py", "debasher_runtime_launcher.py"):
        for statement in ast.parse((engine / module).read_text()).body:
            if isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Constant):
                attributes[statement.targets[0].id] = statement.value.value
    assert _OPTIONS_READ_BY_NAME == {
        "DirectoryWatcher": (f"-{attributes['_WATCH_DIR_OPTION']}",),
        "ProgramLauncher": tuple(
            f"-{attributes[name]}" for name in ("_PFILE_OPTION", "_PROCESS_OPTION", "_RUNS_ROOT_OPTION")
        ),
    }


def test_a_supervisor_with_options_of_its_own_is_refused():
    program = _relay()
    program.processes[2].options.append(_option("x", "-x", "input"))
    _refused(program, "takes no options of its own")


@pytest.mark.parametrize("worker_mode", ["generator", "array"])
def test_the_supervisor_counts_the_tasks_of_a_node_that_reaches_no_counted_family(worker_mode):
    script = generate_script(_generator_fanout(generator_initiator=True, worker_mode=worker_mode))

    sup = _function(script, "sup_define_opts")
    assert 'n_worker_hb=$(debasher::get_process_num_tasks "worker") || return 1' in sup
    assert 'debasher::define_opt_from_proc_task_out "-worker_hb${i}" "worker" "${i}" "-outhb" optlist || return 1' in sup
    assert 'n_outworker_initiator=$(debasher::get_process_num_tasks "worker") || return 1' in sup
    # No command line option is added to the Supervisor to count them
    assert "read_opt_value_from_line" not in sup
    assert _function(script, "sup_identify_cmdline_opts") == 'debasher::opt_is_non_mandatory_cmdline "-no-hold-fifos"'


def test_the_supervisor_counts_the_tasks_of_an_array_whose_families_lost_their_count_source():
    program = _fanout()
    start = program.processes[0]
    start.options[2].countSourceOptionId = None
    program.processes[2].options[1].countSourceOptionId = None

    sup = _function(generate_script(program), "sup_define_opts")
    assert 'n_worker_hb=$(debasher::get_process_num_tasks "worker") || return 1' in sup


# --- what the engine says of the generated modules ----------------------------

_DEBASHER_EXEC = paths.find_bin_tool("debasher_exec")


@pytest.mark.skipif(_DEBASHER_EXEC is None, reason="debasher_exec not installed: run make install")
@pytest.mark.parametrize(
    "program, program_opts",
    [
        (_relay(), []),
        (_relay(with_supervisor=False), []),
        (_fanout(), ["-w", "3"]),
        (_fanout(with_supervisor=False), ["-w", "3"]),
        (_fanout(array_initiator=True), ["-w", "3"]),
        (_generator_fanout(generator_initiator=True), ["-w", "3"]),
        (_generator_fanout(with_supervisor=False), ["-w", "3"]),
        (_generator_fanout(generator_initiator=True, worker_mode="array"), ["-w", "3"]),
    ],
    ids=[
        "relay",
        "relay-no-supervisor",
        "fanout",
        "fanout-no-supervisor",
        "fanout-array-initiator",
        "generator-fanout-initiator",
        "generator-fanout-no-supervisor",
        "array-fanout-counted-by-tasks",
    ],
)
def test_the_engine_accepts_the_generated_module(tmp_path, program, program_opts):
    pfile = tmp_path / f"{program.name}.sh"
    pfile.write_text(generate_script(program))

    result = subprocess.run(
        [
            str(_DEBASHER_EXEC),
            "--pfile",
            str(pfile),
            "--outdir",
            str(tmp_path / "out"),
            "--sched",
            "BUILTIN",
            "--validate",
            *program_opts,
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
