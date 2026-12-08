"""
Import of a resident program (see
the sections from "Script generation and import of a resident program" to
"Generating and importing the Supervisor wiring" in doc/design_doc_webui.md):
the heredoc of a node decomposed into its parts, the fifo tags and the program
type read back, and what import refuses, with an explanation for each place that
does not fit. The round trip of whole programs is in test_round_trip.py.
"""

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

from api.doc_mod import parse_program_durability, parse_program_type
from api.models import NodeCode
from api.debasher_constants import PROCESS_METHOD_DEFINE_OPTS_SUFFIX
from api.option_handler_import import recover_options_handler, scan_fifo_tags
from api.program_import import import_program_from_script, read_preamble_processes
from api.resident_import import ResidentImportRefused, find_preamble_node_kinds, reuse_node
from api.resident_node_code import decompose_heredoc
from api.script_generation import generate_script

from test_resident_generation import _relay

_ENGINE_TEST_DIR = Path(__file__).resolve().parents[2] / "test" / "engine"


# --- the parts of a heredoc ---------------------------------------------------


def test_a_heredoc_written_by_hand_is_decomposed_into_the_parts_of_a_node():
    source = '''from debasher_runtime_lib import FBPProcess as Base
import os


class Counter(Base):
    """A counter."""
    STEP = 2

    def process_data(self, port_name, packet):
        # count
        self.n += self.STEP
    # between methods

    def helper(self):
        return self.n

    def capture_node_state(self):
        return {"n": self.n}

    def restore_node_state(self, state):
        self.n = state["n"]


if __name__ == "__main__":
    Counter().run()
'''
    result = decompose_heredoc(source)

    assert result.kind == "FBPProcess"
    assert result.misfits == []
    assert result.code == NodeCode(
        # An import of the node kind in another form stays in the preamble.
        preamble="from debasher_runtime_lib import FBPProcess as Base\nimport os",
        # A method with the name of a hook and another signature stays in
        # the class body, as an ordinary method.
        classBody=(
            '"""A counter."""\nSTEP = 2\n\n# between methods\n\ndef helper(self):\n    return self.n\n\n'
            'def restore_node_state(self, state):\n    self.n = state["n"]'
        ),
        processData="# count\nself.n += self.STEP",
        captureNodeState='return {"n": self.n}',
    )


def test_the_import_of_the_node_kind_in_the_form_that_script_generation_writes_is_left_out():
    result = decompose_heredoc(
        "from debasher_runtime_lib import DirectoryWatcher\nimport glob\n\n\n"
        "class Watch(DirectoryWatcher):\n    PATTERN = '*.bam'\n\n\nWatch().run()\n"
    )

    assert result.kind == "DirectoryWatcher"
    assert result.code.preamble == "import glob"
    assert result.code.classBody == "PATTERN = '*.bam'"


@pytest.mark.parametrize(
    "source, line, problem",
    [
        (
            "from debasher_runtime_lib import FBPProcess\n\n\n@deco\nclass Counter(FBPProcess):\n    pass\n\n\nCounter().run()\n",
            4,
            "has a decorator",
        ),
        (
            "from debasher_runtime_lib import FBPProcess\n\n\nclass Counter(FBPProcess, Mixin):\n    pass\n\n\nCounter().run()\n",
            4,
            "more than one base",
        ),
        (
            "from debasher_runtime_lib import FBPProcess\n\n\nclass Counter(FBPProcess, metaclass=Meta):\n    pass\n\n\nCounter().run()\n",
            4,
            "a keyword such as metaclass=",
        ),
        (
            "from debasher_runtime_lib import FBPProcess\n\n\nclass Counter(FBPProcess): pass\n\n\nCounter().run()\n",
            4,
            "the class body is on the line of the class declaration",
        ),
        (
            "from debasher_runtime_lib import FBPProcess\n\n\nclass Counter(FBPProcess):\n    pass\n\n\nCounter().run()\nprint('bye')\n",
            9,
            "code after the class",
        ),
        (
            "from debasher_runtime_lib import FBPProcess\n\n\nclass Counter(FBPProcess):\n"
            "    def process_data(self, port_name, packet):\n        pass\n    handler = process_data\n\n\nCounter().run()\n",
            7,
            "uses process_data, which it follows",
        ),
        (
            "from debasher_runtime_lib import Supervisor\n\n\nclass Sup(Supervisor):\n    HEARTBEAT_TIMEOUT_SECS = 3\n\n\nSup().run()\n",
            5,
            "the Supervisor has code of its own",
        ),
        ("class Counter(:\n", 1, "not valid Python"),
        ("from debasher_runtime_lib import FBPProcess\n\n\nclass Counter:\n    pass\n", None, "defines 0 classes"),
        (
            "from debasher_runtime_lib import FBPProcess\n\n\nclass Counter(FBPProcess):\n    pass\n\n\n"
            "class Other(FBPProcess):\n    pass\n\n\nCounter().run()\n",
            None,
            "defines 2 classes",
        ),
    ],
    ids=[
        "decorator", "two-bases", "keyword", "one-line-body", "code-after-the-class", "hook-used-before",
        "supervisor-code", "syntax", "no-node-class", "two-node-classes",
    ],
)
def test_what_the_parts_of_a_node_cannot_hold_is_a_misfit_with_its_line(source, line, problem):
    misfits = decompose_heredoc(source).misfits

    assert [misfit.line for misfit in misfits] == [line]
    assert problem in misfits[0].problem
    assert misfits[0].fix


