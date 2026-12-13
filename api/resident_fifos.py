"""
"Talk to FIFOs" in a resident program (see "The FIFOs of a live program" in
doc/design_doc_webui.md): what the backend writes into an external input and
reads from a business output with no reader. Every line on a channel of a
resident program is an envelope, a JSON object of one line, and a node reads a
line that does not parse as the fragment of a writer that died in the middle of
a message: unless a HELLO follows it, it kills the reader thread of its port,
and with it the node (see "The resync line (`HELLO`)" in
doc/design_doc_resident.md). So nothing here ever leaves part of a line in a
FIFO, whether written or read.
"""

import errno
import json
import math
import os
import select
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .models import Program

# The labels of the roles of a FIFO that "Talk to FIFOs" reaches from outside.
TalkRole = Literal["input", "output"]


def get_talk_role(program: Program, process_name: str, option_label: str) -> TalkRole | None:
    """Takes a resident program, a process name and an option label; returns
    "input" for an external input of a node, which is written from outside,
    "output" for a business output that no node reads, which is read from
    outside, and None for any other option, which nothing outside the program
    may write or read. The same rule as listTalkCandidates in
    frontend/src/models/residentTalk.ts, which a shared case checks."""
    process = next((p for p in program.processes if p.name == process_name), None)
    # Each task of a node of an array or a generator gives its FIFOs names of
    # its own, and the frontend asks for a FIFO with no task
    if process is None or process.optionsHandler.mode != "standard":
        return None
    option = next((o for o in process.options if o.label == option_label), None)
    if option is None or option.channel != "fifo":
        return None
    if option.direction == "input":
        return "input" if option.fifoTag == "external" else None
    # A business output read inside the program would lose to the reader
    # outside the messages it takes; a tagged output is part of the wiring
    if option.fifoTag is not None or any(edge.sourceOptionId == option.id for edge in program.edges):
        return None
    return "output"


# How long a write waits for a reader, or for room in the pipe.
WRITE_TIMEOUT_SECS = 8
# How long a read waits for the first byte of a line. Short, since the
# frontend reads again at once, and a read still waiting when the dialog
# closes may take a message that nobody sees.
READ_TIMEOUT_SECS = 2
# How long a read waits for the rest of a line it has started: the writer
# writes a line whole, so this only runs out when the writer died in the
# middle of it.
LINE_TIMEOUT_SECS = 30
# The pause between two attempts to open a FIFO with no reader, or to write
# into a full pipe, and between two looks at a FIFO with no writer.
_RETRY_SECS = 0.1


class FifoError(Exception):
    """Why a write or a read could not be done: shown to the user."""


def _check_fifo(path: Path) -> None:
    """Takes a path; returns nothing. Raises FifoError when the path does not
    exist or is not a FIFO."""
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        raise FifoError(f"FIFO not found: {path} (has its node started yet?)") from None
    if not stat.S_ISFIFO(mode):
        raise FifoError(f"{path} is not a FIFO.")


def make_data_line(payload: Any) -> bytes:
    """Takes a payload; returns a DATA envelope with no sequence number, since
    what comes from outside the program is not numbered, as one line of strict
    JSON in UTF-8."""
    line = json.dumps({"type": "DATA", "payload": payload}, ensure_ascii=False, allow_nan=False)
    return (line + "\n").encode("utf-8")


def parse_payload(text: str, mode: str) -> Any:
    """Takes the text that the user wrote and the mode, "json" or "text";
    returns the payload: in JSON mode, any JSON value, over several lines if
    need be; in text mode, the text as a JSON string. Raises FifoError for a
    text that is not JSON in JSON mode, or that cannot go into UTF-8."""
    # NaN and the infinities, which Python's parser takes (also as a number
    # too large for a float, such as 1e999), are refused: they are not JSON
    if mode == "text":
        payload = text
    else:
        try:
            payload = json.loads(text, parse_constant=_refuse_constant, parse_float=_parse_finite_float)
        except ValueError as exc:
            raise FifoError(f"Not JSON, nothing was written: {exc}") from None
    # A lone surrogate, which a JSON escape or the text itself may hold, has
    # no form in UTF-8, the encoding of the wire.
    try:
        make_data_line(payload)
    except UnicodeEncodeError:
        raise FifoError("Not UTF-8, nothing was written: the text holds a lone surrogate") from None
    return payload


def _refuse_constant(name: str) -> Any:
    """Takes the name of a JSON constant (NaN, Infinity, -Infinity); never
    returns: raises ValueError, since the constant is not a JSON value."""
    raise ValueError(f"{name} is not a JSON value: send null, or the text in text mode")


