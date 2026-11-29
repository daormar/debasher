import re
import tempfile
from pathlib import Path

from .debasher_constants import (
    DEFAULT_PROCESS_CPUS,
    DEFAULT_PROCESS_MEM,
    DEFAULT_PROCESS_TIME,
    MODULE_DOCUMENT_SUFFIX,
    MODULE_PROGRAM_SUFFIX,
    MODULE_PROGRAM_TYPE_SUFFIX,
    MODULE_SHARED_DIRS_SUFFIX,
    RESERVED_MODULE_METHOD_SUFFIXES,
    PROCESS_METHOD_DOCUMENT_SUFFIX,
    PROCESS_METHOD_EXPLAIN_OPTS_SUFFIX,
    PROCESS_METHOD_EXPLAIN_TASK_SHAPING_OPTS_SUFFIX,
    PROCESS_METHOD_IDENTIFY_CMDLINE_OPTS_SUFFIX,
    PROCESS_METHOD_DEFINE_OPTS_SUFFIX,
    PROCESS_METHOD_GENERATE_OPTS_SIZE_SUFFIX,
    PROCESS_METHOD_GENERATE_OPTS_SUFFIX,
    PROCESS_METHOD_EXEC_SUFFIX,
    PROCESS_METHOD_RESET_OUTFILES_SUFFIX,
    PROCESS_METHOD_POST_SUFFIX,
    PROCESS_METHOD_SKIP_SUFFIX,
    PROCESS_METHOD_CONDA_ENVS_SUFFIX,
    PROCESS_METHOD_DOCKER_IMGS_SUFFIX,
    TASK_IDX_VAR,
)
from .doc_mod import parse_all_envvars_markdown, run_doc_mod, run_get_proc_info
from .markdown_parsing import parse_proc_info_markdown
from .models import ComputationalSpecs, AdditionalSpecs, Program, ProgramOption, SeqAdditionalSpecs, SeqComputationalSpecs
from .process_names import find_option_label_problem
from .resident_generation import resident_program_for_generation
from .topology import code_file_path, method_file_path, tasks_file_path, write_code_files

INDENT_WIDTH = 4
INDENT = " " * INDENT_WIDTH


def _indent_block(text: str, indent: str) -> str:
    """Prefixes every non-blank line of `text` with `indent`, preserving its own relative indentation."""
    return "\n".join(indent + line if line else line for line in text.splitlines())
SCRIPT_HEADER = "# AUTOMATICALLY GENERATED DEBASHER SCRIPT"

def _fill_default_specs(specs: ComputationalSpecs) -> ComputationalSpecs:
    """The computational specifications of a process with the default of
    each of cpus, mem and time that it does not give, which the engine
    requires of a process; a sequential process keeps its own, all of them
    optional."""
    return specs.model_copy(
        update={
            "cpus": DEFAULT_PROCESS_CPUS if specs.cpus is None else specs.cpus,
            "mem": DEFAULT_PROCESS_MEM if specs.mem is None else specs.mem,
            "time": specs.time or DEFAULT_PROCESS_TIME,
        }
    )


def _format_computational_specs(specs: ComputationalSpecs | SeqComputationalSpecs) -> str:
    parts = []
    if specs.cpus is not None:
        parts.append(f"cpus={specs.cpus:g}")
    if specs.mem is not None:
        parts.append(f"mem={specs.mem:g}")
    if specs.time is not None:
        parts.append(f"time={specs.time}")
    # The specifications that the nodes of a resident program read, under
    # the names of the engine (see "Computational specifications of a
    # resident process" in doc/design_doc_resident.md), none of them set for a general program
    # and none held by the specifications of a sequential process.
    for name in RESIDENT_COMP_SPEC_NAMES:
        value = getattr(specs, name, None)
        if value is None:
            continue
        if isinstance(value, bool):
            # The engine reads yes or no (see debasher::_check_resident_comp_spec_values)
            parts.append(f"{name}={'yes' if value else 'no'}")
        else:
            parts.append(f"{name}={value:g}" if isinstance(value, (int, float)) else f"{name}={value}")
    return " ".join(parts)


# The computational specifications that only a node of a resident program
# reads, under the names of the engine, which the Python SDK takes by the
# same names.
RESIDENT_COMP_SPEC_NAMES = (
    "input_log_max_mb",
    "out_backlog_max_mb",
    "out_backlog_fail_mb",
    "gil_switch_interval_ms",
    "inbound_queue_max_mb",
    "startup_timeout_s",
    "max_concurrent_runs",
    "batch_sched",
    "batch_conda_support",
    "batch_docker_support",
    "heartbeat_timeout_s",
)


def _format_alias_opt_map(specs: AdditionalSpecs) -> str | None:
    if not specs.aliasOptMap:
        return None
    return ",".join(f"{m.fromLabel}:{m.toLabel}" for m in specs.aliasOptMap)


def _format_additional_specs(specs: AdditionalSpecs | SeqAdditionalSpecs) -> str:
    parts = []
    # A sequential process has neither "force" nor "processdeps"
    if getattr(specs, "force", False):
        # The engine only recognizes "force=yes" (see
        # debasher::_extract_force_from_process_spec /
        # _define_forced_rerun_processes in
        # engine/debasher_lib_sched_rerun.sh, which checks
        # `[ ${process_forced} = "yes" ]`), a bare "forced" token would
        # never match.
        parts.append("force=yes")
    processdeps = getattr(specs, "processdeps", None)
    if processdeps:
        parts.append(f"processdeps={processdeps}")
    if specs.alias:
        parts.append(f"alias={specs.alias}")
        # The engine's own attribute key is "alias_opt_map" (see
        # debasher::_add_debasher_alias_process / add_debasher_process
        # in engine/debasher_lib_programs.sh), only valid alongside
        # "alias" or "ext_alias". "alias" wins when both are somehow
        # set (see debasher::add_debasher_process's own precedence), so
        # it claims the map first.
        alias_opt_map = _format_alias_opt_map(specs)
        if alias_opt_map:
            parts.append(f"alias_opt_map={alias_opt_map}")
    if specs.externalAlias:
        # The engine's own attribute key is "ext_alias" (see
        # debasher::_extract_ext_alias_from_process_spec /
        # add_debasher_process in engine/debasher_lib_programs.sh);
        # "externalAlias" is only this app's field name for it.
        parts.append(f"ext_alias={specs.externalAlias}")
        if not specs.alias:
            alias_opt_map = _format_alias_opt_map(specs)
            if alias_opt_map:
                parts.append(f"alias_opt_map={alias_opt_map}")
    # Only a sequential process has "sched"
    sched = getattr(specs, "sched", None)
    if sched:
        parts.append(f"sched={sched}")
    # The engine's extract_attr_from_process_additional_specs (unlike
    # its comp-specs counterpart) always splits on ";", with no
    # legacy-space fallback, so joining with anything else here would
    # silently break extraction of every attribute after the first.
    return ";".join(parts)


# Characters that keep a special meaning inside a double-quoted Bash
# string: escaping them makes the string stand for exactly its text.
_DOUBLE_QUOTED_SPECIAL_CHARS = ("\\", '"', "$", "`")


# Descriptions are text, so their callers escape them: a description
# written as it is would be expanded (a "$" or a pair of backquotes in it
# would change it, or run a command, when the module is loaded), and one
# with a double quote would break the module. Option values are not
# escaped: they are Bash words on purpose (see _write_option_definition_lines).
def _quote_text(text: str) -> str:
    """Takes a text; returns it escaped for use inside a double-quoted Bash
    string, which then stands for exactly that text, never expanded or
    run."""
    for char in _DOUBLE_QUOTED_SPECIAL_CHARS:
        text = text.replace(char, "\\" + char)
    return text


def _add_preamble(preamble):
    if preamble:
        return [preamble]
    else:
        return []


def _add_document_module_func(name, description):
    lines = [f"{name}{MODULE_DOCUMENT_SUFFIX}()", "{"]
    if description:
        lines.append(f'{INDENT}debasher::document_module "{_quote_text(description)}"')
    else:
        lines.append(INDENT + ":")
    lines.append("}")
    return lines


def _add_program_type_func(name, durability):
    """The module-level function that makes a module a resident program; a
    general program writes none, since a module without one is general. The
    durability mode goes as the second argument only when it is not the
    default, so that a durable program is declared as it always was."""
    mode = ' "non-durable"' if durability == "non-durable" else ""
    return [f"{name}{MODULE_PROGRAM_TYPE_SUFFIX}()", "{", f'{INDENT}debasher::program_type "resident"{mode}', "}"]


def _get_fifo_tag_flag(option) -> str:
    """The fifo tag of a resident program, written as the last argument of
    define_fifo_opt, where a general program writes --mirror."""
    return f" --{option.fifoTag}" if option.fifoTag else ""


def _add_shared_dirs_func(name, shared_dirs):
    lines = [f"{name}{MODULE_SHARED_DIRS_SUFFIX}()", "{"]
    if shared_dirs:
        for shared_dir in shared_dirs:
            lines.append(f'{INDENT}debasher::define_shared_dir "{shared_dir}"')
    else:
        lines.append(INDENT + ":")
    lines.append("}")
    return lines


