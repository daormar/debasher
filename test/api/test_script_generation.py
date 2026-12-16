import os
import re
import subprocess
from pathlib import Path

import pytest

from api.models import (
    AdditionalSpecs,
    ComputationalSpecs,
    OptionsHandler,
    Position,
    ProcessFiles,
    ProgramOption,
    ProgramProcess,
)
from api.option_handler_generation import _write_define_opts_func_header, _write_option_definition_lines


def _make_process(options):
    return ProgramProcess(
        id="p1",
        name="count",
        description="",
        position=Position(x=0, y=0),
        options=options,
        optionsHandler=OptionsHandler(mode="standard"),
        language="bash",
        code="",
        computationalSpecs=ComputationalSpecs(),
        additionalSpecs=AdditionalSpecs(force=False),
    )


def _make_file_option(direction, label="-outf", value="${process_outdir}/counts.txt"):
    return ProgramOption(
        id="o1",
        label=label,
        direction=direction,
        dataType="file",
        description="",
        value=value,
        commandLine=False,
    )


def test_output_file_option_uses_plain_define_opt():
    # An output file is one that the process creates, so it does not go
    # through define_infile_opt, which checks that the file exists
    option = _make_file_option("output")
    process = _make_process([option])

    lines = _write_option_definition_lines(process, option, {}, {})

    assert lines == ['debasher::define_opt "-outf" "${process_outdir}/counts.txt" optlist || return 1']


def _input_option(**fields):
    return ProgramOption(**(dict(id="o1", label="-x", direction="input", dataType="string", description="",
                                 value="v", commandLine=False) | fields))


@pytest.mark.parametrize("fields, line", [
    # Rule 1: a flag
    (dict(dataType="None", value=""), 'debasher::define_flag "-x" optlist || return 1'),
    (dict(dataType="None", value="", commandLine=True),
     'debasher::define_cmdline_flag_if_given "${cmdline}" "-x" optlist || return 1'),
    # Rule 2: a value descriptor
    (dict(label="-outv", direction="output", channel="value_desc"),
     'debasher::define_value_desc_opt "-outv" optlist || return 1'),
    # Rule 3: a FIFO, mirrored or not
    (dict(channel="fifo", value="f"), 'debasher::define_fifo_opt "-x" "f" optlist || return 1'),
    (dict(label="-outf", direction="output", channel="fifo", value="f", mirror=True),
     'debasher::define_fifo_opt "-outf" "f" optlist --mirror || return 1'),
    # Rule 5: the process specifications
    (dict(fromProcessSpec=True, value="cpus"),
     'debasher::define_procspec_opt "${process_spec}" "-x" "cpus" optlist || return 1'),
    # Rule 6: a command line option, mandatory or not, of a file or not
    (dict(commandLine=True, mandatory=True, value=""),
     'debasher::define_cmdline_opt "${cmdline}" "-x" optlist || return 1'),
    (dict(commandLine=True, value=""),
     'debasher::define_cmdline_opt_if_given "${cmdline}" "-x" optlist || return 1'),
    (dict(dataType="file", commandLine=True, mandatory=True, value=""),
     'debasher::define_cmdline_infile_opt "${cmdline}" "-x" optlist || return 1'),
    (dict(dataType="file", commandLine=True, value=""),
     'debasher::define_cmdline_infile_opt_if_given "${cmdline}" "-x" optlist || return 1'),
])
def test_each_rule_of_the_option_definitions_writes_its_call(fields, line):
    option = _input_option(**fields)
    process = _make_process([option])

    assert _write_option_definition_lines(process, option, {}, {}) == [line]


@pytest.mark.parametrize("fields, call", [
    # A flag before an option channel, an option channel before the process
    # specifications
    (dict(dataType="None", value="", channel="fifo"), "define_flag"),
    (dict(channel="fifo", fromProcessSpec=True, value="cpus"), "define_fifo_opt"),
])
def test_the_first_rule_that_applies_writes_the_option(fields, call):
    option = _input_option(**fields)
    process = _make_process([option])

    [line] = _write_option_definition_lines(process, option, {}, {})

    assert line.startswith(f"debasher::{call} ")


def test_a_value_is_written_as_the_bash_word_it_is():
    # A value is evaluated when the options are defined, so its "$", its
    # command substitutions and its backquotes are kept
    option = _input_option(value="${process_outdir}/x_$(date)`id`")
    process = _make_process([option])

    assert _write_option_definition_lines(process, option, {}, {}) == [
        'debasher::define_opt "-x" "${process_outdir}/x_$(date)`id`" optlist || return 1'
    ]


def test_a_description_is_written_as_text():
    # The characters that keep a meaning between double quotes are escaped,
    # so that the description is never expanded nor run
    from api.script_generation import _add_document_proc_func

    text = 'a "quoted" $HOME `id` and \\'
    escaped = 'a \\"quoted\\" \\$HOME \\`id\\` and \\\\'
    option = _input_option(description=text)
    process = _make_process([option]).model_copy(update={"description": text})

    assert f'    debasher::explain_opt "-x" "<string>" "{escaped}"' in _add_explain_opts_func(process)
    assert f'    debasher::document_process "{escaped}"' in _add_document_proc_func(process)


def test_input_file_option_still_uses_define_infile_opt():
    option = _make_file_option("input", label="-inf")
    process = _make_process([option])

    lines = _write_option_definition_lines(process, option, {}, {})

    assert len(lines) == 1
    assert "debasher::define_infile_opt " in lines[0]


def test_a_dir_option_uses_the_directory_variants():
    # A "dir" input is checked to name an existing directory, which the
    # "file" variants would refuse, given as a value or on the command
    # line, and an optional one only when it is given.
    literal = _make_file_option("input", label="-ref", value="refdir").model_copy(update={"dataType": "dir"})
    mandatory = literal.model_copy(update={"label": "-ind", "commandLine": True, "mandatory": True})
    optional = mandatory.model_copy(update={"label": "-opt", "mandatory": False})
    process = _make_process([literal, mandatory, optional])

    assert _write_option_definition_lines(process, literal, {}, {}) == [
        'debasher::define_indir_opt "-ref" "refdir" optlist "count" || return 1'
    ]
    assert _write_option_definition_lines(process, mandatory, {}, {}) == [
        'debasher::define_cmdline_indir_opt "${cmdline}" "-ind" optlist || return 1'
    ]
    assert _write_option_definition_lines(process, optional, {}, {}) == [
        'debasher::define_cmdline_indir_opt_if_given "${cmdline}" "-opt" optlist || return 1'
    ]


def test_an_output_dir_option_uses_plain_define_opt():
    option = _make_file_option("output", label="-outd", value="${process_outdir}/d").model_copy(update={"dataType": "dir"})
    process = _make_process([option])

    assert _write_option_definition_lines(process, option, {}, {}) == [
        'debasher::define_opt "-outd" "${process_outdir}/d" optlist || return 1'
    ]


def test_the_edges_alone_say_what_is_connected():
    # The value of an input is not looked at to tell whether it is
    # connected: an edge into it connects it, even with no connection
    # sentinel in its value, and a value that looks like one, with no
    # edge, is a literal value.
    option = _make_file_option("input", label="-inf", value="")
    process = _make_process([option])
    connections = {("p1", "o1"): [("producer", "-outf", "standard")]}

    connected = _write_option_definition_lines(process, option, {}, connections)
    stale = _write_option_definition_lines(
        process, option.model_copy(update={"value": "[producer;-outf]", "dataType": "string"}), {}, {}
    )

    assert connected == ['debasher::define_opt_from_proc_out "-inf" "producer" "-outf" optlist || return 1']
    assert stale == ['debasher::define_opt "-inf" "[producer;-outf]" optlist || return 1']


