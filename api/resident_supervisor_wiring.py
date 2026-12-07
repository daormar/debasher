"""
The Supervisor wiring of a resident program (see "The Supervisor and its wiring"
and "Generating and importing the Supervisor wiring" in
doc/design_doc_webui.md): the channels between the Supervisor and the nodes,
which the program model never holds. Script generation derives them from whether
the program has a Supervisor, from its nodes and from which of them are
initiators, and adds them to a copy of the program as options and connections
(SupervisorWiring), so that the options of the wiring are written by the same
rules as those of the user. Their labels are fixed, and no option of the user
may take them. """

import uuid
from dataclasses import dataclass

from .debasher_constants import TASK_IDX_VAR
from .models import Program, ProgramEdge, ProgramOption, ProgramProcess

# The labels of the Supervisor wiring on a node, which no option of the user
# may take.
HEARTBEAT_LABEL = "-outhb"
CONTROL_LABEL = "-control"
RESERVED_NODE_LABELS = (HEARTBEAT_LABEL, CONTROL_LABEL)

# The labels of the Supervisor wiring on the Supervisor that do not depend
# on a node.
MANUAL_LABEL = "-manual"
NO_HOLD_FIFOS_LABEL = "-no-hold-fifos"

_TASK_INDEXED_MODES = {"array", "generator"}


def get_heartbeat_label(process_name: str) -> str:
    """Takes the name of a node; returns the label of the input of the
    Supervisor that reads the heartbeat channel of that node."""
    return f"-{process_name}_hb"


def get_initiator_label(process_name: str) -> str:
    """Takes the name of an initiator; returns the label of the output of the
    Supervisor that is the initiator port to that initiator."""
    return f"-out{process_name}_initiator"


def _get_task_suffix(mode: str) -> str:
    """Takes the mode of the options handler of a node; returns what a fifo
    name of each of its tasks adds, so that each task has its own, or an empty
    string for a node of one task."""
    if mode in ("array", "generator"):
        return "_${" + TASK_IDX_VAR + "}"
    return ""


def _make_option(label, direction, description, **fields) -> ProgramOption:
    return ProgramOption(
        id=str(uuid.uuid4()),
        label=label,
        direction=direction,
        dataType=fields.pop("dataType", "string"),
        description=description,
        value=fields.pop("value", ""),
        commandLine=fields.pop("commandLine", False),
        **fields,
    )


def _connect(edges, source_process, source_option, target_process, target_option) -> None:
    """Takes the edges of the copy of the program and the two ends of a
    connection; returns nothing. Appends an edge between the two options,
    which is all that script generation reads to tell that an option is
    connected."""
    edges.append(
        ProgramEdge(
            id=str(uuid.uuid4()),
            sourceProcessId=source_process.id,
            sourceOptionId=source_option.id,
            targetProcessId=target_process.id,
            targetOptionId=target_option.id,
        )
    )


def _is_fanout_label(label: str) -> bool:
    return label.endswith("-ith") and label[: -len("-ith")].lstrip("-") != ""


def _find_count_source(program: Program, node: ProgramProcess) -> ProgramOption | None:
    """
    Takes a program and an array or generator node of it; returns the command
    line option that counts the fanout family that the node is connected to,
    directly or through the tasks of another array, or None for a node that
    reaches no such family.
    """
    processes_by_id = {process.id: process for process in program.processes}
    seen = {node.id}
    pending = [node]
    while pending:
        current = pending.pop()
        for edge in program.edges:
            if current.id not in (edge.sourceProcessId, edge.targetProcessId):
                continue
            if edge.sourceProcessId == current.id:
                other = processes_by_id.get(edge.targetProcessId)
                other_option_id = edge.targetOptionId
            else:
                other = processes_by_id.get(edge.sourceProcessId)
                other_option_id = edge.sourceOptionId
            if other is None or other.id in seen:
                continue
            if other.optionsHandler.mode in _TASK_INDEXED_MODES:
                seen.add(other.id)
                pending.append(other)
                continue
            other_option = next((o for o in other.options if o.id == other_option_id), None)
            if other_option is None or not _is_fanout_label(other_option.label):
                continue
            count = next((o for o in other.options if o.id == other_option.countSourceOptionId), None)
            if count is not None and count.commandLine:
                return count
    return None


