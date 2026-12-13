"""
DeBasher package
Copyright 2019-2026 Daniel Ortiz-Mart\'inez

This library is free software; you can redistribute it and/or
modify it under the terms of the GNU Lesser General Public License
as published by the Free Software Foundation; either version 3
of the License, or (at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU Lesser General Public License for more details.

You should have received a copy of the GNU Lesser General Public License
along with this program; If not, see <http://www.gnu.org/licenses/>.
"""

# *- python -*

# import modules
import json
from collections import namedtuple


#####################
# CONTROL ENVELOPE  #
#####################
#
# JSON Lines wire format for communication between resident processes
# (FBPProcess/Supervisor). Sibling envelope types, always encoded as their
# own single-line JSON object: a BARRIER or INTERACT message is never
# nested inside DATA's payload, so a reader can dispatch on "type" alone,
# without ever interpreting "payload". DATA, BARRIER and INTERACT carry
# the messages themselves. A DATA also carries a "seq", the sender's
# per-channel counter (see FBPProcess.send_data), unless it comes from a
# plain _PortWorker or from outside the program, neither of which numbers
# what it sends. CLOSE and HELLO belong to the transport: a
# writer sends HELLO as the first line of every incarnation of itself (so
# its reader can discard a fragment left by the previous one) and CLOSE
# when it has finished for good. A halt is not that, since the node is
# resumed later, so a halt sends no CLOSE.

TYPE_DATA = "DATA"
TYPE_BARRIER = "BARRIER"
TYPE_INTERACT = "INTERACT"
TYPE_CLOSE = "CLOSE"
TYPE_HELLO = "HELLO"

_VALID_TYPES = (TYPE_DATA, TYPE_BARRIER, TYPE_INTERACT, TYPE_CLOSE, TYPE_HELLO)

Envelope = namedtuple("Envelope", ["type", "payload", "seq"], defaults=[None])


def encode_data(payload, seq=None):
    """
    Takes a free-form `payload` (whatever the business logic wants to
    send) and the sender's per-channel counter `seq` for this message;
    returns the DATA envelope as one JSON line, without the newline.
    Raises ValueError when `payload` holds a NaN or an infinity, which
    JSON does not have, and TypeError when it is not JSON-serializable.
    """
    obj = {"type": TYPE_DATA}
    # No "seq" key at all when the sender is not one that numbers what it
    # sends.
    if seq is not None:
        obj["seq"] = seq
    obj["payload"] = payload
    return json.dumps(obj, allow_nan=False)


def encode_barrier(epoch, halt=False, last_seq=None):
    """
    Takes the `epoch` of the snapshot round, `halt` (True to use the
    marker for an ordered shutdown instead of a snapshot) and `last_seq`,
    the number of the last DATA that the sender had sent on the channel
    when it captured its state; returns the BARRIER envelope (a
    Chandy-Lamport marker) as one JSON line, without the newline.
    """
    payload = {"epoch": epoch, "halt": halt}
    # No "last_seq" key at all when the sender numbers nothing.
    if last_seq is not None:
        payload["last_seq"] = last_seq
    return _encode(TYPE_BARRIER, payload)


def encode_interact(command, args=None):
    """
    Takes the name of the action `command` (for example "start_snapshot",
    "shutdown", "heartbeat", "checkpoint_saved") and its `args` (a dict,
    empty when None); returns the INTERACT envelope as one JSON line,
    without the newline.
    """
    # The catalog of commands is deliberately open-ended: any name goes.
    return _encode(TYPE_INTERACT, {"command": command, "args": args or {}})


def encode_close(last_seq=None):
    """
    Takes `last_seq`, the sender's own count of the last numbered DATA it
    ever sent on the channel; returns the CLOSE envelope as one JSON line,
    without the newline. A writer sends it as its very last line, when it
    has finished for good: a reader that sees it knows nothing more will
    ever come through that channel from that writer.
    """
    # Without a CLOSE, silence means either that the writer finished or
    # that it stopped and will be relaunched (after a crash, or after a
    # halt), and nothing in the fifo tells the two apart: that is why a
    # halt sends none.
    # With `last_seq` the receiver can tell a message lost between there
    # and here from a channel that simply never carried that many, which
    # a later gap in the numbers could never reveal, since none is coming
    # after a CLOSE. An empty payload when the sender is not one that
    # numbers what it sends.
    payload = {} if last_seq is None else {"last_seq": last_seq}
    return _encode(TYPE_CLOSE, payload)


