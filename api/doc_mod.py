import os
import re
import subprocess
from pathlib import Path

from . import paths
from .debasher_constants import SEQ_PROCESS_DOC_HEADING_PREFIX

_DOC_MOD_TOOL_NAME = "debasher_doc_mod"
_GET_PROC_INFO_TOOL_NAME = "debasher_get_proc_info"
_GET_VERBATIM_FUNC_SOURCE_TOOL_NAME = "debasher_get_verbatim_func_source"

# Editor convenience: a script that hangs while loading (a broken/looping
# preamble) should just fail the caller rather than block the request.
_TOOL_TIMEOUT_SECS = 20

DEFAULT_FLAGS = (
    "--show-shdirs",
    "--show-meths-with-code",
    "--show-opts",
    "--show-opthnd",
    "--show-impl",
    "--show-specs",
    "--show-seq-procs",
)

_MODULE_TITLE_RE = re.compile(r"^# (?P<name>.+)$")
_SHARED_DIRS_TITLE = "Shared Directories"
_SHARED_DIR_ITEM_RE = re.compile(r"^- `(?P<name>.+)`$")
_PROCESS_HEADING_RE = re.compile(r"^## (?P<name>.+)$")
_ALL_SHARED_DIRS_HEADING_RE = re.compile(r"^## All Shared Directories$")
_ALL_ENVVARS_HEADING_RE = re.compile(r"^## All Module Variables$")
_RESOLVED_VARS_HEADING_RE = re.compile(r"^## Resolved Variables$")
_RESOLVED_VAR_ITEM_RE = re.compile(r"^- `(?P<name>.+)`: `(?P<value>.*)`$")

# Titles of the "## <title>" sections debasher_doc_mod prints for the
# module itself, before the first "## <process>" section. Each one
# contains a space, which a process name never can (see
# debasher::_is_valid_processname in engine/debasher_lib_programs.sh),
# so none of them can be mistaken for a process.
_MODULE_SECTION_TITLES = frozenset(
    {
        "Program Type",
        "Durability",
        _SHARED_DIRS_TITLE,
        "All Shared Directories",
        "All Module Variables",
        "Resolved Variables",
    }
)


def run_doc_mod(
    script_path: Path,
    debasher_mod_dir: str = "",
    flags: tuple[str, ...] = DEFAULT_FLAGS,
) -> str:
    """
    Takes the path of a module, the DEBASHER_MOD_DIR to run with and the
    flags of debasher_doc_mod that select the sections it prints (by
    default every one: shared directories, options, option handler,
    implementation, specs; a narrower tuple such as ("--show-impl",) saves
    the work of the others); returns the Markdown that debasher_doc_mod
    prints. Raises RuntimeError when the tool is missing, times out or
    fails.
    """
    tool = paths.find_bin_tool(_DOC_MOD_TOOL_NAME)
    if tool is None:
        raise RuntimeError(f"{_DOC_MOD_TOOL_NAME} tool not found")

    # For the debasher::load_debasher_module calls of the script (modules
    # outside its own directory), as routers/execution.py's _debasher_env and
    # routers/processes.py's _run_preamble_tool forward it
    env = os.environ.copy()
    env["DEBASHER_MOD_DIR"] = debasher_mod_dir

    try:
        result = subprocess.run(
            [str(tool), "-m", str(script_path), *flags],
            env=env,
            capture_output=True,
            text=True,
            timeout=_TOOL_TIMEOUT_SECS,
        )
    except subprocess.TimeoutExpired as err:
        raise RuntimeError(f"Timed out running {_DOC_MOD_TOOL_NAME} on {script_path}") from err

    if result.returncode != 0:
        raise RuntimeError(
            f"{_DOC_MOD_TOOL_NAME} failed on {script_path}: {result.stderr.strip()}"
        )

    return result.stdout


def run_get_proc_info(script_path: Path, process_name: str, debasher_mod_dir: str = "") -> str:
    """
    Takes the path of a script, the name of a process it defines and the
    DEBASHER_MOD_DIR to run with; returns the Markdown documentation of
    that process (for markdown_parsing.parse_proc_info_markdown). The
    script need not have a _program function, nor register any process
    (a preamble alone, or the code of one process, will do), and another
    process without implementation does not make it fail. Raises
    RuntimeError when the tool is missing, times out or fails.
    """
    tool = paths.find_libexec_tool(_GET_PROC_INFO_TOOL_NAME)
    if tool is None:
        raise RuntimeError(f"{_GET_PROC_INFO_TOOL_NAME} tool not found")

    env = os.environ.copy()
    env["DEBASHER_MOD_DIR"] = debasher_mod_dir

    # debasher_get_proc_info calls debasher::_show_process_documentation for
    # this one process, without running _program: the check that every process
    # has an implementation (debasher::_add_debasher_regular_process in
    # engine/debasher_lib_programs.sh) belongs to debasher::add_debasher_process
    try:
        result = subprocess.run(
            [str(tool), str(script_path), process_name],
            env=env,
            capture_output=True,
            text=True,
            timeout=_TOOL_TIMEOUT_SECS,
        )
    except subprocess.TimeoutExpired as err:
        raise RuntimeError(f"Timed out running {_GET_PROC_INFO_TOOL_NAME} on {script_path}") from err

    if result.returncode != 0:
        raise RuntimeError(
            f"{_GET_PROC_INFO_TOOL_NAME} failed on {script_path}: {result.stderr.strip()}"
        )

    return result.stdout