class SupervisorWiring:
    """
    The Supervisor wiring of a copy of a resident program, added to it as
    options and connections: to each node its heartbeat channel, to each
    initiator its control port, and to the Supervisor, if there is one, the
    other ends of both, its manual trigger port, -no-hold-fifos and the
    command line options that count its fanout families.
    """

    def __init__(self, program: Program):
        self.program = program
        self.supervisor = next((p for p in program.processes if p.nodeKind == "Supervisor"), None)
        self.nodes = [p for p in program.processes if p.nodeKind != "Supervisor"]
        self.edges = list(program.edges)
        self.supervisor_options: list[ProgramOption] = []
        # The command line options of the Supervisor that count its fanout
        # families, by label: two families counted by the same option share
        # it.
        self.count_options: dict[str, ProgramOption] = {}

    def get_count_option_id(self, node: ProgramProcess) -> str | None:
        """Takes an array or generator node; returns the id of the option of
        the Supervisor that counts its tasks, added on first use, or None when
        the families of the Supervisor count the tasks of the node itself."""
        count = _find_count_source(self.program, node)
        # With no count source, the families count the number of tasks of the
        # node, which the Supervisor asks the engine for (see
        # _find_fanout_count_process in option_handler_generation.py)
        if count is None:
            return None
        if count.label not in self.count_options:
            self.count_options[count.label] = _make_option(
                count.label,
                "input",
                count.description,
                dataType=count.dataType,
                commandLine=True,
                mandatory=count.mandatory,
            )
        return self.count_options[count.label].id

    def add_heartbeat(self, node: ProgramProcess) -> None:
        """Takes a node; returns nothing. Adds its heartbeat channel: an output
        of the node, read by an input of the Supervisor, or by a fanout family
        of it for an array or generator node, one for each task. A program
        without a Supervisor has none, since nothing would read them."""
        if self.supervisor is None:
            return
        heartbeat = _make_option(
            HEARTBEAT_LABEL,
            "output",
            "heartbeat channel to the Supervisor",
            channel="fifo",
            value=f"{node.name}_hb{_get_task_suffix(node.optionsHandler.mode)}",
        )
        node.options.append(heartbeat)
        if node.optionsHandler.mode in _TASK_INDEXED_MODES:
            reader = _make_option(
                get_heartbeat_label(node.name) + "-ith",
                "input",
                f"heartbeat channel of the i'th task of {node.name}",
                countSourceOptionId=self.get_count_option_id(node),
            )
        else:
            reader = _make_option(get_heartbeat_label(node.name), "input", f"heartbeat channel of {node.name}")
        self.supervisor_options.append(reader)
        _connect(self.edges, node, heartbeat, self.supervisor, reader)

    def add_control_port(self, node: ProgramProcess) -> None:
        """Takes an initiator; returns nothing. Adds its control port: an input
        connected to an initiator port of the Supervisor (a fanout family of it
        for an array or generator initiator), or, without a Supervisor, written
        from outside the program."""
        suffix = _get_task_suffix(node.optionsHandler.mode)
        if self.supervisor is None:
            node.options.append(
                _make_option(
                    CONTROL_LABEL,
                    "input",
                    "control port of this initiator, written from outside the program",
                    channel="fifo",
                    fifoTag="control",
                    value=f"{node.name}_control{suffix}",
                )
            )
            return
        control = _make_option(CONTROL_LABEL, "input", "control port of this initiator")
        node.options.append(control)
        if node.optionsHandler.mode in _TASK_INDEXED_MODES:
            initiator = _make_option(
                get_initiator_label(node.name) + "-ith",
                "output",
                f"initiator port to the i'th task of {node.name}",
                channel="fifo",
                fifoTag="control",
                value=f"{self.supervisor.name}_{node.name}_initiator_${{i}}",
                countSourceOptionId=self.get_count_option_id(node),
            )
        else:
            initiator = _make_option(
                get_initiator_label(node.name),
                "output",
                f"initiator port to {node.name}",
                channel="fifo",
                fifoTag="control",
                value=f"{self.supervisor.name}_{node.name}_initiator",
            )
        self.supervisor_options.append(initiator)
        _connect(self.edges, self.supervisor, initiator, node, control)

    def finish(self) -> None:
        """Takes nothing; returns nothing. Gives the Supervisor its options, the
        ports of its own after those that face the nodes, and the program its
        connections."""
        if self.supervisor is not None:
            self.supervisor.options = [
                *self.supervisor_options,
                _make_option(
                    MANUAL_LABEL,
                    "input",
                    "manual trigger port, written from outside the program",
                    channel="fifo",
                    fifoTag="control",
                    value=f"{self.supervisor.name}_manual",
                ),
                _make_option(
                    NO_HOLD_FIFOS_LABEL,
                    "input",
                    "do not hold the FIFOs of the business channels",
                    dataType="None",
                    commandLine=True,
                ),
                *self.count_options.values(),
            ]
        self.program.edges = self.edges