_HEAD = "from debasher_runtime_lib import FBPProcess\n\n\nclass Counter(FBPProcess):\n"
_TAIL = "\n\nCounter().run()\n"


@pytest.mark.parametrize(
    "body, line",
    [
        ('    def process_data(self, port_name, packet):\n        text = """\nfirst\nsecond"""\n'
         '        self.send_data("out", text)\n', 6),
        ('    TEXT = """\nfirst\n"""\n', 5),
        ('    def initialize_runtime(self):\n        pass\n\n'
         '    def process_data(self, port_name, packet):\n        self.text = """\nat the end"""\n', 9),
    ],
    ids=["in-a-hook", "in-the-class-body", "at-the-end-of-the-last-hook"],
)
def test_a_string_that_the_web_ui_would_indent_again_is_a_misfit(body, line):
    # Its lines at column 0 would get the indentation of the class or of
    # the hook, which changes the string
    result = decompose_heredoc(_HEAD + body + _TAIL)

    assert [misfit.line for misfit in result.misfits] == [line]
    assert "would not write this part of the code back as it is" in result.misfits[0].problem
    assert "textwrap.dedent" in result.misfits[0].fix


def test_a_decorator_with_a_colon_on_the_first_method_is_kept():
    body = ("    @register(key=lambda s: s)\n    def helper(self):\n        return 1\n\n"
            "    def process_data(self, port_name, packet):\n        x = 1\n")
    result = decompose_heredoc(_HEAD + body + _TAIL)

    assert result.misfits == []
    assert result.code.classBody == "@register(key=lambda s: s)\ndef helper(self):\n    return 1"


def test_a_string_of_the_class_body_is_checked_with_the_whole_class_body():
    # The comment at column 0 between the hooks takes the indentation of
    # the whole class body to 0, so the string would move
    body = ('    X = """\n    a\n    """\n\n    def process_data(self, port_name, packet):\n        x = 1\n\n'
            "# section\n\n    def initialize_runtime(self):\n        pass\n")
    result = decompose_heredoc(_HEAD + body + _TAIL)

    assert [misfit.line for misfit in result.misfits] == [5]


def test_a_string_with_a_line_of_spaces_is_a_misfit():
    # Writing the part back empties that line of the string
    body = ('    def process_data(self, port_name, packet):\n        t = """\n        a\n    \n'
            '        b"""\n')
    result = decompose_heredoc(_HEAD + body + _TAIL)

    assert [misfit.line for misfit in result.misfits] == [6]


def test_an_indented_string_of_several_lines_is_kept_as_it_is():
    body = ('    def process_data(self, port_name, packet):\n        text = """\n        first\n'
            '        second"""\n        self.send_data("out", text)\n')
    result = decompose_heredoc(_HEAD + body + _TAIL)

    assert result.misfits == []
    assert result.code.processData == 'text = """\nfirst\nsecond"""\nself.send_data("out", text)'


def test_a_hook_whose_header_takes_several_lines_keeps_its_body():
    body = ("    def process_data(\n        self, port_name, packet\n    ):\n"
            "        self.send_data(\"out\", packet)\n")
    result = decompose_heredoc(_HEAD + body + _TAIL)

    assert result.misfits == []
    assert result.code.processData == 'self.send_data("out", packet)'
    assert result.code.classBody == ""