def test_command_line_option_with_an_option_channel_is_refused():
    # A command-line option takes its value from the command line only
    # (the engine refuses one defined otherwise), so a model option that
    # is both command-line and a fifo would produce a module the engine
    # rejects: script generation refuses it instead.
    option = ProgramOption(
        id="o1",
        label="-threshold",
        direction="input",
        dataType="int",
        channel="fifo",
        description="",
        value="threshold_fifo",
        commandLine=True,
        mandatory=True,
    )
    process = _make_process([option])

    with pytest.raises(ValueError, match="command-line and delivered through channel"):
        _write_option_definition_lines(process, option, {}, {})


# --- Task shaping options -------------------------------------------------

from api.script_generation import (  # noqa: E402
    _add_explain_opts_func,
    _add_explain_task_shaping_opts_func,
    _add_identify_cmdline_opts_func,
)


def _shaping_option(**fields):
    defaults = dict(
        id="ow",
        label="-w",
        direction="input",
        dataType="int",
        description="Number of workers.",
        value="",
        commandLine=True,
        mandatory=True,
        taskShaping=True,
    )
    return ProgramOption(**(defaults | fields))


def test_a_task_shaping_option_is_declared_apart_and_never_defined():
    shaping = _shaping_option()
    task_option = _make_file_option("input", label="-inf")
    process = _make_process([shaping, task_option])

    assert _add_explain_task_shaping_opts_func(process) == [
        "count_explain_task_shaping_opts()",
        "{",
        '    debasher::explain_task_shaping_opt "-w" "<int>" "Number of workers."',
        "}",
    ]
    assert not any("-w" in line for line in _add_explain_opts_func(process))
    assert not any("-w" in line for line in _add_identify_cmdline_opts_func(process))
    assert _write_option_definition_lines(process, shaping, {}, {}) == []


def test_a_process_without_task_shaping_options_gets_no_method_for_them():
    process = _make_process([_make_file_option("input", label="-inf")])

    assert _add_explain_task_shaping_opts_func(process) == []


def test_explain_opts_of_a_process_with_only_task_shaping_options_is_empty():
    process = _make_process([_shaping_option()])

    assert _add_explain_opts_func(process) == ["count_explain_opts()", "{", "    :", "}"]
    assert _add_identify_cmdline_opts_func(process) == ["count_identify_cmdline_opts()", "{", "    :", "}"]


@pytest.mark.parametrize(
    "fields, message",
    [
        (dict(mandatory=False), "must be a mandatory command-line option"),
        (dict(commandLine=False, mandatory=False), "must be a mandatory command-line option"),
        (dict(dataType="None"), "can't be a flag"),
        (dict(label="-outw", direction="output"), "can't be an output"),
        (dict(fromProcessSpec=True), "from the command line only"),
        (dict(label="-w-ith"), "can't be a fanout family"),
    ],
)
def test_a_task_shaping_option_that_the_engine_would_not_take_is_refused(fields, message):
    process = _make_process([_shaping_option(**fields)])

    # Refused before any of the module is written
    with pytest.raises(ValueError, match=message):
        generate_script(_seq_program([], [process]), skip_redundant_check=True)


def test_a_task_shaping_option_cannot_count_a_fanout_family():
    from api.option_handler_generation import _find_fanout_count_source_option

    count = _shaping_option()
    family = ProgramOption(
        id="of",
        label="-outf-ith",
        direction="output",
        dataType="file",
        description="",
        value="${process_outdir}/part_${i}",
        commandLine=False,
        countSourceOptionId="ow",
    )
    process = _make_process([count, family])

    with pytest.raises(ValueError, match="a task shaping option, which no task receives"):
        _find_fanout_count_source_option(process, family)


# --- Sequential processes ------------------------------------------------

from api.models import (  # noqa: E402
    ExecutionOptions,
    GroupSource,
    Program,
    SeqAdditionalSpecs,
    SeqComputationalSpecs,
    SeqProcess,
)
from api.script_generation import _add_stubs_to_processes_without_code, generate_script  # noqa: E402
from api import paths, script_generation  # noqa: E402


def _seq_program(seq_processes, processes=(), **fields):
    defaults = dict(
        id="prog",
        name="prog",
        preamble="",
        envVars={},
        outputDir="",
        executionOptions=ExecutionOptions(scheduler="BUILTIN"),
        programOptions={},
        processes=list(processes),
        seqProcesses=list(seq_processes),
        edges=[],
    )
    return Program(**(defaults | fields))


def test_a_sequential_process_is_written_after_the_processes_and_added_with_its_specs():
    step = SeqProcess(
        id="s",
        name="step",
        description="Adds two.",
        language="python",
        code="print(2)",
        computationalSpecs=SeqComputationalSpecs(cpus=1, mem=32, time="00:01:00"),
    )
    script = generate_script(_seq_program([step], [_make_process([])]), skip_redundant_check=True)

    assert script.index("count_document()") < script.index("step_document()")
    assert 'debasher::document_process "Adds two."' in script
    # A sequential process in Python is run from its process file, as a
    # process is (see refer_to_process_files)
    assert "step_heredoc_py()" not in script
    assert script.index('debasher::add_debasher_process "count"') < script.index(
        'debasher::add_debasher_seq_process "step" "cpus=1 mem=32 time=00:01:00" "ext_alias=step.py"'
    )


def test_a_process_without_computational_specifications_gets_the_defaults():
    # The engine requires cpus, mem and time of every process; one that
    # gives none, as a program.yaml written by hand or an SDK description
    # may, gets those that the editor gives a new process.
    script = generate_script(_seq_program([], [_make_process([])]), skip_redundant_check=True)

    assert 'debasher::add_debasher_process "count" "cpus=1 mem=256 time=01:00:00" ""' in script


def test_a_process_keeps_the_computational_specifications_it_gives():
    process = _make_process([])
    process.computationalSpecs = ComputationalSpecs(cpus=4, time="02:00:00")
    script = generate_script(_seq_program([], [process]), skip_redundant_check=True)

    assert 'debasher::add_debasher_process "count" "cpus=4 mem=256 time=02:00:00" ""' in script


def test_a_sequential_process_with_an_alias_gets_no_code():
    alias = SeqProcess(
        id="a",
        name="aliased",
        code="aliased()\n{\n    :\n}",
        additionalSpecs=SeqAdditionalSpecs(alias="target"),
    )
    script = generate_script(_seq_program([alias]), skip_redundant_check=True)

    assert "aliased()" not in script
    assert 'debasher::add_debasher_seq_process "aliased" "" "alias=target"' in script


def test_the_scheduler_of_the_steps_of_a_sequential_process_is_written_in_sched():
    step = SeqProcess(
        id="s",
        name="heavy",
        code="heavy()\n{\n    :\n}",
        computationalSpecs=SeqComputationalSpecs(cpus=4),
        additionalSpecs=SeqAdditionalSpecs(sched="SLURM"),
    )
    script = generate_script(_seq_program([step]), skip_redundant_check=True)

    assert 'debasher::add_debasher_seq_process "heavy" "cpus=4" "sched=SLURM"' in script


def test_a_name_shared_by_a_process_and_a_sequential_process_is_refused():
    clash = SeqProcess(id="c", name="count", code="count()\n{\n    :\n}")
    with pytest.raises(ValueError, match="cannot be the same"):
        generate_script(_seq_program([clash], [_make_process([])]), skip_redundant_check=True)


# The topology file keys the options of a process by their labels, and
# would keep only one of the two
def test_two_options_with_one_label_are_refused():
    first = _make_file_option("input", label="-in")
    second = first.model_copy(update={"id": "o2"})
    with pytest.raises(ValueError, match='Process "count" has more than one option labeled "-in"'):
        generate_script(_seq_program([], [_make_process([first, second])]), skip_redundant_check=True)


