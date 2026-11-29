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
    run_get_verbatim_func_source,
    split_seq_process_chunks,
)
from .additional_methods_import import resolve_additional_methods
from .function_files_import import recover_function_files
from .markdown_parsing import (
    ProcessInfoOption,
    get_function_header_name,
    parse_proc_info_markdown,
    split_function_blocks,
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
from .option_handler_import import ConnectionRef, SharedDirRef, get_verbatim_manual_code, recover_options_handler
from .resident_import import import_resident_processes
from .script_generation import SCRIPT_HEADER, defines_bash_function, is_provided_by_preamble

# A top-level bash function definition header: "name()", "name ()",
# "name() {", or the same with a leading "function " keyword, anchored
# to column 0 since that's how every function is written throughout
# data/programs (including the occasional brace-on-the-same-line style,
# e.g. debasher_dynamic_fanout.sh's count_chars() {).
_FUNCTION_DEF_RE = re.compile(r"^(?:function\s+)?[A-Za-z_][A-Za-z0-9_]*\s*\(\s*\)\s*\{?\s*$")


def _get_option_direction(label: str) -> Literal["input", "output"]:
    """Mirrors frontend/src/models/option.ts's getOptionDirection."""
    return "output" if label.startswith("-out") or label.startswith("--out") else "input"


def _build_program_option(info: ProcessInfoOption) -> ProgramOption:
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
    """
    A minimal stand-in ProgramOption for a label that a recovered
    connection references but that debasher_doc_mod's "Process Options"
    section never declared: expected for array-mode processes, whose
    per-task options (e.g. an -id or a connected -in built directly in
    generate_opts) commonly aren't pre-declared via explain_opt at all
    (see debasher_host_workflow.sh's host2, whose "-inf" only exists
    inside generate_opts). Without this, such a connection would have
    nowhere in the canvas to attach its edge to.
    """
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
    try:
        return float(raw)
    except ValueError:
        return None


def _build_computational_specs(raw: dict[str, str]) -> ComputationalSpecs:
    """
    Maps debasher::_show_proc_specs's raw "### Computational
    Specifications" attribute dict (engine attribute names: cpus, mem,
    time, plus nodes/account/partition/throttle which ComputationalSpecs
    doesn't model and are ignored here) onto the app's typed
    ComputationalSpecs.
    """
    cpus = raw.get("cpus")
    mem = raw.get("mem")
    # The specifications that the nodes of a resident program read, which
    # debasher_doc_mod prints only when the process gives them.
    resident = {name: _parse_float(raw[name]) for name in _RESIDENT_NUMERIC_SPECS if name in raw}
    if "max_concurrent_runs" in resident and resident["max_concurrent_runs"] is not None:
        resident["max_concurrent_runs"] = int(resident["max_concurrent_runs"])
    return ComputationalSpecs(
        cpus=_parse_float(cpus) if cpus is not None else None,
        mem=_parse_float(mem) if mem is not None else None,
        time=raw.get("time"),
        batch_sched=raw.get("batch_sched"),
        batch_conda_support=_parse_yes_or_no(raw.get("batch_conda_support")),
        batch_docker_support=_parse_yes_or_no(raw.get("batch_docker_support")),
        **resident,
    )


def _parse_yes_or_no(value):
    """The bool of a specification written yes or no, None when not given."""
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
    Parses the engine's "alias_opt_map" attribute value
    ("OLD:NEW[,OLD:NEW...]", see
    debasher::_validate_alias_opt_map in
    engine/debasher_lib_programs.sh) into the app's typed pairs.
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
    Maps debasher::_show_proc_specs's raw "### Additional
    Specifications" attribute dict onto the app's typed AdditionalSpecs.
    "force" (engine value "yes", see script_generation.py's
    _format_additional_specs) is treated as a boolean by presence alone, so
    unlike the other fields it isn't passed through by value.
    """
    return AdditionalSpecs(
        force="force" in raw,
        processdeps=raw.get("processdeps"),
        alias=raw.get("alias"),
        aliasOptMap=_parse_alias_opt_map(raw.get("alias_opt_map")),
        externalAlias=raw.get("ext_alias"),
    )


def _get_verbatim_code(script_path: Path, code: str, debasher_mod_dir: str) -> str:
    """
    Takes the script being imported, the `declare -f` code of one of its
    processes (from debasher_doc_mod's Markdown, see
    parse_proc_info_markdown) and the DEBASHER_MOD_DIR to run with; returns
    that code with each of its functions replaced by its verbatim source
    in the script (comments and indentation intact). Never fails: a
    function whose source cannot be recovered (no header line naming it,
    the tool missing, the scan failing) keeps its `declare -f` block.
    """
    if not code:
        return code
    upgraded_blocks = []
    # `code` may bundle more than one function (debasher::_show_proc_
    # implem_bash_func adds any helper of the same script that the exec
    # function calls), so each block is upgraded on its own: upgrading
    # the whole of it to the source of the function named on its first
    # line would drop every other function in it
    for block in split_function_blocks(code):
        funcname = get_function_header_name(block)
        verbatim = run_get_verbatim_func_source(script_path, funcname, debasher_mod_dir) if funcname else None
        upgraded_blocks.append(verbatim if verbatim else block)
    return "\n\n".join(upgraded_blocks)


def _extract_preamble(script_path: Path) -> str:
    """
    Takes the path of a script; returns its preamble: the text before its
    first top-level function definition (the whole text without one),
    without the SCRIPT_HEADER line of a generated script and the blank
    lines after it. Returns "" for a script that cannot be read.
    """
    # debasher_doc_mod's Markdown has no preamble (it only runs the
    # _program function, skipping a shebang, comments, `source` or
    # load_debasher_module calls and constants before the first function),
    # so the preamble is read from the script itself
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
# pull from: mirrors script_generation.py's own _TASK_INDEXED_MODES.
_TASK_INDEXED_MODES = {"generator", "array"}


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
    process with a task-indexed connection (define_opt_from_proc_task_out
    "${task_idx}") from a source outside _TASK_INDEXED_MODES or outside
    the program.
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
        # _write_option_definition_lines in script_generation.py): any other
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

    # The model counts a family without a count source option only by the
    # tasks of the process at the other end of its connections, in "array"
    # or "generator" mode (see _find_fanout_count_process in
    # script_generation.py): asking any other process could not be written
    # back
    for process_name, fanout_label, count_process in pending_count_processes:
        process = processes_by_name.get(process_name)
        if process is None or process.optionsHandler.mode != "standard":
            continue
        option = next((o for o in process.options if o.label == fanout_label), None)
        if option is None:
            continue
        if option.direction == "input":
            ends = {
                connection.source_process
                for target_name, connection in pending_connections
                if target_name == process_name and connection.option_label == fanout_label
            }
        else:
            ends = {
                target_name
                for target_name, connection in pending_connections
                if connection.source_process == process_name and connection.source_option == fanout_label
            }
        asked = processes_by_name.get(count_process)
        if ends == {count_process} and asked is not None and asked.optionsHandler.mode in ("array", "generator"):
            continue
        raw = option_handler_code_by_process.get(process_name, {})
        define_opts = raw.get(PROCESS_METHOD_DEFINE_OPTS_SUFFIX)
        process.optionsHandler = OptionsHandler(
            mode="manual", manualCode=get_verbatim_manual_code([define_opts], script_path, debasher_mod_dir)
        )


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

        # An option without explain_opt is not listed by debasher_doc_mod
        # (an array process defines per-task options such as -id or a
        # connected -in in generate_opts alone): a minimal option gives the
        # edge somewhere to attach in the canvas
        target_option = next(
            (option for option in target_process.options if option.label == connection.option_label),
            None,
        )
        if target_option is None:
            target_option = _synthesize_option(connection.option_label)
            target_process.options.append(target_option)

        source_option = next(
            (option for option in source_process.options if option.label == connection.source_option),
            None,
        )
        if source_option is None:
            source_option = _synthesize_option(connection.source_option)
            source_process.options.append(source_option)

        edges.append(
            ProgramEdge(
                id=str(uuid.uuid4()),
                sourceProcessId=source_process.id,
                sourceOptionId=source_option.id,
                targetProcessId=target_process.id,
                targetOptionId=target_option.id,
            )
        )

    return edges


def _confirm_shared_dir_options(
    processes: list[ProgramProcess],
    pending_shared_dir_refs: list[tuple[str, str, SharedDirRef]],
    script_path: Path,
    debasher_mod_dir: str,
) -> list[str]:
    """
    Takes the imported processes, the shared directory references recovered
    for their options (process name, option label, SharedDirRef, see
    option_handler_import.py), the script and the DEBASHER_MOD_DIR to run
    with; returns every shared directory reachable from the program
    (--show-all-shdirs), or [] without references. Sets channel
    "shared_dir" on each option with a reference: the directory name when
    the reference resolves to one of them, else the reference as the
    module writes it. Raises RuntimeError as run_doc_mod does.
    """
    # Without references the reachable set is not asked for at all
    if not pending_shared_dir_refs:
        return []

    # The reachable set is needed for the check below, and returned for
    # Program.availableSharedDirs from the same call
    all_shared_dirs = run_doc_mod_all_shared_dirs(script_path, debasher_mod_dir)
    all_shared_dirs_set = set(all_shared_dirs)

    # A bare variable given to get_absolute_shdirname (`get_absolute_shdirname
    # ${SOME_BASENAME}`) is resolved to the name it holds without running
    # the process function that contains it
    var_names = sorted({ref.var_name for _, _, ref in pending_shared_dir_refs if ref.var_name})
    resolved_vars = run_doc_mod_resolve_vars(script_path, var_names, debasher_mod_dir) if var_names else {}

    processes_by_name = {process.name: process for process in processes}
    for process_name, option_label, ref in pending_shared_dir_refs:
        name = ref.literal_name if ref.literal_name is not None else resolved_vars.get(ref.var_name, "")
        # A reference that the engine does not confirm (a directory that no
        # module declares, a variable that holds something else) is kept as
        # the module writes it, so that script generation writes the same
        # define_opt_from_shared_dir again, and the engine checks it and
        # creates its subdirectory as it did
        if not name or name not in all_shared_dirs_set:
            name = ref.literal_name if ref.literal_name is not None else f"${{{ref.var_name}}}"
        process = processes_by_name.get(process_name)
        if process is None:
            continue
        option = next((o for o in process.options if o.label == option_label), None)
        if option is None:
            continue
        option.channel = "shared_dir"
        option.value = name

    return all_shared_dirs


def _build_shared_dir_edges(processes: list[ProgramProcess]) -> list[ProgramEdge]:
    """
    Takes the imported processes; returns one edge for each pair of a
    "shared_dir" output and a "shared_dir" input of two different
    processes that name the same directory, whatever their subpaths.
    """
    # The edges a canvas would get by hand (see the fan-in rule of
    # isValidEdge in frontend/src/models/connections.ts), so N writers and M
    # readers of a directory give N*M edges. They only document: script
    # generation writes a "shared_dir" option without its connections
    options_by_value: dict[str, list[tuple[ProgramProcess, ProgramOption]]] = {}
    for process in processes:
        for option in process.options:
            if option.channel == "shared_dir" and option.value:
                options_by_value.setdefault(option.value, []).append((process, option))

    edges: list[ProgramEdge] = []
    for owned_options in options_by_value.values():
        outputs = [pair for pair in owned_options if pair[1].direction == "output"]
        inputs = [pair for pair in owned_options if pair[1].direction == "input"]
        for source_process, source_option in outputs:
            for target_process, target_option in inputs:
                if source_process is target_process:
                    continue
                edges.append(
                    ProgramEdge(
                        id=str(uuid.uuid4()),
                        sourceProcessId=source_process.id,
                        sourceOptionId=source_option.id,
                        targetProcessId=target_process.id,
                        targetOptionId=target_option.id,
                    )
                )
    return edges


def _build_seq_process(name: str, chunk: str, script_path: Path, debasher_mod_dir: str) -> SeqProcess:
    """
    A sequential process from its section of the module documentation (see
    doc_mod.split_seq_process_chunks), with its code replaced by its
    verbatim source as the code of a process is, and only the
    specifications that a sequential process has (see SeqComputationalSpecs
    and SeqAdditionalSpecs).
    """
    info = parse_proc_info_markdown(chunk)
    comp = _build_computational_specs(info.computationalSpecs)
    add = _build_additional_specs(info.additionalSpecs)
    return SeqProcess(
        id=str(uuid.uuid4()),
        name=name,
        description=info.description,
        language=info.language,
        code=_get_verbatim_code(script_path, info.code, debasher_mod_dir),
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
    available_shared_dirs: list[str]
    seq_processes: list[SeqProcess]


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
        options = [_build_program_option(option) for option in info.options]
        option_handler_code_by_process[process_name] = info.optionHandler

        result = recover_options_handler(info.optionHandler, script_path, debasher_mod_dir)
        for option in options:
            value = result.facts.values.get(option.label)
            if value is not None:
                option.value = value
            # channel is independent of dataType (see models.py): a
            # value_desc option is always output-direction (that call
            # defines an output's own value, the consuming side just
            # connects normally, it never marks itself value_desc), but
            # fifo isn't direction-restricted: a process can legitimately
            # open an *input* on a fifo it rendezvous on by name rather
            # than a plain connection (see debasher_cycle_trigger_
            # interactive.sh's worker, whose "-threshold" is an input
            # fifo that something outside the program writes).
            if option.direction == "output" and option.label in result.facts.value_descriptor_labels:
                option.channel = "value_desc"
            if option.label in result.facts.fifo_labels:
                option.channel = "fifo"
            if option.label in result.facts.mirrored_fifo_labels:
                option.mirror = True
            # The fifo tag of a resident program ("external" or "control"),
            # written where a general program writes --mirror.
            if option.channel == "fifo":
                option.fifoTag = result.fifo_tags.get(option.label)
            # Not a channel (see ProgramOption.fromProcessSpec): a
            # process-spec-sourced option is an ordinary literal once
            # resolved, this only flags where the value in `option.value`
            # (the spec attribute's name, e.g. "cpus") came from.
            if option.label in result.facts.procspec_labels:
                option.fromProcessSpec = True
            # The process output directory is what the process produces
            if option.direction == "output" and option.label in result.facts.process_outdir_labels:
                option.channel = "process_outdir"
                option.value = ""
            # The subpath of a shared or task subdirectory, which stays on
            # the two channels of a directory (see below)
            option.subpath = result.facts.subpaths.get(option.label, "")

        # Resolve each recovered fanout family's count-source label (see
        # OptionHandlerResult.fanout_count_source_labels) into the
        # actual sibling ProgramOption's id, now that both have real
        # ones: mirrors OptionEditor.tsx's own dropdown, which stores
        # the same kind of same-process option reference.
        for fanout_label, count_source_label in result.facts.fanout_count_source_labels.items():
            fanout_option = next((option for option in options if option.label == fanout_label), None)
            count_source_option = next((option for option in options if option.label == count_source_label), None)
            if fanout_option is not None and count_source_option is not None:
                fanout_option.countSourceOptionId = count_source_option.id

        pending_count_processes.extend(
            (process_name, fanout_label, count_process)
            for fanout_label, count_process in result.facts.fanout_count_processes.items()
        )
        pending_connections.extend((process_name, connection) for connection in result.facts.connections)
        pending_shared_dir_refs.extend(
            (process_name, option_label, ref) for option_label, ref in result.facts.shared_dir_refs.items()
        )

        processes.append(
            ProgramProcess(
                id=str(uuid.uuid4()),
                name=process_name,
                description=info.description,
                # The module says nothing about positions: the frontend
                # places the imported processes (see programLayout.ts).
                position=Position(x=0, y=0),
                options=options,
                optionsHandler=result.handler,
                language=info.language,
                code=_get_verbatim_code(script_path, info.code, debasher_mod_dir),
                computationalSpecs=_build_computational_specs(info.computationalSpecs),
                additionalSpecs=_build_additional_specs(info.additionalSpecs),
                additionalMethods=resolve_additional_methods(info.methods, script_path, debasher_mod_dir),
            )
        )
        recover_function_files(processes[-1], script_path.resolve().parent)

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

    available_shared_dirs = _confirm_shared_dir_options(
        processes, pending_shared_dir_refs, script_path, debasher_mod_dir
    )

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
        available_shared_dirs=available_shared_dirs,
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
    The processes that a preamble defines, `process_names` (see
    debasher_list_proc_names), and their connections, read as those of a
    resident module made of the preamble and a program that adds every one
    of them, so that a node can be read together with its Supervisor (see
    resident_import.reuse_node). Nothing is refused here.
    """
    if not process_names:
        return [], []
    name = _PREAMBLE_MODULE_NAME
    added = "\n".join(f'    add_debasher_process "{process}" ""' for process in process_names)
    module = (
        f"{preamble}\n\n"
        f"{name}_document()\n{{\n    :\n}}\n\n"
        f"{name}_shared_dirs()\n{{\n    :\n}}\n\n"
        f'{name}_program_type()\n{{\n    program_type "resident"\n}}\n\n'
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
    Takes the path of a DeBasher script and the DEBASHER_MOD_DIR to run
    debasher_doc_mod with ("" for none); returns the Program read from the
    Markdown of debasher_doc_mod: its name, description, type, durability
    and shared directories, its processes (description, options, code,
    specifications, additional methods) and sequential processes, and the
    preamble read from the script itself (see _extract_preamble). The
    options handler mode, the option values and the connections of each
    process are recovered as far as option_handler_import.py can parse its
    handler code; one it cannot verify falls back to "manual" with that
    code kept, which runs as before but may show fewer connections. The
    execution and program options are left at their defaults.
    Raises RuntimeError as run_doc_mod does, and ResidentImportRefused for
    a resident program that cannot be imported (see resident_import.py).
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
        sourceDir=str(script_path.resolve().parent),
        # Matches the frontend's ExecutionOptionsEditor/createEmptyProgram
        # default, so an imported program still gets a real --sched value
        # (see routers/execution.py) if it's run without ever opening
        # that dialog.
        executionOptions=ExecutionOptions(scheduler="BUILTIN"),
        programOptions={},
        sharedDirs=read.shared_dirs,
        availableSharedDirs=read.available_shared_dirs,
        processes=processes,
        seqProcesses=read.seq_processes,
        edges=edges,
    )