def test_a_comment_after_the_last_statement_of_a_hook_stays_in_the_hook():
    body = ('    def process_data(self, port_name, packet):\n        self.send_data("out", packet)\n'
            "        # nothing else to do\n\n    def initialize_runtime(self):\n        pass\n")
    result = decompose_heredoc(_HEAD + body + _TAIL)

    assert result.code.processData == 'self.send_data("out", packet)\n# nothing else to do'
    assert result.code.initializeRuntime == "pass"


def test_code_after_the_class_is_told_how_a_node_is_started():
    source = (
        "from debasher_runtime_lib import FBPProcess\n\n\nclass Counter(FBPProcess):\n    pass\n\n\n"
        "node = Counter()\nnode.run()\n"
    )

    assert "Counter().run()" in decompose_heredoc(source).misfits[0].fix


# --- what import reads back ---------------------------------------------------


def _define_opts(*lines):
    """The function _define_opts of a process "w" with the lines given
    between its header and its footer, as declare -f prints it."""
    header = ["local cmdline=$1", "local process_spec=$2", "local process_name=$3", "local process_outdir=$4"]
    body = header + ['local optlist=""', *lines, "debasher::save_opt_list optlist"]
    return "w_define_opts()\n{\n" + "".join(f"    {line}\n" for line in body) + "}"


def test_the_flags_that_end_a_fifo_are_read_back_in_the_order_that_script_generation_writes_them():
    source = _define_opts(
        'debasher::define_fifo_opt "-outf" "w_f" optlist --mirror --external || return 1',
        'local count_n=$(debasher::read_opt_value_from_line "${cmdline}" "-n")',
        "for ((i=0; i<count_n; i++))",
        "do",
        'debasher::define_fifo_opt "-outt${i}" "t_${i}" optlist --control || return 1',
        "done",
        'debasher::define_cmdline_opt "${cmdline}" "-n" optlist || return 1',
    )

    result = recover_options_handler({PROCESS_METHOD_DEFINE_OPTS_SUFFIX: source}, Path("w.sh"))

    assert result.handler.mode == "standard"
    assert result.facts.mirrored_fifo_labels == {"-outf"}
    assert result.facts.fifo_tags == {"-outf": "external", "-outt-ith": "control"}
    assert result.facts.values["-outf"] == "w_f"


def test_a_mirrored_fanout_family_is_kept_in_manual_mode(tmp_path):
    source = _define_opts(
        'local count_n=$(debasher::read_opt_value_from_line "${cmdline}" "-n")',
        "for ((i=0; i<count_n; i++))",
        "do",
        'debasher::define_fifo_opt "-outt${i}" "t_${i}" optlist --mirror || return 1',
        "done",
        'debasher::define_cmdline_opt "${cmdline}" "-n" optlist || return 1',
    )
    module = tmp_path / "w.sh"
    module.write_text(source + "\n")

    assert recover_options_handler({PROCESS_METHOD_DEFINE_OPTS_SUFFIX: source}, module).handler.mode == "manual"


def test_the_fifo_tags_of_a_function_outside_the_grammar_are_scanned(tmp_path):
    source = _define_opts(
        'if true; then debasher::define_fifo_opt "-ext" "w_ext" optlist --external || return 1; fi',
    )
    module = tmp_path / "w.sh"
    module.write_text(source + "\n")

    result = recover_options_handler({PROCESS_METHOD_DEFINE_OPTS_SUFFIX: source}, module)

    assert result.handler.mode == "manual"
    assert result.facts.fifo_tags == {"-ext": "external"}


def test_the_fifo_tags_are_read_back_for_single_options_and_fanout_families():
    source = (
        'debasher::define_fifo_opt "-ext" "x_ext" optlist --external || return 1;\n'
        'debasher::define_fifo_opt "-outf" "x_out" optlist || return 1;\n'
        'debasher::define_fifo_opt "-outworker_trig${i}" "t_${i}" optlist --control || return 1;\n'
    )

    assert scan_fifo_tags(source) == {"-ext": "external", "-outworker_trig-ith": "control"}


def test_the_program_type_is_read_from_the_module_documentation():
    assert parse_program_type("# relay\n\n## Program Type\n\n`resident`\n\n## counter\n") == "resident"
    assert parse_program_type("# relay\n\n## Program Type\n\n`general`\n") == "general"
    assert parse_program_type("# relay\n\n## Shared Directories\n") == "general"


# --- what import refuses ------------------------------------------------------


def _refusal(module: Path, debasher_mod_dir: str = "") -> str:
    with pytest.raises(ResidentImportRefused) as refused:
        import_program_from_script(module, debasher_mod_dir)
    return str(refused.value)