def test_two_sequential_processes_with_one_name_are_refused():
    first = SeqProcess(id="a", name="step")
    second = SeqProcess(id="b", name="step")
    with pytest.raises(ValueError, match="cannot be the same"):
        generate_script(_seq_program([first, second]), skip_redundant_check=True)


# On a file system that ignores case, the output directories and the code
# files of the two would be one
def test_names_that_differ_only_in_case_are_refused():
    process = _make_process([])
    shouted = process.model_copy(update={"id": "p2", "name": process.name.upper()})
    with pytest.raises(ValueError, match="whatever the case"):
        generate_script(_seq_program([], [process, shouted]), skip_redundant_check=True)

    first = SeqProcess(id="a", name="step", code="step()\n{\n    :\n}")
    second = SeqProcess(id="b", name="Step", code="Step()\n{\n    :\n}")
    with pytest.raises(ValueError, match="whatever the case"):
        generate_script(_seq_program([first, second]), skip_redundant_check=True)

    clash = SeqProcess(id="c", name=process.name.capitalize(), code="x()\n{\n    :\n}")
    with pytest.raises(ValueError, match="whatever the case"):
        generate_script(_seq_program([clash], [process]), skip_redundant_check=True)


def test_a_list_of_times_on_a_sequential_process_is_refused():
    step = SeqProcess(
        id="s",
        name="step",
        code="step()\n{\n    :\n}",
        computationalSpecs=SeqComputationalSpecs(time="00:01:00,00:02:00"),
    )
    with pytest.raises(ValueError, match="a step runs only once"):
        generate_script(_seq_program([step]), skip_redundant_check=True)


# The function of a process named as its program, or as the program
# followed by the suffix of a module method, would be a method of the
# module: the _document of the process would replace that of the module,
# and a second "<program>_program" stops the run
@pytest.mark.parametrize("name", ["prog", "prog_program", "prog_document", "prog_shared_dirs", "prog_program_type"])
def test_a_process_named_as_a_method_of_the_module_is_refused(name):
    process = _make_process([]).model_copy(update={"name": name})
    with pytest.raises(ValueError, match="rename the process or the program"):
        generate_script(_seq_program([], [process]), skip_redundant_check=True)


def test_a_sequential_process_named_as_a_method_of_the_module_is_refused():
    step = SeqProcess(id="s", name="prog_program")
    with pytest.raises(ValueError, match='Sequential process "prog_program" is named as the method "_program"'):
        generate_script(_seq_program([step]), skip_redundant_check=True)


def test_a_process_whose_name_only_starts_with_the_program_name_is_written():
    process = _make_process([]).model_copy(update={"name": "prog_step"})
    assert 'debasher::add_debasher_process "prog_step"' in generate_script(_seq_program([], [process]), skip_redundant_check=True)


def test_a_resident_program_with_a_sequential_process_is_refused():
    step = SeqProcess(id="s", name="step")
    with pytest.raises(ValueError, match="resident program"):
        generate_script(_seq_program([step], programType="resident"), skip_redundant_check=True)


def test_an_intact_group_adds_its_sequential_processes_with_its_add_debasher_program():
    group = GroupSource(programName="other", groupId="g", groupSize=2)
    process = _make_process([]).model_copy(update={"groupSource": group})
    step = SeqProcess(id="s", name="step", code="step()\n{\n    :\n}", groupSource=group)
    script = generate_script(_seq_program([step], [process]), skip_redundant_check=True)

    assert script.count('debasher::add_debasher_program "other"') == 1
    assert "add_debasher_seq_process" not in script
    assert 'add_debasher_process "count"' not in script


def test_an_intact_group_loads_no_module_of_its_own():
    # The load of its module is in the preamble, which "Add program" writes
    # it into; the module is written as the preamble says, and no more
    group = GroupSource(programName="other", groupId="g", groupSize=2)
    process = _make_process([]).model_copy(update={"groupSource": group})
    step = SeqProcess(id="s", name="step", code="step()\n{\n    :\n}", groupSource=group)
    script = generate_script(_seq_program([step], [process]), skip_redundant_check=True)

    assert 'debasher::add_debasher_program "other"' in script
    assert "load_debasher_module" not in script


_DEBASHER_EXEC = paths.find_bin_tool("debasher_exec")


@pytest.mark.skipif(_DEBASHER_EXEC is None, reason="debasher_exec not installed: run make install")
def test_the_engine_runs_the_program_of_an_intact_group(tmp_path):
    counter = _make_process([]).model_copy(update={"code": "count()\n{\n    echo counted\n}"})
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    other = _seq_program([], [counter], id="other", name="other")
    (other_dir / "other.sh").write_text(generate_script(other, skip_redundant_check=True))

    group = GroupSource(programName="other", groupId="g", groupSize=1)
    # The preamble loads the module of the group, as "Add program" writes it
    prog = _seq_program([], [counter.model_copy(update={"groupSource": group})]).model_copy(
        update={"preamble": 'load_debasher_module "other"'}
    )
    pfile = tmp_path / "prog.sh"
    pfile.write_text(generate_script(prog, skip_redundant_check=True))

    result = subprocess.run(
        [str(_DEBASHER_EXEC), "--pfile", str(pfile), "--outdir", str(tmp_path / "out"),
         "--sched", "BUILTIN", "--validate"],
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "DEBASHER_MOD_DIR": str(other_dir)},
    )

    assert result.returncode == 0, result.stderr[-2000:]
    assert "PROCESS: count ; STATUS: TO-DO" in result.stderr


def test_a_group_missing_its_sequential_process_is_generated_member_by_member():
    group = GroupSource(programName="other", groupId="g", groupSize=2)
    process = _make_process([]).model_copy(update={"groupSource": group})
    script = generate_script(_seq_program([], [process]), skip_redundant_check=True)

    assert "add_debasher_program" not in script
    assert 'debasher::add_debasher_process "count"' in script


def test_a_sequential_process_without_code_gets_a_stub_for_reading_environment_variables():
    step = SeqProcess(id="s", name="step")
    stubbed = _add_stubs_to_processes_without_code(_seq_program([step]))

    assert stubbed.seqProcesses[0].code == "step()\n{\n    :\n}"


# --- The code of an alias target -------------------------------------------

_INCREMENT = "increment()\n{\n    echo $(( $1 + 1 ))\n}"


def test_the_code_of_an_alias_is_never_written():
    # The engine builds the function of an alias from its target, which the
    # program or its preamble defines (import moves there a plain function
    # of the module that an alias runs)
    first = SeqProcess(id="a", name="add_one", code=_INCREMENT, additionalSpecs=SeqAdditionalSpecs(alias="increment"))
    script = generate_script(_seq_program([first]), skip_redundant_check=True)

    assert "increment()" not in script


def test_the_code_of_an_alias_is_not_written_when_the_target_is_a_process_of_the_program():
    target = _make_process([]).model_copy(update={"code": "count()\n{\n    :\n}"})
    alias = SeqProcess(id="a", name="alias", code="count()\n{\n    :\n}", additionalSpecs=SeqAdditionalSpecs(alias="count"))
    script = generate_script(_seq_program([alias], [target]), skip_redundant_check=True)

    assert script.count("count()") == 1


def test_the_code_of_an_alias_is_not_written_when_it_does_not_define_the_target():
    # As an alias created in the web UI, whose code is its own template
    alias = SeqProcess(
        id="a", name="add_one", code="add_one()\n{\n    :\n}", additionalSpecs=SeqAdditionalSpecs(alias="increment")
    )
    script = generate_script(_seq_program([alias]), skip_redundant_check=True)

    assert "add_one()" not in script
    assert "increment()" not in script


def test_the_code_of_an_external_alias_is_never_written():
    alias = SeqProcess(
        id="a", name="ext", code=_INCREMENT, additionalSpecs=SeqAdditionalSpecs(externalAlias="increment.sh")
    )
    script = generate_script(_seq_program([alias]), skip_redundant_check=True)

    assert "increment()" not in script


