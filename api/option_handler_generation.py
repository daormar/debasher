"""
The definition of the options of each process in the module that script
generation writes: the rules that write each option, the fanout families,
the option definition functions of the four modes of the options handler,
the maps of the connections and the normalization of the connected inputs
with their refusals (see "Option definitions" in doc/design_doc_webui.md).
"""

import re

from .bash_text import INDENT, indent_block, quote_func_file_path
from .debasher_constants import (
    PROCESS_METHOD_DEFINE_OPTS_SUFFIX,
    PROCESS_METHOD_GENERATE_OPTS_SIZE_SUFFIX,
    PROCESS_METHOD_GENERATE_OPTS_SUFFIX,
    TASK_IDX_VAR,
)
from .models import Program, ProgramOption
from .topology import get_tasks_file_path


def _get_fifo_tag_flag(option) -> str:
    """Takes an option; returns its fifo tag, which only a resident program
    gives, as the flag that ends its debasher::define_fifo_opt, after
    --mirror, or an empty string."""
    return f" --{option.fifoTag}" if option.fifoTag else ""


def _write_define_opts_func_header():
    """Takes nothing; returns the fixed lines that open an option definition
    function: the arguments that the engine calls it with, and the empty
    option list."""
    lines = []
    lines.append(INDENT + "# Initialize variables")
    lines.append(INDENT + "local cmdline=$1")
    lines.append(INDENT + "local process_spec=$2")
    lines.append(INDENT + "local process_name=$3")
    lines.append(INDENT + "local process_outdir=$4")
    lines.append(INDENT + "local optlist=\"\"")
    return lines


def _write_generate_opts_func_header():
    """Takes nothing; returns the fixed lines that open a _generate_opts:
    those of an option definition function, and the index of the task."""
    # The engine calls _generate_opts with the index of the task as a fifth
    # argument (see debasher_lib_processes.sh)
    lines = _write_define_opts_func_header()
    lines.insert(-1, INDENT + f"local {TASK_IDX_VAR}=$5")
    return lines


def _write_define_opts_func_foot():
    """Takes nothing; returns the fixed line that ends an option definition
    function, which saves the list as the options of its task."""
    lines = []
    lines.append(INDENT + "debasher::save_opt_list optlist")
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
    # other end (debasher::define_opt_from_proc_task_out), whatever that writes
    is_fanout = process.optionsHandler.mode == "standard" and is_fanout_label(option.label)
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


def refuse_inputs_with_several_connections(program: Program) -> None:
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


def refuse_fifos_with_several_readers(program: Program) -> None:
    """Takes a program; returns nothing. Raises ValueError for an output on
    the option channel "fifo" connected to more than one input, the processes
    in "manual" mode aside, at either end."""
    # Each line of a fifo reaches one of its readers only, so the engine
    # refuses a second one (debasher::_register_fifos_read_by_process). Two
    # connections always meet at the fifo of the first task, whatever the modes
    # (see _write_connection_lines). What a manual process reads, and whether
    # it writes a fifo or a file, only its own code says
    manual = {process.id for process in program.processes if process.optionsHandler.mode == "manual"}
    options = _map_options_by_key(program)
    inputs_by_output: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for target, sources in _group_sources_by_input(program).items():
        for source in sources:
            if options[source].channel == "fifo" and source[0] not in manual:
                inputs_by_output.setdefault(source, []).append(target)

    processes = {process.id: process.name for process in program.processes}
    for source, targets in inputs_by_output.items():
        if len(targets) < 2:
            continue
        listed = ", ".join(f'"{options[target].label}" of "{processes[target[0]]}"' for target in targets)
        raise ValueError(
            f'Option "{options[source].label}" of "{processes[source[0]]}" is a FIFO connected to {len(targets)} '
            f"inputs ({listed}), and a FIFO has a single reader: each line written into it reaches only one. Give "
            "the process one FIFO output for each reader, or, in a general program, use a file."
        )


def refuse_connected_inputs_with_value_elsewhere(program: Program) -> None:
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


def normalize_connected_inputs(program: Program) -> Program:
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


