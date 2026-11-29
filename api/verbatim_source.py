"""
The verbatim source of the functions that import reads from a module: the
text as its author wrote it, comments and indentation included, in place
of the canonical form of `declare -f` that the engine reports. A function
whose source cannot be recovered keeps its canonical form, which runs the
same.
"""

from collections.abc import Callable
from pathlib import Path

from .doc_mod import run_get_verbatim_func_source
from .markdown_parsing import get_function_header_name, get_verbatim_function_body_lines, split_function_blocks

# Takes the exact name of a function; returns its verbatim source, or None
# when it cannot be recovered
SourceGetter = Callable[[str], str | None]


def get_module_source_getter(script_path: Path, debasher_mod_dir: str) -> SourceGetter:
    """Takes the path of a module and the DEBASHER_MOD_DIR; returns the getter
    of the verbatim source of the functions that the module defines."""
    return lambda funcname: run_get_verbatim_func_source(script_path, funcname, debasher_mod_dir)


def get_verbatim_function(code: str, get_source: SourceGetter) -> str | None:
    """Takes the `declare -f` source of one function and a getter; returns
    the verbatim source of that function, or None when `code` names no
    function or its source cannot be recovered."""
    funcname = get_function_header_name(code) if code else None
    if funcname is None:
        return None
    return get_source(funcname) or None


def get_verbatim_or_canonical(code: str, get_source: SourceGetter) -> str:
    """Takes the `declare -f` source of one function and a getter; returns
    its verbatim source, or `code` when it cannot be recovered."""
    return get_verbatim_function(code, get_source) or code


def get_verbatim_body_lines(code: str, get_source: SourceGetter) -> list[str] | None:
    """Takes the `declare -f` source of one function and a getter; returns
    the lines of its body as written, or None when its source cannot be
    recovered."""
    verbatim = get_verbatim_function(code, get_source)
    return get_verbatim_function_body_lines(verbatim) if verbatim else None


def replace_with_verbatim(code: str, get_source: SourceGetter) -> str:
    """Takes the `declare -f` code of a process, which may bundle several
    functions, and a getter; returns it with each function replaced by its
    verbatim source, or kept when that cannot be recovered."""
    # The engine adds to the code of a process the helpers of the same file
    # that it calls, so each function is replaced on its own: the source of
    # the first alone would drop the others
    return "\n\n".join(get_verbatim_or_canonical(block, get_source) for block in split_function_blocks(code))
