import re
import textwrap
from typing import Literal

from pydantic import BaseModel, Field

from .debasher_constants import (
    PROCESS_METHOD_DEFINE_OPT_DEPS_SUFFIX,
    PROCESS_METHOD_DEFINE_OPTS_SUFFIX,
    PROCESS_METHOD_GENERATE_OPTS_SIZE_SUFFIX,
    PROCESS_METHOD_GENERATE_OPTS_SUFFIX,
)

# Parses the Markdown produced by debasher::_show_process_documentation
# (engine/debasher_lib_proc_doc.sh) for a single process, e.g.:
#
#   ## generate
#
#   ### Description
#   Generates a text file of a given size and random content.
#
#   ### Process Options
#   - `-outf` <string> output file
#   - `-v` verbose flag (command-line)
#
#   ### Process Methods
#   - `generate_document`
#
#   ### Process Variables
#
#   ### Process Implementation
#   ```bash
#   generate ()
#   { ... }
#   ```
#
# Shared by routers/processes.py (prefilling a process from an
# already-declared preamble function) and program_import.py (importing a
# whole program from an existing script's debasher_doc_mod output, which
# concatenates one of these blocks per process under a "# <module>"
# title).

_OPTION_LINE_RE = re.compile(r"^-\s*`(?P<label>[^`]+)`\s*(?P<rest>.*)$")
# debasher::_show_proc_opts (engine/debasher_lib_proc_doc) prints the option's
# type right after the label, verbatim from whatever was passed as
# debasher::explain_opt's own $2: angle-bracket-wrapped by convention throughout
# every script in data/programs ("<int>", "<string>", ...): and only present at
# all when the option was declared with debasher::explain_opt (typed) rather
# than debasher::explain_flag. This is purely the value's type: how it's
# *delivered* (a plain value, a value descriptor, a fifo, see
# ProgramOption.channel in models.py) is a separate, independent axis, recovered
# instead from _define_opts/_generate_opts source by option_handler_import.py:
# an option's declared type and its actual channel can legitimately diverge
# (e.g. a mandatory cmdline int that's actually sourced from a fifo internally),
# so this section shouldn't try to encode both into one type keyword. "file" and
# "dir" are included here (unlike value_desc/fifo) because there's no dedicated
# primitive call to recover them from _define_opts: a path option may be defined
# with the exact same debasher::define_opt as any other string, so a declaration
# is the only place it can come from at all. Any type in angle brackets marks an
# option with a value, explained with debasher::explain_opt (a
# debasher::explain_flag prints none); one that the model has no data type for
# ("<fifo>", "<value>") is taken as a string
_OPTION_TYPE_RE = re.compile(r"^<(?P<type>[^<>\s]+)>\s+(?P<rest>.*)$")
_MODEL_DATA_TYPES = {"int", "float", "string", "file", "dir"}
_OPTION_FLAGS_RE = re.compile(r"^(?P<desc>.*?)\s*\((?P<flags>[^)]*)\)\s*$")
_CODE_FENCE_START_RE = re.compile(r"^```(?P<lang>\S*)\s*$")

_PROCESS_LANGUAGES: set[str] = {"bash", "python", "perl", "r", "groovy"}

# debasher::_show_proc_opt_handler (engine/debasher_lib_proc_doc) dumps
# one ```bash ... ``` block per option-handler function it finds for the
# process (any of _define_opts, _define_opt_deps, _generate_opts_size,
# _generate_opts) each as its own `declare -f` fence, back to back
# under a single "### Process Option Handler" heading. Longer suffixes
# are checked first only for readability; none of these four suffixes is
# actually a suffix of another, so match order doesn't affect the result.
_OPT_HANDLER_FUNC_SUFFIXES = [
    PROCESS_METHOD_GENERATE_OPTS_SIZE_SUFFIX,
    PROCESS_METHOD_DEFINE_OPT_DEPS_SUFFIX,
    PROCESS_METHOD_DEFINE_OPTS_SUFFIX,
    PROCESS_METHOD_GENERATE_OPTS_SUFFIX,
]
_FUNC_HEADER_RE = re.compile(r"^(?P<name>\S+)\s*\(\)")
# The blank line between two `declare -f` dumps: the first ends with a line
# "}" of its own and the next starts with the header that declare -f writes
# ("name () " and "{ "). A blank line alone separates nothing, since
# declare -f keeps those of a here-document or of a quoted string of several
# lines, and adds one after the terminator of every here-document
_DUMP_BOUNDARY_RE = re.compile(r"(?<=\n\})\n\n(?=\S+ \(\) ?\n\{ ?\n)")