def map_connections_by_option(program: Program) -> dict[tuple[str, str], Connections]:
    """
    Takes a program; returns, for each target option as (process id, option
    id), the edges connected to it, as (source process name, source option
    label, source process mode) triples. A non-command-line, non-fanout
    input may have more than one entry (fan-in, see isValidEdge in the
    frontend); every other option has at most one, or none.
    """
    processes_by_id = {process.id: process for process in program.processes}
    result: dict[str, list[tuple[str, str, str]]] = {}

    # The edges are the one source of truth about what is connected: an
    # option is connected when it has an entry here, whatever its value
    # holds (the "[proc;opt]" connection sentinel that the frontend derives
    # from the edges is only shown and saved)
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


def map_readers_by_option(program: Program) -> dict[tuple[str, str], Readers]:
    """
    Takes a program; returns, for each source option as (process id, option
    id), the processes that its edges reach, as (target process name,
    target process mode) pairs. Only a fanout family without a count source
    option reads the map (see _find_fanout_count_process): its count is
    then the number of tasks of the process that reads it.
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
# debasher::save_opt_list call per task, numbered 0..N-1, generator via the
# engine calling _generate_opts once per task_idx, array via a loop that calls
# debasher::save_opt_list once per task_idx (see debasher_array_example.sh).
# Only a source in one of these modes can be trusted to actually have a task N
# to connect to; a standard source has only task 0, and a manual source's task
# shape is unknown, so both default to task 0 instead (see
# _write_connection_lines below).
_TASK_INDEXED_MODES = {"generator", "array"}

# The non-"-ith" side of a fanout/fanin pairing: whatever "array"-mode offered
# originally (task-numbered members 0..N-1 to read one-by-one via
# debasher::define_opt_from_proc_task_out/define_opt_from_proc_out), a
# "generator" process also provides, its own tasks are numbered the same way
# (see _TASK_INDEXED_MODES above). The "-ith" side itself stays "standard"-only.
_FANOUT_PARTNER_MODES = {"array", "generator"}


# debasher's own convention (see data/programs/debasher_dynamic_fanout.sh)
# for a dynamic-count family of options on a "standard"-mode process: a
# label ending in "-ith" (e.g. "-outf-ith" standing for "-outf0", "-outf1",
# ...), mirrored from frontend/src/models/option.ts's isFanoutOption/
# getFanoutBaseLabel. Only meaningful on a "standard"-mode process, the
# same label on array/generator/manual is just an ordinary option.
_FANOUT_SUFFIX = "-ith"


def _get_fanout_base_label(label: str) -> str:
    """Takes a fanout family label; returns it without its "-ith" suffix."""
    return label[: -len(_FANOUT_SUFFIX)]


def is_fanout_label(label: str) -> bool:
    """Takes an option label; returns True when the label names a fanout
    family: it ends in "-ith" after a base of its own."""
    if not label.endswith(_FANOUT_SUFFIX):
        return False
    # Excludes the degenerate bare "-ith"/"--ith".
    return _get_fanout_base_label(label).lstrip("-") != ""


def is_fanout_member(label: str, family_label: str) -> bool:
    """Takes the label of an option as a task defines it and that of an option
    of the model; returns True when the second names a fanout family and the
    first one of its members, its base followed by an index."""
    if not is_fanout_label(family_label):
        return False
    base = _get_fanout_base_label(family_label)
    return label.startswith(base) and label[len(base):].isdigit()


def _get_fanout_count_var(count_source_label: str) -> str:
    """Takes the label of a count source option; returns the name of the
    Bash variable that holds its count ("-w" -> "count_w")."""
    # Named after the count source option ("-w" -> "count_w"): the prefix
    # keeps it apart from the fixed variables of the function (cmdline,
    # optlist, the loop's i...), which a label such as "-i" would overwrite.
    # Two families with the same count source both declare it, harmlessly
    return "count_" + (re.sub(r"[^a-zA-Z0-9]+", "_", count_source_label.lstrip("-")) or "n")


def _get_fanout_tasks_count_var(option_label: str) -> str:
    """Takes the label of a fanout family; returns the name of the Bash
    variable that holds its count of tasks ("-reportdir-ith" ->
    "n_reportdir")."""
    # The count of a family counted by the tasks of another process,
    # named after the family itself ("-reportdir-ith" -> "n_reportdir"),
    # so that two families of a process never share it.
    return "n_" + (re.sub(r"[^a-zA-Z0-9]+", "_", _get_fanout_base_label(option_label).lstrip("-")) or "family")


def _find_fanout_count_source_option(process, option):
    """
    Takes a process and one of its fanout families with a count source
    option; returns that count source option. Raises ValueError when the
    process has no such option, or when the option is not on the command
    line or is a task shaping option.
    """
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
    Takes a process, one of its fanout families without a count source
    option, the modes of the processes by name, and the connections into
    and the readers of the family; returns the name of the process whose
    number of tasks counts the family: the process that an input family
    reads, or the one that reads an output family. Raises ValueError when
    the family has no such process, several, or one in a mode other than
    "array" or "generator".
    """
    # Only "array" and "generator" have tasks that a family connects to one
    # by one; the engine answers about either, at the cost, for an "array"
    # process not defined yet, of running its whole option definition again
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
    # connected to (debasher::define_opt_from_proc_task_out)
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
    Takes a process and one of its options; returns nothing. Raises
    ValueError for an option whose value would come from two places at
    once, or whose channel, process spec source or subpath does not fit its
    direction or label.
    """
    # A command line option takes its value from the command line and
    # nowhere else, so it can be neither delivered through an option
    # channel nor taken from the process specifications: the engine itself
    # would take whatever value the process defined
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
    # "shared_dir": always debasher::define_opt_from_shared_dir, regardless of
    # any edges into/out of this option, those exist purely to document how the
    # processes share the directory in the canvas (see the frontend's
    # isValidEdge); the engine derives the dependencies on its own, from an
    # output and an input holding the same path. A subpath is a Bash word,
    # written as it is, like a literal value.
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
    the output it reads: a debasher::define_opt_from_proc_out[_task_out], or
    the read of a member of a fanout family in a scatter.
    Raises ValueError for a scatter into a process of another mode.
    """
    # One connection: an input with several reads a shared directory, and
    # never comes here (see refuse_inputs_with_several_connections)
    conn_proc, conn_opt, conn_mode = connections[0]
    if is_fanout_label(conn_opt) and conn_mode == "standard":
        # A scatter: each task reads the member of the fanout family of a
        # "standard" process that its index names. The source saves the whole
        # family in one option list, so debasher::define_opt_from_proc_out, not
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
    # the channel of its connection (see normalize_connected_inputs)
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
        if process.optionsHandler.mode == "standard" and is_fanout_label(option.label):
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
    # debasher::save_opt_list makes the list the options of the one task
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
            f'{INDENT}debasher::tasks_from_file array {quote_func_file_path(process, get_tasks_file_path(process))} '
            f'{_PY_TASKS_ARGS} || return 1'
        )
        lines.append("")
    elif process.optionsHandler.arrayCode:
        # The user's code builds the array under the fixed name "array"
        lines.append(indent_block(process.optionsHandler.arrayCode, INDENT))
        lines.append("")
    # The engine takes each debasher::save_opt_list of one _define_opts for a
    # task (debasher::_save_opt_list_loop), so no _generate_opts_size is needed.
    # task_idx, the name that generator mode gives its index too, is local, so
    # that the loop never writes a variable of a function of the engine
    lines.append(f"{INDENT}local {TASK_IDX_VAR}")
    lines.append(f'{INDENT}for {TASK_IDX_VAR} in "${{!array[@]}}"; do')
    lines.append(f'{INDENT * 2}local optlist=""')
    for option in process.options:
        lines.extend(
            INDENT * 2 + line
            for line in _write_option_definition_lines(process, option, process_modes, connections_by_option)
        )
    lines.append(f'{INDENT * 2}debasher::save_opt_list optlist')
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
            f"{INDENT}debasher::num_tasks_from_file {quote_func_file_path(process, get_tasks_file_path(process))} {_PY_TASKS_ARGS}"
        )
    elif process.optionsHandler.generatorSizeCode:
        # The user's code as it is, which only has to print the count
        lines.append(indent_block(process.optionsHandler.generatorSizeCode, INDENT))
    lines.append("}")
    return lines


# The arguments that a Python tasks file is called with, after its path:
# those that the engine gives _define_opts and _generate_opts_size
_PY_TASKS_ARGS = '"${cmdline}" "${process_name}" "${process_outdir}"'







def add_opts_handler(process, process_modes, connections_by_option, readers_by_option):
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
