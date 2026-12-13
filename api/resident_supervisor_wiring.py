"""
The Supervisor wiring of a resident program (see "The Supervisor and its wiring"
and "Generating and importing the Supervisor wiring" in
doc/design_doc_webui.md): the channels between the Supervisor and the nodes,
which the program model never holds. Script generation derives them from whether
the program has a Supervisor, from its nodes and from which of them are
initiators, and adds them to a copy of the program as options and connections
(add_supervisor_wiring), so that the options of the wiring are written by the same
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


def _make_option(label: str, direction: str, description: str, **fields) -> ProgramOption:
    """Takes the label, the direction and the description of an option of the
    wiring, and any other of its fields; returns the option, with an id of its
    own and no process: it belongs to the process whose options it is appended
    to."""
    # Taken out of fields, each with its default, so that **fields does not
    # give them twice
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


def _make_external_control_port(node: ProgramProcess) -> ProgramOption:
    """Takes an initiator of a program without a Supervisor; returns its
    control port, a FIFO written from outside the program, one for each task
    of an initiator of several tasks."""
    return _make_option(
        CONTROL_LABEL,
        "input",
        "control port of this initiator, written from outside the program",
        channel="fifo",
        fifoTag="control",
        value=f"{node.name}_control{_get_task_suffix(node.optionsHandler.mode)}",
    )


def _is_fanout_label(label: str) -> bool:
    """Takes an option label; returns True when the label names a fanout
    family: it ends in "-ith" after a base of its own."""
    return label.endswith("-ith") and label[: -len("-ith")].lstrip("-") != ""


def _find_count_source(program: Program, node: ProgramProcess) -> ProgramOption | None:
    """
    Takes a program and an array or generator node of it; returns the command
    line option that counts the fanout family that the node is connected to,
    directly or through the tasks of another array, or None for a node that
    reaches no such family.
    """
    # A walk of the graph from the node, through the arrays and generators
    # that it meets, each once
    processes_by_id = {process.id: process for process in program.processes}
    seen = {node.id}
    pending = [node]
    while pending:
        current = pending.pop()
        for edge in program.edges:
            if current.id not in (edge.sourceProcessId, edge.targetProcessId):
                continue
            # The other end of the edge, whichever way the edge goes
            if edge.sourceProcessId == current.id:
                other = processes_by_id.get(edge.targetProcessId)
                other_option_id = edge.targetOptionId
            else:
                other = processes_by_id.get(edge.sourceProcessId)
                other_option_id = edge.sourceOptionId
            if other is None or other.id in seen:
                continue
            # Another array or generator connected to the node has as many
            # tasks as the node, so the family that counts it counts the node
            # too: the walk goes on through it
            if other.optionsHandler.mode in _TASK_INDEXED_MODES:
                seen.add(other.id)
                pending.append(other)
                continue
            # A process of one task: the walk stops at its fanout family, whose
            # count source the Supervisor can copy when it is a command line
            # option
            other_option = next((o for o in other.options if o.id == other_option_id), None)
            if other_option is None or not _is_fanout_label(other_option.label):
                continue
            count_source = next((o for o in other.options if o.id == other_option.countSourceOptionId), None)
            if count_source is not None and count_source.commandLine:
                return count_source
    return None


def add_supervisor_wiring(program: Program) -> None:
    """Takes a copy of a resident program; returns nothing. Adds to it, in
    place, the Supervisor wiring as options and connections: to each node its
    heartbeat channel, to each initiator its control port, and to the
    Supervisor, if there is one, its options (see _SupervisorWiring)."""
    wiring = _SupervisorWiring(program)
    for node in wiring.nodes:
        wiring.add_heartbeat(node)
        if node.initiator:
            wiring.add_control_port(node)
    # The options of the Supervisor and the edges reach the program only here
    wiring.write_into_program()


class _SupervisorWiring:
    """
    The Supervisor wiring of a copy of a resident program, built node by node
    and then written into the program: to each node its heartbeat channel, to
    each initiator its control port, and to the Supervisor, if there is one,
    the other ends of both, its manual trigger port, -no-hold-fifos and the
    command line options that count its fanout families.

    An option of the wiring belongs to the process whose options it is
    appended to: to a node at once, to the Supervisor in write_into_program.
    A label of the wiring on a node repeats from node to node (-outhb,
    -control), each unique within its process, while on the Supervisor it
    carries the name of the node it faces (-counter_hb).
    """

    def __init__(self, program: Program):
        self.program = program
        self.supervisor = next((p for p in program.processes if p.nodeKind == "Supervisor"), None)
        self.nodes = [p for p in program.processes if p.nodeKind != "Supervisor"]
        # A copy of the edges, which write_into_program gives the program
        self.edges = list(program.edges)
        # The options of the Supervisor that face the nodes
        self.supervisor_options: list[ProgramOption] = []
        # The command line options of the Supervisor that count its fanout
        # families, by label: two families counted by the same option share
        # it.
        self.count_source_options: dict[str, ProgramOption] = {}

    def get_count_source_option_id(self, node: ProgramProcess) -> str | None:
        """Takes an array or generator node; returns the id of the option of
        the Supervisor that counts its tasks, added on first use, or None when
        the families of the Supervisor count the tasks of the node itself."""
        count_source = _find_count_source(self.program, node)
        # With no count source, the families count the number of tasks of the
        # node, which the Supervisor asks the engine for (see
        # _find_fanout_count_process in option_handler_generation.py)
        if count_source is None:
            return None
        if count_source.label not in self.count_source_options:
            self.count_source_options[count_source.label] = _make_option(
                count_source.label,
                "input",
                count_source.description,
                dataType=count_source.dataType,
                commandLine=True,
                mandatory=count_source.mandatory,
            )
        return self.count_source_options[count_source.label].id

    def add_heartbeat(self, node: ProgramProcess) -> None:
        """Takes a node; returns nothing. Adds its heartbeat channel: an output
        of the node, read by an input of the Supervisor, or by a fanout family
        of it for an array or generator node, one for each task."""
        # Without a Supervisor nothing would read a heartbeat, so a node has none
        if self.supervisor is None:
            return
        # The output of the node, a FIFO for each of its tasks
        heartbeat = _make_option(
            HEARTBEAT_LABEL,
            "output",
            "heartbeat channel to the Supervisor",
            channel="fifo",
            value=f"{node.name}_hb{_get_task_suffix(node.optionsHandler.mode)}",
        )
        node.options.append(heartbeat)
        # The input of the Supervisor that reads it, kept until
        # write_into_program
        reader = self._make_supervisor_end(node, get_heartbeat_label(node.name), "input", "heartbeat channel of")
        self.supervisor_options.append(reader)
        self._append_edge(node, heartbeat, self.supervisor, reader)

    def add_control_port(self, node: ProgramProcess) -> None:
        """Takes an initiator; returns nothing. Adds its control port, an input
        of the initiator, and, with a Supervisor, an initiator port of the
        Supervisor (a fanout family of it for an initiator of several tasks)
        and the edge from that port to the control port."""
        # Without a Supervisor, the control port is written from outside the
        # program, and nothing else is added
        if self.supervisor is None:
            node.options.append(_make_external_control_port(node))
            return
        # The input of the initiator, whose value comes from the edge
        control = _make_option(CONTROL_LABEL, "input", "control port of this initiator")
        node.options.append(control)
        # The initiator port of the Supervisor, kept until write_into_program
        initiator = self._make_supervisor_end(
            node,
            get_initiator_label(node.name),
            "output",
            "initiator port to",
            value=f"{self.supervisor.name}_{node.name}_initiator",
            channel="fifo",
            fifoTag="control",
        )
        self.supervisor_options.append(initiator)
        # The edge, from the Supervisor to the initiator
        self._append_edge(self.supervisor, initiator, node, control)

    def _make_supervisor_end(
        self, node: ProgramProcess, label: str, direction: str, description: str, value: str = "", **fields
    ) -> ProgramOption:
        """Takes a node, the label, the direction and the start of the
        description of the option of the Supervisor that faces it ("heartbeat
        channel of"), the name of its FIFO, if the Supervisor writes it, and
        any other of its fields; returns that option. For a node of several
        tasks it is the fanout family "<label>-ith", one option for each task,
        counted as the tasks of the node, each FIFO named after its index."""
        if node.optionsHandler.mode not in _TASK_INDEXED_MODES:
            return _make_option(label, direction, f"{description} {node.name}", value=value, **fields)
        return _make_option(
            label + "-ith",
            direction,
            f"{description} the i'th task of {node.name}",
            value=f"{value}_${{i}}" if value else "",
            countSourceOptionId=self.get_count_source_option_id(node),
            **fields,
        )

    def _append_edge(
        self,
        source_process: ProgramProcess,
        source_option: ProgramOption,
        target_process: ProgramProcess,
        target_option: ProgramOption,
    ) -> None:
        """Takes the two ends of a connection; returns nothing. Appends an edge
        between the two options to the copy of the edges, which reaches the
        program in write_into_program; an edge is all that script generation
        reads to tell that an option is connected."""
        self.edges.append(
            ProgramEdge(
                id=str(uuid.uuid4()),
                sourceProcessId=source_process.id,
                sourceOptionId=source_option.id,
                targetProcessId=target_process.id,
                targetOptionId=target_option.id,
            )
        )

    def write_into_program(self) -> None:
        """Takes nothing; returns nothing. Gives the Supervisor, if there is
        one, its options, and the program the edges, those of the wiring
        included."""
        if self.supervisor is not None:
            # Those that face the nodes, then its own ports, then the command
            # line options that count its families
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
                *self.count_source_options.values(),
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


# The options to remove from the processes, as (process name, option id)
_Marks = set[tuple[str, str]]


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

    # The heartbeat channels and the initiator ports
    remaining_edges, marks, initiators = _split_wiring_edges(processes, edges, supervisor)
    # The manual trigger port, or the control ports written from outside
    outside_marks, outside_initiators = _find_control_inputs_fed_from_outside(processes, edges, supervisor)
    marks |= outside_marks
    initiators |= outside_initiators
    # -no-hold-fifos and the options that only count fanout families, after
    # the channels, whose families they count
    supervisor_marks, problems = _find_supervisor_wiring_options(supervisor, marks)
    marks |= supervisor_marks

    removed_labels = _remove_marked_options(processes, marks)
    # What is left tagged control is none of the wiring
    problems += _report_stray_control_options(processes, supervisor)

    return StrippedWiring(remaining_edges, initiators, removed_labels, problems)


def _split_wiring_edges(
    processes: list[ProgramProcess], edges: list[ProgramEdge], supervisor: ProgramProcess | None
) -> tuple[list[ProgramEdge], _Marks, set[str]]:
    """
    Takes the processes and the edges of the program and its Supervisor;
    returns the edges that are not Supervisor wiring, both options of each
    heartbeat channel and initiator port, to remove, and the name of the node
    of each initiator port, an initiator.
    """
    by_id = {process.id: process for process in processes}

    def get_option(process_id, option_id):
        """Takes a process id and an option id; returns the process and the
        option, each None when not found."""
        process = by_id.get(process_id)
        option = next((o for o in process.options if o.id == option_id), None) if process else None
        return process, option

    remaining_edges = []
    marks: _Marks = set()
    initiators: set[str] = set()
    for edge in edges:
        source, source_option = get_option(edge.sourceProcessId, edge.sourceOptionId)
        target, target_option = get_option(edge.targetProcessId, edge.targetOptionId)
        if None in (source, source_option, target, target_option) or supervisor is None:
            remaining_edges.append(edge)
            continue
        is_fifo = source_option.channel == "fifo"
        # A fifo without a tag that a node writes and the Supervisor reads
        if target is supervisor and source is not supervisor and is_fifo and not source_option.fifoTag:
            marks |= {(source.name, source_option.id), (target.name, target_option.id)}
            continue
        # A fifo tagged control that the Supervisor writes and a node reads
        if source is supervisor and target is not supervisor and is_fifo and source_option.fifoTag == "control":
            marks |= {(source.name, source_option.id), (target.name, target_option.id)}
            initiators.add(target.name)
            continue
        remaining_edges.append(edge)
    return remaining_edges, marks, initiators


def _find_control_inputs_fed_from_outside(
    processes: list[ProgramProcess], edges: list[ProgramEdge], supervisor: ProgramProcess | None
) -> tuple[_Marks, set[str]]:
    """
    Takes the processes and the edges of the program and its Supervisor;
    returns the inputs tagged control that no edge connects, to remove (the
    manual trigger port of the Supervisor or, without a Supervisor, the
    control port of an initiator), and the name of the node of each such
    control port, an initiator.
    """
    connected = {(edge.sourceProcessId, edge.sourceOptionId) for edge in edges} | {
        (edge.targetProcessId, edge.targetOptionId) for edge in edges
    }
    marks: _Marks = set()
    initiators: set[str] = set()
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
                marks.add((process.name, option.id))
                if process is not supervisor:
                    initiators.add(process.name)
    return marks, initiators


def _find_supervisor_wiring_options(
    supervisor: ProgramProcess | None, marks: _Marks
) -> tuple[_Marks, list[tuple[str, str]]]:
    """
    Takes the Supervisor (or None) and the options marked so far; returns the
    options of the Supervisor that are wiring but no channel, to remove
    (-no-hold-fifos and the command line options that count its fanout
    families), and a problem for each other option of the Supervisor that is
    not marked.
    """
    if supervisor is None:
        return set(), []
    marked_ids = {option_id for name, option_id in marks if name == supervisor.name}
    count_sources = {
        option.countSourceOptionId
        for option in supervisor.options
        if option.id in marked_ids and option.countSourceOptionId
    }
    found: _Marks = set()
    problems = []
    for option in supervisor.options:
        if option.id in marked_ids:
            continue
        if option.label == NO_HOLD_FIFOS_LABEL and option.dataType == "None":
            found.add((supervisor.name, option.id))
        elif option.id in count_sources and option.commandLine:
            found.add((supervisor.name, option.id))
        else:
            problems.append(
                (
                    supervisor.name,
                    f'the Supervisor has the option "{option.label}", which is none of the '
                    "Supervisor wiring, and the web UI does not edit the options of the "
                    "Supervisor: remove it",
                )
            )
    return found, problems


def _remove_marked_options(processes: list[ProgramProcess], marks: _Marks) -> dict[str, set[str]]:
    """Takes the processes and the options marked to remove; returns the
    labels removed from each process, by process name. Removes the marked
    options from the processes, in place."""
    removed_labels = {}
    for process in processes:
        ids = {option_id for name, option_id in marks if name == process.name}
        # Kept, so that import finds the code of a node that names a port of
        # the wiring, whose label script generation may change
        removed_labels[process.name] = {o.label for o in process.options if o.id in ids}
        process.options = [o for o in process.options if o.id not in ids]
    return removed_labels


def _report_stray_control_options(
    processes: list[ProgramProcess], supervisor: ProgramProcess | None
) -> list[tuple[str, str]]:
    """
    Takes the processes, with the wiring removed, and the Supervisor; returns a
    problem for each option tagged control left on a node. The options of the
    Supervisor are judged by _find_supervisor_wiring_options, so that none is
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
