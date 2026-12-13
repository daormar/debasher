"""
The code of a node of a resident program (see "Generating and importing
the code of a node" in doc/design_doc_webui.md): the Python heredoc of
its process, which script generation assembles from the parts of the code
(the node preamble, the class body and one body for each hook), and the
fixed class of the Supervisor, which has no code of its own. The class is
named after the process, in CamelCase, as the engine requires.

Import does the inverse (decompose_heredoc): it parses the heredoc with
Python's ast module, without running it, and takes the parts back, or says
why the heredoc does not fit them.
"""

import ast
import io
import textwrap
import tokenize
from dataclasses import dataclass

from .models import NodeCode, ProgramProcess

INDENT = " " * 4

# The hooks of a node, in the order script generation writes them: the field
# of NodeCode that holds the body, the name of the method and its fixed
# parameters.
NODE_HOOKS = (
    ("processData", "process_data", "(self, port_name, packet)"),
    ("captureNodeState", "capture_node_state", "(self)"),
    ("restoreNodeState", "restore_node_state", "(self, node_state)"),
    ("initializeRuntime", "initialize_runtime", "(self)"),
    ("observe", "observe", "(self)"),
)

# The classes of the runtime library that a node derives from: its node
# kinds.
RUNTIME_CLASSES = ("FBPProcess", "Supervisor", "ProgramLauncher", "DirectoryWatcher")


def get_node_class_name(process_name: str) -> str:
    """Takes the name of a process; returns the name of the class of its node,
    in CamelCase, as the engine requires ("org.ns.count_words" gives
    "OrgNsCountWords")."""
    # Every part between dots and underscores, its first letter in upper case
    parts = process_name.replace(".", "_").split("_")
    return "".join(part[:1].upper() + part[1:] for part in parts if part)


def normalize_part(text: str) -> str:
    """Takes a part of the code of a node; returns it as script generation
    writes it: without the indentation that all its lines share, and without
    blank lines at its start or its end."""
    lines = textwrap.dedent(text).splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def _indent_lines(text: str, indent: str) -> str:
    """Takes a text and an indent; returns the text with every line that is
    not blank prefixed with `indent`, and every blank line emptied."""
    return "\n".join(indent + line if line.strip() else "" for line in text.splitlines())


def build_node_heredoc(process: ProgramProcess) -> str:
    """Takes a node of a resident program; returns the Python heredoc of its
    process: the import of its node kind, the node preamble, the class
    declaration, the class body, each hook that has a body with its fixed
    signature, and the line that runs the node."""
    kind = process.nodeKind
    name = get_node_class_name(process.name)
    code = process.nodeCode or NodeCode()

    lines = [f"from debasher_runtime_lib import {kind}"]
    preamble = normalize_part(code.preamble)
    if preamble:
        lines += ["", preamble]
    lines += ["", "", f"class {name}({kind}):"]

    blocks = []
    class_body = normalize_part(code.classBody)
    if class_body:
        blocks.append(_indent_lines(class_body, INDENT))
    for field, hook, params in NODE_HOOKS:
        body = normalize_part(getattr(code, field))
        if body:
            blocks.append(f"{INDENT}def {hook}{params}:\n{_indent_lines(body, INDENT * 2)}")
    lines.append("\n\n".join(blocks) if blocks else f"{INDENT}pass")

    lines += ["", "", f"{name}().run()"]
    return "\n".join(lines)


def build_supervisor_heredoc(process: ProgramProcess) -> str:
    """Takes the Supervisor of a resident program; returns the Python heredoc
    of its process, a class with the body pass, since the Supervisor has no
    code of its own."""
    name = get_node_class_name(process.name)
    return "\n".join(
        [
            "from debasher_runtime_lib import Supervisor",
            "",
            "",
            f"class {name}(Supervisor):",
            f"{INDENT}pass",
            "",
            "",
            f"{name}().run()",
        ]
    )


