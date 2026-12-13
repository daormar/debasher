import os
import subprocess
import tempfile
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import inherited_hooks, node_reference, paths
from ..models import NodeCode, NodeKind, OptionsHandler, ProgramOption
from ..process_names import find_process_name_problem
from ..program_import import read_preamble_processes
from ..resident_import import find_preamble_node_kinds, reuse_node
from ..markdown_parsing import ProcessInfo, ProcessInfoOption, parse_proc_info_markdown
from ..verbatim_source import replace_with_verbatim

router = APIRouter(prefix="/api/processes", tags=["processes"])


class ValidateProcessNameRequest(BaseModel):
    name: str


class ValidateProcessNameResponse(BaseModel):
    valid: bool
    # Why the engine would refuse the name, a clause that follows
    # '"<name>" cannot name a process: ', or None when it would take it
    problem: Optional[str] = None


@router.post("/validate-name", response_model=ValidateProcessNameResponse)
def validate_process_name(request: ValidateProcessNameRequest) -> ValidateProcessNameResponse:
    """
    Takes a name; returns whether the engine would take it as the name of a
    process and, when it would not, why (see find_process_name_problem), so
    that the editor and the MCP server say the reason of the engine.
    """
    problem = find_process_name_problem(request.name)
    return ValidateProcessNameResponse(valid=problem is None, problem=problem)


_LIST_PROC_NAMES_SCRIPT = "debasher_list_proc_names"
_GET_PROC_INFO_SCRIPT = "debasher_get_proc_info"
_GET_VERBATIM_FUNC_SOURCE_SCRIPT = "debasher_get_verbatim_func_source"

# Time budget for sourcing a (possibly still-being-edited) preamble.
# These are editor conveniences, so a slow/hanging preamble should just
# yield no result rather than block the request.
_LIBEXEC_TOOL_TIMEOUT_SECS = 10


def _run_preamble_tool(
    script_name: str,
    preamble: str,
    program_env_vars: dict[str, str],
    *extra_args: str,
) -> str | None:
    """
    Takes the name of a libexec tool that sources a preamble file given as
    its first argument (debasher_list_proc_names, debasher_get_proc_info),
    the preamble, the environment variables of the program and the other
    arguments of the tool; returns what the tool prints, or None when it
    cannot be found, fails or takes too long.
    """
    script = paths.find_libexec_tool(script_name)
    if script is None:
        return None

    # The tool resolves the debasher::load_debasher_module calls of the
    # preamble with DEBASHER_MOD_DIR, taken from the environment variables of
    # the program, which it runs with, not from that of the server
    env = os.environ.copy()
    env["DEBASHER_MOD_DIR"] = program_env_vars.get("DEBASHER_MOD_DIR", "")

    with tempfile.NamedTemporaryFile(mode="w", suffix=".sh") as preamble_file:
        preamble_file.write(preamble)
        preamble_file.flush()

        try:
            result = subprocess.run(
                [str(script), preamble_file.name, *extra_args],
                env=env,
                capture_output=True,
                text=True,
                timeout=_LIBEXEC_TOOL_TIMEOUT_SECS,
            )
        except subprocess.TimeoutExpired:
            return None

    if result.returncode != 0:
        return None

    return result.stdout


def _list_proc_names(preamble: str, program_env_vars: dict[str, str]) -> list[str]:
    """
    Takes a preamble and the environment variables of the program; returns
    the names of the processes that the preamble defines, each once, or none
    when the preamble cannot be read.
    """
    stdout = _run_preamble_tool(_LIST_PROC_NAMES_SCRIPT, preamble, program_env_vars)
    if stdout is None:
        return []

    # debasher::_list_proc_names (engine/debasher_lib_processes.sh) echoes
    # each process name once per required method it detects (e.g. both
    # "..._explain_cmdline_opts" and "..._explain_opts"), so dedupe here.
    names: list[str] = []
    seen: set[str] = set()
    for name in stdout.splitlines():
        name = name.strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)

    return names


