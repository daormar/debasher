"""Mutants of Python and Bash source, for mutation.py.

A mutant is a copy of a source file with a single fault put in it on
purpose. There are two kinds:

- function mutant: the body of a function emptied (`return None` in Python,
  `return 0` as its first command in Bash), one for each function;
- point mutant: a condition, a call or an exit of a function changed by one
  of the operators listed in test/utils/README.md.

Only the code inside functions is mutated. A mutant that is not valid code
is not returned. In Bash, what is inside quotes is not mutated, a command
substitution within double quotes included.
"""

import ast
import re
import subprocess

from bash_complexity import FUNCTION_START, HEREDOC, LineScanner


class Mutant:
    """One mutant: its source file, the function and the lines of the code
    it changes, its operator, what it changes as text for the report, and
    the whole text of the mutated file."""

    def __init__(self, path, function, lines, operator, change, text):
        self.path = path
        self.function = function
        self.lines = lines  # (first, last), counted from 1
        self.operator = operator
        self.change = change
        self.text = text


def shorten_code(code):
    """Takes code; returns it as one line of at most 100 characters."""
    code = " ".join(code.split())
    return code if len(code) <= 100 else code[:97] + "..."


def make_change(before, after):
    """Takes the code replaced and its replacement; returns the change as
    one line of text."""
    return f"{shorten_code(before)}  ->  {shorten_code(after)}"


# --- Python ------------------------------------------------------------------

FUNCTION_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)
BOUNDS = {ast.Lt: "<=", ast.LtE: "<", ast.Gt: ">=", ast.GtE: ">"}
COMPARISONS = {ast.Eq: "!=", ast.NotEq: "==", ast.Is: "is not",
               ast.IsNot: "is", ast.In: "not in", ast.NotIn: "in"}
# What a call that only prints or logs is made on: its text is not tested
LOGGING_NAMES = {"print", "log", "logger", "logging", "warnings"}


class PythonSource:
    """The text of a Python file, with the replacement of a node of its
    syntax tree. Offsets are of bytes, as ast gives them."""

    def __init__(self, path, text):
        self.path = path
        self.data = text.encode()
        self.line_starts = [0]
        for line in self.data.splitlines(keepends=True):
            self.line_starts.append(self.line_starts[-1] + len(line))

    def get_span(self, first, last):
        """Takes two nodes; returns the offsets of the start of the first
        and of the end of the last."""
        return (self.line_starts[first.lineno - 1] + first.col_offset,
                self.line_starts[last.end_lineno - 1] + last.end_col_offset)

    def get_code(self, node):
        """Takes a node; returns its source."""
        start, end = self.get_span(node, node)
        return self.data[start:end].decode()

    def replace(self, first, last, code):
        """Takes two nodes and code; returns the text of the file with the
        code in place of everything from the first node to the last, or
        None when it does not parse."""
        start, end = self.get_span(first, last)
        text = (self.data[:start] + code.encode() + self.data[end:]).decode()
        try:
            ast.parse(text)
        except (SyntaxError, ValueError):
            return None
        return text


def get_function_body(function):
    """Takes a function node; returns its statements without the
    docstring."""
    if ast.get_docstring(function) is not None:
        return function.body[1:]
    return function.body


def is_empty_body(body):
    """Takes the statements of a function; returns True when emptying them
    changes nothing: no statement, or only `pass`, `...` or a return of
    nothing."""
    for statement in body:
        value = getattr(statement, "value", None)
        returns_nothing = isinstance(statement, ast.Return) and (
            value is None
            or isinstance(value, ast.Constant) and value.value is None)
        is_ellipsis = (isinstance(statement, ast.Expr)
                       and isinstance(value, ast.Constant))
        if not (isinstance(statement, ast.Pass) or returns_nothing
                or is_ellipsis):
            return False
    return True