def _make_dir_option(direction, label, channel, value="", subpath=""):
    return ProgramOption(
        id="o1",
        label=label,
        direction=direction,
        dataType="string",
        description="",
        value=value,
        commandLine=False,
        channel=channel,
        subpath=subpath,
    )


def test_a_shared_directory_and_a_process_output_directory_are_written_with_their_subpath():
    shared = _make_dir_option("output", "-outd", "shared_dir", value="data", subpath="${task_idx}")
    plain_shared = _make_dir_option("input", "-ind", "shared_dir", value="data")
    outdir = _make_dir_option("output", "-outp", "process_outdir", subpath="${array[$task_idx]}")
    plain_outdir = _make_dir_option("output", "-outq", "process_outdir")
    process = _make_process([shared, plain_shared, outdir, plain_outdir])

    assert _write_option_definition_lines(process, shared, {}, {}) == [
        'debasher::define_opt_from_shared_dir "-outd" "data" optlist --subdir "${task_idx}" || return 1'
    ]
    assert _write_option_definition_lines(process, plain_shared, {}, {}) == [
        'debasher::define_opt_from_shared_dir "-ind" "data" optlist || return 1'
    ]
    assert _write_option_definition_lines(process, outdir, {}, {}) == [
        'debasher::define_opt_from_process_outdir "-outp" optlist --subdir "${array[$task_idx]}" || return 1'
    ]
    assert _write_option_definition_lines(process, plain_outdir, {}, {}) == [
        'debasher::define_opt_from_process_outdir "-outq" optlist || return 1'
    ]


def test_a_process_output_directory_on_an_input_is_refused():
    option = _make_dir_option("input", "-ind", "process_outdir")
    with pytest.raises(ValueError, match="only an output"):
        _write_option_definition_lines(_make_process([option]), option, {}, {})


def test_a_value_descriptor_on_an_option_not_labeled_as_an_output_is_refused():
    option = _make_dir_option("input", "-inv", "value_desc")
    with pytest.raises(ValueError, match='uses channel "value_desc", which only an output'):
        _write_option_definition_lines(_make_process([option]), option, {}, {})


def test_a_subpath_on_an_option_of_another_channel_is_refused():
    option = _make_dir_option("output", "-outf", "none", value="x", subpath="${task_idx}")
    with pytest.raises(ValueError, match="has a subpath"):
        _write_option_definition_lines(_make_process([option]), option, {}, {})


def test_an_output_taken_from_the_process_specifications_is_refused():
    option = _make_dir_option("output", "-outn", "none", value="cpus")
    option.fromProcessSpec = True
    with pytest.raises(ValueError, match="is an output"):
        _write_option_definition_lines(_make_process([option]), option, {}, {})


# --- The channel of a connected input --------------------------------------

from api.models import ProgramEdge  # noqa: E402


def _connected_program(target_channel, source_channel="fifo"):
    """counter writes -outf, on `source_channel`; reader reads it through
    -in, an input on `target_channel`."""
    counter = _make_process([
        ProgramOption(id="out", label="-outf", direction="output", dataType="int", channel=source_channel,
                      description="", value="nums" if source_channel != "none" else "${process_outdir}/n",
                      commandLine=False)
    ]).model_copy(update={"id": "c", "name": "counter"})
    reader = _make_process([
        ProgramOption(id="in", label="-in", direction="input", dataType="int", channel=target_channel,
                      description="", value="nums" if target_channel != "none" else "",
                      commandLine=False)
    ]).model_copy(update={"id": "r", "name": "reader"})
    edge = ProgramEdge(id="e", sourceProcessId="c", sourceOptionId="out", targetProcessId="r", targetOptionId="in")
    return _seq_program([], [counter, reader], sharedDirs=["nums"], edges=[edge])


def test_a_connected_input_reads_its_connection():
    script = generate_script(_connected_program("none"), skip_redundant_check=True)
    assert 'debasher::define_opt_from_proc_out "-in" "counter" "-outf" optlist' in script


@pytest.mark.parametrize("fields, reason", [
    ({"dataType": "None"}, "is a flag"),
    ({"commandLine": True, "mandatory": True}, "takes its value from the command line"),
    ({"commandLine": True, "mandatory": True, "taskShaping": True}, "takes its value from the command line"),
    ({"fromProcessSpec": True, "value": "cpus"}, "takes its value from the process specifications"),
])
def test_a_connection_into_an_input_that_takes_its_value_elsewhere_is_refused(fields, reason):
    # Written by its own rule, the input would lose its connection without
    # a word
    program = _connected_program("none", source_channel="none")
    reader_input = program.processes[1].options[0]
    for field, value in fields.items():
        setattr(reader_input, field, value)
    with pytest.raises(ValueError, match=f'"-in" on "reader" {reason}, so it can\'t be connected'):
        generate_script(program, skip_redundant_check=True)


def test_a_connection_into_an_input_of_a_manual_process_is_not_judged():
    # A manual process is written as its function is
    program = _connected_program("none", source_channel="none")
    program.processes[1].options[0].commandLine = True
    program.processes[1].optionsHandler = OptionsHandler(mode="manual", manualCode="reader_define_opts()\n{\n    :\n}")
    generate_script(program, skip_redundant_check=True)


@pytest.mark.parametrize("reader_mode, counter_mode, call", [
    ("array", "array", 'debasher::define_opt_from_proc_task_out "-in" "counter" "${task_idx}" "-outf" optlist'),
    ("generator", "array", 'debasher::define_opt_from_proc_task_out "-in" "counter" "${task_idx}" "-outf" optlist'),
    ("array", "generator", 'debasher::define_opt_from_proc_task_out "-in" "counter" "${task_idx}" "-outf" optlist'),
    ("array", "standard", 'debasher::define_opt_from_proc_out "-in" "counter" "-outf" optlist'),
    ("standard", "array", 'debasher::define_opt_from_proc_out "-in" "counter" "-outf" optlist'),
])
def test_a_reader_of_several_tasks_reads_a_source_of_several_tasks_task_by_task(reader_mode, counter_mode, call):
    # Any other reader reads the source as a whole
    program = _connected_program("none")
    reader = program.processes[1]
    reader.optionsHandler = OptionsHandler(mode=reader_mode)
    lines = _write_option_definition_lines(
        reader, reader.options[0], {"counter": counter_mode, "reader": reader_mode},
        {("r", "in"): [("counter", "-outf", counter_mode)]},
    )
    assert lines == [f"{call} || return 1"]


@pytest.mark.parametrize("target_channel, source_channel", [("fifo", "fifo"), ("shared_dir", "fifo")])
def test_a_connected_input_on_a_channel_of_its_own_reads_its_connection(target_channel, source_channel):
    # The edges are the one source of truth of what is connected: the
    # channel field of a connected input, which a program edited by hand
    # may hold, is never written
    script = generate_script(_connected_program(target_channel, source_channel), skip_redundant_check=True)
    assert 'debasher::define_opt_from_proc_out "-in" "counter" "-outf" optlist' in script
    assert 'define_fifo_opt "-in"' not in script
    assert 'define_opt_from_shared_dir "-in"' not in script


@pytest.mark.parametrize("target_channel", ["shared_dir", "none", "fifo"])
def test_a_connected_input_names_the_shared_directory_of_the_output_it_reads(target_channel):
    program = _connected_program(target_channel, "shared_dir")
    # Whatever directory the input names, with a subdirectory of its own
    reader_option = program.processes[1].options[0]
    reader_option.value = "other"
    reader_option.subpath = "3"
    script = generate_script(program, skip_redundant_check=True)
    assert 'debasher::define_opt_from_shared_dir "-in" "nums" optlist --subdir "3"' in script


# --- Fanout families counted by the tasks of another process ---------------


