"""
The reference of the runtime library of resident programs that the code
prompt of a node carries (see "The code prompt of a node" in
doc/design_doc_webui.md): what the code of a node uses of its class, the
hooks that it redefines, the methods that it calls and the class attributes
that it may set, each with its documentation. It is read from the runtime
library itself, as the inherited hooks are (see inherited_hooks.py), so that
it says what the library that the node imports does: the modules are parsed,
never imported, the installed copy first.

The names are those that the page of the documentation on the classes of
the nodes lists (rtdocs/source/api_resident_nodes.rst), which a test keeps
in step with this module.
"""

import ast
import re

from .inherited_hooks import RuntimeLibraryError, read_runtime_class

# What the code of a node uses of each class, in the order of the page of
# the documentation: (class, module, hooks, methods, class attributes). A
# hook is a method that the node redefines; a method, one that it calls (or,
# for the classes derived from FBPProcess, may redefine).
_CLASSES = {
    "FBPProcess": (
        "debasher_runtime_fbp.py",
        ("process_data", "capture_node_state", "restore_node_state", "initialize_runtime", "observe"),
        ("send_data", "sleep", "inject", "observe_now", "set_notice", "clear_notice"),
        (
            "OBSERVE_PORT", "OBSERVE_INTERVAL_SECS", "HEARTBEAT_INTERVAL_SECS",
            "INPUT_LOG_MAX_BYTES", "OUT_BACKLOG_MAX_BYTES", "OUT_BACKLOG_FAIL_BYTES",
            "GIL_SWITCH_INTERVAL_SECS", "NOTICE_MAX_CHARS",
        ),
    ),
    "DirectoryWatcher": (
        "debasher_runtime_watcher.py",
        (),
        ("request_for", "is_complete"),
        ("PATTERN", "STABLE_OBSERVATIONS", "REQUESTS_PORT", "FILE_OPTION"),
    ),
    "ProgramLauncher": (
        "debasher_runtime_launcher.py",
        (),
        (),
        (
            "DONE_PORT", "MAX_CONCURRENT_RUNS", "BATCH_SCHED", "BATCH_CONDA_SUPPORT",
            "BATCH_DOCKER_SUPPORT", "STATUS_CHECK_INTERVAL_SECS",
        ),
    ),
}

# The node kinds that have a code prompt, and the classes whose reference
# each one carries: its own and the ones it derives from. A Supervisor has
# no code of its own (script generation writes it), so it has none.
_KIND_CLASSES = {
    "FBPProcess": ("FBPProcess",),
    "DirectoryWatcher": ("FBPProcess", "DirectoryWatcher"),
    "ProgramLauncher": ("FBPProcess", "ProgramLauncher"),
}


def list_documented_names() -> dict[str, tuple[str, ...]]:
    """Takes nothing; returns {class: every hook, method and class attribute
    that the reference names}."""
    return {cls: hooks + methods + attrs for cls, (_, hooks, methods, attrs) in _CLASSES.items()}


def build_node_reference(kind: str) -> str:
    """
    Takes a node kind; returns the reference, in Markdown, of what the code of
    such a node uses of the runtime library, one section per class from
    FBPProcess down to the class of the node kind, or an empty string for a
    node kind with no code prompt. Raises RuntimeLibraryError when the library
    cannot be read or lacks a name that the reference documents.
    """
    sections = []
    for cls in _KIND_CLASSES.get(kind, ()):
        sections.append(_build_class_reference(cls, *_CLASSES[cls]))
    return "\n\n".join(sections)


def _build_class_reference(cls: str, module: str, hooks, methods, attrs) -> str:
    """Takes a class of the runtime library, its module and the names of its
    hooks, methods and class attributes to document; returns its section of the
    reference: its documentation, the signature and documentation of each hook
    and method, and each class attribute with its value and its documentation.
    Raises RuntimeLibraryError when a name is missing."""
    source, node = read_runtime_class(cls, module)
    lines = [f"### {cls}", "", ast.get_docstring(node) or ""]
    for title, names in (("Hooks", hooks), ("Methods", methods)):
        lines += _format_functions(cls, module, source, node, title, names)
    lines += _format_attributes(cls, module, source, node, attrs)
    return "\n".join(lines)


def _format_functions(cls: str, module: str, source: str, node: ast.ClassDef, title: str, names) -> list[str]:
    """Takes a class of the runtime library, its module, the source of the
    module, the class, the title of a group (hooks or methods) and the names
    of the group; returns the lines of the group: the signature and the
    documentation of each name, none for an empty group. Raises
    RuntimeLibraryError for a name that the class does not define."""
    if not names:
        return []
    # Only what the class itself defines: each class of a node kind
    # documents its own, the classes above it have sections of their own
    functions = {f.name: f for f in node.body if isinstance(f, ast.FunctionDef)}
    lines = ["", f"#### {title} of {cls}"]
    for name in names:
        function = functions.get(name)
        # A reference that silently lacked a hook would let the AI tool
        # write it without its contract
        if function is None:
            raise RuntimeLibraryError(f"{module} defines no method {cls}.{name}")
        # A missing docstring only leaves the documentation empty
        lines += ["", f"`{_get_signature(source, function)}`", "", ast.get_docstring(function) or ""]
    return lines


def _format_attributes(cls: str, module: str, source: str, node: ast.ClassDef, names) -> list[str]:
    """Takes a class of the runtime library, its module, the source of the
    module, the class and the names of its class attributes to document;
    returns the lines of the attributes, each with its value and its
    documentation, none when there are no names. Raises RuntimeLibraryError
    for a name without its `#:` comment."""
    if not names:
        return []
    documented = _read_documented_attributes(source, node)
    lines = ["", f"#### Class attributes of {cls}", ""]
    for name in names:
        # The #: comment is all that the reference says of an attribute
        if name not in documented:
            raise RuntimeLibraryError(f"{module} documents no class attribute {cls}.{name}")
        value, doc = documented[name]
        lines.append(f"- `{name} = {value}`: {doc}")
    return lines


def _get_signature(source: str, function: ast.FunctionDef) -> str:
    """Takes the source of a module and a function of it; returns the line that
    defines the function, without its colon: def f(self, x)."""
    header = ast.get_source_segment(source, function).split("\n")[0]
    return re.sub(r":\s*$", "", header.strip())


def _read_documented_attributes(source: str, node: ast.ClassDef) -> dict[str, tuple[str, str]]:
    """
    Takes the source of a module and a class of it; returns {name: (value,
    documentation)} for each class attribute that the comment lines starting
    with `#:` right above it document, the convention of the Sphinx
    documentation of the library.
    """
    lines = source.split("\n")
    documented = {}
    for statement in node.body:
        if not (isinstance(statement, ast.Assign) and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name)):
            continue
        comments = []
        row = statement.lineno - 2
        while row >= 0 and lines[row].strip().startswith("#:"):
            comments.insert(0, lines[row].strip()[2:].strip())
            row -= 1
        if comments:
            value = ast.get_source_segment(source, statement.value)
            documented[statement.targets[0].id] = (value, " ".join(comments))
    return documented