def _add_document_proc_func(process):
    lines = [f"{process.name}{PROCESS_METHOD_DOCUMENT_SUFFIX}()", "{"]
    if process.description:
        lines.append(f'{INDENT}debasher::document_process "{_quote_text(process.description)}"')
    else:
        lines.append(INDENT + ":")
    lines.append("}")
    return lines


def _list_task_options(process):
    """The options that the tasks of the process receive: all but its task
    shaping options."""
    return [option for option in process.options if not option.taskShaping]


def _add_explain_opts_func(process):
    """Takes a process; returns the lines of its _explain_opts, which
    explains each option that a task receives, or does nothing."""
    lines = [f"{process.name}{PROCESS_METHOD_EXPLAIN_OPTS_SUFFIX}()", "{"]
    task_options = _list_task_options(process)
    if task_options:
        for option in task_options:
            if option.dataType == "None":
                lines.append(f'{INDENT}debasher::explain_flag "{option.label}" "{_quote_text(option.description)}"')
            else:
                # The data type between angle brackets ("<int>"), as the
                # modules of data/programs write it; the option channel is
                # not said here
                lines.append(f'{INDENT}debasher::explain_opt "{option.label}" "<{option.dataType}>" "{_quote_text(option.description)}"')
    else:
        lines.append(INDENT + ":")
    lines.append("}")
    return lines


def _refuse_bad_task_shaping_option(process, option) -> None:
    """
    Refuses a task shaping option that the engine would not take as one:
    it is a mandatory command line option with a value, which no
    connection, option channel or process specification can give, and
    which is not a fanout family.
    """
    if not (option.commandLine and option.mandatory):
        raise ValueError(
            f'Task shaping option "{option.label}" on "{process.name}" must be a '
            "mandatory command-line option."
        )
    if option.dataType == "None":
        raise ValueError(f'Task shaping option "{option.label}" on "{process.name}" can\'t be a flag.')
    if option.direction == "output":
        raise ValueError(f'Task shaping option "{option.label}" on "{process.name}" can\'t be an output.')
    if option.channel != "none" or option.fromProcessSpec:
        raise ValueError(
            f'Task shaping option "{option.label}" on "{process.name}" takes its value '
            "from the command line only."
        )
    if process.optionsHandler.mode == "standard" and _is_fanout_label(option.label):
        raise ValueError(f'Task shaping option "{option.label}" on "{process.name}" can\'t be a fanout family.')


def _add_explain_task_shaping_opts_func(process):
    """The method that declares the task shaping options of the process, or
    nothing when it has none."""
    shaping_options = [option for option in process.options if option.taskShaping]
    if not shaping_options:
        return []
    lines = [f"{process.name}{PROCESS_METHOD_EXPLAIN_TASK_SHAPING_OPTS_SUFFIX}()", "{"]
    for option in shaping_options:
        _refuse_bad_task_shaping_option(process, option)
        lines.append(f'{INDENT}debasher::explain_task_shaping_opt "{option.label}" "<{option.dataType}>" "{_quote_text(option.description)}"')
    lines.append("}")
    return lines


def _add_identify_cmdline_opts_func(process):
    # A task shaping option is a command line option already, and the
    # engine refuses a mark on it
    lines = [f"{process.name}{PROCESS_METHOD_IDENTIFY_CMDLINE_OPTS_SUFFIX}()", "{"]
    task_options = _list_task_options(process)
    if task_options:
        cmdline_option_found = False
        for option in task_options:
            if option.commandLine:
                if option.mandatory:
                    lines.append(f'{INDENT}debasher::opt_is_cmdline "{option.label}"')
                else:
                    lines.append(f'{INDENT}debasher::opt_is_non_mandatory_cmdline "{option.label}"')
                cmdline_option_found = True
        if not cmdline_option_found:
            lines.append(INDENT + ":")
    else:
        lines.append(INDENT + ":")
    lines.append("}")
    return lines


def _write_define_opts_func_header():
    """Returns the fixed lines that open an option definition function: the
    arguments that the engine calls it with, and the empty option list."""
    lines = []
    lines.append(INDENT + "# Initialize variables")
    lines.append(INDENT + "local cmdline=$1")
    lines.append(INDENT + "local process_spec=$2")
    lines.append(INDENT + "local process_name=$3")
    lines.append(INDENT + "local process_outdir=$4")
    lines.append(INDENT + "local optlist=\"\"")
    return lines


def _write_generate_opts_func_header():
    """Returns the fixed lines that open a _generate_opts: those of an
    option definition function, and the index of the task."""
    # The engine calls _generate_opts with the index of the task as a fifth
    # argument (see debasher_lib_processes.sh)
    lines = _write_define_opts_func_header()
    lines.insert(-1, INDENT + f"local {TASK_IDX_VAR}=$5")
    return lines


def _write_define_opts_func_foot():
    """Returns the fixed line that ends an option definition function, which
    saves the list as the options of its task."""
    lines = []
    lines.append(INDENT + "save_opt_list optlist")
    return lines


# The connections into one option: (source process name, source option
# label, source process mode) for each edge that targets it.
Connections = list[tuple[str, str, str]]


def _get_connected_input_channel(process, option, source_option) -> str:
    """Takes a connected input, its process and the output it reads; returns
    the option channel that the connection gives the input: "shared_dir"
    when the output names a shared directory, "none" otherwise. The frontend
    keeps the same rule (getConnectedInputChannel)."""
    # The input of a fanout family reads each task of the process at the
    # other end (define_opt_from_proc_task_out), whatever that writes
    is_fanout = process.optionsHandler.mode == "standard" and _is_fanout_label(option.label)
    return "shared_dir" if source_option.channel == "shared_dir" and not is_fanout else "none"


def _map_options_by_key(program: Program) -> dict[tuple[str, str], ProgramOption]:
    """Takes a program; returns its options by (process id, option id)."""
    options = {}
    for process in program.processes:
        for option in process.options:
            options[(process.id, option.id)] = option
    return options


def _group_sources_by_input(program: Program) -> dict[tuple[str, str], list[tuple[str, str]]]:
    """Takes a program; returns, by input as (process id, option id), the
    outputs connected to it, as (process id, option id), leaving out the
    inputs of the processes in "manual" mode."""
    options = _map_options_by_key(program)
    # A manual process is written as its function is, which may read an
    # input from one output or another; its edges only draw that
    manual = {process.id for process in program.processes if process.optionsHandler.mode == "manual"}
    sources_by_input: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for edge in program.edges:
        source = (edge.sourceProcessId, edge.sourceOptionId)
        target = (edge.targetProcessId, edge.targetOptionId)
        if edge.targetProcessId not in manual and source in options and target in options:
            sources_by_input.setdefault(target, []).append(source)
    return sources_by_input


def _is_one_shared_dir(sources: list, options: dict) -> bool:
    """Takes outputs, as (process id, option id), and the options by that
    key; returns whether every one is a "shared_dir" output of the same
    directory."""
    return all(options[source].channel == "shared_dir" for source in sources) and (
        len({options[source].value for source in sources}) == 1
    )


def _refuse_inputs_with_several_connections(program: Program) -> None:
    """
    Takes a program; returns nothing. Raises ValueError for an input with
    more than one connection whose sources are not all outputs that name
    the same shared directory: the engine could not tell which value the
    input takes, and would refuse values that differ only when it runs.
    """
    options = _map_options_by_key(program)
    for target, sources in _group_sources_by_input(program).items():
        if len(sources) < 2 or _is_one_shared_dir(sources, options):
            continue
        # The names, for the message only
        processes = {process.id: process.name for process in program.processes}
        names = {key: f'"{options[key].label}" of "{processes[key[0]]}"' for key in [target, *sources]}
        listed = ", ".join(names[source] for source in sources)
        raise ValueError(
            f"Option {names[target]} is connected to {len(sources)} outputs ({listed}): an input "
            'takes one connection, except from "shared_dir" outputs that name the same directory. '
            "Remove all its connections but one."
        )


def _refuse_connected_inputs_with_value_elsewhere(program: Program) -> None:
    """
    Takes a program; returns nothing. Raises ValueError for a connection
    into an input that takes its value from elsewhere: a flag, a command
    line option (a task shaping option is one) or an option taken from the
    process specifications, of a process not in "manual" mode.
    """
    # The options are written by the first rule that applies, and those of
    # a flag, a command line option and the specifications come before the
    # connection, which would be left out of the module without a word. The
    # editor never draws such an edge (takesValueElsewhere in isValidEdge)
    processes = {process.id: process for process in program.processes}
    for edge in program.edges:
        process = processes.get(edge.targetProcessId)
        if process is None or process.optionsHandler.mode == "manual":
            continue
        option = next((o for o in process.options if o.id == edge.targetOptionId), None)
        if option is None:
            continue
        if option.dataType == "None":
            source, way_out = "is a flag", "make it an option with a value"
        elif option.commandLine:
            source, way_out = "takes its value from the command line", 'unmark "command line"'
        elif option.fromProcessSpec:
            source, way_out = "takes its value from the process specifications", 'unmark "from process spec"'
        else:
            continue
        raise ValueError(
            f'Option "{option.label}" on "{process.name}" {source}, so it can\'t be connected: '
            f"remove the connection or {way_out}."
        )


