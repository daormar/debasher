import itertools
import re
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .debasher_constants import (
    PROCESS_METHOD_DEFINE_OPTS_SUFFIX,
    PROCESS_METHOD_GENERATE_OPTS_SIZE_SUFFIX,
    PROCESS_METHOD_GENERATE_OPTS_SUFFIX,
)
from .doc_mod import (
    parse_module_markdown,
    parse_program_durability,
    parse_program_type,
    run_doc_mod,
    run_doc_mod_all_shared_dirs,
    run_doc_mod_resolve_vars,
    split_seq_process_chunks,
)
from .additional_methods_import import resolve_additional_methods
from .function_files_import import recover_function_files
from .markdown_parsing import (
    ProcessInfoOption,
    parse_proc_info_markdown,
)
from .models import (
    AdditionalSpecs,
    AliasOptMapping,
    ComputationalSpecs,
    ExecutionOptions,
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
from .option_handler_import import ConnectionRef, OptionHandlerResult, SharedDirRef, get_verbatim_manual_code, recover_options_handler
from .resident_import import import_resident_processes
from .verbatim_source import get_module_source_getter, replace_with_verbatim
from .script_generation import SCRIPT_HEADER, defines_bash_function, is_provided_by_preamble

# A top-level bash function definition header: "name()", "name ()",
# "name() {", or the same with a leading "function " keyword, anchored
# to column 0 since that's how every function is written throughout
# data/programs (including the occasional brace-on-the-same-line style,
# e.g. debasher_dynamic_fanout.sh's count_chars() {).
_FUNCTION_DEF_RE = re.compile(r"^(?:function\s+)?[A-Za-z_][A-Za-z0-9_]*\s*\(\s*\)\s*\{?\s*$")


def _get_option_direction(label: str) -> Literal["input", "output"]:
    """Takes the label of an option; returns "output" when the label starts
    with "-out" or "--out", "input" otherwise, as getOptionDirection in
    frontend/src/models/option.ts does."""
    return "output" if label.startswith("-out") or label.startswith("--out") else "input"


def _build_program_option(info: ProcessInfoOption) -> ProgramOption:
    """Takes an option that debasher_get_proc_info documents; returns a new
    option of the program model with its fields, a new id, an empty value
    and its direction taken from the label."""
    return ProgramOption(
        id=str(uuid.uuid4()),
        label=info.label,
        direction=_get_option_direction(info.label),
        dataType=info.dataType,
        description=info.description,
        value="",
        commandLine=info.commandLine,
        mandatory=info.mandatory,
        taskShaping=info.taskShaping,
    )


def _synthesize_option(label: str) -> ProgramOption:
    """Takes the label of an option that a connection names and no
    debasher::explain_opt declares; returns a new option of type string with
    that label, its direction taken from the label."""
    return ProgramOption(
        id=str(uuid.uuid4()),
        label=label,
        direction=_get_option_direction(label),
        dataType="string",
        description="",
        value="",
        commandLine=False,
        mandatory=False,
    )


def _parse_float(raw: str) -> float | None:
    """Takes the raw value of a specification; returns it as a float, or
    None when it is not a number."""
    try:
        return float(raw)
    except ValueError:
        return None


def _parse_whole_number(name: str, field: str, raw: str | None) -> int | None:
    """Takes the name of a process, the name of a specification and its raw
    value; returns the value as an int, or None when it is not given. Raises
    RuntimeError when the value is not a positive whole number."""
    if raw is None:
        return None
    # The engine takes for mem a list of attempts under Slurm and a unit
    # suffix, which the model, a whole number of MB, cannot hold: refused,
    # rather than lost as they were
    if field == "mem" and "," in raw:
        raise RuntimeError(
            f'Process "{name}" gives mem={raw}, a list of attempts, which the web UI cannot hold: '
            "give one value, a whole number of MB, in the module before importing it."
        )
    if field == "mem" and re.fullmatch(r"[0-9]+[KMGT]", raw.strip()):
        raise RuntimeError(
            f'Process "{name}" gives mem={raw}, with a unit, which the web UI cannot hold: '
            "give the memory as a whole number of MB in the module before importing it."
        )
    if not raw.strip().isdigit() or int(raw) == 0:
        raise RuntimeError(
            f'Process "{name}" gives {field}={raw}, which is not a positive whole number: '
            "give a whole number of CPUs and of MB of memory, 1 or more, in the module before importing it."
        )
    return int(raw)


def _build_computational_specs(name: str, raw: dict[str, str]) -> ComputationalSpecs:
    """
    Takes the name of a process and the raw "### Computational
    Specifications" dict that debasher::_show_proc_specs prints for it
    (engine attribute names); returns the typed ComputationalSpecs of the
    model. Attributes the model does not hold (nodes, account, partition,
    throttle) are left out. Raises RuntimeError when cpus or mem is not a
    positive whole number.
    """
    # The specifications that the nodes of a resident program read, which
    # debasher_doc_mod prints only when the process gives them.
    resident = {name: _parse_float(raw[name]) for name in _RESIDENT_NUMERIC_SPECS if name in raw}
    if "max_concurrent_runs" in resident and resident["max_concurrent_runs"] is not None:
        resident["max_concurrent_runs"] = int(resident["max_concurrent_runs"])
    return ComputationalSpecs(
        cpus=_parse_whole_number(name, "cpus", raw.get("cpus")),
        mem=_parse_whole_number(name, "mem", raw.get("mem")),
        time=raw.get("time"),
        batch_sched=raw.get("batch_sched"),
        batch_conda_support=_parse_yes_or_no(raw.get("batch_conda_support")),
        batch_docker_support=_parse_yes_or_no(raw.get("batch_docker_support")),
        **resident,
    )


def _parse_yes_or_no(value):
    """Takes the raw value of a specification written yes or no, or None;
    returns True for "yes" (any case and blanks), False for any other value,
    None when the value is not given."""
    if value is None:
        return None
    return str(value).strip().lower() == "yes"


_RESIDENT_NUMERIC_SPECS = (
    "input_log_max_mb",
    "out_backlog_max_mb",
    "out_backlog_fail_mb",
    "gil_switch_interval_ms",
    "inbound_queue_max_mb",
    "startup_timeout_s",
    "max_concurrent_runs",
    "heartbeat_timeout_s",
)


def _parse_alias_opt_map(raw_value: str | None) -> list[AliasOptMapping]:
    """
    Takes the raw value of the engine's "alias_opt_map" attribute
    ("OLD:NEW[,OLD:NEW...]", see debasher::_validate_alias_opt_map in
    engine/debasher_lib_programs.sh), or None; returns its typed pairs, or
    [] when the value is empty or not given.
    """
    if not raw_value:
        return []
    mappings = []
    for pair in raw_value.split(","):
        old, _, new = pair.partition(":")
        mappings.append(AliasOptMapping(fromLabel=old, toLabel=new))
    return mappings


def _build_additional_specs(raw: dict[str, str]) -> AdditionalSpecs:
    """
    Takes the raw "### Additional Specifications" dict that
    debasher::_show_proc_specs prints for a process; returns the typed
    AdditionalSpecs of the model, with force True when the dict holds
    "force", whatever its value.
    """
    return AdditionalSpecs(
        # "force" (engine value "yes", see script_generation.py's
        # _format_additional_specs) is a boolean by presence alone, so unlike
        # the other fields it is not passed through by value
        force="force" in raw,
        processdeps=raw.get("processdeps"),
        alias=raw.get("alias"),
        aliasOptMap=_parse_alias_opt_map(raw.get("alias_opt_map")),
        externalAlias=raw.get("ext_alias"),
    )


def _extract_preamble(script_path: Path) -> str:
    """
    Takes the path of a script; returns its preamble: the text before its
    first top-level function definition (the whole text without one),
    without the SCRIPT_HEADER line of a generated script and the blank
    lines after it. Returns "" for a script that cannot be read.
    """
    # debasher_doc_mod's Markdown has no preamble (it only runs the _program
    # function, skipping a shebang, comments, `source` or
    # debasher::load_debasher_module calls and constants before the first
    # function), so the preamble is read from the script itself
    try:
        lines = script_path.read_text().splitlines()
    except OSError:
        return ""

    # The header of a generated script is not part of the preamble:
    # keeping it would add one more header to the preamble on each round
    # trip of import and generation
    if lines and lines[0] == SCRIPT_HEADER:
        lines = lines[1:]
        while lines and not lines[0].strip():
            lines = lines[1:]

    # The preamble of the frontend is the Bash written verbatim before
    # every function definition (see script_generation.py's
    # _add_preamble), so the text before the first one is that preamble
    for index, line in enumerate(lines):
        if _FUNCTION_DEF_RE.match(line):
            return "\n".join(lines[:index]).rstrip()

    return "\n".join(lines).rstrip()


# Modes whose resolved OptionsHandler guarantees a task N to actually
# pull from: mirrors option_handler_generation.py's own _TASK_INDEXED_MODES.
_TASK_INDEXED_MODES = {"generator", "array"}


def _find_option_by_label(options: list[ProgramOption], label: str) -> ProgramOption | None:
    """Takes the options of a process and a label; returns the option with
    that label, or None."""
    return next((option for option in options if option.label == label), None)


def _find_option(processes_by_name: dict[str, ProgramProcess], process_name: str, label: str) -> ProgramOption | None:
    """Takes the processes by name, the name of a process and a label;
    returns the option of that process with that label, or None when either
    is missing."""
    process = processes_by_name.get(process_name)
    return _find_option_by_label(process.options, label) if process is not None else None


def _make_edge(source: tuple[ProgramProcess, ProgramOption], target: tuple[ProgramProcess, ProgramOption]) -> ProgramEdge:
    """Takes the (process, option) of an output and of an input; returns a
    new edge between them."""
    return ProgramEdge(
        id=str(uuid.uuid4()),
        sourceProcessId=source[0].id,
        sourceOptionId=source[1].id,
        targetProcessId=target[0].id,
        targetOptionId=target[1].id,
    )


def _downgrade_unverifiable_task_indexed_connections(
    processes: list[ProgramProcess],
    pending_connections: list[tuple[str, ConnectionRef]],
    option_handler_code_by_process: dict[str, dict[str, str]],
    script_path: Path,
    debasher_mod_dir: str,
) -> None:
    """
    Takes the imported processes, the connections recovered for them
    (target process name, connection), the `declare -f` code of the
    options handler methods of each process, the module path and the
    DEBASHER_MOD_DIR; returns nothing. Sets to "manual", with the verbatim
    source of its handler functions, each "generator" or "array"
    process with a task-indexed connection
    (debasher::define_opt_from_proc_task_out "${task_idx}") from a source
    outside _TASK_INDEXED_MODES or outside the program.
    """
    processes_by_name = {process.name: process for process in processes}

    for target_name, connection in pending_connections:
        if not connection.task_indexed:
            continue

        target = processes_by_name.get(target_name)
        if target is None or target.optionsHandler.mode not in _TASK_INDEXED_MODES:
            continue

        # Task N pairs with task N of the source only when the source is
        # sure to have a task N, and script generation writes such a
        # connection only for a pair of _TASK_INDEXED_MODES (see
        # _write_option_definition_lines in option_handler_generation.py): any other
        # source (or one of another module) could not be written back
        source = processes_by_name.get(connection.source_process)
        if source is not None and source.optionsHandler.mode in _TASK_INDEXED_MODES:
            continue

        # As any function kept in "manual" mode, the functions keep their
        # verbatim source
        raw = option_handler_code_by_process.get(target_name, {})
        if target.optionsHandler.mode == "generator":
            functions = [raw.get(PROCESS_METHOD_GENERATE_OPTS_SIZE_SUFFIX), raw.get(PROCESS_METHOD_GENERATE_OPTS_SUFFIX)]
        else:  # "array"
            functions = [raw.get(PROCESS_METHOD_DEFINE_OPTS_SUFFIX)]
        target.optionsHandler = OptionsHandler(
            mode="manual", manualCode=get_verbatim_manual_code(functions, script_path, debasher_mod_dir)
        )


def _find_family_ends(process_name: str, option: ProgramOption, pending_connections: list) -> set[str]:
    """Takes the name of a process, one of its fanout families and the
    connections recovered for the program; returns the names of the
    processes at the other end of the family: those it reads, for an input,
    or those that read it, for an output."""
    ends = set()
    for target_name, connection in pending_connections:
        if option.direction == "input":
            if target_name == process_name and connection.option_label == option.label:
                ends.add(connection.source_process)
        elif connection.source_process == process_name and connection.source_option == option.label:
            ends.add(target_name)
    return ends


def _downgrade_unverifiable_fanout_counts(
    processes: list[ProgramProcess],
    pending_connections: list[tuple[str, ConnectionRef]],
    pending_count_processes: list[tuple[str, str, str]],
    option_handler_code_by_process: dict[str, dict[str, str]],
    script_path: Path,
    debasher_mod_dir: str,
) -> None:
    """
    Takes the imported processes, the connections recovered for them, the
    fanout families counted by the tasks of a process (process, family
    label, process asked), the `declare -f` code of the options handler
    methods of each process, the module path and the DEBASHER_MOD_DIR;
    returns nothing. Sets to "manual", with the verbatim source of its
    _define_opts, each "standard" process with a family whose process
    asked is not the only process at the other end of its connections, or
    is not in "array" or "generator" mode.
    """
    processes_by_name = {process.name: process for process in processes}
    for process_name, fanout_label, count_process in pending_count_processes:
        # Only a family of a "standard" process that the module declares
        process = processes_by_name.get(process_name)
        option = _find_option(processes_by_name, process_name, fanout_label)
        if option is None or process.optionsHandler.mode != "standard":
            continue
        # The count is written back only when it asks the one process at
        # the other end, in "array" or "generator" mode (see
        # _find_fanout_count_process in option_handler_generation.py)
        asked = processes_by_name.get(count_process)
        ends = _find_family_ends(process_name, option, pending_connections)
        if ends == {count_process} and asked is not None and asked.optionsHandler.mode in ("array", "generator"):
            continue
        # Otherwise the process keeps its function, verbatim, in manual mode
        define_opts = option_handler_code_by_process.get(process_name, {}).get(PROCESS_METHOD_DEFINE_OPTS_SUFFIX)
        process.optionsHandler = OptionsHandler(
            mode="manual", manualCode=get_verbatim_manual_code([define_opts], script_path, debasher_mod_dir)
        )

def _find_or_add_option(process: ProgramProcess, label: str) -> ProgramOption:
    """Takes a process and a label that a connection names; returns its
    option of that label, added to it when the process declares none."""
    # An option without debasher::explain_opt is not listed by debasher_doc_mod
    # (an array process defines per-task options such as -id or a connected -in
    # in generate_opts alone): a minimal option gives the edge somewhere to
    # attach in the canvas
    option = _find_option_by_label(process.options, label)
    if option is None:
        option = _synthesize_option(label)
        process.options.append(option)
    return option


def _build_edges(
    processes: list[ProgramProcess],
    pending_connections: list[tuple[str, ConnectionRef]],
) -> list[ProgramEdge]:
    """
    Takes the imported processes and the connections recovered for them
    (target process name, ConnectionRef with names of processes and
    options); returns one edge, by ids, per connection between two
    processes of the program. A connection with a process outside the
    program is dropped; an option missing from its process is added to it
    (see _synthesize_option).
    """
    processes_by_name = {process.name: process for process in processes}
    edges: list[ProgramEdge] = []
    for target_process_name, connection in pending_connections:
        target_process = processes_by_name.get(target_process_name)
        source_process = processes_by_name.get(connection.source_process)
        # A process of another module, loaded apart: dropped rather than
        # left dangling
        if target_process is None or source_process is None:
            continue
        target_option = _find_or_add_option(target_process, connection.option_label)
        source_option = _find_or_add_option(source_process, connection.source_option)
        edges.append(_make_edge((source_process, source_option), (target_process, target_option)))
    return edges

def _get_shared_dir_name(ref: SharedDirRef, resolved_vars: dict[str, str], reachable: set[str]) -> str:
    """Takes a shared directory reference, the values of the variables that
    the engine resolved and the shared directories that the program
    reaches; returns the name that the option takes: the directory, when
    the reference names a reachable one, else the reference as the module
    writes it."""
    name = ref.literal_name if ref.literal_name is not None else resolved_vars.get(ref.var_name, "")
    # A reference that the engine does not confirm (a directory that no
    # module declares, a variable that holds something else) is kept as
    # the module writes it, so that script generation writes the same
    # debasher::define_opt_from_shared_dir again, and the engine checks it and
    # creates its subdirectory as it did
    if not name or name not in reachable:
        name = ref.literal_name if ref.literal_name is not None else f"${{{ref.var_name}}}"
    return name


def _mark_shared_dir_options(processes, pending_shared_dir_refs, reachable: set[str], resolved_vars) -> None:
    """Takes the imported processes, the shared directory references of their
    options, the reachable shared directories and the values of the
    resolved variables; returns nothing, and puts each option with a
    reference on "shared_dir" with its name."""
    processes_by_name = {process.name: process for process in processes}
    for process_name, option_label, ref in pending_shared_dir_refs:
        option = _find_option(processes_by_name, process_name, option_label)
        if option is not None:
            option.channel = "shared_dir"
            option.value = _get_shared_dir_name(ref, resolved_vars, reachable)


def _confirm_shared_dir_options(
    processes: list[ProgramProcess],
    pending_shared_dir_refs: list[tuple[str, str, SharedDirRef]],
    script_path: Path,
    debasher_mod_dir: str,
) -> None:
    """
    Takes the imported processes, the shared directory references recovered
    for their options (process name, option label, SharedDirRef, see
    option_handler_import.py), the script and the DEBASHER_MOD_DIR to run
    with; returns nothing. Sets channel "shared_dir" on each option with a
    reference: the directory name when the reference resolves to a shared
    directory that the program reaches (--show-all-shdirs), else the
    reference as the module writes it. Raises RuntimeError as run_doc_mod
    does.
    """
    # Without references the reachable set is not asked for at all
    if not pending_shared_dir_refs:
        return
    all_shared_dirs = run_doc_mod_all_shared_dirs(script_path, debasher_mod_dir)
    # A bare variable given to debasher::get_absolute_shdirname
    # (`debasher::get_absolute_shdirname ${SOME_BASENAME}`) is resolved to the
    # name it holds without running the process function that contains it
    var_names = sorted({ref.var_name for _, _, ref in pending_shared_dir_refs if ref.var_name})
    resolved_vars = run_doc_mod_resolve_vars(script_path, var_names, debasher_mod_dir) if var_names else {}
    _mark_shared_dir_options(processes, pending_shared_dir_refs, set(all_shared_dirs), resolved_vars)


def _group_shared_dir_options(processes: list[ProgramProcess]) -> dict[str, tuple[list, list]]:
    """Takes the imported processes; returns, by shared directory, its
    writers and its readers, as lists of (process, option) of the
    "shared_dir" outputs and inputs that name it."""
    groups: dict[str, tuple[list, list]] = {}
    for process in processes:
        for option in process.options:
            if option.channel == "shared_dir" and option.value:
                outputs, inputs = groups.setdefault(option.value, ([], []))
                (outputs if option.direction == "output" else inputs).append((process, option))
    return groups


def _build_shared_dir_edges(processes: list[ProgramProcess]) -> list[ProgramEdge]:
    """
    Takes the imported processes; returns one edge for each pair of a
    "shared_dir" output and a "shared_dir" input of two different
    processes that name the same directory, whatever their subpaths.
    """
    # The edges a canvas would get by hand (see the fan-in rule of
    # isValidEdge in frontend/src/models/connections.ts), N writers and M
    # readers of a directory giving N*M edges. They only document: script
    # generation writes a "shared_dir" option without its connections
    edges: list[ProgramEdge] = []
    for outputs, inputs in _group_shared_dir_options(processes).values():
        for source, target in itertools.product(outputs, inputs):
            # No edge from a process to itself
            if source[0] is target[0]:
                continue
            edges.append(_make_edge(source, target))
    return edges

def _build_seq_process(name: str, chunk: str, script_path: Path, debasher_mod_dir: str) -> SeqProcess:
    """
    Takes the name of a sequential process, its section of the module
    documentation (see doc_mod.split_seq_process_chunks), the path of the
    module and DEBASHER_MOD_DIR; returns the SeqProcess, with its code
    replaced by its verbatim source as the code of a process is, and only
    the specifications that a sequential process has.
    """
    info = parse_proc_info_markdown(chunk)
    comp = _build_computational_specs(name, info.computationalSpecs)
    add = _build_additional_specs(info.additionalSpecs)
    return SeqProcess(
        id=str(uuid.uuid4()),
        name=name,
        description=info.description,
        language=info.language,
        code=replace_with_verbatim(info.code, get_module_source_getter(script_path, debasher_mod_dir)),
        computationalSpecs=SeqComputationalSpecs(cpus=comp.cpus, mem=comp.mem, time=comp.time),
        additionalSpecs=SeqAdditionalSpecs(
            alias=add.alias,
            aliasOptMap=add.aliasOptMap,
            externalAlias=add.externalAlias,
            sched=info.additionalSpecs.get("sched"),
        ),
    )


@dataclass
class _ModuleDescription:
    """What import reads of a module before it lays out its processes: its
    header, its processes and their connections, as for a general program."""

    name: str
    description: str
    shared_dirs: list[str]
    program_type: str
    durability: str
    processes: list[ProgramProcess]
    edges: list[ProgramEdge]
    seq_processes: list[SeqProcess]


def _apply_handler_result(options: list[ProgramOption], result: OptionHandlerResult) -> None:
    """Takes the options of a process and the result of the recovery of its
    options handler; returns nothing, and gives each option what the
    option definition functions say of it: its value, its option channel,
    its mirror and fifo tag, whether it comes from the process
    specifications, its subpath, and the count source of a fanout family."""
    facts = result.facts
    for option in options:
        value = facts.values.get(option.label)
        if value is not None:
            option.value = value
        # The channel does not follow from the data type: a value descriptor
        # is an output, while a FIFO may be an input that something outside
        # the program writes
        if option.direction == "output" and option.label in facts.value_descriptor_labels:
            option.channel = "value_desc"
        if option.label in facts.fifo_labels:
            option.channel = "fifo"
        if option.label in facts.mirrored_fifo_labels:
            option.mirror = True
        # The fifo tag of a resident program ("external" or "control"),
        # written where a general program writes --mirror
        if option.channel == "fifo":
            option.fifoTag = facts.fifo_tags.get(option.label)
        # Not a channel: the value is the name of the specification
        if option.label in facts.procspec_labels:
            option.fromProcessSpec = True
        # The process output directory is what the process produces
        if option.direction == "output" and option.label in facts.process_outdir_labels:
            option.channel = "process_outdir"
            option.value = ""
        # The subpath of a shared or task subdirectory, which stays on the
        # two channels of a directory (see _describe_module)
        option.subpath = facts.subpaths.get(option.label, "")
    # The count source of a family, by its label, becomes the id of the
    # option of the same process, as the editor stores it
    for fanout_label, count_source_label in facts.fanout_count_source_labels.items():
        fanout_option = _find_option_by_label(options, fanout_label)
        count_source_option = _find_option_by_label(options, count_source_label)
        if fanout_option is not None and count_source_option is not None:
            fanout_option.countSourceOptionId = count_source_option.id


def _build_process(name: str, info, result: OptionHandlerResult, script_path: Path, debasher_mod_dir: str) -> ProgramProcess:
    """Takes the name of a process, what the engine describes of it, the
    result of the recovery of its options handler, the module path and the
    DEBASHER_MOD_DIR; returns the process of the model."""
    options = [_build_program_option(option) for option in info.options]
    _apply_handler_result(options, result)
    process = ProgramProcess(
        id=str(uuid.uuid4()),
        name=name,
        description=info.description,
        # The module says nothing about positions: the frontend places the
        # imported processes (see programLayout.ts)
        position=Position(x=0, y=0),
        options=options,
        optionsHandler=result.handler,
        language=info.language,
        code=replace_with_verbatim(info.code, get_module_source_getter(script_path, debasher_mod_dir)),
        computationalSpecs=_build_computational_specs(name, info.computationalSpecs),
        additionalSpecs=_build_additional_specs(info.additionalSpecs),
        additionalMethods=resolve_additional_methods(info.methods, script_path, debasher_mod_dir),
    )
    recover_function_files(process, script_path.resolve().parent)
    return process


def _describe_module(script_path: Path, debasher_mod_dir: str) -> _ModuleDescription:
    """
    Takes the path of a module and the DEBASHER_MOD_DIR; returns what the
    engine describes of it, in the pieces of the model: its name,
    description, type, durability and shared directories, its processes and
    their edges, the shared directories it reaches and its sequential
    processes, the processes of a resident program still as those of a
    general one. Raises RuntimeError as run_doc_mod does.
    """
    markdown = run_doc_mod(script_path, debasher_mod_dir)
    name, description, shared_dirs, chunks = parse_module_markdown(markdown)
    process_chunks, seq_process_chunks = split_seq_process_chunks(chunks)
    program_type = parse_program_type(markdown)
    durability = parse_program_durability(markdown)

    processes: list[ProgramProcess] = []
    pending_connections: list[tuple[str, ConnectionRef]] = []
    pending_shared_dir_refs: list[tuple[str, str, SharedDirRef]] = []
    pending_count_processes: list[tuple[str, str, str]] = []
    option_handler_code_by_process: dict[str, dict[str, str]] = {}

    for process_name, chunk in process_chunks:
        info = parse_proc_info_markdown(chunk)
        option_handler_code_by_process[process_name] = info.optionHandler
        result = recover_options_handler(info.optionHandler, script_path, debasher_mod_dir)
        processes.append(_build_process(process_name, info, result, script_path, debasher_mod_dir))
        # What can only be judged once every process is read
        pending_count_processes.extend(
            (process_name, fanout_label, count_process)
            for fanout_label, count_process in result.facts.fanout_count_processes.items()
        )
        pending_connections.extend((process_name, connection) for connection in result.facts.connections)
        pending_shared_dir_refs.extend(
            (process_name, option_label, ref) for option_label, ref in result.facts.shared_dir_refs.items()
        )

    _downgrade_unverifiable_task_indexed_connections(
        processes, pending_connections, option_handler_code_by_process, script_path, debasher_mod_dir
    )
    _downgrade_unverifiable_fanout_counts(
        processes,
        pending_connections,
        pending_count_processes,
        option_handler_code_by_process,
        script_path,
        debasher_mod_dir,
    )

    _confirm_shared_dir_options(processes, pending_shared_dir_refs, script_path, debasher_mod_dir)

    # Only the two channels of a directory take a subpath
    for process in processes:
        for option in process.options:
            if option.channel not in ("shared_dir", "process_outdir"):
                option.subpath = ""

    edges = _build_edges(processes, pending_connections) + _build_shared_dir_edges(processes)
    return _ModuleDescription(
        name=name,
        description=description,
        shared_dirs=shared_dirs,
        program_type=program_type,
        durability=durability,
        processes=processes,
        edges=edges,
        seq_processes=[
            _build_seq_process(seq_process_name, chunk, script_path, debasher_mod_dir)
            for seq_process_name, chunk in seq_process_chunks
        ],
    )


# The name of the module that read_preamble_processes writes around a
# preamble: a name that a module loaded by a preamble is unlikely to take.
_PREAMBLE_MODULE_NAME = "webui_preamble_processes"


def read_preamble_processes(
    preamble: str, process_names: list[str], debasher_mod_dir: str = ""
) -> tuple[list[ProgramProcess], list[ProgramEdge]]:
    """
    Takes a preamble, the names of the processes that it defines (see
    debasher_list_proc_names) and the DEBASHER_MOD_DIR; returns those
    processes and their connections, refusing none. Raises RuntimeError as
    run_doc_mod does.
    """
    if not process_names:
        return [], []
    # A resident module made of the preamble and a program that adds every
    # process, so that a node is read together with the Supervisor that
    # recognizes its heartbeat channel (see resident_import.reuse_node)
    name = _PREAMBLE_MODULE_NAME
    added = "\n".join(f'    debasher::add_debasher_process "{process}" ""' for process in process_names)
    module = (
        f"{preamble}\n\n"
        f"{name}_document()\n{{\n    :\n}}\n\n"
        f"{name}_shared_dirs()\n{{\n    :\n}}\n\n"
        f'{name}_program_type()\n{{\n    debasher::program_type "resident"\n}}\n\n'
        f"{name}_program()\n{{\n{added}\n}}\n"
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        script_path = Path(tmp_dir) / f"{name}.sh"
        script_path.write_text(module)
        # The processes as a general program has them: the caller reads a
        # node together with its Supervisor itself
        read = _describe_module(script_path, debasher_mod_dir)
    return read.processes, read.edges


def _move_alias_targets_into_preamble(
    preamble: str, members: list, debasher_mod_dir: str
) -> str:
    """
    Takes the preamble read from a module, its processes and sequential
    processes, and the DEBASHER_MOD_DIR; returns the preamble with the code
    of each plain function that an alias runs and that the module itself
    defines, once. Such an alias is left without code of its own.
    """
    # The engine reports, as the code of an alias, that of the function it
    # runs (see "Code that a loaded module already provides"). For a function that is not a process of
    # the program, that copy would be the only one in the model, held by
    # every alias of it; the preamble holds it once, by name
    own_names = {member.name for member in members}
    moved: set[str] = set()
    for member in members:
        target = member.additionalSpecs.alias
        if not target or member.additionalSpecs.externalAlias or target in own_names:
            continue
        if member.language != "bash" or not defines_bash_function(member.code, target):
            continue
        code, member.code = member.code, ""
        # A function that a module of the preamble defines identically
        # comes with that module; one that it defines otherwise is written,
        # since in the module its own definition, loaded later, was the one
        # that ran
        if target in moved or is_provided_by_preamble(target, "bash", code, preamble, debasher_mod_dir):
            continue
        moved.add(target)
        preamble = f"{preamble.rstrip()}\n\n{code}" if preamble.strip() else code
    return preamble


def import_program_from_script(script_path: Path, debasher_mod_dir: str = "") -> Program:
    """
    Takes the path of a module and the DEBASHER_MOD_DIR to read it with;
    returns the program that the engine describes, with the preamble read
    from the script and the execution options at their defaults. Raises
    RuntimeError as run_doc_mod does, and ResidentImportRefused for a
    resident program that cannot be imported.
    """
    read = _describe_module(script_path, debasher_mod_dir)
    processes, edges = read.processes, read.edges
    preamble = _move_alias_targets_into_preamble(
        _extract_preamble(script_path), [*processes, *read.seq_processes], debasher_mod_dir
    )
    if read.program_type == "resident":
        # Turns the processes into nodes and removes the Supervisor wiring,
        # or refuses the program (see resident_import.py).
        edges = import_resident_processes(processes, edges)

    return Program(
        id=str(uuid.uuid4()),
        name=read.name,
        programType=read.program_type,
        durability=read.durability,
        description=read.description,
        preamble=preamble,
        # Kept so that the program still finds its modules afterwards (when
        # it runs, or when the info of a process is read from its preamble)
        envVars={"DEBASHER_MOD_DIR": debasher_mod_dir} if debasher_mod_dir else {},
        homeDir="",
        outputDir="",
        importDir=str(script_path.resolve().parent),
        # Matches the frontend's ExecutionOptionsEditor/createEmptyProgram
        # default, so an imported program still gets a real --sched value
        # (see routers/execution.py) if it's run without ever opening
        # that dialog.
        executionOptions=ExecutionOptions(scheduler="BUILTIN"),
        programOptions={},
        sharedDirs=read.shared_dirs,
        processes=processes,
        seqProcesses=read.seq_processes,
        edges=edges,
    )
