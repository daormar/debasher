"""
The hooks that a node inherits from a class of the runtime library (see "The
code of a node" in doc/design_doc_webui.md): a ProgramLauncher or a
DirectoryWatcher implements every hook, and a body that the user gives replaces
the one of its class. The node code editor shows the inherited code, read only,
next to the hook, so that the user sees what a body would replace. It is read
from the runtime library itself, the module parsed and never imported, the
installed copy first, since that is the one a node imports (see
paths.find_runtime_module).
"""

import ast
import textwrap

from . import paths
from .resident_node_code import NODE_HOOKS

# The node kinds whose class implements the hooks, and the module of the
# runtime library that defines each.
_KIND_MODULES = {
    "ProgramLauncher": "debasher_runtime_launcher.py",
    "DirectoryWatcher": "debasher_runtime_watcher.py",
}


class RuntimeLibraryError(Exception):
    """The runtime library could not be found or read, or lacks a class or a
    name that the web UI reads from it."""


def read_runtime_class(cls: str, module: str) -> tuple[str, ast.ClassDef]:
    """Takes a class of the runtime library and its module; returns the source
    of the module and the class parsed from it, never imported, the installed
    copy first. Raises RuntimeLibraryError when the module cannot be found or
    read, or does not define the class."""
    path = paths.find_runtime_module(module)
    if path is None:
        raise RuntimeLibraryError(f"the runtime library ({module}) was not found")
    try:
        source = path.read_text()
        tree = ast.parse(source)
    except (OSError, SyntaxError) as exc:
        raise RuntimeLibraryError(f"cannot read {path}: {exc}") from exc
    node = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls), None)
    if node is None:
        raise RuntimeLibraryError(f"{path} defines no class {cls}")
    return source, node


def read_inherited_hooks(kind: str) -> dict[str, str]:
    """
    Takes a node kind; returns {field of NodeCode: source of the method} for
    each hook that its class defines, with its signature and its docstring,
    dedented, or an empty dict for a node kind whose class implements no hook
    (an FBPProcess). Raises RuntimeLibraryError when the runtime library cannot
    be found or read.
    """
    module = _KIND_MODULES.get(kind)
    if module is None:
        return {}
    source, cls = read_runtime_class(kind, module)
    methods = {node.name: node for node in cls.body if isinstance(node, ast.FunctionDef)}

    hooks = {}
    for field, hook, _ in NODE_HOOKS:
        method = methods.get(hook)
        if method is not None:
            hooks[field] = textwrap.dedent(ast.get_source_segment(source, method, padded=True))
    return hooks
