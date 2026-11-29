"""
The words and the texts that script generation writes into a module: the
indentation of its functions, a description escaped as text, and a path or
a name written as a word between double quotes.
"""

import re

INDENT_WIDTH = 4
INDENT = " " * INDENT_WIDTH


def indent_block(text: str, indent: str) -> str:
    """Prefixes every non-blank line of `text` with `indent`, preserving its own relative indentation."""
    return "\n".join(indent + line if line else line for line in text.splitlines())


# Characters that keep a special meaning inside a double-quoted Bash
# string: escaping them makes the string stand for exactly its text.
_DOUBLE_QUOTED_SPECIAL_CHARS = ("\\", '"', "$", "`")


# Descriptions are text, so their callers escape them: a description
# written as it is would be expanded (a "$" or a pair of backquotes in it
# would change it, or run a command, when the module is loaded), and one
# with a double quote would break the module. Option values are not
# escaped: they are Bash words on purpose (see
# option_handler_generation._write_option_definition_lines).
def quote_text(text: str) -> str:
    """Takes a text; returns it escaped for use inside a double-quoted Bash
    string, which then stands for exactly that text, never expanded or
    run."""
    for char in _DOUBLE_QUOTED_SPECIAL_CHARS:
        text = text.replace(char, "\\" + char)
    return text


# What a path, a name or an image written as a word of the module between
# double quotes may not contain, since Bash would expand it or it would end
# the word
_UNQUOTABLE_RE = re.compile(r'["$`\\\n]')


def quote_word(text: str, what: str) -> str:
    """Takes a text and what it is, for the message; returns the text
    between double quotes, as a word of the module. Raises ValueError for
    an empty text or one that Bash would read as something else."""
    if not text or _UNQUOTABLE_RE.search(text):
        raise ValueError(f"{what} {text!r} cannot be written in the module: it is empty or holds a quote, $, `, \\ or a newline.")
    return f'"{text}"'


def quote_func_file_path(process, path: str) -> str:
    """Takes a process and the path of one of its Python function files;
    returns the path as a word of the module. Raises ValueError as
    quote_word does."""
    return quote_word(path, f'The path of a Python file of process "{process.name}",')