# debasher::_show_proc_specs (engine/debasher_lib_proc_doc) prints one
# "- `<attr>`: <value>" bullet per attribute actually set on the
# process's debasher::add_debasher_process call, under "### Computational
# Specifications"/"### Additional Specifications": only present when
# the Markdown was produced with --show-specs.
_SPEC_LINE_RE = re.compile(r"^-\s*`(?P<key>[^`]+)`:\s*(?P<value>.*)$")

# debasher::_show_proc_methods (engine/debasher_lib_proc_doc) prints one
# "#### <label>" subheading per method (e.g. "reset_outfiles", "post",
# "exec") followed by its own ```bash ... ``` `declare -f` fence, all
# under the single "### Process Methods" heading: only present when the
# Markdown was produced with --show-meths-with-code (a plain --show-meths
# only lists method names as bullets, with no "#### " subsections at
# all).
_METHOD_HEADING_RE = re.compile(r"^#### (?P<label>.+)$")

OptionDataType = Literal["int", "float", "string", "file", "dir", "None"]
ProcessLanguage = Literal["bash", "python", "perl", "r", "groovy"]


class ProcessInfoOption(BaseModel):
    label: str
    dataType: OptionDataType
    description: str
    commandLine: bool
    mandatory: bool
    # Listed under "### Task Shaping Options" rather than "### Process
    # Options" (see debasher::_show_process_documentation)
    taskShaping: bool = False


class ProcessInfo(BaseModel):
    description: str
    options: list[ProcessInfoOption]
    language: ProcessLanguage
    code: str
    # Reserved method suffix (e.g. PROCESS_METHOD_DEFINE_OPTS_SUFFIX) ->
    # raw `declare -f` source (header + body) for that option-handler
    # function, for whichever of them the process actually defines. Only
    # populated when the Markdown was produced with --show-opthnd; empty
    # otherwise (see option_handler_import.py for what recovers from it).
    optionHandler: dict[str, str] = Field(default_factory=dict)
    # Raw attribute -> value maps from "### Computational/Additional
    # Specifications" (e.g. {"cpus": "1", "mem": "32", "time":
    # "00:01:00"} / {"processdeps": "afterok:count"}): engine attribute
    # names, not yet mapped onto ComputationalSpecs/AdditionalSpecs (see
    # program_import.py for that). Only populated with --show-specs.
    computationalSpecs: dict[str, str] = Field(default_factory=dict)
    additionalSpecs: dict[str, str] = Field(default_factory=dict)
    # Method label (e.g. "reset_outfiles", "skip", "exec") -> raw
    # `declare -f` source, for every method the process defines. Only
    # populated when the Markdown was produced with
    # --show-meths-with-code; empty otherwise (see
    # additional_methods_import.py for what recovers from it).
    methods: dict[str, str] = Field(default_factory=dict)


def split_markdown_sections(markdown: str) -> dict[str, list[str]]:
    """Takes the Markdown of a process; returns {title: lines} with the lines
    under each "### <title>" heading, up to the next "### " or "## "
    heading."""
    sections: dict[str, list[str]] = {}
    current: str | None = None

    for line in markdown.splitlines():
        if line.startswith("### "):
            current = line[len("### "):].strip()
            sections[current] = []
        elif line.startswith("## "):
            current = None
        elif current is not None:
            sections[current].append(line)

    return sections


def _join_option_items(lines: list[str]) -> list[str]:
    """
    Takes the lines of a section of options; returns one line per item of
    its list, each line that starts no item joined to the item before it
    with a blank. Lines before the first item and blank lines are left out.
    """
    # The engine prints the description of an option as it was given, so a
    # description with a newline goes on in the lines after its item, before
    # the flags that end it
    items: list[str] = []
    for line in lines:
        if _OPTION_LINE_RE.match(line):
            items.append(line)
        elif items and line.strip():
            items[-1] = f"{items[-1].rstrip()} {line.strip()}"
    return items


def parse_options(lines: list[str]) -> list[ProcessInfoOption]:
    """Takes the lines of a section of options; returns one ProcessInfoOption
    per item of its list, with "string" as the data type of an item whose
    declared type the model does not know."""
    options = []

    for line in _join_option_items(lines):
        line_match = _OPTION_LINE_RE.match(line)
        if not line_match:
            continue

        # An item is the label, the type between angle brackets, the
        # description and the flags between parentheses at its end
        label = line_match.group("label").strip()
        rest = line_match.group("rest")

        data_type: OptionDataType = "None"
        type_match = _OPTION_TYPE_RE.match(rest)
        if type_match:
            declared_type = type_match.group("type")
            # To the engine the type is free text that it only shows (an
            # empty one makes a flag); the model knows five, and takes any
            # other as a string
            data_type = declared_type if declared_type in _MODEL_DATA_TYPES else "string"  # type: ignore[assignment]
            rest = type_match.group("rest")

        # The flags say whether the option is a command line option, and a
        # mandatory one
        flags_match = _OPTION_FLAGS_RE.match(rest)
        if flags_match:
            description = flags_match.group("desc").strip()
            flags = [flag.strip() for flag in flags_match.group("flags").split(",")]
        else:
            description = rest.strip()
            flags = []

        options.append(
            ProcessInfoOption(
                label=label,
                dataType=data_type,
                description=description,
                commandLine="command-line" in flags,
                mandatory="mandatory" in flags,
            )
        )

    return options