def _normalize_connected_inputs(program: Program) -> Program:
    """
    Takes a program; returns a copy with every connected input on the
    option channel that its connection gives it: on "shared_dir", with the
    directory of the output it reads and its own subpath, or on "none",
    without a fifo tag, a mirror or a subpath. The edges are the one source
    of truth about what is connected, so the channel field of a connected
    input, which a program edited by hand may hold, is never written.
    """
    options = {}
    for process in program.processes:
        for option in process.options:
            options[(process.id, option.id)] = option
    # The output that each connected input reads; several edges into one
    # input all name the same shared directory
    sources = {}
    for edge in program.edges:
        source = options.get((edge.sourceProcessId, edge.sourceOptionId))
        if source is not None and (edge.targetProcessId, edge.targetOptionId) in options:
            sources.setdefault((edge.targetProcessId, edge.targetOptionId), source)

    processes = []
    for process in program.processes:
        normalized = []
        for option in process.options:
            source = sources.get((process.id, option.id))
            if source is None:
                normalized.append(option)
            elif _get_connected_input_channel(process, option, source) == "shared_dir":
                normalized.append(option.model_copy(update={
                    "channel": "shared_dir", "value": source.value, "fifoTag": None, "mirror": False,
                }))
            else:
                normalized.append(option.model_copy(update={
                    "channel": "none", "fifoTag": None, "mirror": False, "subpath": "",
                }))
        processes.append(process.model_copy(update={"options": normalized}))
    return program.model_copy(update={"processes": processes})


def _map_connections_by_option(program: Program) -> dict[tuple[str, str], Connections]:
    """
    Maps a target option, as (process id, option id), to the edges
    connected to it, as (source process name, source option label, source
    process mode) triples. The edges are the one source of truth about what
    is connected: an option is connected when it has an entry here, whatever
    its value holds (the "[proc;opt]" connection sentinel that the frontend
    derives from the edges is only shown and saved). A non-command-line,
    non-fanout input may have more than one entry (fan-in, see isValidEdge
    in the frontend); every other option has at most one, or none.
    """
    processes_by_id = {process.id: process for process in program.processes}
    result: dict[str, list[tuple[str, str, str]]] = {}

    for edge in program.edges:
        source_process = processes_by_id.get(edge.sourceProcessId)
        if source_process is None:
            continue
        source_option = next(
            (option for option in source_process.options if option.id == edge.sourceOptionId),
            None,
        )
        if source_option is None:
            continue
        result.setdefault((edge.targetProcessId, edge.targetOptionId), []).append(
            (source_process.name, source_option.label, source_process.optionsHandler.mode)
        )

    return result


# The processes that read one output: (target process name, target
# process mode) for each edge that leaves it.
Readers = list[tuple[str, str]]


def _map_readers_by_option(program: Program) -> dict[tuple[str, str], Readers]:
    """
    Maps a source option, as (process id, option id), to the processes
    that its edges reach. Only a fanout family without a count source
    option reads it (see _find_fanout_count_process): its count is then the
    number of tasks of the process that reads it.
    """
    processes_by_id = {process.id: process for process in program.processes}
    result: dict[tuple[str, str], Readers] = {}
    for edge in program.edges:
        target_process = processes_by_id.get(edge.targetProcessId)
        if target_process is None:
            continue
        result.setdefault((edge.sourceProcessId, edge.sourceOptionId), []).append(
            (target_process.name, target_process.optionsHandler.mode)
        )
    return result


# Modes whose _define_opts/_generate_opts is guaranteed to produce one
# save_opt_list call per task, numbered 0..N-1, generator via the
# engine calling _generate_opts once per task_idx, array via a loop that
# calls save_opt_list once per task_idx (see debasher_array_example.sh). Only
# a source in one of these modes can be trusted to actually have a task
# N to connect to; a standard source has only task 0, and a manual
# source's task shape is unknown, so both default to task 0 instead (see
# _write_connection_lines below).
_TASK_INDEXED_MODES = {"generator", "array"}

# The non-"-ith" side of a fanout/fanin pairing: whatever "array"-mode
# offered originally (task-numbered members 0..N-1 to read one-by-one via
# define_opt_from_proc_task_out/define_opt_from_proc_out), a "generator"
# process also provides, its own tasks are numbered the same way (see
# _TASK_INDEXED_MODES above). The "-ith" side itself stays "standard"-only.
_FANOUT_PARTNER_MODES = {"array", "generator"}


# debasher's own convention (see data/programs/debasher_dynamic_fanout.sh)
# for a dynamic-count family of options on a "standard"-mode process: a
# label ending in "-ith" (e.g. "-outf-ith" standing for "-outf0", "-outf1",
# ...), mirrored from frontend/src/models/option.ts's isFanoutOption/
# getFanoutBaseLabel. Only meaningful on a "standard"-mode process, the
# same label on array/generator/manual is just an ordinary option.
_FANOUT_SUFFIX = "-ith"


def _get_fanout_base_label(label: str) -> str:
    return label[: -len(_FANOUT_SUFFIX)]


def _is_fanout_label(label: str) -> bool:
    if not label.endswith(_FANOUT_SUFFIX):
        return False
    # Excludes the degenerate bare "-ith"/"--ith".
    return _get_fanout_base_label(label).lstrip("-") != ""


def _get_fanout_count_var(count_source_label: str) -> str:
    # Named after the count source option ("-w" -> "count_w"): the prefix
    # keeps it apart from the fixed variables of the function (cmdline,
    # optlist, the loop's i...), which a label such as "-i" would overwrite.
    # Two families with the same count source both declare it, harmlessly
    return "count_" + (re.sub(r"[^a-zA-Z0-9]+", "_", count_source_label.lstrip("-")) or "n")


def _get_fanout_tasks_count_var(option_label: str) -> str:
    # The count of a family counted by the tasks of another process,
    # named after the family itself ("-reportdir-ith" -> "n_reportdir"),
    # so that two families of a process never share it.
    return "n_" + (re.sub(r"[^a-zA-Z0-9]+", "_", _get_fanout_base_label(option_label).lstrip("-")) or "family")


def _find_fanout_count_source_option(process, option):
    source = next(
        (o for o in process.options if o.id == option.countSourceOptionId),
        None,
    )
    if source is None:
        raise ValueError(
            f'Fanout option "{option.label}" on process "{process.name}" has as its count '
            "source an option that the process does not have: choose a command line option "
            "of the same process, or none, to count the tasks of the generator at the other "
            "end of its connections."
        )
    if not source.commandLine:
        raise ValueError(
            f'Fanout option "{option.label}" on "{process.name}" counts its members with '
            f'"{source.label}", which is not a command line option: mark "{source.label}" as '
            "command line, or choose another count source."
        )
    if source.taskShaping:
        raise ValueError(
            f'Fanout option "{option.label}" on process "{process.name}" is counted by '
            f'"{source.label}", a task shaping option, which no task receives: the task '
            "could not tell how many options of the family it gets."
        )
    return source


def _find_fanout_count_process(process, option, process_modes, connections: Connections, readers: Readers) -> str:
    """
    The process whose number of tasks counts a fanout family without a
    count source option: the one at the other end of its connections, the
    process that it reads for an input family and the one that reads it
    for an output family. It has to be in "array" or "generator" mode, the
    modes whose tasks a family connects to one by one; the engine answers
    about either, at the cost, for an "array" process not defined yet, of
    running its whole option definition again.
    """
    ends = {name for name, _, _ in connections} if option.direction == "input" else {name for name, _ in readers}
    if not ends:
        raise ValueError(
            f'Fanout output "{option.label}" on "{process.name}" has no count source option '
            "and no connection: choose a command line option of the same process as its count "
            'source, or connect it to an "array"- or "generator"-mode process, whose number of '
            "tasks then counts it."
        )
    if len(ends) > 1:
        raise ValueError(
            f'Fanout output "{option.label}" on "{process.name}" has no count source option '
            f'and is read by several processes ({", ".join(sorted(ends))}): it can count the '
            "tasks of only one, so choose a command line option of the same process as its "
            "count source, or connect it to one process."
        )
    end = next(iter(ends))
    if process_modes.get(end) not in _FANOUT_PARTNER_MODES:
        raise ValueError(
            f'Fanout option "{option.label}" on "{process.name}" has no count source option, '
            f'so it would count the tasks of "{end}", which is in "{process_modes.get(end)}" '
            f'mode and has no tasks to count. Put "{end}" in "array" or "generator" mode, or '
            "choose a command line option of the same process as the count source of the family."
        )
    return end


def _refuse_fanout_value_source(process, option) -> None:
    """Takes a process and one of its fanout family options; returns
    nothing. Raises ValueError for a family whose members would take their
    value from elsewhere than its loop: a flag, the command line, the
    process specifications, a subpath."""
    if option.dataType == "None":
        raise ValueError(f'Fanout option "{option.label}" on "{process.name}" can\'t be a flag.')
    if option.commandLine:
        raise ValueError(f'Fanout option "{option.label}" on "{process.name}" can\'t itself be command-line.')
    if option.fromProcessSpec:
        raise ValueError(f'Fanout option "{option.label}" on "{process.name}" can\'t be sourced from process spec.')
    # A family is on "none" or "fifo", which take no subpath; a family does
    # not go through _refuse_conflicting_option_sources, which refuses it elsewhere
    if option.subpath:
        raise ValueError(
            f'Fanout option "{option.label}" on "{process.name}" has a subpath, which only '
            'the channels "shared_dir" and "process_outdir" take. Leave the subpath of the family empty.'
        )