# --- import: the parts of a heredoc ------------------------------------------


@dataclass
class Misfit:
    """Why the heredoc of a node does not fit the parts of a node: the line
    where it does not (None for the whole heredoc), what the web UI finds
    there, and how to change the code so that it fits."""

    line: int | None
    problem: str
    fix: str


@dataclass
class DecomposedHeredoc:
    """What import takes from the heredoc of a node: its node kind, and the
    parts of its code, None for a Supervisor or for a heredoc that does not
    fit them (see misfits)."""

    kind: str | None
    code: NodeCode | None
    misfits: list[Misfit]


_HOOK_PARAMS = {hook: params[1:-1].split(", ") for _, hook, params in NODE_HOOKS}
_HOOK_FIELDS = {hook: field for field, hook, _ in NODE_HOOKS}
_RUNTIME_MODULE = "debasher_runtime_lib"


# What the engine reads of the source of a node is in debasher_node_source.py
# of the runtime library. The API keeps a copy of the part it needs, since it
# parses the runtime library and never imports it, and a test keeps the two in
# step. The rules of this copy are stricter where the web UI has to write the
# code back: the line that starts the node is alone, after the class.


def _find_runtime_aliases(tree: ast.Module) -> dict[str, str]:
    """Takes the tree of a heredoc; returns the class of the runtime library
    that each name imported by the heredoc stands for, as the engine resolves
    them."""
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in RUNTIME_CLASSES:
                    aliases[alias.asname or alias.name] = alias.name
    return aliases


def _get_base_kind(base: ast.expr, aliases: dict[str, str]) -> str | None:
    """Takes a base of a class and the aliases of the heredoc; returns the class
    of the runtime library that the base names, or None."""
    if isinstance(base, ast.Name):
        name = base.id
    elif isinstance(base, ast.Attribute):
        name = base.attr
    else:
        return None
    kind = aliases.get(name, name)
    return kind if kind in RUNTIME_CLASSES else None


def _is_run_call(statement: ast.stmt, class_name: str) -> bool:
    """Returns True when `statement` is the line that runs the node of class
    `class_name`: <Name>().run()."""
    if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call):
        return False
    call = statement.value
    return (
        not call.args
        and not call.keywords
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "run"
        and isinstance(call.func.value, ast.Call)
        and isinstance(call.func.value.func, ast.Name)
        and call.func.value.func.id == class_name
        and not call.func.value.args
        and not call.func.value.keywords
    )


def _is_run_line(statement: ast.stmt, class_name: str) -> bool:
    """Returns True when `statement` is the line that runs the node of class
    `class_name`, bare or under if __name__ == "__main__":."""
    if _is_run_call(statement, class_name):
        return True
    # The guard changes nothing: the engine runs the heredoc as the main module
    return (
        isinstance(statement, ast.If)
        and not statement.orelse
        and len(statement.body) == 1
        and _is_run_call(statement.body[0], class_name)
        and isinstance(statement.test, ast.Compare)
        and isinstance(statement.test.left, ast.Name)
        and statement.test.left.id == "__name__"
        and len(statement.test.ops) == 1
        and isinstance(statement.test.ops[0], ast.Eq)
        and isinstance(statement.test.comparators[0], ast.Constant)
        and statement.test.comparators[0].value == "__main__"
    )


def _is_hook(statement: ast.stmt) -> bool:
    """Returns True when a statement of the class is a hook: a method with the
    name of a hook, its fixed signature, no annotation, no decorator, and a
    body on lines of its own. Any other method stays in the class body."""
    if not isinstance(statement, ast.FunctionDef) or statement.name not in _HOOK_PARAMS:
        return False
    args = statement.args
    return (
        not statement.decorator_list
        and statement.returns is None
        and not args.posonlyargs
        and not args.vararg
        and not args.kwonlyargs
        and not args.kwarg
        and not args.defaults
        and [arg.arg for arg in args.args] == _HOOK_PARAMS[statement.name]
        and all(arg.annotation is None for arg in args.args)
        and statement.body[0].lineno > statement.lineno
    )


