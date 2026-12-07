"""
Import of a resident program (see
the sections from "Script generation and import of a resident program" to
"Generating and importing the Supervisor wiring" in doc/design_doc_webui.md), on
top of that of a general one: program_import.py reads the processes, their
options and their connections as for any program, and this module turns them
into the nodes of a resident program, or refuses the program.

- The code of every process is decomposed into the parts of a node (see
  resident_node_code.decompose_heredoc), which also gives its node kind.
- The Supervisor wiring is recognized by the roles of the ends of each fifo
  and removed (see resident_supervisor_wiring.strip_wiring), which also says
  which nodes are initiators.
- Whatever the web UI cannot hold is refused, the whole program at once,
  with an explanation for each place that does not fit: a resident program
  has no counterpart of the manual mode of a general one, since the parts
  of a node already cover what a node can do.
"""

import ast
from dataclasses import dataclass

from .models import ProgramEdge, ProgramProcess
from .resident_node_code import decompose_heredoc
from .resident_supervisor_wiring import strip_wiring


class ResidentImportRefused(RuntimeError):
    """A resident program that the web UI cannot hold, which the engine runs
    as it is. Its message lists every place that does not fit, and how to
    change the code to fit it."""


@dataclass
class _Problem:
    process: str
    line: int | None
    text: str

    def __str__(self) -> str:
        where = f"{self.process}, line {self.line}" if self.line else self.process
        return f"- {where}: {self.text}."


