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
        chunk.decode("utf-8")
    except UnicodeDecodeError:
        return True

    return False


def read_first_lines(path: Path, max_lines: int = MAX_INSPECT_LINES) -> tuple[str, bool]:
    """Takes the path of a text file; returns its first `max_lines` lines and
    whether the file has more. Raises OSError when it cannot be read."""
    lines: list[str] = []

    # Line by line: a much larger file is never loaded into memory
    with path.open("r", errors="replace") as f:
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
