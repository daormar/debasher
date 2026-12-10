"""
"Talk to FIFOs" in a resident program (see api/resident_fifos.py), on plain
FIFOs: what is written is a whole DATA envelope or nothing, and a read takes
one line and nothing after it.
"""

import importlib
import json
import os
import threading
import time
from pathlib import Path

import pytest

from api import resident_fifos
from api.resident_fifos import FifoError


@pytest.fixture
def fifo(tmp_path):
    path = tmp_path / "port"
    os.mkfifo(path)
    return path


def _reader(fifo):
    """A read end that holds the FIFO, as a node holds its input."""
    return os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)


def _writer(fifo, reader):
    """A write end, as a node holds its output (a reader must exist)."""
    return os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)


def _drain(fd):
    data = b""
    while True:
        try:
            chunk = os.read(fd, 65536)
        except BlockingIOError:
            return data
        if not chunk:
            return data
        data += chunk


# --- writing ------------------------------------------------------------------


def test_a_payload_is_written_as_one_data_envelope_with_no_sequence_number():
    assert json.loads(resident_fifos.make_data_line({"n": 1})) == {"type": "DATA", "payload": {"n": 1}}
    assert resident_fifos.make_data_line("a1").endswith(b"\n")
    assert resident_fifos.make_data_line("a1").count(b"\n") == 1


def test_json_mode_keeps_the_type_of_the_value_and_text_mode_sends_a_string():
    assert resident_fifos.parse_payload('[1,\n 2]', "json") == [1, 2]
    assert resident_fifos.parse_payload("42", "json") == 42
    assert resident_fifos.parse_payload("42", "text") == "42"
    assert resident_fifos.parse_payload("two\nlines", "text") == "two\nlines"


def test_text_that_is_not_json_is_refused_in_json_mode():
    with pytest.raises(FifoError, match="Not JSON"):
        resident_fifos.parse_payload("hello", "json")


def test_nan_and_infinity_are_refused_in_json_mode():
    # Python's parser takes them, but they are not JSON, and a reader that
    # is not Python may refuse the line or turn them into null.
    for text in ("NaN", "[1, Infinity]", '{"x": -Infinity}', "1e999"):
        with pytest.raises(FifoError, match="Not JSON"):
            resident_fifos.parse_payload(text, "json")


def test_a_payload_that_has_no_form_in_utf8_is_refused():
    for text, mode in (('"\\ud800"', "json"), ("\ud800", "text")):
        with pytest.raises(FifoError, match="Not UTF-8"):
            resident_fifos.parse_payload(text, mode)


def test_a_payload_is_written_in_utf8():
    assert resident_fifos.make_data_line("café") == '{"type": "DATA", "payload": "café"}\n'.encode("utf-8")


def test_a_line_reaches_the_reader_whole(fifo):
    reader = _reader(fifo)
    try:
        resident_fifos.write_line(fifo, resident_fifos.make_data_line(5))
        assert _drain(reader) == b'{"type": "DATA", "payload": 5}\n'
    finally:
        os.close(reader)


def test_a_write_waits_for_a_node_that_opens_its_input_later(fifo):
    # As a node being relaunched opens its input a moment after the write
    readers = []
    opener = threading.Timer(0.3, lambda: readers.append(_reader(fifo)))
    opener.start()
    try:
        resident_fifos.write_line(fifo, resident_fifos.make_data_line(1), timeout_secs=3)
        opener.join()
        assert _drain(readers[0]) == resident_fifos.make_data_line(1)
    finally:
        opener.join()
        for reader in readers:
            os.close(reader)


def test_a_fifo_with_nothing_on_its_read_end_is_reported(fifo):
    # An external input is held by its node alone: the Supervisor holds only
    # the channels between two nodes.
    with pytest.raises(FifoError, match="Nothing holds the read end of the FIFO: its node is down.$"):
        resident_fifos.write_line(fifo, resident_fifos.make_data_line(1), timeout_secs=0.3)