def test_a_supervisor_with_code_of_its_own_is_refused_with_its_lines():
    message = _refusal(_ENGINE_TEST_DIR / "debasher_chaos_ref.sh", str(_ENGINE_TEST_DIR))

    assert message.startswith("The web UI cannot hold this resident program, which the engine runs as it is.")
    assert "- sup, line 5: the Supervisor has code of its own" in message


def test_option_definitions_outside_the_grammar_are_refused_rather_than_kept_manual():
    message = _refusal(_ENGINE_TEST_DIR / "debasher_array_ref.sh", str(_ENGINE_TEST_DIR))

    assert "- worker: its option definition functions are outside what import understands" in message


def test_a_control_port_written_from_outside_with_a_supervisor_is_refused():
    message = _refusal(_ENGINE_TEST_DIR / "debasher_startup_ref.sh", str(_ENGINE_TEST_DIR))

    assert '- slow: option "-trigger" is a control port written from outside the program' in message


@pytest.mark.parametrize(
    "fields, problem",
    [
        ({"additionalSpecs": {"force": True}}, "it has additional specifications"),
        ({"additionalMethods": {"postCode": "echo done"}}, "it has additional methods"),
        ({"language": "bash"}, "its code is not a Python heredoc"),
    ],
    ids=["additional-specs", "additional-methods", "not-python"],
)
def test_a_process_that_a_resident_program_does_not_offer_is_refused(fields, problem):
    from api.resident_import import import_resident_processes

    node = _wiring_process("counter", None, []).model_copy(
        update={"code": "from debasher_runtime_lib import FBPProcess\n\n\nclass Counter(FBPProcess):\n    pass\n\n\nCounter().run()\n"}
    )
    node = node.model_validate({**node.model_dump(), **fields})

    with pytest.raises(ResidentImportRefused, match=f"- counter: {problem}"):
        import_resident_processes([node], [])


def test_code_that_names_a_port_of_the_wiring_is_refused():
    program = _relay()
    program.processes[0].nodeCode.processData = 'self.send_data("outhb", packet)'

    with tempfile.TemporaryDirectory() as tmp_dir:
        module = Path(tmp_dir) / "relay.sh"
        module.write_text(generate_script(program))
        message = _refusal(module)

    assert 'the code names "outhb", a port of the Supervisor wiring' in message


# --- a node of a module, reused ------------------------------------------------

_LAUNCHER_PREAMBLE = 'load_debasher_module "debasher_launcher_ref.sh"'
_LAUNCHER_NAMES = ["launch", "sink", "sup"]


def test_the_nodes_of_a_preamble_are_suggested_with_their_kinds_and_never_its_supervisor():
    processes, edges = read_preamble_processes(_LAUNCHER_PREAMBLE, _LAUNCHER_NAMES, str(_ENGINE_TEST_DIR))

    assert find_preamble_node_kinds(processes, edges) == {"launch": "ProgramLauncher", "sink": "FBPProcess"}


def test_a_reused_node_brings_its_code_and_options_without_the_wiring_nor_its_connections():
    processes, edges = read_preamble_processes(_LAUNCHER_PREAMBLE, _LAUNCHER_NAMES, str(_ENGINE_TEST_DIR))

    launch = reuse_node(processes, edges, "launch")

    assert launch.nodeKind == "ProgramLauncher"
    assert launch.nodeCode.classBody.startswith("HEARTBEAT_INTERVAL_SECS = 0.2")
    assert launch.initiator is False
    assert [(o.label, o.channel, o.fifoTag, o.value) for o in launch.options] == [
        ("-pfile", "none", None, "debasher_launcher_batch.sh"),
        ("-requests", "fifo", "external", "launch_requests"),
        ("-outdone", "fifo", None, "launch_done"),
    ]


def test_a_reused_node_loses_the_connections_of_the_program_it_comes_from():
    processes, edges = read_preamble_processes(_LAUNCHER_PREAMBLE, _LAUNCHER_NAMES, str(_ENGINE_TEST_DIR))

    sink = reuse_node(processes, edges, "sink")

    assert [(o.label, o.value) for o in sink.options] == [("-from_launch", "")]


def test_a_reused_node_keeps_a_value_between_brackets_that_no_connection_gave():
    processes, edges = read_preamble_processes(_LAUNCHER_PREAMBLE, _LAUNCHER_NAMES, str(_ENGINE_TEST_DIR))
    launch = next(process for process in processes if process.name == "launch")
    # A valid Bash word, which stays as written when it matches no file
    launch.options[0].value = "[1,2]"

    reused = reuse_node(processes, edges, "launch")

    assert reused.options[0].value == "[1,2]"