def run_get_verbatim_func_source(
    script_path: Path, funcname: str, debasher_mod_dir: str = ""
) -> str | None:
    """
    Takes the path of a script, the exact name of one of its functions and
    the DEBASHER_MOD_DIR; returns the verbatim source of that function,
    comments and indentation intact, or None when it cannot be recovered.
    """
    # The name is the one that the header of its `declare -f` dump gives:
    # no resolution of process methods or aliases, as debasher_get_proc_info
    # does
    tool = paths.find_libexec_tool(_GET_VERBATIM_FUNC_SOURCE_TOOL_NAME)
    if tool is None:
        return None

    env = os.environ.copy()
    env["DEBASHER_MOD_DIR"] = debasher_mod_dir

    try:
        result = subprocess.run(
            [str(tool), str(script_path), funcname],
            env=env,
            capture_output=True,
            text=True,
            timeout=_TOOL_TIMEOUT_SECS,
        )
    except subprocess.TimeoutExpired:
        return None

    if result.returncode != 0 or not result.stdout:
        return None

    return result.stdout.rstrip("\n")


def _parse_bullet_section(
    markdown: str, heading_re: re.Pattern[str], item_re: re.Pattern[str]
) -> list[re.Match[str]]:
    """
    Takes the Markdown of debasher_doc_mod, the pattern of a section heading
    and the pattern of an item; returns the matches of `item_re` among the
    lines after the first line matching `heading_re`, up to the next
    "## ..." heading.
    """
    # Scoped as parse_module_markdown scopes its own "## Shared Directories"
    # section. The callers below run doc_mod with only their own flag, so
    # that no other "## ..." section precedes the one read here
    matches: list[re.Match[str]] = []
    in_section = False
    for line in markdown.splitlines():
        if not in_section:
            if heading_re.match(line):
                in_section = True
            continue
        if _PROCESS_HEADING_RE.match(line):
            break
        item_match = item_re.match(line)
        if item_match:
            matches.append(item_match)
    return matches


def parse_all_shared_dirs_markdown(markdown: str) -> list[str]:
    """
    Takes the Markdown of debasher_doc_mod --show-all-shdirs; returns the
    names of every shared directory reachable from the program (its module
    and every module it loads, transitively, see
    debasher::_show_all_program_shared_dirs), unlike the `shared_dirs` of
    parse_module_markdown, which are those the module itself defines.
    """
    return [
        m.group("name").strip()
        for m in _parse_bullet_section(markdown, _ALL_SHARED_DIRS_HEADING_RE, _SHARED_DIR_ITEM_RE)
    ]


def parse_all_envvars_markdown(markdown: str) -> dict[str, str]:
    """
    Takes the Markdown of debasher_doc_mod run with --show-all-envvars
    alone (no other "## ..." section before it, see _parse_bullet_section);
    returns each variable newly bound while sourcing the module and every
    module it loads, transitively (see debasher::_show_all_program_envvars),
    mapped to its value. Unlike parse_resolved_vars_markdown, it needs no
    names to look up.
    """
    return {
        m.group("name").strip(): m.group("value")
        for m in _parse_bullet_section(markdown, _ALL_ENVVARS_HEADING_RE, _RESOLVED_VAR_ITEM_RE)
    }


def parse_resolved_vars_markdown(markdown: str) -> dict[str, str]:
    """
    Takes the Markdown that run_doc_mod_resolve_vars reads from
    debasher_doc_mod; returns each name of its "## Resolved Variables"
    section mapped to its value, a name never set after loading the module
    mapped to "", not omitted.
    """
    return {
        m.group("name").strip(): m.group("value")
        for m in _parse_bullet_section(markdown, _RESOLVED_VARS_HEADING_RE, _RESOLVED_VAR_ITEM_RE)
    }


def run_doc_mod_all_shared_dirs(script_path: Path, debasher_mod_dir: str = "") -> list[str]:
    """
    Takes the path of a module and the DEBASHER_MOD_DIR to run with;
    returns every shared directory reachable from its program: its own and
    those of every module it loads, transitively. Raises RuntimeError as
    run_doc_mod does.
    """
    # The flag alone: callers want this set by itself (to check a shared
    # directory name resolved by run_doc_mod_resolve_vars)
    markdown = run_doc_mod(script_path, debasher_mod_dir, flags=("--show-all-shdirs",))
    return parse_all_shared_dirs_markdown(markdown)