def _parse_finite_float(text: str) -> float:
    """Takes the text of a JSON number; returns the number as a float.
    Raises ValueError when the number is too large for a finite float."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{text} is too large for a float: send the text in text mode")
    return value


def write_line(path: Path, line: bytes, timeout_secs: float = WRITE_TIMEOUT_SECS) -> None:
    """
    Takes the path of a FIFO, a line and a timeout; returns nothing. Writes the
    whole line or nothing, never interleaved with another writer's line.
    Raises FifoError when the line is longer than PIPE_BUF, or when nothing
    holds the read end or the FIFO stays full until the timeout.
    """
    _check_fifo(path)
    # Before waiting for a reader, which would not make the line fit
    _check_line_fits(path, line)
    deadline = time.monotonic() + timeout_secs
    fd = _open_for_writing(path, deadline)
    try:
        _write_whole(fd, line, deadline)
    finally:
        os.close(fd)


def _check_line_fits(path: Path, line: bytes) -> None:
    """Takes the path of a FIFO and a line; returns nothing. Raises FifoError
    when the line is longer than what the FIFO takes in one write."""
    # A single write() is atomic for at most PIPE_BUF bytes, which POSIX lets
    # ask of the path of a FIFO
    pipe_buf = os.pathconf(path, "PC_PIPE_BUF")
    if len(line) > pipe_buf:
        raise FifoError(
            f"The message takes {len(line)} bytes as a line, and at most {pipe_buf} "
            "can be written at once without the risk of leaving part of it."
        )


def _open_for_writing(path: Path, deadline: float) -> int:
    """Takes the path of a FIFO and a deadline; returns a descriptor open for
    writing without blocking. Raises FifoError when the FIFO cannot be opened,
    or nothing holds its read end until the deadline."""
    while True:
        try:
            return os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        except OSError as exc:
            if exc.errno != errno.ENXIO:
                raise FifoError(f"Cannot open {path}: {exc.strerror}") from None
        # ENXIO: nothing holds the read end yet, as while its node is
        # relaunched, so the open is tried again until the deadline
        if time.monotonic() >= deadline:
            raise FifoError("Nothing holds the read end of the FIFO: its node is down.")
        time.sleep(_RETRY_SECS)


def _write_whole(fd: int, line: bytes, deadline: float) -> None:
    """Takes a descriptor open without blocking, a line that fits in PIPE_BUF
    and a deadline; writes the line in one write(). Returns nothing. Raises
    FifoError when the FIFO stays full until the deadline."""
    while True:
        # With O_NONBLOCK, a write of at most PIPE_BUF bytes writes the whole
        # line or nothing, so a line given up on leaves no part behind
        try:
            os.write(fd, line)
            return
        except BlockingIOError:
            pass
        # The pipe is full: its node is not reading, for now
        if time.monotonic() >= deadline:
            raise FifoError("The FIFO is full: its node is not reading it.")
        time.sleep(_RETRY_SECS)


def _read_line(fd: int, first_byte_deadline: float) -> bytes | None:
    """
    Takes the descriptor of a FIFO and a deadline; returns one line from it,
    without its newline, or None if no line starts before the deadline. A line
    started is read to its end within LINE_TIMEOUT_SECS, or raises FifoError.
    """
    # One byte at a time, so that nothing after the line is taken from the
    # FIFO
    line = bytearray()
    deadline = first_byte_deadline
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            # Its writer writes a line whole, so part of a line at the
            # deadline is a writer that stopped in the middle of it
            if line:
                raise FifoError(
                    f"A line was cut: its writer stopped in the middle of it ({bytes(line[:60])!r})."
                )
            return None
        # Waits for a byte without going past the deadline, which the top of
        # the loop checks again
        readable, _, _ = select.select([fd], [], [], remaining)
        if not readable:
            continue
        try:
            byte = os.read(fd, 1)
        except BlockingIOError:
            # Another reader of the FIFO took the byte that select saw
            continue
        if not byte:
            # No writer holds the FIFO (its node is down): nothing to read
            # for now. With O_NONBLOCK, select reports such a FIFO readable at
            # once, so the loop sleeps rather than spin
            time.sleep(_RETRY_SECS)
            continue
        # With the first byte, the deadline goes from the time for a line to
        # start to the time to finish it
        if not line:
            deadline = time.monotonic() + LINE_TIMEOUT_SECS
        if byte == b"\n":
            return bytes(line)
        line += byte


@dataclass
class ReadEnvelope:
    """What a read found: an envelope, or a line that is not one."""

    type: str | None = None
    seq: int | None = None
    payload: Any = None
    # A line that does not parse as an envelope, as it was read.
    unparsable: str | None = None


def read_envelope(path: Path, timeout_secs: float = READ_TIMEOUT_SECS) -> ReadEnvelope | None:
    """
    Takes the path of a FIFO and a timeout; returns the first envelope read
    from it other than a HELLO (with which every incarnation of a writer
    starts), a line that is not an envelope as such, or None if nothing
    arrives within the timeout. Blank lines are skipped. What it reads is
    taken from the channel, as any reader takes it.
    """
    _check_fifo(path)
    deadline = time.monotonic() + timeout_secs
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        while True:
            raw = _read_line(fd, deadline)
            if raw is None:
                return None
            # A line that is not UTF-8 is not an envelope, as the runtime
            # reads it; it is decoded with replacement only to be shown.
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                return ReadEnvelope(unparsable=raw.decode("utf-8", errors="replace"))
            if not text.strip():
                continue
            try:
                obj = json.loads(text)
            except json.JSONDecodeError:
                return ReadEnvelope(unparsable=text)
            if not isinstance(obj, dict) or not isinstance(obj.get("type"), str):
                return ReadEnvelope(unparsable=text)
            if obj["type"] == "HELLO":
                continue
            return ReadEnvelope(type=obj["type"], seq=obj.get("seq"), payload=obj.get("payload"))
    finally:
        os.close(fd)