def _refuse_bad_fanout_output(process, option, connections: Connections) -> None:
    """Takes a process, one of its output fanout families and the
    connections into it; returns nothing. Raises ValueError for a family
    on a channel other than "none" or "fifo", mirrored, or connected."""
    # "fifo" gives a family of per-task named pipes ("dispatch_fifo_${i}");
    # "value_desc" has no single descriptor for a whole family
    if option.channel not in ("none", "fifo"):
        raise ValueError(
            f'Fanout output "{option.label}" on "{process.name}" must use channel "none" or "fifo".'
        )
    if option.mirror:
        raise ValueError(
            f'Fanout output "{option.label}" on "{process.name}" can\'t be watched: '
            '"Watch FIFO" watches one FIFO, not a family. Unmark "Watch FIFO".'
        )
    if connections:
        raise ValueError(
            f'Fanout output "{option.label}" on "{process.name}" can\'t be connected, '
            'give it a literal value referencing "$i" instead.'
        )


def _refuse_bad_fanout_input(process, option, process_modes, connections: Connections) -> None:
    """Takes a process, one of its input fanout families, the modes of the
    processes by name and the connections into it; returns nothing. Raises
    ValueError for a family on a channel other than "none", or not
    connected to one output of a process in "array" or "generator" mode."""
    # A gather input reads the output of each task of the process it is
    # connected to (define_opt_from_proc_task_out)
    if option.channel != "none":
        raise ValueError(f'Fanout input "{option.label}" on "{process.name}" must use channel "none".')
    if not connections:
        raise ValueError(
            f'Fanout input "{option.label}" on "{process.name}" must be connected '
            'to an "array"- or "generator"-mode process output.'
        )
    # A family reads the tasks of one process; several connections into
    # it pass the check of an input only when they come from "shared_dir"
    # outputs of one directory, and the loop would read the first alone
    if len(connections) > 1:
        listed = ", ".join(f'"{label}" of "{name}"' for name, label, _ in connections)
        raise ValueError(
            f'Fanout input "{option.label}" on "{process.name}" is connected to '
            f"{len(connections)} outputs ({listed}): a family reads one output of the "
            "tasks of one process. Remove all its connections but one."
        )
    conn_proc, _, _ = connections[0]
    if process_modes.get(conn_proc) not in _FANOUT_PARTNER_MODES:
        raise ValueError(
            f'Fanout input "{option.label}" on "{process.name}" is connected to '
            f'"{conn_proc}", which is in "{process_modes.get(conn_proc)}" mode: a family reads '
            'the tasks of a process in "array" or "generator" mode. Change the mode of '
            f'"{conn_proc}", or connect the family to such a process.'
        )


def _refuse_unwritable_fanout_option(process, option, process_modes, connections: Connections) -> None:
    """Takes a process, one of its fanout family options, the modes of the
    processes by name and the connections into the family; returns
    nothing. Raises ValueError for a family that the loop of script
    generation cannot write."""
    _refuse_fanout_value_source(process, option)
    if option.direction == "output":
        _refuse_bad_fanout_output(process, option, connections)
    else:
        _refuse_bad_fanout_input(process, option, process_modes, connections)


def _write_fanout_count_lines(process, option, process_modes, connections, readers, indent: str) -> tuple[list[str], str]:
    """
    Takes a "standard" process, one of its fanout family options, the modes
    of the processes by name, the connections into the family and its
    readers, and the indent of the lines; returns the lines that read the
    count of the family and the name of the variable that holds it.
    Raises ValueError for a family that no count can be given.
    """
    if option.countSourceOptionId:
        # The count is the value of another command line option of the
        # same process
        count_source = _find_fanout_count_source_option(process, option)
        count_var = _get_fanout_count_var(count_source.label)
        return [
            f'{indent}local {count_var}=$(debasher::read_opt_value_from_line "${{cmdline}}" "{count_source.label}")',
        ], count_var
    else:
        # Without a count source, the count is the number of tasks of the
        # process at the other end of its connections. It is assigned
        # apart from the "local" that declares it, so that a failure to
        # know it stops the function
        count_process = _find_fanout_count_process(process, option, process_modes, connections, readers)
        count_var = _get_fanout_tasks_count_var(option.label)
        return [
            f'{indent}local {count_var}',
            f'{indent}{count_var}=$(debasher::get_process_num_tasks "{count_process}") || return 1',
        ], count_var


def _write_fanout_member_line(option, connections, indent: str) -> str:
    """Takes a fanout family option, the connections into it and the indent
    of the loop; returns the line, inside the loop, that defines the member
    of index i."""
    base_label = _get_fanout_base_label(option.label)
    if option.direction == "output":
        # Scatter: an output whose literal value refers to "$i"
        func = "define_fifo_opt" if option.channel == "fifo" else "define_opt"
        tag_flag = _get_fifo_tag_flag(option) if option.channel == "fifo" else ""
        return f'{indent}{INDENT}debasher::{func} "{base_label}${{i}}" "{option.value}" optlist{tag_flag} || return 1'
    else:
        # Gather: an input that reads the output of each task of the
        # "array" or "generator" process it is connected to
        conn_proc, conn_opt, _ = connections[0]
        return f'{indent}{INDENT}debasher::define_opt_from_proc_task_out "{base_label}${{i}}" "{conn_proc}" "${{i}}" "{conn_opt}" optlist || return 1'


def _write_fanout_definition_lines(
    process, option, process_modes, connections_by_option, readers_by_option, indent: str
) -> list[str]:
    """
    Takes a "standard" process, one of its fanout family options, the
    modes of the processes by name, the connections and the readers by
    option, and the indent of the lines; returns the lines of its
    _define_opts function that define the members of the family, one per
    iteration of a loop over their count. Raises ValueError for a family
    that cannot be written: a flag, a command line option, a wrong channel
    or connection, or no count it can be given.
    """
    connections = connections_by_option.get((process.id, option.id), [])
    readers = readers_by_option.get((process.id, option.id), [])
    _refuse_unwritable_fanout_option(process, option, process_modes, connections)
    count_lines, count_var = _write_fanout_count_lines(process, option, process_modes, connections, readers, indent)
    # One member per value of i from 0 to count-1
    return [
        *count_lines,
        f'{indent}for ((i=0; i<{count_var}; i++)); do',
        _write_fanout_member_line(option, connections, indent),
        f'{indent}done',
    ]


def _refuse_conflicting_option_sources(process, option) -> None:
    """
    Refuses an option whose value would come from two places at once. A
    command line option takes its value from the command line and nowhere
    else, so it can be neither delivered through an option channel nor
    taken from the process specifications: the engine itself would take
    whatever value the process defined.
    """
    if option.commandLine and option.channel != "none":
        raise ValueError(
            f'Option "{option.label}" on "{process.name}" can\'t be both '
            f'command-line and delivered through channel "{option.channel}".'
        )
    if option.commandLine and option.fromProcessSpec:
        raise ValueError(
            f'Option "{option.label}" on "{process.name}" can\'t be both '
            '"from process spec" and command-line.'
        )
    # An output names what the process produces, never an attribute of
    # its specifications
    if option.direction == "output" and option.fromProcessSpec:
        raise ValueError(
            f'Option "{option.label}" on "{process.name}" is an output, which can\'t '
            "take its value from the process specifications."
        )
    # The process output directory is what the process produces: another
    # process reads it through an ordinary connection to that output
    if option.channel == "process_outdir" and option.direction != "output":
        raise ValueError(
            f'Option "{option.label}" on "{process.name}" uses channel "process_outdir", '
            "which only an output can use."
        )
    # The task writes the value of a value descriptor, and the engine
    # records it as produced only for an output, which it tells by the label
    if option.channel == "value_desc" and not option.label.startswith(("-out", "--out")):
        raise ValueError(
            f'Option "{option.label}" on "{process.name}" uses channel "value_desc", '
            'which only an output, labeled -out* or --out*, can use.'
        )
    if option.subpath and option.channel not in ("shared_dir", "process_outdir"):
        raise ValueError(
            f'Option "{option.label}" on "{process.name}" has a subpath, which only '
            'the channels "shared_dir" and "process_outdir" take.'
        )


def _write_flag_lines(option) -> list[str]:
    """Takes a flag; returns the line that defines it: given on the command
    line, or always set."""
    if option.commandLine:
        return [f'debasher::define_cmdline_flag_if_given "${{cmdline}}" "{option.label}" optlist || return 1']
    return [f'debasher::define_flag "{option.label}" optlist || return 1']


def _write_channel_lines(option) -> list[str]:
    """Takes an option on an option channel other than "none"; returns the
    line that defines it from its channel, whatever its connections."""
    if option.channel == "value_desc":
        return [f'debasher::define_value_desc_opt "{option.label}" optlist || return 1']
    if option.channel == "fifo":
        # --mirror only makes sense on the writing end (see
        # ProgramOption.mirror's docstring); silently ignored on an
        # input-direction fifo option rather than raising, since the
        # frontend's OptionEditor already only ever offers the checkbox
        # for direction == "output".
        mirror_flag = " --mirror" if option.mirror and option.direction == "output" else ""
        return [
            f'debasher::define_fifo_opt "{option.label}" "{option.value}" optlist'
            f"{mirror_flag}{_get_fifo_tag_flag(option)} || return 1"
        ]
    # "shared_dir": always define_opt_from_shared_dir, regardless of any
    # edges into/out of this option, those exist purely to document how
    # the processes share the directory in the canvas (see the frontend's
    # isValidEdge); the engine derives the dependencies on its own, from
    # an output and an input holding the same path. A subpath is a Bash
    # word, written as it is, like a literal value.
    if option.channel == "shared_dir":
        return [f'debasher::define_opt_from_shared_dir "{option.label}" "{option.value}" optlist{_get_subdir_flag(option)} || return 1']
    # "process_outdir": the process output directory of the option's own
    # process, or a task subdirectory of it
    return [f'debasher::define_opt_from_process_outdir "{option.label}" optlist{_get_subdir_flag(option)} || return 1']