# --- import: the wiring recognized and removed ---------------------------------


@dataclass
class StrippedWiring:
    """What removing the Supervisor wiring leaves: the connections that are
    not part of it, the processes that are initiators, the labels of the
    options removed from each process, by process name, and what import
    refuses because it is none of the wiring, as (process name, reason)."""

    edges: list[ProgramEdge]
    initiators: set[str]
    removed_labels: dict[str, set[str]]
    problems: list[tuple[str, str]]


def strip_wiring(processes: list[ProgramProcess], edges: list[ProgramEdge]) -> StrippedWiring:
    """
    Takes the processes and the edges of an imported resident program; returns
    what removing the Supervisor wiring leaves (see StrippedWiring). Removes
    every option of the wiring from the processes, in place. The wiring is
    recognized by the roles of the ends of each fifo, as the engine gives each
    process its ports (see "Ports from the engine" in
    doc/design_doc_resident.md), not by the labels of its options. Any other
    option of the Supervisor, and any other fifo tagged control, is a problem.
    """
    supervisor = next((p for p in processes if p.nodeKind == "Supervisor"), None)
    removed: dict[str, set[str]] = {}
    initiators: set[str] = set()

    def remove(process, option):
        removed.setdefault(process.name, set()).add(option.id)

    # The heartbeat channels and the initiator ports
    remaining_edges = _strip_wiring_edges(processes, edges, supervisor, remove, initiators)
    # The manual trigger port, or the control ports written from outside
    _strip_control_inputs_fed_from_outside(processes, edges, supervisor, remove, initiators)
    # -no-hold-fifos and the options that only count fanout families
    problems = _strip_supervisor_options(supervisor, removed, remove)

    removed_labels = {}
    for process in processes:
        ids = removed.get(process.name, set())
        removed_labels[process.name] = {o.label for o in process.options if o.id in ids}
        process.options = [o for o in process.options if o.id not in ids]
    problems += _report_stray_control_options(processes, supervisor)

    return StrippedWiring(remaining_edges, initiators, removed_labels, problems)