def _get_start_line(statement: ast.stmt) -> int:
    """Takes a statement; returns the number of its first line, that of its
    first decorator when it has any."""
    decorators = getattr(statement, "decorator_list", [])
    return min([statement.lineno, *(decorator.lineno for decorator in decorators)])


def _find_loaded_names(statement: ast.stmt) -> set[str]:
    """Takes a statement of a class body; returns the names that it reads when
    the class is created, those of the bodies of the functions and classes
    that it defines left out, since they run later."""
    names = set()
    pending = [statement]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            names.add(node.id)
        for field, value in ast.iter_fields(node):
            if field == "body" and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                continue
            children = value if isinstance(value, list) else [value]
            pending.extend(child for child in children if isinstance(child, ast.AST))
    return names


def decompose_heredoc(source: str) -> DecomposedHeredoc:
    """
    Takes the heredoc of a process of a resident program; returns its node
    kind, the parts of its node code and its misfits, parsed with ast and never
    run. A misfit is what script generation could not write again from the
    parts, or any code of the Supervisor beyond its class with the body pass.
    """
    # Code that does not parse
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return DecomposedHeredoc(None, None, [_make_syntax_misfit(exc)])

    # The class of the node: the one class that derives from a class of the
    # runtime library, whose base gives the node kind
    found, misfit = _find_node_class(tree)
    if misfit is not None:
        return DecomposedHeredoc(None, None, [misfit])
    index, cls, kind = found

    # What script generation could not write again around the class: its
    # declaration, and code after it other than the line that runs the node
    lines = source.split("\n")
    misfits = _check_class_declaration(tree, index, cls, kind)
    preamble = _get_preamble(lines, tree, index, cls, kind)

    # The Supervisor has no parts: script generation writes all of it
    if kind == "Supervisor":
        return DecomposedHeredoc(kind, None, misfits + _check_supervisor_code(cls, preamble))

    # The parts are cut line by line from the line after the declaration, so
    # a class body on the line of the declaration cannot be cut
    if cls.body[0].lineno == cls.lineno:
        return DecomposedHeredoc(kind, None, misfits + [_make_one_line_body_misfit(cls)])

    # The hooks and the rest of the class, which is the class body; after
    # the class comes only the line that runs it (_check_class_declaration)
    heredoc = _HeredocSource(lines, _SourceLayout(source), tree)
    class_body, hooks, body_misfits = _split_class(heredoc, index, cls)
    code = NodeCode(
        preamble=preamble,
        classBody=class_body,
        **{_HOOK_FIELDS[hook]: body for hook, body in hooks.items()},
    )
    return DecomposedHeredoc(kind, code, misfits + body_misfits)


def _make_syntax_misfit(exc: SyntaxError) -> Misfit:
    """Takes the error of a heredoc that does not parse; returns its misfit."""
    return Misfit(exc.lineno, f"the code is not valid Python ({exc.msg})", "fix the syntax error")


def _make_one_line_body_misfit(cls: ast.ClassDef) -> Misfit:
    """Takes the class of a node whose body is on the line of its declaration;
    returns its misfit."""
    return Misfit(
        cls.lineno,
        "the class body is on the line of the class declaration",
        "write the class body on the lines below the declaration",
    )


def _find_node_class(tree: ast.Module) -> tuple[tuple[int, ast.ClassDef, str] | None, Misfit | None]:
    """Takes the tree of a heredoc; returns ((index in the module, class, node
    kind), None) for the one class that derives from a class of the runtime
    library, or (None, misfit) for a module with none or several."""
    aliases = _find_runtime_aliases(tree)
    node_classes = []
    for index, statement in enumerate(tree.body):
        if not isinstance(statement, ast.ClassDef):
            continue
        kind = _find_base_kind(statement, aliases)
        if kind is not None:
            node_classes.append((index, statement, kind))
    if len(node_classes) != 1:
        return None, Misfit(
            None,
            f"the code defines {len(node_classes)} classes that derive from a class of the runtime library",
            "define exactly one, the class of the node",
        )
    return node_classes[0], None


