import codecs
import re
from dataclasses import dataclass
from pathlib import Path

# The most lines of a text that any inspection action and the program files
# panel show, so that no answer to the browser is arbitrarily large.
MAX_INSPECT_LINES = 10_000


def looks_binary(path: Path, sample_size: int = 8192) -> bool:
    """Takes the path of a file; returns whether its first `sample_size` bytes
    do not look like text: a NUL byte, or bytes that are not UTF-8. False for a
    file that cannot be read."""
    try:
        with path.open("rb") as f:
            chunk = f.read(sample_size)
    except OSError:
        return False

    if b"\x00" in chunk:
        return True

    try:
        # The sample may end in the middle of a character
        codecs.getincrementaldecoder("utf-8")().decode(chunk, final=len(chunk) < sample_size)
    except UnicodeDecodeError:
        return True

    return False


# What Python reads a byte that is not UTF-8 as, with errors="surrogateescape".
_SURROGATE_RE = re.compile("[\\udc80-\\udcff]")


@dataclass
class UserText:
    content: str
    # Whether the file has more lines than `content`.
    truncated: bool
    # Whether `content` has a replacement character for a byte that is not
    # UTF-8.
    replaced: bool


def read_user_text(path: Path) -> UserText:
    """Takes the path of a text file; returns its first MAX_INSPECT_LINES lines,
    with their own line ends, and what a client that writes them back would
    lose. Raises OSError when it cannot be read."""
    content, truncated = read_first_lines(path, errors="surrogateescape", newline="")
    shown = _SURROGATE_RE.sub("\N{REPLACEMENT CHARACTER}", content)
    return UserText(content=shown, truncated=truncated, replaced=shown != content)


def read_first_lines(
    path: Path, max_lines: int = MAX_INSPECT_LINES, errors: str = "replace", newline: str | None = None
) -> tuple[str, bool]:
    """Takes the path of a text file, a number of lines and the `errors` and
    `newline` of open(); returns its first `max_lines` lines and whether the
    file has more. Raises OSError when it cannot be read."""
    lines: list[str] = []

    # Line by line: a much larger file is never loaded into memory
    with path.open("r", encoding="utf-8", errors=errors, newline=newline) as f:
        for line in f:
            if len(lines) == max_lines:
                return "".join(lines), True
            lines.append(line)

    return "".join(lines), False


def read_text_capped(path: Path, max_lines: int = MAX_INSPECT_LINES) -> str:
    """Takes the path of a text file; returns its first `max_lines` lines, after
    a warning when it has more. Raises OSError when it cannot be read."""
    content, has_more = read_first_lines(path, max_lines)
    if not has_more:
        return content

    return (
        f"Warning: file has more than {max_lines} lines, "
        f"showing only the first {max_lines}.\n\n"
    ) + content


def list_dir_capped(path: Path) -> list[str]:
    """Takes the path of a directory; returns its entries, sorted, each
    subdirectory with a "/" after its name, the first MAX_INSPECT_LINES after a
    warning when there are more. Raises OSError when it cannot be listed."""
    entries = sorted(f"{entry.name}/" if entry.is_dir() else entry.name for entry in path.iterdir())
    if len(entries) <= MAX_INSPECT_LINES:
        return entries
    return [
        f"Warning: directory has {len(entries)} entries, showing only the first {MAX_INSPECT_LINES}.",
        *entries[:MAX_INSPECT_LINES],
    ]