def run_doc_mod_resolve_vars(
    script_path: Path, names: list[str] | tuple[str, ...], debasher_mod_dir: str = ""
) -> dict[str, str]:
    """
    Takes the path of a module, the names of variables and the
    DEBASHER_MOD_DIR to run with; returns each name mapped to its value
    once the module and every module it loads are sourced ("" for a name
    never set), or {} without names. Raises RuntimeError as run_doc_mod
    does.
    """
    if not names:
        return {}
    # --resolve-var reads `${!name}`, calling no function, so it adds no
    # risk to that of any run_doc_mod call, though `script_path` can come
    # from the client (the import endpoint in routers/programs.py)
    flags = tuple(flag for name in names for flag in ("--resolve-var", name))
    markdown = run_doc_mod(script_path, debasher_mod_dir, flags=flags)
    return parse_resolved_vars_markdown(markdown)


def _parse_module_section_value(markdown: str, title: str) -> str | None:
    """Takes the Markdown of debasher_doc_mod and the title of a module
    section; returns the first non-empty line of the section "## <title>",
    stripped of blanks and backticks, or None when the section is missing
    or blank."""
    in_section = False
    for line in markdown.splitlines():
        heading_match = _PROCESS_HEADING_RE.match(line)
        if heading_match:
            in_section = heading_match.group("name").strip() == title
            continue
        if in_section and line.strip():
            return line.strip().strip("`")
    return None


def parse_program_type(markdown: str) -> str:
    """
    Takes the Markdown of debasher_doc_mod for a module; returns the
    program type that the engine resolved, from its "## Program Type"
    section: "resident", or "general" without the section or for any
    other type.
    """
    return "resident" if _parse_module_section_value(markdown, "Program Type") == "resident" else "general"


def parse_program_durability(markdown: str) -> str:
    """
    Takes the Markdown of debasher_doc_mod for a module; returns the
    durability mode of its "## Durability" section (see "The non-durable
    mode" in doc/design_doc_resident.md): "non-durable", or "durable"
    without the section or for any other value.
    """
    return "non-durable" if _parse_module_section_value(markdown, "Durability") == "non-durable" else "durable"


def parse_module_markdown(
    markdown: str,
) -> tuple[str, str, list[str], list[tuple[str, str]]]:
    """
    Takes the Markdown of debasher_doc_mod for a module; returns its name,
    its description, the shared directories the module itself defines
    (the "- `<name>`" bullets of "## Shared Directories", printed only
    with --show-shdirs, see debasher::_show_module_shared_dirs in
    engine/debasher_lib_modules.sh) and a (process name, Markdown) pair
    per "## <process>" section, each one for
    markdown_parsing.parse_proc_info_markdown as a debasher_get_proc_info
    block is. The other module sections (_MODULE_SECTION_TITLES) are
    skipped.
    """
    name = ""
    description_lines: list[str] = []
    shared_dirs: list[str] = []
    processes: list[tuple[str, str]] = []

    # The section that the line being read belongs to: a process, or a
    # section of the module, or the description before them
    current_process_name: str | None = None
    current_process_lines: list[str] = []
    current_module_section: str | None = None

    def flush_process() -> None:
        """Takes nothing; returns nothing. Adds the process being read, if
        any, with its lines to `processes`."""
        if current_process_name is not None:
            processes.append((current_process_name, "\n".join(current_process_lines)))

    # The title of the module, "# <name>", is its first line
    lines = markdown.splitlines()
    start = 0
    if lines:
        title_match = _MODULE_TITLE_RE.match(lines[0])
        if title_match:
            name = title_match.group("name").strip()
            start = 1

    for line in lines[start:]:
        # A "## " heading ends the section before it: either a section of
        # the module, or a process, whose lines are kept whole for
        # parse_proc_info_markdown
        heading_match = _PROCESS_HEADING_RE.match(line)
        if heading_match:
            flush_process()
            title = heading_match.group("name").strip()
            if title in _MODULE_SECTION_TITLES:
                current_module_section = title
                current_process_name = None
            else:
                current_module_section = None
                current_process_name = title
                current_process_lines = []
        elif current_process_name is not None:
            current_process_lines.append(line)
        # Of the sections of the module, only the shared directories are
        # read here; the lines before any heading are the description
        elif current_module_section == _SHARED_DIRS_TITLE:
            item_match = _SHARED_DIR_ITEM_RE.match(line)
            if item_match:
                shared_dirs.append(item_match.group("name").strip())
        elif current_module_section is None:
            description_lines.append(line)
    flush_process()

    description = "\n".join(description_lines).strip()

    return name, description, shared_dirs, processes


def split_seq_process_chunks(
    chunks: list[tuple[str, str]],
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """
    Takes the (name, Markdown) pairs of parse_module_markdown; returns
    those of the processes and those of the sequential processes, the
    name of a sequential process without its prefix.
    """
    # debasher_doc_mod --show-seq-procs prints a sequential process under a
    # heading of its own, SEQ_PROCESS_DOC_HEADING_PREFIX and the name
    processes = []
    seq_processes = []
    for name, chunk in chunks:
        if name.startswith(SEQ_PROCESS_DOC_HEADING_PREFIX):
            seq_processes.append((name[len(SEQ_PROCESS_DOC_HEADING_PREFIX):], chunk))
        else:
            processes.append((name, chunk))
    return processes, seq_processes