def test_a_line_longer_than_what_is_written_at_once_is_refused_and_nothing_is_written(fifo):
    reader = _reader(fifo)
    try:
        pipe_buf = os.fpathconf(reader, "PC_PIPE_BUF")
        with pytest.raises(FifoError, match="at most"):
            resident_fifos.write_line(fifo, resident_fifos.make_data_line("x" * pipe_buf))
        assert _drain(reader) == b""
    finally:
        os.close(reader)


def test_a_line_too_long_is_refused_at_once_even_with_nothing_on_the_read_end(fifo):
    # Too long is said before waiting for a reader that would not change it
    pipe_buf = os.pathconf(fifo, "PC_PIPE_BUF")

    started = time.monotonic()
    with pytest.raises(FifoError, match="at most"):
        resident_fifos.write_line(fifo, resident_fifos.make_data_line("x" * pipe_buf), timeout_secs=3)
    assert time.monotonic() - started < 1


def test_a_full_pipe_is_reported_and_leaves_no_part_of_the_line(fifo):
    reader = _reader(fifo)
    filler = _writer(fifo, reader)
    try:
        # Full to the last byte: blocks of 100 first, then one at a time.
        filled = 0
        for size in (100, 1):
            while True:
                try:
                    filled += os.write(filler, b"x" * size)
                except BlockingIOError:
                    break
        with pytest.raises(FifoError, match="full"):
            resident_fifos.write_line(fifo, resident_fifos.make_data_line(1), timeout_secs=0.3)
        assert _drain(reader) == b"x" * filled
    finally:
        os.close(filler)
        os.close(reader)


def test_a_path_that_is_not_a_fifo_is_reported(tmp_path):
    with pytest.raises(FifoError, match="not found"):
        resident_fifos.write_line(tmp_path / "nope", b"{}\n")
    (tmp_path / "file").write_text("")
    with pytest.raises(FifoError, match="is not a FIFO"):
        resident_fifos.read_envelope(tmp_path / "file")


# --- reading ------------------------------------------------------------------


def test_a_read_skips_blank_lines_and_hello_and_takes_nothing_after_the_envelope(fifo):
    reader = _reader(fifo)
    writer = _writer(fifo, reader)
    try:
        os.write(
            writer,
            b'{"type": "HELLO", "payload": {}}\n\n'
            b'{"type": "DATA", "seq": 1, "payload": 6}\n'
            b'{"type": "BARRIER", "payload": {"epoch": 7, "halt": false}}\n',
        )

        first = resident_fifos.read_envelope(fifo)
        second = resident_fifos.read_envelope(fifo)

        assert (first.type, first.seq, first.payload) == ("DATA", 1, 6)
        assert (second.type, second.payload) == ("BARRIER", {"epoch": 7, "halt": False})
    finally:
        os.close(writer)
        os.close(reader)


def test_a_line_that_is_not_an_envelope_is_given_as_it_was_read(fifo):
    reader = _reader(fifo)
    writer = _writer(fifo, reader)
    try:
        os.write(writer, b'not json\n[1, 2]\n')

        assert resident_fifos.read_envelope(fifo).unparsable == "not json"
        assert resident_fifos.read_envelope(fifo).unparsable == "[1, 2]"
    finally:
        os.close(writer)
        os.close(reader)


def test_a_line_that_is_not_utf8_is_not_an_envelope(fifo):
    reader = _reader(fifo)
    writer = _writer(fifo, reader)
    try:
        os.write(writer, '{"type": "DATA", "payload": "café"}\n'.encode("latin-1"))

        assert resident_fifos.read_envelope(fifo).unparsable == '{"type": "DATA", "payload": "caf\ufffd"}'
    finally:
        os.close(writer)
        os.close(reader)