class SuggestProcessNamesRequest(BaseModel):
    preamble: str
    envVars: dict[str, str]


class SuggestProcessNamesResponse(BaseModel):
    names: list[str]


@router.post("/suggest-names", response_model=SuggestProcessNamesResponse)
def suggest_process_names(request: SuggestProcessNamesRequest) -> SuggestProcessNamesResponse:
    """
    Takes a preamble and the environment variables of the program; returns
    the names of the processes that the preamble defines, which the dialog
    that names a new process suggests, or none when the preamble cannot be
    read.
    """
    return SuggestProcessNamesResponse(
        names=_list_proc_names(request.preamble, request.envVars)
    )


# --- debasher_get_proc_info ------------------------------------------
#
# Fetches a single process's Markdown documentation from a program's
# preamble; the actual parsing lives in markdown_parsing.py, shared with
# program_import.py.


def _get_proc_info(
    preamble: str, name: str, program_env_vars: dict[str, str]
) -> ProcessInfo | None:
    """
    Takes a preamble, the name of a process that it defines and the
    environment variables of the program; returns the description, the
    options and the code of the process, or None when the preamble cannot be
    read or defines no such process.
    """
    stdout = _run_preamble_tool(
        _GET_PROC_INFO_SCRIPT, preamble, program_env_vars, name
    )
    if stdout is None:
        return None

    info = parse_proc_info_markdown(stdout)

    # debasher_get_proc_info exits 0 even for an unknown process name,
    # printing only warnings (to stderr) and otherwise-empty sections:
    # treat that as "not found" rather than injecting blank data.
    if not info.description and not info.options and not info.code:
        return None

    return info.copy(update={"code": _get_verbatim_code(info.code, preamble, program_env_vars)})


def _get_verbatim_code(code: str, preamble: str, program_env_vars: dict[str, str]) -> str:
    """Takes the `declare -f` code of a process that a preamble defines, the
    preamble and the environment variables of the program; returns the
    code with each of its functions replaced by its verbatim source, or
    kept when that cannot be recovered."""
    if not code:
        return code

    def get_source(funcname: str) -> str | None:
        """Takes a function name; returns its verbatim source, or None when
        that cannot be recovered."""
        verbatim = _run_preamble_tool(_GET_VERBATIM_FUNC_SOURCE_SCRIPT, preamble, program_env_vars, funcname)
        return verbatim.rstrip("\n") if verbatim else None

    return replace_with_verbatim(code, get_source)


class GetProcessInfoRequest(BaseModel):
    preamble: str
    envVars: dict[str, str]
    name: str


class GetProcessInfoResponse(BaseModel):
    info: ProcessInfo | None


@router.post("/get-info", response_model=GetProcessInfoResponse)
def get_process_info(request: GetProcessInfoRequest) -> GetProcessInfoResponse:
    """
    Takes a preamble, the environment variables of the program and the name
    of a process that the preamble defines; returns its description, options
    and code, with which the editor fills a new process of that name, or no
    info when the preamble cannot be read or defines no such process.
    """
    return GetProcessInfoResponse(
        info=_get_proc_info(request.preamble, request.name, request.envVars)
    )


# --- the nodes of a preamble, for a resident program -----------------
#
# A node can only be told from the processes around it: its heartbeat
# channel is recognized by the Supervisor that reads it. So the processes
# that the preamble defines are read together, by the rules of import (see
# program_import.read_preamble_processes and resident_import.reuse_node),
# where a general program reads a single process with
# debasher_get_proc_info.


class SuggestNodesRequest(BaseModel):
    preamble: str
    envVars: dict[str, str]


class SuggestedNode(BaseModel):
    name: str
    nodeKind: NodeKind


class SuggestNodesResponse(BaseModel):
    nodes: list[SuggestedNode]