def _get_subdir_flag(option) -> str:
    """Takes an option; returns its --subdir flag, with a leading blank, or
    the empty string when it has no subpath."""
    return f' --subdir "{option.subpath}"' if option.subpath else ""


def _write_procspec_lines(option) -> list[str]:
    """Takes an option taken from the process specifications; returns the
    line that defines it from the specification its value names."""
    return [f'debasher::define_procspec_opt "${{process_spec}}" "{option.label}" "{option.value}" optlist || return 1']


# The validating variant of a command-line or literal option of a path
# type, which checks that the path exists and makes it absolute (see
# debasher::define_cmdline_infile_opt and debasher::define_infile_opt in
# engine/debasher_lib_opts.sh): the path names a file or a directory.
_CMDLINE_PATH_FUNCS = {"file": "define_cmdline_infile_opt", "dir": "define_cmdline_indir_opt"}
_LITERAL_PATH_FUNCS = {"file": "define_infile_opt", "dir": "define_indir_opt"}


def _write_cmdline_lines(option) -> list[str]:
    """Takes a command line option; returns the line that defines it from
    the command line, checked as a path for a file or a directory, and
    only when given for an option that is not mandatory."""
    base = _CMDLINE_PATH_FUNCS.get(option.dataType, "define_cmdline_opt")
    if option.mandatory:
        return [f'debasher::{base} "${{cmdline}}" "{option.label}" optlist || return 1']
    return [f'debasher::{base}_if_given "${{cmdline}}" "{option.label}" optlist || return 1']


def _write_connection_lines(process, option, process_modes, connections: Connections) -> list[str]:
    """
    Takes a process, one of its options, the modes of the processes and the
    connection of the option; returns the line that defines the option from
    the output it reads: a define_opt_from_proc_out[_task_out], or the read
    of a member of a fanout family in a scatter.
    Raises ValueError for a scatter into a process of another mode.
    """
    # One connection: an input with several reads a shared directory, and
    # never comes here (see _refuse_inputs_with_several_connections)
    conn_proc, conn_opt, conn_mode = connections[0]
    if _is_fanout_label(conn_opt) and conn_mode == "standard":
        # A scatter: each task reads the member of the fanout family of a
        # "standard" process that its index names. The source saves the
        # whole family in one option list, so define_opt_from_proc_out, not
        # _task_out
        if process.optionsHandler.mode not in _FANOUT_PARTNER_MODES:
            raise ValueError(
                f'Option "{option.label}" on "{process.name}" is connected to fanout '
                f'family "{conn_opt}" on "{conn_proc}", which is read one member per task: '
                f'put "{process.name}" in "array" or "generator" mode, or connect the option '
                "to an output that is not a family."
            )
        base_conn_opt = _get_fanout_base_label(conn_opt)
        return [f'debasher::define_opt_from_proc_out "{option.label}" "{conn_proc}" "{base_conn_opt}${{{TASK_IDX_VAR}}}" optlist || return 1']
    elif process.optionsHandler.mode in _TASK_INDEXED_MODES and conn_mode in _TASK_INDEXED_MODES:
        # Two processes of several tasks each are read task by task
        return [
            f'debasher::define_opt_from_proc_task_out "{option.label}" "{conn_proc}" "${{{TASK_IDX_VAR}}}" "{conn_opt}" optlist || return 1'
        ]
    else:
        return [f'debasher::define_opt_from_proc_out "{option.label}" "{conn_proc}" "{conn_opt}" optlist || return 1']


def _write_literal_lines(process, option) -> list[str]:
    """Takes a process and one of its options with a literal value; returns
    the line that defines it with that value."""
    if option.dataType in _LITERAL_PATH_FUNCS and option.direction == "input":
        # An input file or directory is resolved relative to the module (see
        # debasher::define_infile_opt), so that a path shipped with the
        # program can be given portably
        return [
            f'debasher::{_LITERAL_PATH_FUNCS[option.dataType]} "{option.label}" "{option.value}" optlist '
            f'"{process.name}" || return 1'
        ]
    else:
        # An output is created by the process, so it is not checked to exist
        return [f'debasher::define_opt "{option.label}" "{option.value}" optlist || return 1']


def _write_option_definition_lines(process, option, process_modes, connections_by_option):
    """
    Takes a process, one of its options, the modes of the processes by name
    and the connections by option; returns the lines that define the
    option, one, or none for a task shaping option. Raises ValueError as
    _refuse_conflicting_option_sources and _write_connection_lines do.
    """
    # The order of the checks is the precedence of the sources of a value:
    # a flag, an option channel, the process specifications, the command
    # line, a connection, a literal value; a connected input already holds
    # the channel of its connection (see _normalize_connected_inputs)
    _refuse_conflicting_option_sources(process, option)
    # Only the options handler reads a task shaping option: no task
    # receives it
    if option.taskShaping:
        return []
    if option.dataType == "None":
        return _write_flag_lines(option)
    if option.channel != "none":
        return _write_channel_lines(option)
    if option.fromProcessSpec:
        return _write_procspec_lines(option)
    if option.commandLine:
        return _write_cmdline_lines(option)
    connections = connections_by_option.get((process.id, option.id))
    if connections:
        return _write_connection_lines(process, option, process_modes, connections)
    return _write_literal_lines(process, option)


def _add_opts_definition_func(process, suffix, header_lines, process_modes, connections_by_option, readers_by_option):
    """Takes a process, the suffix of its option definition method, the
    fixed lines of its header, the modes of the processes by name and the
    maps of connections and readers by option; returns the lines of the
    function that defines the options of its one task. Raises ValueError as
    the definition of each option does."""
    # The fixed header holds the arguments that the engine calls the
    # function with
    lines = [f"{process.name}{suffix}()", "{", *header_lines, ""]
    for option in process.options:
        # A fanout family exists only in "standard" mode, written as a loop;
        # in "generator" mode a label in "-ith" is an ordinary option
        if process.optionsHandler.mode == "standard" and _is_fanout_label(option.label):
            lines.extend(
                _write_fanout_definition_lines(
                    process, option, process_modes, connections_by_option, readers_by_option, INDENT
                )
            )
        else:
            lines.extend(
                INDENT + line
                for line in _write_option_definition_lines(process, option, process_modes, connections_by_option)
            )
    # save_opt_list makes the list the options of the one task
    lines.append("")
    lines.extend(_write_define_opts_func_foot())
    lines.append("}")
    return lines


def _add_array_opts_func(process, process_modes, connections_by_option):
    """
    Takes a process in array mode, the modes of the processes and the
    connections of each option; returns the lines of its _define_opts,
    which builds the array and defines the options of each task in a loop
    over it. Raises ValueError as _write_option_definition_lines does.
    """
    lines = [f"{process.name}{PROCESS_METHOD_DEFINE_OPTS_SUFFIX}()", "{"]
    # The header without its "local optlist=": each task declares its own
    # list, empty, at the top of its turn of the loop
    lines.extend(_write_define_opts_func_header()[:-1])
    lines.append("")
    if process.optionsHandler.language == "python":
        # The tasks file in Python gives the elements of the array, which
        # the engine reads from it (see "Python function files" in
        # doc/design_doc_engine.md)
        lines.append(f"{INDENT}local array")
        lines.append(
            f'{INDENT}debasher::tasks_from_file array {_quote_func_file_path(process, tasks_file_path(process))} '
            f'{_PY_TASKS_ARGS} || return 1'
        )
        lines.append("")
    elif process.optionsHandler.arrayCode:
        # The user's code builds the array under the fixed name "array"
        lines.append(_indent_block(process.optionsHandler.arrayCode, INDENT))
        lines.append("")
    # The engine takes each save_opt_list of one _define_opts for a task
    # (debasher::_save_opt_list_loop), so no _generate_opts_size is needed.
    # task_idx, the name that generator mode gives its index too, is local,
    # so that the loop never writes a variable of a function of the engine
    lines.append(f"{INDENT}local {TASK_IDX_VAR}")
    lines.append(f'{INDENT}for {TASK_IDX_VAR} in "${{!array[@]}}"; do')
    lines.append(f'{INDENT * 2}local optlist=""')
    for option in process.options:
        lines.extend(
            INDENT * 2 + line
            for line in _write_option_definition_lines(process, option, process_modes, connections_by_option)
        )
    lines.append(f'{INDENT * 2}save_opt_list optlist')
    lines.append(f'{INDENT}done')
    lines.append("}")
    return lines