def test_a_read_with_nothing_written_or_no_writer_times_out(fifo):
    reader = _reader(fifo)
    writer = _writer(fifo, reader)
    try:
        assert resident_fifos.read_envelope(fifo, timeout_secs=0.3) is None
        os.close(writer)
        writer = None
        assert resident_fifos.read_envelope(fifo, timeout_secs=0.3) is None
    finally:
        if writer is not None:
            os.close(writer)
        os.close(reader)


def test_a_line_that_its_writer_leaves_unfinished_is_reported(fifo, monkeypatch):
    monkeypatch.setattr(resident_fifos, "LINE_TIMEOUT_SECS", 0.3)
    reader = _reader(fifo)
    writer = _writer(fifo, reader)
    try:
        os.write(writer, b'{"type": "DATA", "pay')

        with pytest.raises(FifoError, match="A line was cut"):
            resident_fifos.read_envelope(fifo, timeout_secs=0.3)
    finally:
        os.close(writer)
        os.close(reader)


# --- the format of the runtime ------------------------------------------------
#
# The API writes and reads envelopes with its own copy of the format of
# the runtime; these tests keep the two in step.


@pytest.fixture
def runtime_envelope(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "engine"))
    return importlib.import_module("debasher_runtime_envelope")


@pytest.mark.parametrize(
    "payload",
    [7, "text", "a non-ASCII text: café, 日本", {"nested": {"list": [1, 2.5, None]}}, None],
    ids=["number", "string", "non-ascii", "nested", "none"],
)
def test_what_the_api_writes_is_a_data_envelope_that_the_runtime_decodes(runtime_envelope, payload):
    envelope = runtime_envelope.decode_envelope(resident_fifos.make_data_line(payload).decode("utf-8"))

    assert (envelope.type, envelope.seq, envelope.payload) == ("DATA", None, payload)


def test_the_api_reads_what_the_runtime_writes(runtime_envelope, fifo):
    reader = _reader(fifo)
    writer = _writer(fifo, reader)
    try:
        lines = [
            runtime_envelope.encode_hello(),
            runtime_envelope.encode_data({"x": "é"}, seq=4),
            runtime_envelope.encode_barrier(2, halt=True, last_seq=4),
            runtime_envelope.encode_close(4),
        ]
        os.write(writer, "".join(line + "\n" for line in lines).encode("utf-8"))

        read = [resident_fifos.read_envelope(fifo) for _ in range(3)]

        assert [(e.type, e.seq, e.payload) for e in read] == [
            ("DATA", 4, {"x": "é"}),
            ("BARRIER", None, {"epoch": 2, "halt": True, "last_seq": 4}),
            ("CLOSE", None, {"last_seq": 4}),
        ]
    finally:
        os.close(writer)
        os.close(reader)


def test_only_what_talk_to_fifos_offers_is_written_or_read_from_outside():
    # The dialog and the MCP tools decide the same by their own copy of the
    # rule, and their test reads the same case
    from test_resident_generation import _edge, _option, _process, _program

    case = json.loads((Path(__file__).parent / "talk_candidates_case.json").read_text())
    processes = []
    for process in case["processes"]:
        options = [
            _option(f"{process['name']} {label}", label, direction, channel=channel, fifoTag=fifo_tag)
            for label, direction, channel, fifo_tag in process["options"]
        ]
        processes.append(_process(process["name"], process["kind"], options, mode=process["mode"]))
    edges = [
        _edge(source, f"{source} {source_label}", target, f"{target} {target_label}")
        for source, source_label, target, target_label in case["edges"]
    ]
    program = _program("case", processes, edges)

    roles = {"input": [], "output": []}
    for process in case["processes"]:
        for label, *_ in process["options"]:
            role = resident_fifos.get_talk_role(program, process["name"], label)
            if role is not None:
                roles[role].append(f"{process['name']} {label}")

    assert roles == {"input": case["inputs"], "output": case["outputs"]}
    assert resident_fifos.get_talk_role(program, "missing", "-ext") is None