def encode_hello():
    """
    Takes nothing; returns the HELLO envelope as one JSON line, without
    the newline. A writer sends it as the first thing it does every time
    it starts, in one write together with a leading newline (see
    _PortWorker._writer_loop).
    """
    # If the previous incarnation of the writer died in the middle of a
    # message, what it left in the fifo is an unterminated fragment: the
    # leading newline turns the fragment into a line of its own, and the
    # reader, which tolerates one unparsable line only when a HELLO
    # follows it, drops that line.
    return _encode(TYPE_HELLO, {})


def _encode(envelope_type, payload):
    """
    Takes the `envelope_type` and its `payload`; returns the envelope as
    one JSON line, without the newline. Raises ValueError when `payload`
    holds a NaN or an infinity.
    """
    # No trailing newline: writing one (one write per line to the FIFO)
    # is the caller's job, keeping this symmetric with json.dumps itself.
    # Strict JSON, as in encode_data: no NaN or infinity on the wire.
    return json.dumps({"type": envelope_type, "payload": payload}, allow_nan=False)


def decode_envelope(line):
    """
    Takes one JSON line `line` (as written by encode_data, encode_barrier,
    encode_interact, encode_close or encode_hello); returns it as an
    Envelope(type, payload, seq) namedtuple, whose "seq" is None unless
    the line carries one, which only a numbered DATA does. Raises
    json.JSONDecodeError on malformed JSON, ValueError when "type" or
    "payload" is missing, "type" is not one of the valid envelope types,
    or a field has the wrong type for its envelope (see _check_fields).
    """
    return _make_envelope(json.loads(line), line)


def _make_envelope(obj, what):
    """
    Takes an envelope `obj` already decoded from JSON and `what`, where
    the envelope came from (the line, or a place in a file), only used in
    the error messages; returns it as an Envelope(type, payload, seq).
    Raises ValueError when `obj` is not a valid envelope (see
    decode_envelope).
    """
    if not isinstance(obj, dict) or "type" not in obj or "payload" not in obj:
        raise ValueError(f"envelope missing 'type' or 'payload': {what!r}")

    envelope_type = obj["type"]
    if envelope_type not in _VALID_TYPES:
        raise ValueError(f"unknown envelope type: {envelope_type!r}")

    problem = _check_fields(envelope_type, obj["payload"], obj.get("seq"))
    if problem is not None:
        raise ValueError(f"malformed {envelope_type} envelope, {problem}: {what!r}")

    return Envelope(type=envelope_type, payload=obj["payload"], seq=obj.get("seq"))


def _is_int(value):
    """Takes any `value`; returns True when it is an int and not a bool."""
    # A bool is an int to Python, never to the protocol.
    return isinstance(value, int) and not isinstance(value, bool)


def _check_fields(envelope_type, payload, seq):
    """
    Takes the `envelope_type`, the `payload` and the `seq` of an envelope;
    returns a phrase that says what is wrong with its fields, or None
    when nothing is. Checks the fields that the engine reads, with the
    types that the encoders above give them.
    """
    # The arguments of an INTERACT are left to the handler of its command,
    # since the catalog of commands is open.
    if seq is not None and not _is_int(seq):
        return f"its seq {seq!r} is not an integer"
    if envelope_type == TYPE_DATA:
        return None
    if not isinstance(payload, dict):
        return f"its payload {payload!r} is not an object"
    if envelope_type == TYPE_BARRIER:
        if not _is_int(payload.get("epoch")):
            return f"its epoch {payload.get('epoch')!r} is not an integer"
        if not isinstance(payload.get("halt"), bool):
            return f"its halt {payload.get('halt')!r} is not a boolean"
        if "last_seq" in payload and not _is_int(payload["last_seq"]):
            return f"its last_seq {payload['last_seq']!r} is not an integer"
    elif envelope_type == TYPE_INTERACT:
        if not isinstance(payload.get("command"), str):
            return f"its command {payload.get('command')!r} is not a string"
    elif envelope_type == TYPE_CLOSE:
        if "last_seq" in payload and not _is_int(payload["last_seq"]):
            return f"its last_seq {payload['last_seq']!r} is not an integer"
    return None