def _find_quoted_strings(source: str) -> dict[str, int]:
    """Takes the source of a heredoc; returns each string constant in it with
    the line of its first use, or nothing when the source does not parse."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    found: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.setdefault(node.value, node.lineno)
    return found


def _check_process(process: ProgramProcess) -> list[_Problem]:
    """Takes a process of a resident program; returns a problem for each thing
    it holds that the web UI does not offer in one (the manual mode, additional
    specifications, additional methods)."""
    problems = []
    if process.optionsHandler.mode == "manual":
        problems.append(
            _Problem(
                process.name,
                None,
                "its option definition functions are outside what import understands, which "
                "a general program keeps in manual mode, a mode that a resident program does "
                "not offer: write them as flat calls of the define_* functions, or as the loop "
                "of an array",
            )
        )
    specs = process.additionalSpecs
    if specs.force or specs.processdeps or specs.alias or specs.externalAlias or specs.aliasOptMap:
        problems.append(
            _Problem(
                process.name,
                None,
                "it has additional specifications (force, processdeps, an alias or an external "
                "alias), which a resident program does not offer: remove them",
            )
        )
    if process.additionalMethods.model_dump(exclude_defaults=True):
        problems.append(
            _Problem(
                process.name,
                None,
                "it has additional methods (reset_outfiles, post, skip, conda_envs or "
                "docker_imgs), which a resident program does not offer: remove them",
            )
        )
    return problems


@dataclass
class _Analysis:
    """What import finds in the processes of a resident program: the
    connections that are not part of the Supervisor wiring, the heredoc of
    each process decomposed, the initiators, and every problem."""

    edges: list[ProgramEdge]
    decomposed: dict
    initiators: set[str]
    problems: list[_Problem]


def _analyze(processes: list[ProgramProcess], edges: list[ProgramEdge]) -> _Analysis:
    """Takes the processes and the edges of an imported resident program;
    returns the analysis: the edges left once the Supervisor wiring is
    removed, the heredoc of each process decomposed, the initiators, and every
    problem, sorted by process and line. Gives every process its node kind and
    removes the wiring from its options, in place."""
    problems: list[_Problem] = []
    decomposed = {}

    for process in processes:
        if process.language != "python" or not process.code:
            problems.append(
                _Problem(
                    process.name,
                    None,
                    "its code is not a Python heredoc, which every process of a resident program has",
                )
            )
            continue
        result = decompose_heredoc(process.code)
        decomposed[process.name] = result
        process.nodeKind = result.kind
        problems.extend(_Problem(process.name, misfit.line, f"{misfit.problem}; {misfit.fix}") for misfit in result.misfits)
        problems.extend(_check_process(process))

    stripped = strip_wiring(processes, edges)
    problems.extend(_Problem(process, None, problem) for process, problem in stripped.problems)

    # The code of a node that names a port of the wiring would stop working
    # once script generation writes the wiring again, under labels of its
    # own: the runtime gives each port the label of its option, without its
    # dash.
    for process in processes:
        ports = {label.lstrip("-") for label in stripped.removed_labels.get(process.name, set())}
        quoted = _find_quoted_strings(process.code)
        for port in sorted(ports & quoted.keys()):
            problems.append(
                _Problem(
                    process.name,
                    quoted[port],
                    f'the code names "{port}", a port of the Supervisor wiring, whose label script '
                    "generation may change; the runtime already handles that port by its role, so "
                    "remove the reference",
                )
            )

    problems.sort(key=lambda problem: (problem.process, problem.line or 0))
    return _Analysis(stripped.edges, decomposed, stripped.initiators, problems)


def _make_node(process: ProgramProcess, analysis: _Analysis) -> None:
    """Takes a process that fits and the analysis of its program; returns
    nothing. Gives the process, in place, the parts of its node code and its
    initiator mark, and empties its code, which the model holds in parts."""
    process.nodeCode = analysis.decomposed[process.name].code
    process.initiator = process.name in analysis.initiators
    process.language = "python"
    process.code = ""


def import_resident_processes(processes: list[ProgramProcess], edges: list[ProgramEdge]) -> list[ProgramEdge]:
    """
    Takes the processes and the edges of an imported resident program;
    returns the edges that are not part of the Supervisor wiring. Turns the
    processes into nodes, in place. Raises ResidentImportRefused, listing every
    node that does not fit, when the web UI cannot hold the program.
    """
    analysis = _analyze(processes, edges)
    if analysis.problems:
        raise ResidentImportRefused(
            "The web UI cannot hold this resident program, which the engine runs as it is. "
            "Change the code of these processes to fit the parts of a node, and import it again:\n"
            + "\n".join(str(problem) for problem in analysis.problems)
        )
    for process in processes:
        _make_node(process, analysis)
    return analysis.edges


def find_preamble_node_kinds(processes: list[ProgramProcess], edges: list[ProgramEdge]) -> dict[str, str]:
    """
    Takes the processes and the edges of the modules of a preamble (see
    program_import.read_preamble_processes); returns the node kind of each node
    among them, by name, the Supervisor and the processes that are not nodes
    left out. These are the nodes that the dialog that names a new process of a
    resident program suggests.
    """
    _analyze(processes, edges)
    return {
        process.name: process.nodeKind
        for process in processes
        if process.nodeKind is not None and process.nodeKind != "Supervisor"
    }


def reuse_node(processes: list[ProgramProcess], edges: list[ProgramEdge], name: str) -> ProgramProcess:
    """
    Takes the processes and the edges of the modules of a preamble and the name
    of a node among them; returns that node, read by the rules of import, to add
    to a resident program: its node kind, the parts of its code and its options
    without the Supervisor wiring, and no connection. Raises
    ResidentImportRefused when no node has that name, or with the problems of
    that node alone when the web UI cannot hold it.
    """
    analysis = _analyze(processes, edges)
    node = next((process for process in processes if process.name == name), None)
    if node is None or node.nodeKind is None or node.nodeKind == "Supervisor":
        raise ResidentImportRefused(f'The modules of the preamble define no node named "{name}".')
    problems = [problem for problem in analysis.problems if problem.process == name]
    if problems:
        raise ResidentImportRefused(
            f'The web UI cannot hold the node "{name}", which the engine runs as it is. Change its '
            "code to fit the parts of a node:\n" + "\n".join(str(problem) for problem in problems)
        )
    _make_node(node, analysis)
    node.initiator = False
    # Its connections stay behind with the program it comes from. Import
    # leaves a connected input empty, the connection sentinel being only of
    # the frontend, so nothing is cleared, and a value between brackets is a
    # value of its own.
    return node