def parse_code(lines: list[str]) -> tuple[ProcessLanguage, str]:
    """Takes the lines of a section; returns the language and the code of its
    first fenced block, with "bash" as the language when the fence names
    none that a process can have, and "" as the code without a block."""
    language: ProcessLanguage = "bash"
    code_lines: list[str] = []
    in_fence = False

    for line in lines:
        if not in_fence:
            fence_match = _CODE_FENCE_START_RE.match(line)
            if fence_match:
                in_fence = True
                candidate = fence_match.group("lang")
                # The engine writes only these languages, and itself falls
                # back to bash for an external file of an unknown extension
                # (debasher::_get_doc_language_for_file)
                if candidate in _PROCESS_LANGUAGES:
                    language = candidate  # type: ignore[assignment]
        elif line.strip() == "```":
            break
        else:
            code_lines.append(line)

    return language, "\n".join(code_lines)


def get_function_body_lines(source: str) -> list[str] | None:
    """
    Takes a `declare -f` dump ("<name> ()\\n{\\n ... \\n}"); returns its
    body, one stripped statement per line without a trailing ";". None
    when the source lacks that shape of header, opening brace and closing
    brace, which declare -f always writes, so only for a malformed or
    truncated source.
    """
    lines = source.splitlines()
    if len(lines) < 3:
        return None
    if lines[1].strip() != "{" or lines[-1].strip() != "}":
        return None

    body = []
    for line in lines[2:-1]:
        stripped = line.strip()
        # declare -f ends every simple statement with ";", even one alone
        # on its line in the original source: stripped here once rather
        # than in every regex that reads the body
        if stripped.endswith(";"):
            stripped = stripped[:-1].rstrip()
        body.append(stripped)
    return body


def get_function_header_name(source: str) -> str | None:
    """
    Takes a `declare -f` dump; returns the function name of its header
    line ("<name> ()", see _FUNC_HEADER_RE), or None when the source is
    empty or its first line is no such header.
    """
    # This is the name that debasher::_search_process_func resolved (of
    # an exec function, an alias target, a method, an option handler):
    # the one to give doc_mod.run_get_verbatim_func_source, rather than a
    # name derived from the process name and a guessed suffix
    if not source:
        return None
    match = _FUNC_HEADER_RE.match(source.splitlines()[0])
    return match.group("name") if match else None


def split_function_blocks(code: str) -> list[str]:
    """
    Takes the code of a "Process Implementation" code fence; returns its
    `declare -f` dumps, one per function (a single one for a process with
    no helpers), or an empty list for empty code.
    """
    # debasher::_show_proc_implem_bash_func (engine/debasher_lib_proc_doc.sh)
    # writes each helper of the same script that the exec function calls,
    # then the exec function, one blank line apart
    if not code:
        return []
    return [block for block in _DUMP_BOUNDARY_RE.split(code) if block.strip()]


def join_verbatim_body_lines(lines: list[str]) -> str:
    """
    Takes the lines of a verbatim function body (see
    get_verbatim_function_body_lines); returns them joined into text, without
    the blank lines at either end and without the indentation that every
    line shares.
    """
    # Only whole blank lines are trimmed: a str.strip() would also eat the
    # indentation of the first line kept (the normalized
    # "\n".join(body).strip() is safe only because get_function_body_lines
    # strips every line, which a verbatim body must not be)
    start = 0
    end = len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    # Only the relative indentation within the body is kept:
    # script_generation.py indents a stored body again when it wraps it in
    # a function (see _indent_block), so the original indentation would
    # gain one more level on every import and generation
    return textwrap.dedent("\n".join(lines[start:end]))