@router.post("/suggest-nodes", response_model=SuggestNodesResponse)
def suggest_nodes(request: SuggestNodesRequest) -> SuggestNodesResponse:
    """
    Takes a preamble and the environment variables of the program; returns
    the nodes that the modules of the preamble define, with their node kinds,
    which the dialog that names a new process of a resident program suggests:
    never a Supervisor, nor a process that is not a node.
    """
    # Suggestions are a convenience: when the preamble cannot be read, there
    # are none
    names = _list_proc_names(request.preamble, request.envVars)
    try:
        processes, edges = read_preamble_processes(
            request.preamble, names, request.envVars.get("DEBASHER_MOD_DIR", "")
        )
    except RuntimeError:
        return SuggestNodesResponse(nodes=[])
    kinds = find_preamble_node_kinds(processes, edges)
    return SuggestNodesResponse(
        nodes=[SuggestedNode(name=name, nodeKind=kinds[name]) for name in names if name in kinds]
    )


class NodeInfo(BaseModel):
    """What a node of a module brings to the resident program it is added
    to: its description, node kind, code and options, without the
    Supervisor wiring or its connections."""

    description: str
    nodeKind: NodeKind
    nodeCode: NodeCode
    options: list[ProgramOption]
    optionsHandler: OptionsHandler


class GetNodeInfoRequest(BaseModel):
    preamble: str
    envVars: dict[str, str]
    name: str


class GetNodeInfoResponse(BaseModel):
    info: NodeInfo


@router.post("/get-node-info", response_model=GetNodeInfoResponse)
def get_node_info(request: GetNodeInfoRequest) -> GetNodeInfoResponse:
    """
    Takes a preamble, the environment variables of the program and the name
    of a node that the modules of the preamble define; returns the node, read
    by the rules of import, to add it to a resident program. Answers 400,
    saying why line by line as import does, for a preamble that cannot be read
    or a node that the web UI cannot hold.
    """
    names = _list_proc_names(request.preamble, request.envVars)
    try:
        processes, edges = read_preamble_processes(
            request.preamble, names, request.envVars.get("DEBASHER_MOD_DIR", "")
        )
        node = reuse_node(processes, edges, request.name)
    except RuntimeError as err:
        raise HTTPException(status_code=400, detail=str(err))
    return GetNodeInfoResponse(
        info=NodeInfo(
            description=node.description,
            nodeKind=node.nodeKind,
            nodeCode=node.nodeCode,
            options=node.options,
            optionsHandler=node.optionsHandler,
        )
    )


class InheritedHooksRequest(BaseModel):
    kind: str


class InheritedHooksResponse(BaseModel):
    # {field of NodeCode: source of the method} for each hook that the class
    # of the node kind implements; empty for an FBPProcess.
    hooks: dict[str, str] = {}
    error: str | None = None


@router.post("/inherited-hooks", response_model=InheritedHooksResponse)
def get_inherited_hooks(request: InheritedHooksRequest) -> InheritedHooksResponse:
    """
    Takes a node kind; returns the code of the hooks that a node of that kind
    inherits from its class of the runtime library, which the node code
    editor shows read only next to each hook, or an answer with `error` when
    the library cannot be read.
    """
    try:
        return InheritedHooksResponse(hooks=inherited_hooks.read_inherited_hooks(request.kind))
    except inherited_hooks.RuntimeLibraryError as exc:
        return InheritedHooksResponse(error=str(exc))


class NodeReferenceRequest(BaseModel):
    kind: str


class NodeReferenceResponse(BaseModel):
    # The reference, in Markdown, of what the code of a node of the kind
    # uses of the runtime library; empty for a kind with no code prompt.
    reference: str = ""
    error: str | None = None


@router.post("/node-reference", response_model=NodeReferenceResponse)
def get_node_reference(request: NodeReferenceRequest) -> NodeReferenceResponse:
    """
    Takes a node kind; returns the reference of the runtime library that the
    code prompt of a node of that kind carries (the documentation of the
    hooks, methods and class attributes that its code uses, read from the
    library itself), or an answer with `error` when the library cannot be
    read.
    """
    try:
        return NodeReferenceResponse(reference=node_reference.build_node_reference(request.kind))
    except inherited_hooks.RuntimeLibraryError as exc:
        return NodeReferenceResponse(error=str(exc))