def _add_generate_opts_size_func(process):
    """
    Takes a process in generator mode; returns the lines of its
    _generate_opts_size, which prints its number of tasks.
    """
    lines = [f"{process.name}{PROCESS_METHOD_GENERATE_OPTS_SIZE_SUFFIX}()", "{"]
    # The engine gives it the arguments of _define_opts
    # (debasher::_define_opts_generator), so it gets the same header, but
    # for "local optlist=", which a count does not use
    lines.extend(_write_define_opts_func_header()[:-1])
    lines.append("")
    if process.optionsHandler.language == "python":
        # The tasks file in Python prints the number of tasks
        lines.append(
            f"{INDENT}debasher::num_tasks_from_file {_quote_func_file_path(process, tasks_file_path(process))} {_PY_TASKS_ARGS}"
        )
    elif process.optionsHandler.generatorSizeCode:
        # The user's code as it is, which only has to print the count
        lines.append(_indent_block(process.optionsHandler.generatorSizeCode, INDENT))
    lines.append("}")
    return lines


# The arguments that a Python tasks file is called with, after its path:
# those that the engine gives _define_opts and _generate_opts_size
_PY_TASKS_ARGS = '"${cmdline}" "${process_name}" "${process_outdir}"'

# What a path, a name or an image written as a word of the module between
# double quotes may not contain, since Bash would expand it or it would end
# the word
_UNQUOTABLE_RE = re.compile(r'["$`\\\n]')


def _quote_word(text: str, what: str) -> str:
    """Takes a text and what it is, for the message; returns the text
    between double quotes, as a word of the module. Raises ValueError for
    an empty text or one that Bash would read as something else."""
    if not text or _UNQUOTABLE_RE.search(text):
        raise ValueError(f"{what} {text!r} cannot be written in the module: it is empty or holds a quote, $, `, \\ or a newline.")
    return f'"{text}"'


def _quote_func_file_path(process, path: str) -> str:
    """Takes a process and the path of one of its Python function files;
    returns the path as a word of the module. Raises ValueError as
    _quote_word does."""
    return _quote_word(path, f'The path of a Python file of process "{process.name}",')


def _add_opts_handler(process, process_modes, connections_by_option, readers_by_option):
    """
    Takes a process, the modes of the processes, the connections of each
    option and the readers of each output; returns the lines of the
    functions that define the options of its tasks, as its options handler
    mode says. Raises ValueError for a manual process whose options
    handler is in Python, and as _write_option_definition_lines does.
    """
    handler = process.optionsHandler
    # One task: a _define_opts with the calls of its options
    if handler.mode == "standard":
        return _add_opts_definition_func(
            process,
            PROCESS_METHOD_DEFINE_OPTS_SUFFIX,
            _write_define_opts_func_header(),
            process_modes,
            connections_by_option,
            readers_by_option,
        )
    # A generator: the number of its tasks, then the options of the task of
    # each index
    if handler.mode == "generator":
        lines = _add_generate_opts_size_func(process)
        lines.extend(["", ""])
        lines.extend(
            _add_opts_definition_func(
                process,
                PROCESS_METHOD_GENERATE_OPTS_SUFFIX,
                _write_generate_opts_func_header(),
                process_modes,
                connections_by_option,
                readers_by_option,
            )
        )
        return lines
    # An array: a _define_opts that builds the array and loops over it
    if handler.mode == "array":
        return _add_array_opts_func(process, process_modes, connections_by_option)
    # Manual: the function that the user wrote, as it is, Bash only
    if handler.mode == "manual":
        if handler.language == "python":
            raise ValueError(
                f'Process "{process.name}" is in manual mode, whose code is a Bash function, and its options handler is in Python: '
                "set optionsHandler.language to bash, or use the array or generator mode for a Python tasks file."
            )
        manual_code = handler.manualCode
        return [manual_code] if manual_code else []
    raise NotImplementedError(
        f'Options handler mode "{handler.mode}" is not implemented yet'
    )


# A process implemented in anything but bash isn't a bash function at
# all: the engine recognizes it via a function named
# "<processname>_heredoc_<suffix>" (debasher_lib.sh's
# DEBASHER_PROCESS_FUNCNAMES/DEBASHER_HEREDOC_LANGUAGES) that prints the
# raw interpreter source, and auto-generates the actual "<processname>()"
# wrapper around it (debasher::_create_process_func_heredoc), see
# debasher::_is_heredoc_process in engine/debasher_lib_programs.sh. The
# engine also accepts the legacy variable form, "<processname>_<suffix>",
# which import still reads, but a Bash variable name cannot contain the
# "." of a namespaced process ("mymodule.hello_py=..." runs as a command),
# so script generation always writes the function.
_HEREDOC_FUNCNAME_SUFFIXES = {
    "python": "heredoc_py",
    "r": "heredoc_r",
    "perl": "heredoc_perl",
    "groovy": "heredoc_groovy",
}


def _write_code_definition_lines(process_name: str, language: str, code: str) -> list[str]:
    """Takes the name of a process, the language of its code and the code;
    returns the lines that define it in the module: the Bash function as it
    is, or a heredoc function that prints the code in another language."""
    if language == "bash":
        return [code]
    suffix = _HEREDOC_FUNCNAME_SUFFIXES[language]
    return [f"{process_name}_{suffix}()", "{", "    cat <<'EOF'", code, "EOF", "}"]


def _add_exec_func(process):
    # An alias/external alias supplies the implementation itself (the
    # engine builds the "<processname>()" wrapper from the "alias"/
    # "ext_alias" additional-spec attribute, see
    # debasher::_add_debasher_alias_process/_add_debasher_ext_alias_process
    # in engine/debasher_lib_programs.sh), so process.code, if any, is
    # never actually used and embedding it would just be dead code.
    if process.additionalSpecs.alias or process.additionalSpecs.externalAlias:
        return []
    if not process.code:
        return []
    return _write_code_definition_lines(process.name, process.language, process.code)


# The DEBASHER_PROCESS_METHODS (engine/debasher_lib.sh) not covered by any
# other _add_*_func: unlike _add_exec_func, the frontend only collects
# each of these as a function *body* (see AdditionalMethodsEditor.tsx),
# so the definition itself is generated here rather than embedded
# verbatim. None of them take a fixed positional-arg header, reset_
# outfiles/post/skip receive the same args as the process's own exec
# function (accessible via "$@", see debasher_lib_sched.sh's
# debasher::_execute_task), while conda_envs/docker_imgs are called
# with no arguments at all.
_ADDITIONAL_METHOD_SUFFIXES = (
    ("resetOutfilesCode", PROCESS_METHOD_RESET_OUTFILES_SUFFIX),
    ("postCode", PROCESS_METHOD_POST_SUFFIX),
    ("skipCode", PROCESS_METHOD_SKIP_SUFFIX),
    ("condaEnvsCode", PROCESS_METHOD_CONDA_ENVS_SUFFIX),
    ("dockerImgsCode", PROCESS_METHOD_DOCKER_IMGS_SUFFIX),
)


def _write_conda_env_lines(envs) -> str:
    """Takes the Conda environments given as data; returns the body of the
    method that declares them."""
    return "\n".join(
        f"debasher::define_conda_env {_quote_word(env.name, 'A Conda environment name')} "
        f"{_quote_word(env.file, 'A Conda environment file')} || return 1"
        for env in envs
    )


def _write_docker_img_lines(imgs) -> str:
    """Takes the Docker images given as data; returns the body of the method
    that pulls them."""
    return "\n".join(f"debasher::pull_docker_img {_quote_word(img, 'A Docker image')} || return 1" for img in imgs)


def _set_body_from_data(process, bodies: dict, field: str, data_field: str, what: str, body: str) -> None:
    """Takes a process, the bodies of its methods by field, the field of a
    method, the field of the same data given as a list, the name of that
    data and the body written from the list; returns nothing, and sets the
    body. Raises ValueError when the method has a body of its own too."""
    if bodies[field]:
        raise ValueError(
            f'Process "{process.name}" gives its {what} both as a list and as the body of the method: '
            f"empty {field} or remove {data_field}."
        )
    bodies[field] = body


def _get_method_bodies(process) -> dict[str, str]:
    """The body of each additional method of a process, by the field of
    AdditionalMethods that holds it: as the process gives it, but for a skip
    method in Python, which calls its skip file, and for the Conda
    environments and Docker images given as data, which become the calls
    of the engine that declare them. Raises ValueError for data given both
    as a list and as the body of its method."""
    methods = process.additionalMethods
    bodies = {field: getattr(methods, field) for field, _ in _ADDITIONAL_METHOD_SUFFIXES}
    if methods.skipLanguage == "python" and methods.skipCode:
        path = _quote_func_file_path(process, method_file_path(process, "skip"))
        bodies["skipCode"] = f'debasher::skip_from_file "{process.name}" {path} "$@"'
    if methods.condaEnvs:
        _set_body_from_data(process, bodies, "condaEnvsCode", "condaEnvs", "Conda environments",
                            _write_conda_env_lines(methods.condaEnvs))
    if methods.dockerImgs:
        _set_body_from_data(process, bodies, "dockerImgsCode", "dockerImgs", "Docker images",
                            _write_docker_img_lines(methods.dockerImgs))
    return bodies


def _add_method_body_func(process_name, suffix, code):
    """Takes the name of a process, the suffix of one of its additional
    methods and its body; returns the lines of the method, or none for a
    method without a body, which the engine does not require."""
    if not code:
        return []
    lines = [f"{process_name}{suffix}()", "{"]
    lines.append(_indent_block(code, INDENT))
    lines.append("}")
    return lines