def _family_program(family_direction, partner_modes, count_source=False):
    """fam, a standard process, has a fanout family connected to one task
    option of each partner, in the mode given for it: an input family
    reads the first partner, an output family is read by every one."""
    is_input = family_direction == "input"
    options = [
        ProgramOption(id="fam", label="-ind-ith" if is_input else "-outf-ith", direction=family_direction,
                      dataType="string", description="", value="" if is_input else "part_${i}",
                      commandLine=False, countSourceOptionId="w" if count_source else None),
    ]
    if count_source:
        options.append(ProgramOption(id="w", label="-w", direction="input", dataType="int", description="",
                                     value="", commandLine=True, mandatory=True))
    fam = _make_process(options).model_copy(update={"id": "f", "name": "fam"})
    processes, edges = [fam], []
    for index, mode in enumerate(partner_modes):
        name = f"partner{index}"
        partner = _make_process([
            ProgramOption(id="t", label="-outf" if is_input else "-inf", direction="output" if is_input else "input",
                          dataType="string", description="", value="out_${task_idx}" if is_input else "",
                          commandLine=False)
        ]).model_copy(update={
            "id": name,
            "name": name,
            "optionsHandler": OptionsHandler(mode=mode, generatorSizeCode="echo 2", arrayCode="array=(a b)"),
        })
        processes.append(partner)
        if is_input:
            edges.append(ProgramEdge(id=f"e{index}", sourceProcessId=name, sourceOptionId="t",
                                     targetProcessId="f", targetOptionId="fam"))
        else:
            edges.append(ProgramEdge(id=f"e{index}", sourceProcessId="f", sourceOptionId="fam",
                                     targetProcessId=name, targetOptionId="t"))
        if is_input:
            break
    return _seq_program([], processes, edges=edges)


@pytest.mark.parametrize("second_mode", ["array", "standard"])
def test_an_input_family_with_two_connections_is_refused(second_mode):
    # Two "shared_dir" outputs of one directory pass the check of an input
    # with several connections; with a count source, the loop would read
    # the first and drop the other without a word
    program = _family_program("input", ["array"], count_source=True)
    second = program.processes[1].model_copy(update={"id": "second", "name": "second"})
    second.optionsHandler = second.optionsHandler.model_copy(update={"mode": second_mode})
    program.processes.append(second)
    program.edges.append(program.edges[0].model_copy(update={"id": "e9", "sourceProcessId": "second"}))
    for partner in program.processes[1:]:
        partner.options[0].channel, partner.options[0].value, partner.options[0].dataType = "shared_dir", "nums", "dir"
    program = program.model_copy(update={"sharedDirs": ["nums"]})

    with pytest.raises(ValueError, match=r'"-ind-ith" on "fam" is connected to 2 outputs .*: a family reads'):
        generate_script(program, skip_redundant_check=True)


def test_the_input_of_a_family_reads_each_task_of_a_shared_directory_output():
    # A shared directory is no channel for a family, which reads each task
    # of the process at the other end
    program = _family_program("input", ["array"])
    partner_output = program.processes[1].options[0]
    partner_output.channel, partner_output.value, partner_output.dataType = "shared_dir", "nums", "dir"
    program.processes[0].options[0].channel = "shared_dir"
    program.processes[0].options[0].value = "nums"
    script = generate_script(program.model_copy(update={"sharedDirs": ["nums"]}), skip_redundant_check=True)
    assert 'debasher::define_opt_from_proc_task_out "-ind${i}" "partner0" "${i}" "-outf" optlist' in script


@pytest.mark.parametrize("partner_mode", ["generator", "array"])
@pytest.mark.parametrize("family_direction, var", [("input", "n_ind"), ("output", "n_outf")])
def test_a_family_without_count_source_counts_the_tasks_of_the_process_at_its_other_end(
    family_direction, var, partner_mode
):
    script = generate_script(_family_program(family_direction, [partner_mode]), skip_redundant_check=True)

    assert f"    local {var}\n    {var}=$(debasher::get_process_num_tasks \"partner0\") || return 1\n" in script
    assert f"    for ((i=0; i<{var}; i++)); do\n" in script


@pytest.mark.parametrize(
    "family_direction, reason",
    [
        # An input family refuses the connection itself first
        ("input", r'connected to "partner0", which is in "manual" mode: a family reads the tasks'),
        ("output", r'"partner0", which is in "manual" mode and has no tasks to count'),
    ],
)
def test_a_family_without_count_source_connected_to_a_manual_process_is_refused(family_direction, reason):
    with pytest.raises(ValueError, match=reason):
        generate_script(_family_program(family_direction, ["manual"]), skip_redundant_check=True)


def test_a_reader_of_a_family_not_in_array_or_generator_mode_is_refused():
    # A family is read one member per task, which only a process of several
    # tasks has
    with pytest.raises(ValueError, match=r'"-inf" on "partner0" is connected to fanout family "-outf-ith" on "fam"'):
        generate_script(_family_program("output", ["standard"], count_source=True), skip_redundant_check=True)


def test_a_count_source_option_that_is_not_a_command_line_option_is_refused():
    # The count is read from the command line
    program = _family_program("output", ["generator"], count_source=True)
    count_source = program.processes[0].options[1]
    count_source.commandLine, count_source.mandatory = False, False

    with pytest.raises(ValueError, match=r'"-outf-ith" on "fam" counts its members with "-w", which is not a command line option'):
        generate_script(program, skip_redundant_check=True)


@pytest.mark.parametrize("family_direction", ["input", "output"])
def test_a_family_with_a_count_source_option_keeps_reading_it(family_direction):
    script = generate_script(
        _family_program(family_direction, ["generator"], count_source=True), skip_redundant_check=True
    )

    assert 'local count_w=$(debasher::read_opt_value_from_line "${cmdline}" "-w")' in script
    assert "get_process_num_tasks" not in script


def test_the_count_of_a_family_does_not_overwrite_a_variable_of_its_function():
    # A count source labeled "-i" would otherwise give the loop
    # "for ((i=0; i<i; i++))", which runs no time
    program = _family_program("output", ["generator"], count_source=True)
    program.processes[0].options[1].label = "-i"
    script = generate_script(program, skip_redundant_check=True)

    assert 'local count_i=$(debasher::read_opt_value_from_line "${cmdline}" "-i")' in script
    assert "    for ((i=0; i<count_i; i++)); do\n" in script


def test_an_output_family_without_count_source_nor_connection_is_refused():
    with pytest.raises(ValueError, match="has no count source option and no connection"):
        generate_script(_family_program("output", []), skip_redundant_check=True)


def test_an_output_family_without_count_source_read_by_two_processes_is_refused():
    with pytest.raises(ValueError, match=r"is read by several processes \(partner0, partner1\)"):
        generate_script(_family_program("output", ["generator", "generator"]), skip_redundant_check=True)


def _family_option(program):
    return program.processes[0].options[0]


def _connect_to_the_family(program):
    # An edge whose target is the output family of fam
    program.edges.append(ProgramEdge(id="into", sourceProcessId="partner0", sourceOptionId="t",
                                     targetProcessId="f", targetOptionId="fam"))