def _find_base_kind(cls: ast.ClassDef, aliases: dict[str, str]) -> str | None:
    """Takes a class of a heredoc and the aliases of the heredoc; returns the
    class of the runtime library named by its first base that names one, or
    None."""
    for base in cls.bases:
        kind = _get_base_kind(base, aliases)
        if kind is not None:
            return kind
    return None


def _check_class_declaration(tree: ast.Module, index: int, cls: ast.ClassDef, kind: str) -> list[Misfit]:
    """Takes the tree of a heredoc, the index of the class of its node in it,
    the class and its node kind; returns the misfits of the declaration of the
    class (a decorator, another base or a keyword) and of what follows the
    class (anything but the line that runs the node)."""
    misfits = []
    if cls.decorator_list:
        misfits.append(
            Misfit(
                cls.decorator_list[0].lineno,
                "the class of the node has a decorator, which the web UI does not keep",
                "remove the decorator, and do what it does in the class body or the node preamble",
            )
        )
    if len(cls.bases) != 1 or cls.keywords:
        misfits.append(
            Misfit(
                cls.lineno,
                "the class of the node has more than one base, or a keyword such as metaclass=, "
                f"where the web UI writes class {cls.name}({kind}):",
                f"derive the class from {kind} alone",
            )
        )
    for statement in tree.body[index + 1 :]:
        if not _is_run_line(statement, cls.name):
            misfits.append(
                Misfit(
                    _get_start_line(statement),
                    f"there is code after the class other than the line {cls.name}().run(), "
                    "which is all that the web UI writes there",
                    "move it into the node preamble, before the class, or into a method of the class; "
                    f"a node is started only by the line {cls.name}().run()",
                )
            )
    return misfits


def _get_preamble(lines: list[str], tree: ast.Module, index: int, cls: ast.ClassDef, kind: str) -> str:
    """Takes the lines and the tree of a heredoc, the index of the class of its
    node, the class and its node kind; returns the node preamble: what comes
    before the class, comments included, less the import of its node kind when
    it has exactly the form that script generation writes."""
    preamble_lines = lines[: _get_start_line(cls) - 1]
    for statement in tree.body[:index]:
        if (
            isinstance(statement, ast.ImportFrom)
            and statement.module == _RUNTIME_MODULE
            and statement.level == 0
            and len(statement.names) == 1
            and statement.names[0].name == kind
            and statement.names[0].asname is None
        ):
            for line in range(statement.lineno, statement.end_lineno + 1):
                preamble_lines[line - 1] = None
            break
    return normalize_part("\n".join(line for line in preamble_lines if line is not None))


def _check_supervisor_code(cls: ast.ClassDef, preamble: str) -> list[Misfit]:
    """Takes the class of a Supervisor and the code before it; returns a misfit
    for each statement of code of its own, in the class or before it."""
    own_code = [
        statement
        for statement in cls.body
        if not isinstance(statement, ast.Pass)
        and not (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant))
    ]
    misfits = [
        Misfit(
            _get_start_line(statement),
            "the Supervisor has code of its own, which the web UI does not edit and has nowhere to keep",
            "remove it: the web UI writes the whole Supervisor, with the body pass",
        )
        for statement in own_code
    ]
    if preamble:
        misfits.append(
            Misfit(
                1,
                "the Supervisor has code of its own before its class, which the web UI does not edit "
                "and has nowhere to keep",
                f"leave only the line from {_RUNTIME_MODULE} import Supervisor before the class",
            )
        )
    return misfits