def _add_additional_methods_funcs(process):
    """Takes a process; returns the lines of the function of each of its
    additional methods that has a body, one list per function."""
    bodies = _get_method_bodies(process)
    return [_add_method_body_func(process.name, suffix, bodies[field]) for field, suffix in _ADDITIONAL_METHOD_SUFFIXES]


def _get_intact_group_ids(program):
    """
    Takes a program; returns the set of the groupIds of its groups whose
    members, processes and sequential processes, all still carry their
    groupSource (as many as groupSize).
    """
    # The editor dissolves a group before an edit that touches it; this
    # checks again a program saved against that rule, such as one edited by
    # hand
    group_sizes = {}
    member_counts = {}
    for member in [*program.processes, *program.seqProcesses]:
        group = member.groupSource
        if group is None:
            continue
        group_sizes[group.groupId] = group.groupSize
        member_counts[group.groupId] = member_counts.get(group.groupId, 0) + 1
    return {
        group_id
        for group_id, size in group_sizes.items()
        if member_counts[group_id] == size
    }


def _add_program_function(program):
    """
    Takes a program; returns the lines of the _program method of its
    module, which adds each process and sequential process, or a whole
    intact group with one add_debasher_program.
    """
    lines = [f"{program.name}{MODULE_PROGRAM_SUFFIX}()", "{"]
    intact_group_ids = _get_intact_group_ids(program)
    emitted_group_ids = set()
    # The processes, then the sequential processes: a member of an intact
    # group, of either kind, is added by its group's add_debasher_program,
    # written once, where its first member comes
    members = [(process, "add_debasher_process") for process in program.processes]
    members += [(seq_process, "add_debasher_seq_process") for seq_process in program.seqProcesses]
    for member, add_function in members:
        group = member.groupSource
        if group is not None and group.groupId in intact_group_ids:
            if group.groupId in emitted_group_ids:
                continue
            emitted_group_ids.add(group.groupId)
            lines.append(f'{INDENT}add_debasher_program "{group.programName}"')
            continue
        # The line of a member that no intact group adds carries its
        # computational and its additional specifications. Only a process
        # gets the default ones, since the engine requires cpus, mem and
        # time of a process; a sequential process keeps its own, all
        # optional
        specs = member.computationalSpecs
        if add_function == "add_debasher_process":
            specs = _fill_default_specs(specs)
        comp_specs = _format_computational_specs(specs)
        add_specs = _format_additional_specs(member.additionalSpecs)
        lines.append(
            f'{INDENT}{add_function} "{member.name}" "{comp_specs}" "{add_specs}"'
        )
    lines.append("}")
    return lines


def _refuse_bad_option_labels(program: Program) -> None:
    """Takes a program; returns nothing. Raises ValueError for an option
    whose label the engine refuses, which would fail the run when the
    engine defines the options of the process."""
    for process in program.processes:
        for option in process.options:
            problem = find_option_label_problem(option.label)
            if problem:
                raise ValueError(f'Option "{option.label}" on "{process.name}": {problem}')


def _refuse_bad_seq_processes(program: Program) -> None:
    """
    Refuses a program whose sequential processes the engine would refuse:
    any in a resident program, and a name that a process and a sequential
    process, or two sequential processes, share (see
    debasher::add_debasher_seq_process in engine/debasher_lib_programs.sh).
    """
    if not program.seqProcesses:
        return
    if program.programType == "resident":
        raise ValueError("A resident program cannot have sequential processes.")
    process_names = {process.name for process in program.processes}
    seen = set()
    for seq_process in program.seqProcesses:
        if seq_process.name in process_names:
            raise ValueError(f'Sequential process "{seq_process.name}" has the name of a process.')
        if seq_process.name in seen:
            raise ValueError(f'Two sequential processes are named "{seq_process.name}".')
        seen.add(seq_process.name)


def _refuse_module_method_names(program: Program) -> None:
    """
    Refuses a process or a sequential process whose function would be a
    method of the module of the program: one named as the program, whose
    `_document` method would be that of the module, or as the program
    followed by the suffix of a module method (`<program>_program`). The
    rule of the engine for a process name does not see it, since it
    depends on the name of the module and not on the process alone.
    """
    module_methods = {program.name + suffix: suffix for suffix in RESERVED_MODULE_METHOD_SUFFIXES}
    members = [("Process", p) for p in program.processes] + [("Sequential process", p) for p in program.seqProcesses]
    for kind, member in members:
        if member.name == program.name:
            raise ValueError(
                f'{kind} "{member.name}" has the name of its program, and its method '
                f'"{member.name}{MODULE_DOCUMENT_SUFFIX}" would be that of the module: rename the process or '
                "the program."
            )
        if member.name in module_methods:
            raise ValueError(
                f'{kind} "{member.name}" is named as the method "{module_methods[member.name]}" of the module '
                f'of program "{program.name}": rename the process or the program.'
            )


def defines_bash_function(code: str, name: str) -> bool:
    """Takes Bash code and a function name; returns whether the code defines
    a function of that name, in either form that Bash accepts ("name()" or
    "function name")."""
    # Mirrors definesBashFunction in frontend/src/models/seqProcess.ts
    escaped = re.escape(name)
    pattern = rf"^\s*(function\s+{escaped}(\s*\(\s*\)|\s|$)|{escaped}\s*\(\s*\))"
    return re.search(pattern, code, re.MULTILINE) is not None


def _join_blocks(blocks: list[list[str]]) -> list[str]:
    """Takes the lines of the functions of a module, one list per function,
    an empty one for a function that is not written; returns them as the
    lines of the module, each function followed by two blank lines."""
    lines: list[str] = []
    for block in blocks:
        if block:
            lines.extend([*block, "", ""])
    return lines


def _write_module_head_blocks(program: Program) -> list[list[str]]:
    """Takes a program; returns the head of its module: the header line, the
    preamble and the methods of the module, one list of lines each."""
    blocks = [[SCRIPT_HEADER], _add_preamble(program.preamble)]
    blocks.append(_add_document_module_func(program.name, program.description))
    blocks.append(_add_shared_dirs_func(program.name, program.sharedDirs))
    # Only a resident program says its type
    if program.programType == "resident":
        blocks.append(_add_program_type_func(program.name, program.durability))
    return blocks


def _write_process_blocks(
    process, provided_processes, process_modes, connections_by_option, readers_by_option
) -> list[list[str]]:
    """Takes a process, the names of the processes whose code the preamble
    provides, the modes of the processes by name and the maps of
    connections and readers by option; returns the functions of the
    process, one list of lines each. Raises ValueError as its option
    definitions do."""
    return [
        _add_document_proc_func(process),
        _add_explain_opts_func(process),
        _add_explain_task_shaping_opts_func(process),
        _add_identify_cmdline_opts_func(process),
        _add_opts_handler(process, process_modes, connections_by_option, readers_by_option),
        # The code that a module of the preamble provides is left out
        [] if process.name in provided_processes else _add_exec_func(process),
        *_add_additional_methods_funcs(process),
    ]


def _write_seq_process_blocks(seq_process, provided_processes) -> list[list[str]]:
    """Takes a sequential process and the names of the processes whose code
    the preamble provides; returns its functions, its description and its
    code, written as those of a process."""
    return [
        _add_document_proc_func(seq_process),
        [] if seq_process.name in provided_processes else _add_exec_func(seq_process),
    ]


def _build_script(
    program: Program,
    provided_processes: frozenset[str] = frozenset(),
) -> str:
    """
    Takes a program and the names of its processes and sequential
    processes whose code a module of the preamble provides, which are left
    out; returns the text of its module, in the order of "Layout of the
    generated module". Raises ValueError for what the module could not
    express.
    """
    # The checks that need every connection, before any line is written
    process_modes = {p.name: p.optionsHandler.mode for p in program.processes}
    _refuse_inputs_with_several_connections(program)
    _refuse_connected_inputs_with_value_elsewhere(program)
    program = _normalize_connected_inputs(program)
    connections_by_option = _map_connections_by_option(program)
    readers_by_option = _map_readers_by_option(program)

    blocks = _write_module_head_blocks(program)
    for process in program.processes:
        blocks.extend(_write_process_blocks(
            process, provided_processes, process_modes, connections_by_option, readers_by_option
        ))
    for seq_process in program.seqProcesses:
        blocks.extend(_write_seq_process_blocks(seq_process, provided_processes))
    # The program function ends the module, with no blank line after it
    return "\n".join([*_join_blocks(blocks), *_add_program_function(program)]) + "\n"


def _get_proc_info_code(script_path: Path, process_name: str, debasher_mod_dir: str) -> str:
    markdown = run_get_proc_info(script_path, process_name, debasher_mod_dir)
    return parse_proc_info_markdown(markdown).code


def _get_module_provided_code(process_name: str, preamble: str, debasher_mod_dir: str) -> str:
    """
    Takes a process name, a preamble and the DEBASHER_MOD_DIR to load
    modules from; returns the code that debasher_get_proc_info reports for
    that name when only the preamble, with the modules it loads, is
    sourced, or an empty string when nothing there defines it. Raises
    RuntimeError when debasher_get_proc_info is missing, fails or times
    out.
    """
    # The code the process would get from the preamble alone, without
    # embedding its own code in the generated script
    with tempfile.TemporaryDirectory() as tmp_dir:
        preamble_path = Path(tmp_dir) / "preamble.sh"
        preamble_path.write_text(preamble)
        return _get_proc_info_code(preamble_path, process_name, debasher_mod_dir)