@pytest.mark.parametrize(
    "family_direction, change, reason",
    [
        ("output", lambda p: setattr(_family_option(p), "dataType", "None"), "can't be a flag"),
        ("output", lambda p: setattr(_family_option(p), "commandLine", True), "can't itself be command-line"),
        ("output", lambda p: setattr(_family_option(p), "fromProcessSpec", True), "can't be sourced from process spec"),
        ("output", lambda p: setattr(_family_option(p), "channel", "value_desc"), 'must use channel "none" or "fifo"'),
        ("output", lambda p: setattr(_family_option(p), "mirror", True), "can't be watched"),
        ("output", _connect_to_the_family, "can't be connected"),
        ("output", lambda p: setattr(_family_option(p), "subpath", "${i}"), "has a subpath"),
        # A connected input takes the channel of its connection, without a
        # subpath, so only an input that is not connected keeps them
        ("input", lambda p: (setattr(_family_option(p), "channel", "fifo"), p.edges.clear()), 'must use channel "none"'),
        ("input", lambda p: (setattr(_family_option(p), "subpath", "${i}"), p.edges.clear()), "has a subpath"),
        ("input", lambda p: p.edges.clear(), "must be connected"),
    ],
)
def test_a_fanout_family_that_its_loop_cannot_define_is_refused(family_direction, change, reason):
    program = _family_program(family_direction, ["generator"], count_source=True)
    change(program)

    with pytest.raises(ValueError, match=reason):
        generate_script(program, skip_redundant_check=True)


def test_a_family_whose_count_source_option_is_gone_is_refused_with_the_way_out():
    program = _family_program("input", ["generator"])
    program.processes[0].options[0].countSourceOptionId = "removed"

    with pytest.raises(ValueError, match="an option that the process does not have"):
        generate_script(program, skip_redundant_check=True)


# --- the process files that the module refers to ------------------------------


def _python_process(name="hello", **fields):
    defaults = dict(
        id=f"id-{name}",
        name=name,
        description="",
        position=Position(x=0, y=0),
        options=[],
        optionsHandler=OptionsHandler(mode="standard"),
        language="python",
        code="print('hi')",
        computationalSpecs=ComputationalSpecs(),
        additionalSpecs=AdditionalSpecs(force=False),
    )
    return ProgramProcess(**(defaults | fields))


def test_a_process_of_another_language_is_run_from_its_process_file():
    script = generate_script(_seq_program([], [_python_process()]), skip_redundant_check=True)

    assert '"ext_alias=hello.py"' in script
    assert "hello_heredoc_py()" not in script
    assert "print('hi')" not in script


def test_the_process_file_a_process_was_loaded_with_is_the_one_referred_to():
    process = _python_process(files=ProcessFiles(code="src/hello_world.py"))

    script = generate_script(_seq_program([], [process]), skip_redundant_check=True)

    assert '"ext_alias=src/hello_world.py"' in script


def test_a_bash_process_and_a_process_without_code_stay_as_they_are():
    bash = _make_process([])
    bash = bash.model_copy(update={"code": "count()\n{\n    :\n}"})
    nothing = _python_process("later", code="")

    script = generate_script(_seq_program([], [bash, nothing]), skip_redundant_check=True)

    assert "ext_alias" not in script
    assert "count()\n{\n    :\n}" in script


def test_a_process_with_an_alias_of_its_own_keeps_it():
    process = _python_process(additionalSpecs=AdditionalSpecs(force=False, externalAlias="./tools/hello.py"))

    script = generate_script(_seq_program([], [process]), skip_redundant_check=True)

    assert '"ext_alias=./tools/hello.py"' in script
    assert "ext_alias=hello.py" not in script


# --- Python function files, and the environments of a process as data ----------

from api.models import AdditionalMethods, CondaEnv  # noqa: E402


def _bash_process(name="worker", **fields):
    return _make_process([]).model_copy(update={"id": f"id-{name}", "name": name, "code": f"{name}()\n{{\n    :\n}}"} | fields)


def test_the_tasks_of_an_array_in_python_come_from_its_tasks_file():
    process = _bash_process(
        optionsHandler=OptionsHandler(mode="array", arrayCode="def tasks(run):\n    return [1]", language="python")
    )

    script = generate_script(_seq_program([], [process]), skip_redundant_check=True)

    assert (
        "    local array\n"
        '    debasher::tasks_from_file array "worker_tasks.py" "${cmdline}" "${process_name}" "${process_outdir}" || return 1\n'
        "\n"
        "    local task_idx\n"
    ) in script
    assert "def tasks" not in script


def test_the_number_of_tasks_of_a_generator_in_python_comes_from_its_tasks_file():
    process = _bash_process(
        optionsHandler=OptionsHandler(
            mode="generator", generatorSizeCode="def tasks(run):\n    return 2", language="python"
        ),
        files=ProcessFiles(tasks="py/worker.py"),
    )

    script = generate_script(_seq_program([], [process]), skip_redundant_check=True)

    assert (
        '    debasher::num_tasks_from_file "py/worker.py" "${cmdline}" "${process_name}" "${process_outdir}"\n}'
    ) in script


def test_a_skip_method_in_python_calls_its_skip_file():
    process = _bash_process(
        additionalMethods=AdditionalMethods(skipCode="def skip(task):\n    return False", skipLanguage="python")
    )

    script = generate_script(_seq_program([], [process]), skip_redundant_check=True)

    assert 'worker_skip()\n{\n    debasher::skip_from_file "worker" "worker_skip.py" "$@"\n}' in script


def test_the_conda_environments_and_docker_images_as_data_become_the_calls_that_declare_them():
    process = _bash_process(
        additionalMethods=AdditionalMethods(
            condaEnvs=[CondaEnv(name="py27", file="py27.yml"), CondaEnv(name="r4", file="r4.yml")],
            dockerImgs=["library/hello-world"],
        )
    )

    script = generate_script(_seq_program([], [process]), skip_redundant_check=True)

    assert (
        "worker_conda_envs()\n{\n"
        '    debasher::define_conda_env "py27" "py27.yml" || return 1\n'
        '    debasher::define_conda_env "r4" "r4.yml" || return 1\n}'
    ) in script
    assert 'worker_docker_imgs()\n{\n    debasher::pull_docker_img "library/hello-world" || return 1\n}' in script


@pytest.mark.parametrize(
    "fields, message",
    [
        (
            {"additionalMethods": AdditionalMethods(condaEnvs=[CondaEnv(name="a", file="a.yml")], condaEnvsCode=":")},
            "both as a list and as the body",
        ),
        (
            {"additionalMethods": AdditionalMethods(dockerImgs=["img"], dockerImgsCode=":")},
            "both as a list and as the body",
        ),
        ({"additionalMethods": AdditionalMethods(dockerImgs=['bad"img'])}, "cannot be written in the module"),
        (
            {"additionalMethods": AdditionalMethods(condaEnvs=[CondaEnv(name="$HOME", file="a.yml")])},
            "cannot be written in the module",
        ),
        (
            {
                "optionsHandler": OptionsHandler(mode="array", arrayCode="x", language="python"),
                "files": ProcessFiles(tasks="my tasks$.py"),
            },
            "cannot be written in the module",
        ),
        (
            {"optionsHandler": OptionsHandler(mode="manual", manualCode="worker_define_opts() { :; }", language="python")},
            "manual mode",
        ),
    ],
)
def test_what_cannot_be_written_as_a_call_of_the_engine_is_refused(fields, message):
    with pytest.raises(ValueError, match=message):
        generate_script(_seq_program([], [_bash_process(**fields)]), skip_redundant_check=True)


def test_a_refusal_says_what_to_change():
    both = _bash_process(additionalMethods=AdditionalMethods(dockerImgs=["img"], dockerImgsCode=":"))
    with pytest.raises(ValueError, match="empty dockerImgsCode or remove dockerImgs"):
        generate_script(_seq_program([], [both]), skip_redundant_check=True)

    manual = _bash_process(optionsHandler=OptionsHandler(mode="manual", manualCode=":", language="python"))
    with pytest.raises(ValueError, match="set optionsHandler.language to bash, or use the array or generator mode"):
        generate_script(_seq_program([], [manual]), skip_redundant_check=True)

    with pytest.raises(ValueError, match='put "partner0" in "array" or "generator" mode'):
        generate_script(_family_program("output", ["standard"], count_source=True), skip_redundant_check=True)

    watched = _family_program("output", ["generator"], count_source=True)
    watched.processes[0].options[0].channel, watched.processes[0].options[0].mirror = "fifo", True
    with pytest.raises(ValueError, match='Unmark "Watch FIFO"'):
        generate_script(watched, skip_redundant_check=True)

    not_cmdline = _family_program("output", ["generator"], count_source=True)
    not_cmdline.processes[0].options[1].commandLine = False
    not_cmdline.processes[0].options[1].mandatory = False
    with pytest.raises(ValueError, match='mark "-w" as command line, or choose another count source'):
        generate_script(not_cmdline, skip_redundant_check=True)