class _SourceLayout:
    """What the tokens of a source say of its lines, which ast does not keep:
    where a header ends, which lines hold only a comment, and where the
    strings of several lines are."""

    def __init__(self, source: str):
        self.colons = []
        self.comments = {}
        self.multiline_strings = []
        code_lines = set()
        trivial = (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER)
        fstring_start = getattr(tokenize, "FSTRING_START", None)
        fstring_end = getattr(tokenize, "FSTRING_END", None)
        open_fstrings = []
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            (start_line, start_col), (end_line, _) = token.start, token.end
            if token.type == tokenize.OP and token.string == ":":
                self.colons.append(token.start)
            if token.type == tokenize.COMMENT:
                self.comments[start_line] = start_col
            if token.type not in trivial:
                code_lines.update(range(start_line, end_line + 1))
            if token.type == tokenize.STRING and end_line > start_line:
                self.multiline_strings.append((start_line, end_line))
            # Since Python 3.12 an f-string comes as several tokens
            if token.type == fstring_start:
                open_fstrings.append(start_line)
            if token.type == fstring_end and open_fstrings:
                first = open_fstrings.pop()
                if end_line > first:
                    self.multiline_strings.append((first, end_line))
        # A line whose only token is a comment: never part of a string
        self.comment_lines = {line: col for line, col in self.comments.items() if line not in code_lines}

    def get_header_end(self, statement: ast.stmt) -> int:
        """Takes a class or a function whose body starts on a line of its own;
        returns the line of the colon that ends its header."""
        # From the first line of the first statement, its decorators
        # included, whose colons are not those of the header
        body_start = (_get_start_line(statement.body[0]), 0)
        return max(line for line, col in self.colons if (statement.lineno, 0) <= (line, col) < body_start)

    def get_block_end(self, statement: ast.stmt, limit: int, lines: list[str], blanks: bool) -> int:
        """Takes a class or a function, the last line it may reach, the lines
        of the source and whether to count blank lines; returns its last line:
        that of its last statement, then the lines below it that hold only a
        comment indented more than its header, and, with `blanks`, the blank
        lines among and after them."""
        end = statement.end_lineno
        for line in range(end + 1, limit + 1):
            col = self.comment_lines.get(line)
            if col is not None and col > statement.col_offset:
                end = line
            elif col is not None:
                break
            # Past the last statement, so never inside a string
            elif not lines[line - 1].strip():
                if blanks:
                    end = line
            else:
                break
        return end

    def find_changed_string(self, lines: list[str], part_lines: list[int], indent: str) -> int | None:
        """Takes the lines of the source, the line numbers of a part and the
        indentation with which script generation writes the part back; returns
        the first line of a string of several lines in the part that the
        writing back would change, or None."""
        in_part = set(part_lines)
        strings = [(start, end) for start, end in self.multiline_strings if start in in_part and end in in_part]
        if not strings:
            return None
        text = "\n".join(lines[line - 1] for line in part_lines)
        removed = next(
            (len(a) - len(b) for a, b in zip(text.splitlines(), textwrap.dedent(text).splitlines()) if a.strip()),
            len(indent),
        )
        # A string changes when the indentation that the part loses to
        # normalize_part and the one it gets back differ, or when a line of
        # it holds only spaces, which both empty
        for start, end in strings:
            spaces_only = any(lines[line - 1] and not lines[line - 1].strip() for line in range(start + 1, end + 1))
            if removed != len(indent) or spaces_only:
                return start
        return None


@dataclass
class _HeredocSource:
    """A heredoc as import cuts it into parts: its lines, what its tokens say
    of them and its tree."""

    lines: list[str]
    layout: _SourceLayout
    tree: ast.Module