def get_verbatim_function_body_lines(source: str) -> list[str] | None:
    """
    Takes the original source of a function (see
    doc_mod.run_get_verbatim_func_source), which comment lines may
    precede; returns the lines of its body exactly as written, with their
    indentation, comments and any trailing ";". None when no header
    ("<name> ()", see _FUNC_HEADER_RE) is found or what follows it is not
    the "{\\n...\\n}" shape (e.g. "name() { ... }" on one line, or a body
    without braces); the caller then falls back to get_function_body_lines on
    the `declare -f` source, as if the original source were unavailable.
    """
    # The header is found by its shape, not taken from the first line: a
    # doc comment may come before it (see
    # debasher::_get_verbatim_func_source), and is dropped, since it
    # describes the original function and means nothing once the body is
    # spliced into a newly written one (option_handler_generation.py's
    # _add_method_body_func, _add_array_opts_func and
    # _add_generate_opts_size_func, which use the body, not the whole
    # source)
    lines = source.splitlines()
    header_index = next((i for i, line in enumerate(lines) if _FUNC_HEADER_RE.match(line)), None)
    if header_index is None:
        return None
    brace_index = header_index + 1
    if brace_index >= len(lines) - 1:
        return None
    if lines[brace_index].strip() != "{" or lines[-1].strip() != "}":
        return None
    return lines[brace_index + 1 : -1]


def parse_code_blocks(lines: list[str]) -> list[str]:
    """
    Takes the lines of a section; returns the code of every ```<lang> ... ```
    fenced block in `lines`, fence lines excluded, where parse_code returns
    only the first.
    """
    # For sections that may concatenate several blocks back to back, such
    # as "Process Option Handler"
    blocks: list[str] = []
    current: list[str] | None = None

    for line in lines:
        if current is None:
            if _CODE_FENCE_START_RE.match(line):
                current = []
        elif line.strip() == "```":
            blocks.append("\n".join(current))
            current = None
        else:
            current.append(line)

    return blocks


def parse_option_handler(lines: list[str]) -> dict[str, str]:
    """Takes the lines of the "Process Option Handler" section; returns
    {reserved method suffix: block} for each block of parse_code_blocks
    whose function name (first line, "<funcname> ()") ends with one of the
    suffixes. A block whose name matches none of them is left out."""
    handlers: dict[str, str] = {}

    for block in parse_code_blocks(lines):
        header_match = _FUNC_HEADER_RE.match(block.strip())
        if not header_match:
            continue
        funcname = header_match.group("name")
        for suffix in _OPT_HANDLER_FUNC_SUFFIXES:
            if funcname.endswith(suffix):
                handlers[suffix] = block
                break

    return handlers


def parse_methods_with_code(lines: list[str]) -> dict[str, str]:
    """
    Takes the lines of the "Process Methods" section; returns {method label:
    raw `declare -f` source} for each "#### <label>" subsection (see
    _METHOD_HEADING_RE), or {} when the section has no such subsections at
    all, as when the Markdown was produced with a plain --show-meths rather
    than --show-meths-with-code.
    """
    methods: dict[str, str] = {}
    current_label: str | None = None
    current_block: list[str] | None = None

    for line in lines:
        heading_match = _METHOD_HEADING_RE.match(line)
        if heading_match:
            current_label = heading_match.group("label").strip()
            current_block = None
            continue
        if current_block is None:
            if current_label is not None and _CODE_FENCE_START_RE.match(line):
                current_block = []
            continue
        if line.strip() == "```":
            methods[current_label] = "\n".join(current_block)
            current_label = None
            current_block = None
        else:
            current_block.append(line)

    return methods


def parse_specs(lines: list[str]) -> dict[str, str]:
    """Takes the lines of a section of specifications; returns {key: value}
    for each "- `<key>`: <value>" line of it."""
    specs = {}

    for line in lines:
        match = _SPEC_LINE_RE.match(line)
        if match:
            specs[match.group("key")] = match.group("value").strip()

    return specs


def parse_proc_info_markdown(markdown: str) -> ProcessInfo:
    """Takes the Markdown that debasher_get_proc_info prints for a process;
    returns its ProcessInfo, each field read from its section, empty when
    the section is missing."""
    sections = split_markdown_sections(markdown)

    description = "\n".join(sections.get("Description", [])).strip()
    # The task shaping options come in a section of their own, which only
    # a process that declares them has
    options = parse_options(sections.get("Process Options", [])) + [
        option.model_copy(update={"taskShaping": True})
        for option in parse_options(sections.get("Task Shaping Options", []))
    ]
    language, code = parse_code(sections.get("Process Implementation", []))
    option_handler = parse_option_handler(sections.get("Process Option Handler", []))
    computational_specs = parse_specs(sections.get("Computational Specifications", []))
    additional_specs = parse_specs(sections.get("Additional Specifications", []))
    methods = parse_methods_with_code(sections.get("Process Methods", []))

    return ProcessInfo(
        description=description,
        options=options,
        language=language,
        code=code,
        optionHandler=option_handler,
        methods=methods,
        computationalSpecs=computational_specs,
        additionalSpecs=additional_specs,
    )