# --- The label of an option -------------------------------------------------


@pytest.mark.parametrize("label", ["in", "-1n", "---x", "- x", "-é"])
def test_a_label_that_the_engine_refuses_is_refused(label):
    # The engine takes "-" or "--" followed by an ASCII letter or an
    # underscore, and would fail the run when it loads the module
    program = _connected_program("none")
    program.processes[1].options[0].label = label
    with pytest.raises(ValueError, match="followed by an ASCII letter or an underscore"):
        generate_script(program, skip_redundant_check=True)


@pytest.mark.parametrize("label", [" -in", "-in "])
def test_a_label_with_spaces_around_it_is_refused(label):
    program = _connected_program("none")
    program.processes[1].options[0].label = label
    with pytest.raises(ValueError, match="no spaces around it"):
        generate_script(program, skip_redundant_check=True)


@pytest.mark.parametrize("label", ["-in", "--in", "-_in"])
def test_a_label_that_the_engine_takes_is_written(label):
    program = _connected_program("none")
    program.processes[1].options[0].label = label
    script = generate_script(program, skip_redundant_check=True)
    assert f'debasher::define_opt_from_proc_out "{label}" "counter" "-outf" optlist' in script


# --- An input with several connections ---------------------------------------


def _fed_program(first_channel, second_channel, second_directory="nums"):
    """counter and doubler write -outf, on the channels given; reader reads
    both through -in, as a program edited by hand may connect it."""
    program = _connected_program("none", first_channel)
    doubler = program.processes[0].model_copy(deep=True, update={"id": "d", "name": "doubler"})
    doubler.options[0].channel = second_channel
    doubler.options[0].value = second_directory if second_channel == "shared_dir" else "${process_outdir}/n"
    edge = ProgramEdge(id="e2", sourceProcessId="d", sourceOptionId="out", targetProcessId="r", targetOptionId="in")
    return program.model_copy(update={
        "processes": [*program.processes, doubler],
        "edges": [*program.edges, edge],
        "sharedDirs": ["nums", "other"],
    })


@pytest.mark.parametrize("first_channel, second_channel, second_directory", [
    ("none", "none", ""),
    ("fifo", "none", ""),
    # Two writers of a shared directory, one of which moved to another, or
    # left it
    ("shared_dir", "shared_dir", "other"),
    ("shared_dir", "none", ""),
])
def test_an_input_with_several_connections_is_refused(first_channel, second_channel, second_directory):
    # The engine could not tell which value the input takes
    program = _fed_program(first_channel, second_channel, second_directory)
    with pytest.raises(ValueError, match="is connected to 2 outputs .* Remove all its connections but one"):
        generate_script(program, skip_redundant_check=True)


def _read_twice_program(channel):
    """counter writes -outf, on the channel given; reader and other read it,
    each through -in."""
    program = _connected_program("none", channel)
    reader = next(process for process in program.processes if process.id == "r")
    other = reader.model_copy(deep=True, update={"id": "o", "name": "other"})
    edge = ProgramEdge(id="e2", sourceProcessId="c", sourceOptionId="out", targetProcessId="o", targetOptionId="in")
    return program.model_copy(update={"processes": [*program.processes, other], "edges": [*program.edges, edge]})


def test_a_fifo_with_two_readers_is_refused():
    with pytest.raises(ValueError, match='"-outf" of "counter" is a FIFO connected to 2 inputs .*"reader".*"other"'):
        generate_script(_read_twice_program("fifo"), skip_redundant_check=True)


def test_a_file_with_two_readers_is_written():
    script = generate_script(_read_twice_program("none"), skip_redundant_check=True)
    assert script.count('debasher::define_opt_from_proc_out "-in" "counter" "-outf"') == 2


@pytest.mark.parametrize("name", ["counter", "other"])
def test_an_end_of_a_fifo_in_manual_mode_is_left_to_the_engine(name):
    program = _read_twice_program("fifo")
    manual = next(process for process in program.processes if process.name == name)
    manual.optionsHandler = OptionsHandler(mode="manual", manualCode=":")
    generate_script(program, skip_redundant_check=True)


def test_an_input_fed_by_writers_of_the_same_shared_directory_reads_it():
    script = generate_script(_fed_program("shared_dir", "shared_dir"), skip_redundant_check=True)
    assert 'debasher::define_opt_from_shared_dir "-in" "nums" optlist || return 1' in script


def test_an_input_of_a_manual_process_may_have_several_connections():
    # Its function is written as it is, and may read the input from one
    # output or another; the edges only draw that
    program = _fed_program("none", "none")
    reader = program.processes[1]
    reader.optionsHandler = OptionsHandler(
        mode="manual",
        manualCode='debasher::define_opt_from_proc_out "-in" "counter" "-outf" optlist || return 1',
    )
    script = generate_script(program, skip_redundant_check=True)
    assert 'debasher::define_opt_from_proc_out "-in" "counter" "-outf" optlist' in script


def test_an_empty_preamble_asks_the_engine_about_no_process(monkeypatch):
    # Nothing can provide code then, and each question costs a run of
    # debasher_get_proc_info on every save
    def fail(*args, **kwargs):
        raise AssertionError("debasher_get_proc_info was asked")

    monkeypatch.setattr(script_generation, "_get_proc_info_code", fail)
    program = _seq_program([], [_bash_process()]).model_copy(update={"preamble": "  \n"})

    generate_script(program)


def test_the_module_holds_its_parts_in_the_order_of_its_layout():
    # The header, the preamble, the methods of the module, those of each
    # process, those of each sequential process and the program function,
    # in this order
    worker = _bash_process("worker", description="Works")
    step = SeqProcess(id="s", name="step", code="step()\n{\n    :\n}")
    program = _seq_program([step], [worker], preamble="MY_PREAMBLE=1", sharedDirs=["shd"],
                           description="Prog")

    script = generate_script(program, skip_redundant_check=True)

    marks = ["MY_PREAMBLE=1", "prog_document()", "prog_shared_dirs()", "worker_document()",
             "worker_explain_opts()", "worker_define_opts()", "worker()", "step()", "prog_program()"]
    positions = [script.index(f"\n{mark}") for mark in marks]
    assert positions == sorted(positions)
    assert script.splitlines()[0] == script_generation.SCRIPT_HEADER


def test_the_module_holds_nothing_of_what_only_the_program_keeps():
    # The environment variables, the execution options, the values of the
    # program options and the positions are the program's, not the module's
    worker = _bash_process("worker").model_copy(update={"position": Position(x=12345, y=67890)})
    program = _seq_program(
        [], [worker],
        envVars={"SENTINEL_VAR": "sentinel_value"},
        executionOptions=ExecutionOptions(scheduler="BUILTIN", dfltThrottle="98765"),
        programOptions={"-w": "sentinel_option_value"},
    )

    script = generate_script(program, skip_redundant_check=True)

    for sentinel in ("SENTINEL_VAR", "sentinel_value", "98765", "sentinel_option_value", "12345", "67890"):
        assert sentinel not in script



# --- Code that a loaded module already provides --------------------------

_GET_PROC_INFO = paths.find_libexec_tool("debasher_get_proc_info")

_LIBRARY = """\
libmod_document()
{
    debasher::document_module "library"
}

shout()
{
    # A comment of the library
    echo HI
}

helper()
{
    echo helping
}
"""