def _canonicalize_own_code(process_name: str, language: str, code: str, debasher_mod_dir: str) -> str:
    """
    Takes a process name, the language and code of the process and the
    DEBASHER_MOD_DIR to load modules from; returns the code that
    debasher_get_proc_info reports for that name from a file holding only
    that code, in the same printed form as _get_module_provided_code returns.
    Raises RuntimeError when debasher_get_proc_info is missing, fails or
    times out.
    """
    # The code of a process is typed freely, so it is compared only once
    # debasher_get_proc_info has printed it in its own `declare -f` form.
    # It is wrapped as _add_exec_func embeds it (a heredoc function for a
    # language other than Bash), so that debasher_get_proc_info recognizes
    # it as it would in the generated script
    with tempfile.TemporaryDirectory() as tmp_dir:
        code_path = Path(tmp_dir) / "code.sh"
        code_path.write_text("\n".join(_write_code_definition_lines(process_name, language, code)) + "\n")
        return _get_proc_info_code(code_path, process_name, debasher_mod_dir)


def _add_stub_if_without_code(member):
    """Takes a process or a sequential process; returns it with a Bash
    function that does nothing as its code when it has neither code nor
    an alias, or the member itself otherwise."""
    # An alias takes its code from what it names, so it needs none
    if member.additionalSpecs.alias or member.additionalSpecs.externalAlias or member.code:
        return member
    return member.model_copy(update={"language": "bash", "code": f"{member.name}()\n{{\n    :\n}}"})


def _add_stubs_to_processes_without_code(program: Program) -> Program:
    """
    Takes a program; returns a copy in which every process and sequential
    process with neither code nor an alias has a Bash function that does
    nothing as its code, the program itself left untouched.
    """
    return program.model_copy(update={
        "processes": [_add_stub_if_without_code(process) for process in program.processes],
        "seqProcesses": [_add_stub_if_without_code(seq_process) for seq_process in program.seqProcesses],
    })


def get_all_envvars(program: Program) -> dict[str, str]:
    """
    Takes a program; returns, by name, every variable newly bound while
    its generated script is sourced, or an empty dict for a program with
    no name or when debasher_doc_mod is missing, fails or times out.
    Raises ValueError or NotImplementedError for a program that
    generate_script refuses.
    """
    if not program.name:
        return {}

    # Deferred import: persistence imports this module, so importing it
    # at module scope here would be circular.
    from .persistence import copy_ext_alias_files

    debasher_mod_dir = program.envVars.get("DEBASHER_MOD_DIR", "")
    # debasher_doc_mod calls add_debasher_process for every process of
    # the script (see _add_program_function), and that fails the whole run
    # for any process with no exec function (debasher::
    # _add_debasher_regular_process in engine/debasher_lib_programs.sh),
    # not just that process. A program being edited often has a process
    # with no code yet, so each one gets a trivial stub, for this check
    # only and never in the saved script
    stubbed_program = _add_stubs_to_processes_without_code(program)

    with tempfile.TemporaryDirectory() as tmp_dir:
        # The engine resolves a relative ext_alias against the directory
        # of the .sh being loaded, here `tmp_dir`, not the home directory:
        # without its file, debasher_doc_mod would abort with "file not
        # found", and the failure, swallowed below, would hide every
        # variable of the program, not only those of that process
        copy_ext_alias_files(stubbed_program, tmp_dir)
        # The process files that the script refers to, for the same reason
        write_code_files(stubbed_program, tmp_dir)
        # debasher_doc_mod derives the expected "_program" function name
        # from the file's own basename (debasher::_get_program_funcname
        # in engine/debasher_lib_modules.sh), which must match what
        # _add_program_function actually emitted.
        script_path = Path(tmp_dir) / f"{program.name}.sh"
        # The whole generated script, not just the preamble, so that a
        # variable bound by something else is seen too. The check of
        # redundant exec functions is skipped: it costs one or two
        # debasher_get_proc_info runs per process, each time the editor of
        # the variables opens, and only keeps a duplicate out of a script
        # that here is thrown away
        # after one debasher_doc_mod run, where it does not matter which
        # copy of a function Bash keeps
        script_path.write_text(generate_script(stubbed_program, skip_redundant_check=True))
        try:
            markdown = run_doc_mod(script_path, debasher_mod_dir, flags=("--show-all-envvars",))
        except RuntimeError:
            # A failure of the tool is a convenience miss, not an error, as
            # _find_processes_provided_by_preamble treats a failing
            # _get_module_provided_code
            return {}
    return parse_all_envvars_markdown(markdown)


def is_provided_by_preamble(name: str, language: str, code: str, preamble: str, debasher_mod_dir: str) -> bool:
    """
    Takes the name, the language and the code of a function, a preamble
    and the DEBASHER_MOD_DIR; returns whether a module that the preamble
    loads, or the preamble itself, already defines that function
    identically. A check that fails counts as not provided, so that the
    caller keeps the code: it can only keep a duplicate, never lose code.
    """
    # debasher_get_proc_info, unlike debasher_doc_mod, never runs the
    # "_program" function of the script nor registers anything through
    # add_debasher_process, so it cannot fail because another process has
    # no code of its own: it looks only at the name it is asked about (see
    # run_get_proc_info)
    try:
        provided = _get_module_provided_code(name, preamble, debasher_mod_dir)
        if not provided:
            return False
        # Both in the printed form of debasher_get_proc_info, so that the
        # comments and the layout of the code do not count
        return provided == _canonicalize_own_code(name, language, code, debasher_mod_dir)
    except RuntimeError:
        return False


def _find_processes_provided_by_preamble(program: Program) -> frozenset[str]:
    """
    Takes a program; returns the names of its processes and sequential
    processes whose code a module that the preamble loads already
    defines, identically, so that writing it again would only duplicate
    the same Bash function.
    """
    debasher_mod_dir = program.envVars.get("DEBASHER_MOD_DIR", "")
    provided: set[str] = set()
    # A sequential process has its code written like that of a process, so
    # a loaded module may provide it too
    for process in [*program.processes, *program.seqProcesses]:
        # An alias embeds no code of its own (see _add_exec_func)
        if process.additionalSpecs.alias or process.additionalSpecs.externalAlias or not process.code:
            continue
        if is_provided_by_preamble(process.name, process.language, process.code, program.preamble, debasher_mod_dir):
            provided.add(process.name)
    return frozenset(provided)


def _refers_to_code_file(process) -> bool:
    """Whether the module refers to the process file of `process` instead
    of embedding its code: a process, or a sequential process, of a
    language other than Bash that has code of its own and no alias."""
    return (
        process.language != "bash"
        and bool(process.code)
        and not process.additionalSpecs.alias
        and not process.additionalSpecs.externalAlias
        and getattr(process, "nodeKind", None) is None
    )


def with_process_files_as_aliases(program: Program) -> Program:
    """
    Takes a program; returns a copy in which every process and sequential
    process that _refers_to_code_file selects is an external alias of its
    process file, or the program itself when there is none.
    """
    # The module refers to the process file, which the artifact holds
    # beside it, and runs it as it is, instead of embedding the code in a
    # heredoc function: only a file knows where it is, so that it imports
    # the files beside it, finds its data and names itself in its errors
    # (see "The process files" in doc/design_doc_webui.md). A Bash function stays
    # embedded, since it relies on the library of the engine. A node of a
    # resident program keeps its heredoc, since the launch record compares
    # the generated script, which has to hold its code
    if not any(_refers_to_code_file(process) for process in [*program.processes, *program.seqProcesses]):
        return program

    def referenced(process):
        if not _refers_to_code_file(process):
            return process
        specs = process.additionalSpecs.model_copy(update={"externalAlias": code_file_path(program.name, process)})
        return process.model_copy(update={"additionalSpecs": specs})

    return program.model_copy(
        update={
            "processes": [referenced(process) for process in program.processes],
            "seqProcesses": [referenced(process) for process in program.seqProcesses],
        }
    )


def generate_script(program: Program, skip_redundant_check: bool = False) -> str:
    """
    Takes a program and whether to skip the check of code that a module of
    the preamble already provides; returns the contents of its
    <program.name>.sh module. The code of a process that a module of the
    preamble defines identically is left out, unless `skip_redundant_check`
    is set. Raises ValueError for a program
    that the module could not express or that the engine would refuse.
    """
    # Refuse what the engine would not take; each option is checked later,
    # as it is written, since its checks need the modes and the connections
    _refuse_bad_seq_processes(program)
    _refuse_module_method_names(program)
    _refuse_bad_option_labels(program)
    if program.programType == "resident":
        # The code of every node is assembled from its parts, never taken
        # from a module that the preamble loads, so there is nothing
        # redundant to leave out.
        return _build_script(resident_program_for_generation(program))
    # Code in another language runs from its process file
    program = with_process_files_as_aliases(program)
    # Leave out the code that the preamble already provides. An empty
    # preamble loads no module and defines nothing, so it provides no code,
    # and the engine is not asked about each process
    check_provided = not skip_redundant_check and bool(program.preamble.strip())
    provided_processes = _find_processes_provided_by_preamble(program) if check_provided else frozenset()
    return _build_script(program, provided_processes=provided_processes)