def _strip_wiring_edges(processes, edges, supervisor, remove, initiators):
    """
    Takes the processes and the edges of the program, its Supervisor, the
    function that marks an option to remove and the set of initiators; returns
    the edges that are not Supervisor wiring. Marks both options of each
    heartbeat channel and initiator port, and adds the node of each initiator
    port to `initiators`.
    """
    by_id = {process.id: process for process in processes}

    def get_option(process_id, option_id):
        process = by_id.get(process_id)
        option = next((o for o in process.options if o.id == option_id), None) if process else None
        return process, option

    remaining_edges = []
    for edge in edges:
        source, source_option = get_option(edge.sourceProcessId, edge.sourceOptionId)
        target, target_option = get_option(edge.targetProcessId, edge.targetOptionId)
        if None in (source, source_option, target, target_option) or supervisor is None:
            remaining_edges.append(edge)
            continue
        is_fifo = source_option.channel == "fifo"
        # A fifo without a tag that a node writes and the Supervisor reads
        if target is supervisor and source is not supervisor and is_fifo and not source_option.fifoTag:
            remove(source, source_option)
            remove(target, target_option)
            continue
        # A fifo tagged control that the Supervisor writes and a node reads
        if source is supervisor and target is not supervisor and is_fifo and source_option.fifoTag == "control":
            remove(source, source_option)
            remove(target, target_option)
            initiators.add(target.name)
            continue
        remaining_edges.append(edge)
    return remaining_edges


def _strip_control_inputs_fed_from_outside(processes, edges, supervisor, remove, initiators):
    """
    Takes the processes and the edges of the program, its Supervisor, the
    function that marks an option to remove and the set of initiators; returns
    nothing. Marks the inputs tagged control that no edge connects: the manual
    trigger port of the Supervisor or, without a Supervisor, the control port
    of an initiator, whose node goes into `initiators`.
    """
    connected = {(edge.sourceProcessId, edge.sourceOptionId) for edge in edges} | {
        (edge.targetProcessId, edge.targetOptionId) for edge in edges
    }
    for process in processes:
        for option in process.options:
            fed_from_outside = (
                option.channel == "fifo"
                and option.fifoTag == "control"
                and option.direction == "input"
                and (process.id, option.id) not in connected
            )
            if not fed_from_outside:
                continue
            if process is supervisor or supervisor is None:
                remove(process, option)
                if process is not supervisor:
                    initiators.add(process.name)


def _strip_supervisor_options(supervisor, removed, remove):
    """
    Takes the Supervisor (or None), the options marked so far by process and
    the function that marks an option to remove; returns a problem for each
    option of the Supervisor that is not wiring. Marks those that are wiring
    but no channel: -no-hold-fifos and the command line options that count its
    fanout families.
    """
    if supervisor is None:
        return []
    problems = []
    removed_ids = removed.get(supervisor.name, set())
    count_sources = {
        option.countSourceOptionId
        for option in supervisor.options
        if option.id in removed_ids and option.countSourceOptionId
    }
    for option in supervisor.options:
        if option.id in removed_ids:
            continue
        if option.label == NO_HOLD_FIFOS_LABEL and option.dataType == "None":
            remove(supervisor, option)
        elif option.id in count_sources and option.commandLine:
            remove(supervisor, option)
        else:
            problems.append(
                (
                    supervisor.name,
                    f'the Supervisor has the option "{option.label}", which is none of the '
                    "Supervisor wiring, and the web UI does not edit the options of the "
                    "Supervisor: remove it",
                )
            )
    return problems


def _report_stray_control_options(processes, supervisor):
    """
    Takes the processes, with the wiring removed, and the Supervisor; returns a
    problem for each option tagged control left on a node. The options of the
    Supervisor are judged by _strip_supervisor_options, so that none is
    reported twice.
    """
    problems = []
    for process in processes:
        if process is supervisor:
            continue
        for option in process.options:
            if option.fifoTag != "control":
                continue
            if supervisor is not None and option.direction == "input":
                problems.append(
                    (
                        process.name,
                        f'option "{option.label}" is a control port written from outside the '
                        "program, and in a program with a Supervisor the web UI gives every "
                        "initiator an initiator port of the Supervisor instead: read the "
                        "control port from an initiator port of the Supervisor",
                    )
                )
            else:
                problems.append(
                    (
                        process.name,
                        f'option "{option.label}" is a fifo tagged control that is none of the '
                        "Supervisor wiring",
                    )
                )
    return problems