def _library_program(tmp_path, processes, mod_dir=None):
    """A program whose preamble loads libmod, a module written in
    tmp_path that defines shout and helper."""
    (tmp_path / "libmod.sh").write_text(_LIBRARY)
    return _seq_program([], processes, preamble='load_debasher_module "libmod"',
                        envVars={"DEBASHER_MOD_DIR": mod_dir if mod_dir is not None else str(tmp_path)})


@pytest.mark.skipif(_GET_PROC_INFO is None, reason="debasher_get_proc_info not built: run make")
def test_the_code_that_a_loaded_module_defines_identically_is_left_out(tmp_path):
    # Compared in its canonical form, so its own comments and layout do not
    # count
    shout = _bash_process("shout", code="shout() {\n  echo HI\n}")

    script = generate_script(_library_program(tmp_path, [shout]))

    assert "\nshout()" not in script
    assert 'debasher::add_debasher_process "shout"' in script


@pytest.mark.skipif(_GET_PROC_INFO is None, reason="debasher_get_proc_info not built: run make")
def test_the_code_that_a_loaded_module_defines_otherwise_is_written(tmp_path):
    # In the module, the code of the process, loaded after the preamble, is
    # the one that runs
    shout = _bash_process("shout", code="shout()\n{\n    echo LOUDER\n}")

    script = generate_script(_library_program(tmp_path, [shout]))

    assert "echo LOUDER" in script


@pytest.mark.skipif(_GET_PROC_INFO is None, reason="debasher_get_proc_info not built: run make")
def test_the_code_is_written_when_the_query_fails(tmp_path):
    # The check can only save a duplicate, never lose code: a preamble that
    # does not load leaves every process its code
    shout = _bash_process("shout", code="shout() {\n  echo HI\n}")

    script = generate_script(_library_program(tmp_path, [shout], mod_dir=str(tmp_path / "nowhere")))

    assert "\nshout()" in script


# Slurm takes whole numbers, and the built-in scheduler compares them with
# the integer arithmetic of Bash: the model refuses a value that a run would
@pytest.mark.parametrize("specs", [dict(cpus=0.5), dict(mem=0), dict(cpus=-1)])
def test_the_model_takes_cpus_and_mem_as_positive_whole_numbers(specs):
    import pydantic

    for specs_class in (ComputationalSpecs, SeqComputationalSpecs):
        with pytest.raises(pydantic.ValidationError):
            specs_class(**specs)
    assert ComputationalSpecs(cpus=4, mem=512).cpus == 4


def test_the_frontend_gives_the_header_of_an_options_handler_as_generated():
    """The code prompt and the editor of an options handler show the lines
    that script generation writes before its code, from a copy in the
    frontend: the arguments that the engine calls the function with."""
    source = (
        Path(__file__).resolve().parents[2] / "frontend" / "src" / "models" / "optionsHandlerPrompt.ts"
    ).read_text()
    match = re.search(r"export const OPTIONS_HANDLER_HEADER = \[(.*?)\];", source, re.S)
    assert match, "OPTIONS_HANDLER_HEADER not found in optionsHandlerPrompt.ts"
    frontend = re.findall(r'"([^"]*)"', match.group(1))
    generated = [line.strip() for line in _write_define_opts_func_header() if re.match(r"\s*local \w+=\$\d+$", line)]
    assert frontend == generated


# --- Code that a loaded module already provides ----------------------------

_WORK = 'work()\n{\n    echo "${LIMIT}"\n}\n'
_WORK_WITH_TRAP = 'work()\n{\n    trap "cleanup" EXIT\n}\n'
_CLEANUP = "cleanup()\n{\n    echo a\n}\n"


def _is_provided(tmp_path, module_code, own_code):
    """Takes a directory, the code of a module and that of the process "work";
    returns whether the module, loaded by a preamble, provides the process."""
    (tmp_path / "lib_mod.sh").write_text(module_code)
    preamble = 'debasher::load_debasher_module "lib_mod"\n'
    return script_generation.is_provided_by_preamble("work", "bash", own_code, preamble, str(tmp_path))


@pytest.mark.parametrize("module_code, own_code", [
    (_WORK, "# a comment\n\nwork() {\n  # another\n  echo \"${LIMIT}\"\n}\n"),
    (_CLEANUP + _WORK_WITH_TRAP, _CLEANUP + _WORK_WITH_TRAP),
])
def test_code_identical_to_that_of_a_loaded_module_is_provided(tmp_path, module_code, own_code):
    assert _is_provided(tmp_path, module_code, own_code)


@pytest.mark.parametrize("module_code, own_code", [
    (_WORK, _WORK.replace("echo", "printf")),
    # A statement out of every function, before or after them
    (_WORK, "LIMIT=5\n" + _WORK),
    (_WORK, _WORK + "LIMIT=5\n"),
    # A helper that the engine does not see called
    (_CLEANUP + _WORK_WITH_TRAP, _CLEANUP.replace("echo a", "echo b") + _WORK_WITH_TRAP),
    (_WORK_WITH_TRAP, _CLEANUP + _WORK_WITH_TRAP),
])
def test_code_with_anything_that_the_loaded_module_lacks_is_not_provided(tmp_path, module_code, own_code):
    assert not _is_provided(tmp_path, module_code, own_code)


def test_code_that_is_not_provided_is_written_in_the_module(tmp_path):
    (tmp_path / "lib_mod.sh").write_text(_WORK)
    process = _bash_process().model_copy(update={"name": "work", "code": "LIMIT=5\n" + _WORK})
    program = _seq_program([], [process]).model_copy(update={
        "preamble": 'debasher::load_debasher_module "lib_mod"\n', "envVars": {"DEBASHER_MOD_DIR": str(tmp_path)},
    })

    assert "LIMIT=5\nwork()" in generate_script(program)


@pytest.mark.parametrize("code, names", [
    (_CLEANUP + "\n# a comment\n" + _WORK, ["cleanup", "work"]),
    ("function f { echo; }\ng() ( echo )\na.b() { :; }", ["f", "g", "a.b"]),
    ("f()\n{\n    cat <<EOF\n}\n  x\nEOF\n}\n", ["f"]),
    ("f() { :; }\nf\n", None),
    ("f() { :; }; X=1", None),
    # More than a function on the line of its closing brace
    ("f() { :; } && X=1", None),
    ("f() { :; } | cat", None),
    ("f() { :; } &", None),
    # A brace that closes nothing
    ("f() { :; }\n}\nX=1\n{\n:", None),
    ("f() {", None),
])
def test_the_functions_of_a_code_are_listed_only_when_it_holds_nothing_else(code, names):
    assert script_generation._list_functions_if_alone(code) == names


@pytest.mark.parametrize("code", ["touch {ran}\n" + _WORK.replace("{", "{{").replace("}", "}}"), ":\n}}\ntouch {ran}\n{{\n:"])
def test_listing_the_functions_of_a_code_does_not_run_it(tmp_path, code):
    script_generation._list_functions_if_alone(code.format(ran=tmp_path / "ran"))

    assert not (tmp_path / "ran").exists()


# --- The numbers of the specifications -------------------------------------


@pytest.mark.parametrize("field, value, written", [
    ("cpus", 4, "4"),
    ("mem", 1048576, "1048576"),
    ("max_concurrent_runs", 1000000, "1000000"),
    ("startup_timeout_s", 30.0, "30"),
    ("startup_timeout_s", 0.5, "0.5"),
    ("startup_timeout_s", 0.00001, "0.00001"),
    ("input_log_max_mb", 123456.7, "123456.7"),
])
def test_a_number_of_the_specifications_is_written_whole_and_in_digits(field, value, written):
    # The engine takes no exponent
    specs = script_generation.ComputationalSpecs(**{field: value})
    assert script_generation._format_computational_specs(specs) == f"{field}={written}"
