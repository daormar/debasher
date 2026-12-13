"""
The words and the texts that script generation writes into a module: the
indentation of its functions, a description escaped as text, and a path or
a name written as a word between double quotes; and the words that the
engine writes with printf '%q', read back.
"""

import re
import shlex

INDENT_WIDTH = 4
INDENT = " " * INDENT_WIDTH


def indent_block(text: str, indent: str) -> str:
    """Takes a text and an indent; returns the text with every non-empty line
    prefixed with `indent`, its own relative indentation kept."""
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


# A word quoted by Bash as $'...', which printf '%q' writes for a value with a
# control character or, in the C locale, a letter that is not ASCII; not one
# whose "$" is escaped, which is part of a value
_ANSI_C_WORD_RE = re.compile(r"(?<!\\)\$'((?:[^'\\]|\\.)*)'", re.DOTALL)

# The escapes of $'...' that stand for one character
_ANSI_C_ESCAPES = {
    "a": 0x07, "b": 0x08, "e": 0x1B, "E": 0x1B, "f": 0x0C, "n": 0x0A, "r": 0x0D,
    "t": 0x09, "v": 0x0B, "\\": 0x5C, "'": 0x27, '"': 0x22, "?": 0x3F,
}


def _decode_ansi_c(body: str) -> str:
    """Takes the text between the quotes of a $'...' word; returns the value
    that Bash gives it."""
    # Bytes first: an octal or hexadecimal escape is one byte, and a letter
    # that is not ASCII may be written as several
    value = bytearray()
    i = 0
    while i < len(body):
        if body[i] != "\\" or i + 1 == len(body):
            value += body[i].encode()
            i += 1
            continue
        escape = body[i + 1]
        octal = re.match(r"[0-7]{1,3}", body[i + 1:])
        hexadecimal = re.match(r"x([0-9a-fA-F]{1,2})", body[i + 1:])
        if escape in _ANSI_C_ESCAPES:
            value.append(_ANSI_C_ESCAPES[escape])
            i += 2
        elif octal:
            value.append(int(octal.group(), 8) & 0xFF)
            i += 1 + len(octal.group())
        elif hexadecimal:
            value.append(int(hexadecimal.group(1), 16))
            i += 1 + len(hexadecimal.group())
        else:
            # An escape that Bash leaves as it is
            value += body[i:i + 2].encode()
            i += 2
    return value.decode(errors="replace")


def split_bash_words(line: str) -> list[str]:
    """Takes a line written with printf '%q'; returns its words as Bash reads
    them. Raises ValueError for a line that cannot be split."""
    # shlex knows the quotes and the backslashes of printf '%q', not $'...':
    # each such word is quoted again in a form that shlex reads
    requoted = _ANSI_C_WORD_RE.sub(lambda match: shlex.quote(_decode_ansi_c(match.group(1))), line)
    return shlex.split(requoted)