def is_generator(function):
    """Takes a function node; returns True when the function itself, not
    one nested in it, has a yield."""
    pending = list(function.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return True
        if not isinstance(node, (*FUNCTION_NODES, ast.Lambda, ast.ClassDef)):
            pending.extend(ast.iter_child_nodes(node))
    return False


def walk_python_functions(tree):
    """Takes a syntax tree; yields (qualified name, node) for every function
    and method, nested ones included."""
    pending = [("", tree)]
    while pending:
        prefix, node = pending.pop()
        for child in ast.iter_child_nodes(node):
            name = prefix
            if isinstance(child, (*FUNCTION_NODES, ast.ClassDef)):
                name = f"{prefix}{child.name}."
            if isinstance(child, FUNCTION_NODES):
                yield name[:-1], child
            pending.append((name, child))


def make_python_function_mutants(path, text):
    """Takes the path and the text of a Python file; returns its function
    mutants."""
    source = PythonSource(path, text)
    mutants = []
    for name, function in walk_python_functions(ast.parse(text)):
        body = get_function_body(function)
        if is_empty_body(body):
            continue
        # An emptied generator is still one, with nothing to give: a
        # function returning None would fail in any caller that iterates
        code = "return; yield" if is_generator(function) else "return None"
        mutated = source.replace(body[0], body[-1], code)
        if mutated is not None:
            lines = (body[0].lineno, body[-1].end_lineno)
            mutants.append(Mutant(path, name, lines, "empty",
                                  "body emptied", mutated))
    return mutants


def is_logging_call(call):
    """Takes a call node; returns True when it prints or logs."""
    target = call.func
    while isinstance(target, ast.Attribute):
        if target.attr.lstrip("_") in LOGGING_NAMES:
            return True
        target = target.value
    return (isinstance(target, ast.Name)
            and target.id.lstrip("_").lower() in LOGGING_NAMES)


def get_expression_changes(node, source, negated):
    """Takes an expression or comprehension node, its source and the set of
    the conditions already negated; returns the point changes it admits, as
    (operator, node replaced, code)."""
    changes = []
    if isinstance(node, ast.IfExp):
        changes.append(("negate", node.test,
                        f"(not ({source.get_code(node.test)}))"))
        negated.add(node.test)
    elif isinstance(node, ast.comprehension):
        for test in node.ifs:
            changes.append(("filter", test, "True"))
    elif isinstance(node, ast.BoolOp):
        word = " or " if isinstance(node.op, ast.And) else " and "
        values = [f"({source.get_code(value)})" for value in node.values]
        changes.append(("boolop", node, f"({word.join(values)})"))
    elif isinstance(node, ast.Compare) and len(node.ops) == 1:
        kind = type(node.ops[0])
        left = source.get_code(node.left)
        right = source.get_code(node.comparators[0])
        if kind in BOUNDS:
            changes.append(("bound", node, f"({left} {BOUNDS[kind]} {right})"))
        elif node not in negated:
            # The same as negating the condition when it is all of it
            changes.append(("compare", node,
                            f"({left} {COMPARISONS[kind]} {right})"))
    return changes


def get_statement_changes(node, source, negated):
    """Takes a statement node, its source and the set of the conditions
    already negated, to which it adds; returns the point changes it admits,
    as (operator, node replaced, code)."""
    if isinstance(node, (ast.If, ast.While)):
        negated.add(node.test)
        return [("negate", node.test,
                 f"(not ({source.get_code(node.test)}))")]
    if isinstance(node, ast.Raise):
        return [("del-raise", node, "pass")]
    if isinstance(node, (ast.Continue, ast.Break)):
        return [("del-jump", node, "pass")]
    if isinstance(node, ast.Return) and isinstance(node.value, ast.Constant):
        if isinstance(node.value.value, bool):
            return [("return", node.value, str(not node.value.value))]
    if isinstance(node, ast.Expr):
        call = node.value
        if isinstance(call, ast.Await):
            call = call.value
        if isinstance(call, ast.Call) and not is_logging_call(call):
            return [("del-call", node, "pass")]
    return []


def get_header_lines(statement):
    """Takes a statement; returns its first and last line, without the
    lines of the statements it holds (the branches of an `if`)."""
    body = getattr(statement, "body", None)
    if isinstance(body, list) and body:
        return (statement.lineno, max(statement.lineno, body[0].lineno - 1))
    return (statement.lineno, statement.end_lineno)


def make_python_point_mutants(path, text):
    """Takes the path and the text of a Python file; returns its point
    mutants."""
    source = PythonSource(path, text)
    mutants = []
    for name, function in walk_python_functions(ast.parse(text)):
        negated = set()
        pending = [(node, None) for node in reversed(get_function_body(function))]
        while pending:
            node, lines = pending.pop()
            # A nested function comes on its own, and the expressions
            # inside an f-string have no usable position before Python 3.12
            if isinstance(node, (*FUNCTION_NODES, ast.ClassDef, ast.JoinedStr)):
                continue
            if isinstance(node, ast.stmt):
                lines = get_header_lines(node)
                changes = get_statement_changes(node, source, negated)
            else:
                # An except handler or a match case is neither, and keeps
                # the lines of its statement
                changes = get_expression_changes(node, source, negated)
            for operator, replaced, code in changes:
                mutated = source.replace(replaced, replaced, code)
                if mutated is not None:
                    change = make_change(source.get_code(replaced), code)
                    mutants.append(Mutant(path, name, lines, operator, change,
                                          mutated))
            children = list(ast.iter_child_nodes(node))
            pending.extend((child, lines) for child in reversed(children))
    return mutants


# --- Bash --------------------------------------------------------------------

# (operator, what it replaces, replacement), on the code without its quotes.
# The last field says whether the rule only holds inside a test ([ or [[).
BASH_RULES = [
    ("negate", re.compile(r"\b(?:el)?if (?=\S)"), r"\g<0>! ", False),
    ("boolop", re.compile(r"&&"), "||", False),
    ("boolop", re.compile(r"\|\|"), "&&", False),
    ("compare", re.compile(r"(?<= )-eq(?= )"), "-ne", True),
    ("compare", re.compile(r"(?<= )-ne(?= )"), "-eq", True),
    ("compare", re.compile(r"(?<= )-z(?= )"), "-n", True),
    ("compare", re.compile(r"(?<= )-n(?= )"), "-z", True),
    ("compare", re.compile(r"(?<= )==?(?= )"), "!=", True),
    ("compare", re.compile(r"(?<= )!=(?= )"), "=", True),
    ("bound", re.compile(r"(?<= )-gt(?= )"), "-ge", True),
    ("bound", re.compile(r"(?<= )-ge(?= )"), "-gt", True),
    ("bound", re.compile(r"(?<= )-lt(?= )"), "-le", True),
    ("bound", re.compile(r"(?<= )-le(?= )"), "-lt", True),
    ("return", re.compile(r"\breturn 0\b"), "return 1", False),
    ("return", re.compile(r"\breturn [1-9]\d*\b"), "return 0", False),
    ("del-jump", re.compile(r"\b(?:continue|break)\b(?=\s*(?:;|\}|$))"), ":",
     False),
]
BASH_CALL = re.compile(r"\s*debasher::\w+(?:\s|$)")
BASH_NOTHING = re.compile(r"\s*(?::|return(?: 0)?|\{|\})?\s*")


class BashFunction:
    """A function of a Bash file: its name and the indexes, from 0, of the
    first line of its body and of the line of its closing brace."""

    def __init__(self, name, start, end):
        self.name = name
        self.start = start
        self.end = end


def blank_bash_text(lines):
    """Takes the lines of a Bash file; returns them with the quoted text,
    the comments and the here-documents blanked, the columns kept."""
    scanner = LineScanner()
    heredoc = None  # (delimiter, whether its leading tabs are dropped)
    blanked = []
    for line in lines:
        if heredoc:
            delimiter, strip_tabs = heredoc
            if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                heredoc = None
            blanked.append("")
            continue
        code = scanner.code(line)
        # The delimiter may be quoted, so it is looked for in the line
        match = HEREDOC.search(line) if "<<" in code else None
        if match:
            heredoc = (match.group(3), match.group(1) == "-")
        blanked.append(code)
    return blanked


def find_bash_functions(lines, code):
    """Takes the lines of a Bash file and the same ones blanked; returns its
    functions, nested ones included."""
    functions = []
    for index, line in enumerate(code):
        match = FUNCTION_START.match(line)
        if not match:
            continue
        closing = match.group("indent") + "}"
        end = index + 1
        while end < len(lines) and lines[end].rstrip() != closing:
            end += 1
        # The opening brace may have a line of its own
        start = index + 1 if match.group("brace") else index + 2
        if start < end < len(lines):
            name = match.group("kw_name") or match.group("name")
            functions.append(BashFunction(name, start, end))
    return functions


def get_bash_function_at(functions, index):
    """Takes the functions of a file and the index of a line; returns the
    innermost function whose body holds the line, or None."""
    holders = [f for f in functions if f.start <= index < f.end]
    return max(holders, key=lambda f: f.start, default=None)


def replace_bash_line(lines, index, line):
    """Takes the lines of a Bash file, the index of one and what replaces
    it; returns the text of the file, or None when Bash cannot parse it."""
    text = "\n".join(lines[:index] + [line] + lines[index + 1:])
    check = subprocess.run(["bash", "-n"], input=text, text=True,
                           capture_output=True)
    return text if check.returncode == 0 else None


def make_bash_function_mutants(path, text):
    """Takes the path and the text of a Bash file; returns its function
    mutants."""
    lines = text.split("\n")
    code = blank_bash_text(lines)
    mutants = []
    for function in find_bash_functions(lines, code):
        body = range(function.start, function.end)
        if all(BASH_NOTHING.fullmatch(code[i]) for i in body):
            continue
        first = function.start
        mutated = replace_bash_line(lines, first, f"return 0; {lines[first]}"
                                    if code[first].strip() else "return 0")
        if mutated is not None:
            mutants.append(Mutant(path, function.name,
                                  (first + 1, function.end), "empty",
                                  "body emptied", mutated))
    return mutants


def get_bash_line_changes(line, code):
    """Takes a line of a Bash function and the same line blanked; returns
    the point changes it admits, as (operator, new line)."""
    changes = []
    for operator, pattern, replacement, in_test in BASH_RULES:
        for match in pattern.finditer(code):
            if in_test and "[" not in code[:match.start()]:
                continue
            new = match.expand(replacement)
            changes.append((operator, line[:match.start()] + new
                            + line[match.end():]))
    return changes


def is_bash_call(lines, code, index):
    """Takes the lines of a Bash file, the same ones blanked and the index
    of one; returns True when the line is a whole command that calls a
    function of the engine."""
    return (BASH_CALL.match(code[index]) is not None
            and not lines[index].endswith("\\")
            and not lines[index - 1].endswith("\\"))


def make_bash_point_mutants(path, text):
    """Takes the path and the text of a Bash file; returns its point
    mutants."""
    lines = text.split("\n")
    code = blank_bash_text(lines)
    functions = find_bash_functions(lines, code)
    mutants = []
    for index, line in enumerate(lines):
        function = get_bash_function_at(functions, index)
        if function is None or FUNCTION_START.match(code[index]):
            continue
        changes = get_bash_line_changes(line, code[index])
        if is_bash_call(lines, code, index):
            changes.append(("del-call", ":"))
        for operator, new_line in changes:
            mutated = replace_bash_line(lines, index, new_line)
            if mutated is not None:
                mutants.append(Mutant(path, function.name,
                                      (index + 1, index + 1), operator,
                                      make_change(line, new_line), mutated))
    return mutants


MAKERS = {
    (".py", "function"): make_python_function_mutants,
    (".py", "point"): make_python_point_mutants,
    (".sh", "function"): make_bash_function_mutants,
    (".sh", "point"): make_bash_point_mutants,
}


def make_mutants(path, text, kind):
    """Takes the path of a source file (.py or .sh), its text and the kind
    of mutants, "function" or "point"; returns its mutants, by line."""
    suffix = path[path.rindex("."):]
    mutants = MAKERS[suffix, kind](path, text)
    return sorted(mutants, key=lambda mutant: mutant.lines[0])