def test_a_node_that_does_not_fit_is_refused_alone_and_its_neighbors_are_still_reused(tmp_path):
    # The Supervisor of the launcher module has code of its own, which import
    # refuses, and a node of this module has a decorated class.
    program = _relay()
    module = generate_script(program).replace("class Sink(FBPProcess):", "@decorate\nclass Sink(FBPProcess):")
    (tmp_path / "relay.sh").write_text(module)
    preamble = 'load_debasher_module "relay.sh"'
    processes, edges = read_preamble_processes(preamble, ["counter", "sink", "sup"], str(tmp_path))

    with pytest.raises(ResidentImportRefused, match=r'(?s)the node "sink".*- sink, line 4: the class of the node has a decorator'):
        reuse_node(processes, edges, "sink")

    processes, edges = read_preamble_processes(preamble, ["counter", "sink", "sup"], str(tmp_path))
    assert reuse_node(processes, edges, "counter").nodeKind == "FBPProcess"


def test_a_supervisor_or_a_process_that_is_not_a_node_is_not_reused():
    processes, edges = read_preamble_processes(_LAUNCHER_PREAMBLE, _LAUNCHER_NAMES, str(_ENGINE_TEST_DIR))

    with pytest.raises(ResidentImportRefused, match="no node named"):
        reuse_node(processes, edges, "sup")


# --- strip_wiring, on the program model ----------------------------------------


def _wiring_option(option_id, label, direction, **fields):
    from api.models import ProgramOption

    defaults = {"id": option_id, "label": label, "direction": direction, "dataType": "string",
                "description": label, "value": "", "commandLine": False, "channel": "fifo"}
    return ProgramOption(**{**defaults, **fields})


def _wiring_process(name, kind, options):
    from api.models import AdditionalSpecs, ComputationalSpecs, OptionsHandler, Position, ProgramProcess

    return ProgramProcess(id=name, name=name, description=name, position=Position(x=0, y=0), options=list(options),
                          optionsHandler=OptionsHandler(mode="standard"), language="python", code="",
                          computationalSpecs=ComputationalSpecs(), additionalSpecs=AdditionalSpecs(force=False),
                          nodeKind=kind)


def _wiring_edge(source, source_option, target, target_option):
    from api.models import ProgramEdge

    return ProgramEdge(id=f"{source}.{source_option}->{target}.{target_option}", sourceProcessId=source,
                       sourceOptionId=source_option, targetProcessId=target, targetOptionId=target_option)


def test_a_control_option_of_the_supervisor_that_is_no_wiring_is_one_problem():
    from api.resident_supervisor_wiring import strip_wiring

    sup = _wiring_process("sup", "Supervisor", [_wiring_option("odd", "-odd", "output", fifoTag="control")])
    node = _wiring_process("n", "FBPProcess", [])

    stripped = strip_wiring([sup, node], [])

    assert [process for process, _ in stripped.problems] == ["sup"]
    assert '"-odd"' in stripped.problems[0][1]


def test_an_edge_whose_option_does_not_exist_is_kept():
    from api.resident_supervisor_wiring import strip_wiring

    sup = _wiring_process("sup", "Supervisor", [])
    node = _wiring_process("n", "FBPProcess", [_wiring_option("out", "-outd", "output")])
    edge = _wiring_edge("n", "missing", "sup", "hb")

    stripped = strip_wiring([sup, node], [edge])

    assert stripped.edges == [edge]


def test_without_a_supervisor_a_control_input_fed_from_outside_makes_its_node_an_initiator():
    from api.resident_supervisor_wiring import strip_wiring

    node = _wiring_process("n", "FBPProcess", [_wiring_option("ctl", "-ctl", "input", fifoTag="control")])

    stripped = strip_wiring([node], [])

    assert stripped.initiators == {"n"}
    assert stripped.removed_labels["n"] == {"-ctl"}
    assert stripped.problems == []


def test_the_durability_mode_is_read_from_the_module_documentation():
    markdown = "# relay\n\n## Program Type\n\n`resident`\n\n## Durability\n\n`non-durable`\n\n## counter\n"
    assert parse_program_durability(markdown) == "non-durable"
    assert parse_program_durability("# relay\n\n## Program Type\n\n`resident`\n\n## Durability\n\n`durable`\n") == "durable"
    assert parse_program_durability("# relay\n\n## Program Type\n\n`resident`\n") == "durable"