def _split_class(heredoc: _HeredocSource, index: int, cls: ast.ClassDef) -> tuple[str, dict[str, str], list[Misfit]]:
    """Takes a heredoc, the index of the class of its node in its module and
    the class; returns the class body, the body of each hook by name, both
    normalized, and the misfits of the class: a statement that uses a hook it
    follows, and a part with a string that writing it back would change."""
    lines, tree = heredoc.lines, heredoc.tree
    first = heredoc.layout.get_header_end(cls) + 1
    limit = _get_start_line(tree.body[index + 1]) - 1 if index + 1 < len(tree.body) else len(lines)
    last = heredoc.layout.get_block_end(cls, limit, lines, blanks=False)
    misfits = []

    class_lines = {line: lines[line - 1] for line in range(first, last + 1)}
    hooks: dict[str, str] = {}
    for position, statement in enumerate(cls.body):
        # A hook, the first of its name, cut out of the class, its header
        # included; another method of that name stays in the class body
        if _is_hook(statement) and statement.name not in hooks:
            body_lines = _get_hook_body_lines(heredoc, cls, position, last)
            hooks[statement.name] = normalize_part("\n".join(lines[line - 1] for line in body_lines))
            misfits += _check_written_back(heredoc, body_lines, INDENT * 2)
            for line in range(statement.lineno, body_lines[-1] + 1):
                class_lines.pop(line, None)
            continue
        # Any other statement stays in the class body, which script
        # generation writes before the hooks
        misfit = _find_hook_used_before(statement, set(hooks))
        if misfit is not None:
            misfits.append(misfit)
    # As one text, since normalize_part takes the indentation of the whole
    # class body
    misfits += _check_written_back(heredoc, sorted(class_lines), INDENT)
    misfits.sort(key=lambda misfit: misfit.line or 0)
    return normalize_part("\n".join(class_lines.values())), hooks, misfits


def _get_hook_body_lines(heredoc: _HeredocSource, cls: ast.ClassDef, position: int, last: int) -> list[int]:
    """Takes a heredoc, the class of its node, the position of a hook in the
    class body and the last line of the class; returns the numbers of the
    lines of the body of the hook, with the comments and the blank lines that
    follow it."""
    hook = cls.body[position]
    # The body ends at the latest on the line before the next statement of
    # the class
    following = _get_start_line(cls.body[position + 1]) - 1 if position + 1 < len(cls.body) else last
    body_start = heredoc.layout.get_header_end(hook) + 1
    body_end = heredoc.layout.get_block_end(hook, following, heredoc.lines, blanks=True)
    return list(range(body_start, body_end + 1))


def _find_hook_used_before(statement: ast.stmt, hooks_seen: set[str]) -> Misfit | None:
    """Takes a statement of the class body and the hooks that come before it;
    returns the misfit of a statement that reads one of them, or None."""
    used = _find_loaded_names(statement) & hooks_seen
    if not used:
        return None
    hook = sorted(used)[0]
    return Misfit(
        _get_start_line(statement),
        f"this statement of the class body uses {hook}, which it follows: the web UI "
        "writes the hooks after the rest of the class body, where it would come first",
        f"move the statement above def {hook}, or refer to the method some other way",
    )


def _check_written_back(heredoc: _HeredocSource, part_lines: list[int], indent: str) -> list[Misfit]:
    """Takes a heredoc, the line numbers of a part and the indentation with
    which script generation writes it back; returns the misfit of a part that
    the writing back would change, or nothing."""
    line = heredoc.layout.find_changed_string(heredoc.lines, part_lines, indent)
    if line is None:
        return []
    return [
        Misfit(
            line,
            "the web UI would not write this part of the code back as it is: it writes each part "
            "with 4 spaces per level, which would change this string of several lines (a line of "
            "it is less indented than the code, the code is not indented with 4 spaces per level, "
            "or a line of it holds only spaces)",
            "write the line breaks of the string as \\n, or indent the code with 4 spaces per level "
            "and the lines of the string with it, and take textwrap.dedent of the string",
        )
    ]
