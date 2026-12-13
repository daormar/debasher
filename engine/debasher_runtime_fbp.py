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
import os
import copy
import dataclasses
import json
import signal
import sys
import threading
import time

from debasher_runtime_envelope import (
    TYPE_BARRIER,
    TYPE_CLOSE,
    TYPE_DATA,
    TYPE_INTERACT,
    decode_envelope,
    encode_data,
)
from debasher_runtime_transport import (
    DURABILITY_DURABLE,
    DURABILITY_NON_DURABLE,
    _PortWorker,
    _STOP,
    _join_until,
)
from debasher_runtime_inputlog import LogCapReached, _InputLog

# What a replay has asked of the notice so far when it has asked nothing
# (see FBPProcess._replayed_notice), which None, a request to clear it,
# cannot stand for.
_NO_NOTICE_REQUEST = object()


#####################
# Rounds            #
#####################


@dataclasses.dataclass
class _Checkpoint:
    """
    What a round captures at a node, and the fields of its checkpoint file,
    with the same names. channel_state fills while the round is open; the
    rest is taken when the round opens.
    """

    epoch: int
    node_state: object
    capture_pos: int = 0
    closed_ports: frozenset = frozenset()
    out_seq: dict = dataclasses.field(default_factory=dict)
    last_seq: dict = dataclasses.field(default_factory=dict)
    out_backlog: dict = dataclasses.field(default_factory=dict)
    channel_state: dict = dataclasses.field(default_factory=dict)

    def to_dict(self, schema_version):
        """Takes the schema version to write; returns the checkpoint as the
        JSON object of its file."""
        return {
            "schema_version": schema_version,
            "epoch": self.epoch,
            "capture_pos": self.capture_pos,
            "closed_ports": sorted(self.closed_ports),
            "out_seq": dict(self.out_seq),
            "last_seq": dict(self.last_seq),
            "out_backlog": self.out_backlog,
            "node_state": self.node_state,
            "channel_state": self.channel_state,
        }

    @classmethod
    def from_dict(cls, data, schema_version, where):
        """
        Takes the JSON object `data` of the checkpoint file `where` and the
        schema version expected; returns the _Checkpoint that `data` holds.
        Raises ValueError if `data` was written with another schema version,
        and KeyError, naming the field, if a field that it reads is missing.
        """
        if data["schema_version"] != schema_version:
            raise ValueError(
                f"checkpoint {where} has schema version {data['schema_version']!r}, "
                f"expected {schema_version!r}"
            )
        # The channel state is not read: a restore never uses it (the input
        # log holds those messages above capture_pos).
        return cls(
            epoch=data["epoch"],
            node_state=data["node_state"],
            capture_pos=data["capture_pos"],
            closed_ports=frozenset(data["closed_ports"]),
            out_seq=data["out_seq"],
            last_seq=data["last_seq"],
            out_backlog=data["out_backlog"],
        )


@dataclasses.dataclass
class _Round:
    """
    The round open at a node: whether it is a halt, the input ports whose
    marker it still waits for, and what it captured when it opened.
    """

    halt: bool
    pending: set
    capture: _Checkpoint

    @property
    def epoch(self):
        """Takes nothing; returns the epoch of the capture of the round."""
        return self.capture.epoch


def _list_checkpoint_epochs(checkpoints_dir):
    """Takes a checkpoints directory; returns the epochs of the checkpoint
    files `<epoch>.json` in `checkpoints_dir`, in no particular order."""
    epochs = []
    for name in os.listdir(checkpoints_dir):
        if not name.endswith(".json"):
            continue
        try:
            epochs.append(int(name[: -len(".json")]))
        except ValueError:
            continue
    return epochs


#####################
# FBPProcess        #
#####################
#
# Base class for a long-running, stateful "resident" process. Adds, on
# top of _PortWorker's generic thread-per-port plumbing: INPUT_PORTS/
# OUTPUT_PORTS declaration, the heartbeat thread, Chandy-Lamport barrier
# logic, INTERACT dispatch, checkpointing, the input log and the
# checkpoint/recovery startup sequence (run()).


def _format_missing_numbers(first, last):
    """Takes the first and the last of a range of missing sequence numbers;
    returns the range as an error names it: "4", or "4 to 7"."""
    return f"{first}" if first == last else f"{first} to {last}"


class FBPProcess(_PortWorker):
    """
    The base class of every node of a resident program. A module defines a
    node with a subclass, named after its process in CamelCase, that
    redefines the four hooks process_data(), capture_node_state(),
    restore_node_state() and initialize_runtime(), and whose Python code
    creates it and calls run(): `Counter().run()`.

    The ports of the node are the options of its process connected to a
    FIFO, named without their leading dash (`inf` for `-inf`). The engine
    gives them to the node from the options of its module, so the class
    declares none. Every option of the process is in `self.opts`, a dict
    from the name of the option, without its dash, to its value, a
    string; a flag, an option given with no value, is True when it is
    given, and its name has to be listed in the class attribute `FLAGS`
    (for example `FLAGS = ("verbose",)`). `self.log` is a logger from the
    standard `logging` module, which writes to the standard error of the
    process.

    A node acts only in reaction to what it receives: the framework calls
    process_data() once for each message, and a node sends only from
    there. In a durable program (the default), after a crash the node is
    restored from its latest checkpoint and process_data() is called again
    for every message received since, in the same order, so that the node
    returns to the state it had. In a non-durable program (declared with
    debasher::program_type "resident" "non-durable") the node keeps no
    checkpoint and no input log: after a crash it starts again with its initial state, and
    capture_node_state() and restore_node_state() are never called.
    """

    # Its ports are option names, without their leading dash(es) (e.g.
    # "inf" for -inf). A node run by the engine takes them from the options
    # of its module (see _take_ports_from_engine); a node built without the
    # engine, as the unit tests build them, declares them in the class
    # attributes below.

    INPUT_PORTS = []
    OUTPUT_PORTS = []

    # The INPUT_PORTS entries that carry only INTERACT commands (from the
    # Supervisor, or from whoever writes commands into a fifo of this node).
    # They are read like any other, but take no part in the barrier, in any
    # round, and a CLOSE on them does not close them: several writers feed
    # them in turn, and none ends them for the others.
    CONTROL_PORTS = []

    # The INPUT_PORTS entries fed only from outside the program (a source
    # with no other business port of this program upstream of it), which
    # therefore never carries a marker: a round waits for it like any other
    # port, unless it is declared here, in which case the round never
    # depends on it. A CLOSE on it still closes it for good, like on any
    # other business port, since (unlike a control port) its writer is not
    # expected to come back. A source that does know the protocol may still
    # write the marker of the round the initiator opened: it is then read
    # like any other, opening or settling a round exactly as if the port
    # were not declared here.
    EXTERNAL_PORTS = []

    # Name of the OUTPUT_PORTS entry wired to the supervisor's heartbeat
    # channel, if any. A supervisor is optional (0 or 1 per resident
    # program): leave this None to run without one, in which case
    # checkpoints are still written, just never announced anywhere.
    SUPERVISOR_PORT = None

    #: How often, in seconds, the node tells the Supervisor of the program
    #: that it is alive.
    HEARTBEAT_INTERVAL_SECS = 5

    # The observation of the outside world (see observe()): the name of the
    # port under which what the node observes reaches process_data, which is
    # not a fifo and so not one of its input ports, or None for a node that
    # observes only to act; and how often observe() runs.
    #: The name under which what observe() brings in with inject() reaches
    #: process_data(), as its `port_name`. It is not a FIFO and not one of the
    #: ports of the node. None, the default, for a node that observes only to
    #: act, which cannot call inject().
    OBSERVE_PORT = None
    #: How often, in seconds, observe() runs.
    OBSERVE_INTERVAL_SECS = 1.0

    # The GIL switch interval of the node's process (sys.setswitchinterval),
    # set when run() starts; None keeps Python's own, 5 ms. A reader thread
    # that has taken a block from its fifo needs the GIL back before it can
    # log the block, and while process_data computes it may wait up to this
    # long, with the block only in memory, where the death of the process
    # loses it (see the Contract's limits). A short interval keeps that wait
    # short, at no cost that a measurement tells apart from noise. It applies
    # to the whole process, which the node has to itself.
    #: The GIL switch interval of the process of the node, in seconds (0.5 ms
    #: by default). A program sets it for one of its processes with the
    #: computational specification `gil_switch_interval_ms`.
    GIL_SWITCH_INTERVAL_SECS = 0.0005
    CHECKPOINT_SCHEMA_VERSION = 2
    CHECKPOINT_RETENTION = 3

    # Size limits of the input log (see _InputLog). The cap on all its
    # segments together is a safety net, never the normal way old history
    # goes away (that is pruning by position after each checkpoint): if it is
    # reached, the node has gone so long without closing an epoch that pruning
    # could not keep up (no periodic or triggered snapshot), a real problem to
    # surface as an error, not something to paper over by discarding history
    # that a recovery may need. A segment is closed, and a new one started,
    # when it reaches the second size.
    #: The size, in bytes, that the input log of the node may reach (100 MiB
    #: by default). The log holds what the node received since its latest
    #: checkpoint, so it only reaches this size when no snapshot has been
    #: taken for a long time; the node then stops with an error. A program
    #: sets it for one of its processes with the computational specification
    #: `input_log_max_mb`.
    INPUT_LOG_MAX_BYTES = 100 * 1024 * 1024
    # The size at which a segment of the input log is closed, at most: a
    # quarter of INPUT_LOG_MAX_BYTES when that is less (see _open_input_log).
    INPUT_LOG_SEGMENT_BYTES = 4 * 1024 * 1024

    # In a non-durable program nothing is logged, so the cap of the input
    # log does not bound what the node has read and not yet processed. This
    # bound does: a reader thread that has a block to queue waits, under
    # _arrival_lock, while the lines on the inbound queue weigh this much
    # or more, so the pressure goes back into its fifo and from there into
    # the backlog of the writer, whose OUT_BACKLOG_FAIL_BYTES names a reader
    # that does not keep up (see _wait_for_room_in_inbound_queue). The queue
    # can pass the bound by the block that was waiting. Not used in a durable
    # program.
    #: The size, in bytes, of the messages that the node has read and not
    #: yet processed, over which its reader threads wait, in a non-durable
    #: program (100 MiB by default; in a durable program the cap of the
    #: input log bounds them). A program sets it for one of its processes
    #: with the computational specification `inbound_queue_max_mb`.
    INBOUND_QUEUE_MAX_BYTES = 100 * 1024 * 1024
    # How often a reader thread that waits for room on the inbound queue
    # looks at it again (see _wait_for_room_in_inbound_queue).
    _INBOUND_POLL_SECS = 0.1

    # Total size, across every output port, of the DATA that send_data has
    # numbered but the writer thread has not yet finished writing (the
    # outbound backlog, see _unwritten). The first limit only decides how
    # big a single checkpoint is allowed to grow: over it, _save_checkpoint
    # skips writing that checkpoint rather than raising, since the previous
    # one plus the replay of the input log after it regenerate every output
    # since, so nothing is lost by waiting for a smaller round while a
    # neighbor is slow for a while. The second one bounds the memory the
    # backlog takes: send_data raises rather than go over it, since a
    # backlog that keeps growing means that a reader is not reading (it was
    # stopped, is down or stuck, or is slower than this node for good), and
    # a loud failure is better than a node that eats the memory of the
    # machine. A replay of the input log waits for room instead, since it
    # can run faster than a writer thread can write, whoever the reader is;
    # a single message larger than the limit raises in either case.
    #: The size, in bytes, of what send_data() has taken and the node has not
    #: yet written into its FIFOs, since their readers are slow, over which
    #: the node skips a checkpoint and waits for the next round (8 MiB by
    #: default). A program sets it for one of its processes with the
    #: computational specification `out_backlog_max_mb`.
    OUT_BACKLOG_MAX_BYTES = 8 * 1024 * 1024
    #: The size, in bytes, of what send_data() has taken and the node has not
    #: yet written into its FIFOs, over which send_data() raises, since a
    #: reader of the node is not reading, or waits for room while the node
    #: replays its input log; a single message larger than it raises in
    #: either case (64 MiB by default). A program sets it for one of its
    #: processes with the computational specification `out_backlog_fail_mb`.
    OUT_BACKLOG_FAIL_BYTES = 64 * 1024 * 1024
    # How often a replay that waits for room in the outbound backlog looks
    # at it again (see _wait_for_room_in_backlog).
    _BACKLOG_POLL_SECS = 0.01
    # The notice of a node (see set_notice): its levels, and the length at
    # which its text is cut.
    NOTICE_LEVELS = ("info", "warning")
    #: The length at which set_notice() cuts the text of a notice.
    NOTICE_MAX_CHARS = 1000

    # The class of the runtime library that a node derives from, which its
    # node info file names (see _write_node_info): a subclass in the runtime
    # library that a module derives from in turn sets its own.
    _RUNTIME_CLASS = "FBPProcess"

    # The computational specifications of a process that set the limits
    # above for that process of a program (see _PortWorker._apply_comp_specs).
    _COMP_SPEC_ATTRS = {
        "input_log_max_mb": ("INPUT_LOG_MAX_BYTES", 1024 * 1024),
        "out_backlog_max_mb": ("OUT_BACKLOG_MAX_BYTES", 1024 * 1024),
        "out_backlog_fail_mb": ("OUT_BACKLOG_FAIL_BYTES", 1024 * 1024),
        "gil_switch_interval_ms": ("GIL_SWITCH_INTERVAL_SECS", 0.001),
        "inbound_queue_max_mb": ("INBOUND_QUEUE_MAX_BYTES", 1024 * 1024),
    }

    # The field of DEBASHER_PROCESS_PORTS that gives each of the class
    # attributes above that name ports (see
    # _PortWorker._take_ports_from_engine).
    _PORT_FIELDS = {
        "input": "INPUT_PORTS",
        "output": "OUTPUT_PORTS",
        "control": "CONTROL_PORTS",
        "external": "EXTERNAL_PORTS",
        "supervisor": "SUPERVISOR_PORT",
    }

    def __init__(self, argv=None, opts=None):
        super().__init__(argv, opts)

        self._heartbeat_thread = None
        self._heartbeat_stop = threading.Event()
        # When this incarnation started its threads (see start_threads).
        self._started_at = None

        # The observation thread, started only for a class that defines
        # observe(), and what wakes it before its interval (observe_now).
        self._observe_thread = None
        self._observe_stop = threading.Event()
        self._observe_wake = threading.Event()
        observe_port = self._get_observe_port()
        if observe_port is not None and observe_port in self.INPUT_PORTS:
            raise ValueError(
                f"{type(self).__name__}: OBSERVE_PORT names {observe_port!r}, which is one of "
                "its input ports: what the node observes is not read from a fifo, and "
                "process_data has to tell it apart from what arrives on its ports"
            )

        # The Chandy-Lamport round open at this node, None when there is none.
        self._round = None
        # Highest epoch this node has closed or abandoned; -1 means none
        # yet, so the first round it self-initiates is epoch 0. run() seeds
        # it from the restored checkpoint, or a relaunched node would start
        # renumbering from 0 again.
        self._last_epoch = -1

        # The input ports whose writer has said CLOSE, as far as the brain
        # thread has processed: the position of a CLOSE in the input log
        # decides, so what the reader threads have already read but the
        # brain has not reached does not count. Once the threads run, only
        # the brain thread changes it; run() fills it from the checkpoint
        # and the input log before they start.
        self._closed_ports = set()
        # What it held when the threads started, which the readers of those
        # ports start out knowing (see _is_closed_at_start).
        self._closed_at_start_ports = frozenset()

        # The sender's own counter of each output port: the number of the
        # last DATA that send_data numbered on it, 0 before the first one.
        # Restored from the checkpoint (before initialize_runtime(), see
        # run()) so that a replay regenerates the same numbers a crashed
        # incarnation had already used. Only the thread inside process_data()
        # ever calls send_data (see it below), so this needs no lock.
        self._out_seq = {}
        # The receiver's own view of the last DATA number it has processed on
        # each input port, updated by the brain thread as it dispatches each
        # one (mirrors _current_pos, but per channel): what a round's capture
        # takes for the checkpoint, which is why it lags behind
        # _accepted_seq below. Restored from the checkpoint before
        # initialize_runtime(), like _out_seq.
        self._last_seq = {}
        # The reader threads' own view of the same thing, ahead of _last_seq:
        # updated at arrival, under _arrival_lock, before a DATA is logged or
        # queued, so that a duplicate produced by a replay is dropped before
        # either happens. Restored at startup from the checkpoint's
        # last_seq plus whatever the input log holds after capture_pos (see
        # _replay_input_log), since that is what the reader threads had
        # already accepted, whether the brain had processed it or not.
        self._accepted_seq = {}
        # DATA that send_data has numbered and queued but the writer thread
        # has not yet finished writing (the outbound backlog): {tag: [(seq,
        # line), ...]}, in the order send_data queued them, so the entry at
        # index 0 is always the next one _on_written can confirm. A single
        # kill -9 destroys the outbound queue itself, so a round's capture
        # copies this (decoded, see _snapshot_out_backlog) into the
        # checkpoint, and recovery re-enqueues it with the same numbers
        # before anything else is sent (see _restore_out_backlog). Touched by
        # both the thread inside process_data() (send_data appends) and the
        # writer threads (_on_written pops), hence the lock.
        self._unwritten = {}
        # The size of every line in _unwritten together, kept up to date
        # with it (under the same lock) so that send_data checks
        # OUT_BACKLOG_FAIL_BYTES at no cost.
        self._unwritten_bytes = 0
        # The same, for each output port, which the node info file reports
        # (see _write_node_info) and the error of send_data names, with no
        # need to go through the backlog.
        self._unwritten_port_bytes = {}
        self._out_backlog_lock = threading.Lock()
        # Whether this replay has already said that it waits for room in the
        # outbound backlog (see _wait_for_room_in_backlog).
        self._replay_wait_warned = False
        # The epoch of the first round whose checkpoint was skipped because
        # of the size of the outbound backlog, since the last one written;
        # None while checkpoints are being written. Only the brain thread
        # writes it; a reader thread reads it to explain an input log that
        # reached its cap (see _on_arrivals).
        self._checkpoints_skipped_since = None

        # Every envelope that a reader thread queues gets a position and a record
        # in the input log before the brain thread can see it. The lock makes
        # taking the position, writing the record and queuing the envelope a
        # single step, so that the order of the positions, of the log and of
        # the queue is one and the same. It also keeps pruning from running
        # while a record is being appended. The log is opened by run(), or by
        # start_threads() when the node is driven without run().
        self._arrival_lock = threading.Lock()
        self._input_log = None
        # In a non-durable program there is no log to give the positions:
        # the last one given to a queued envelope, from 0 at each
        # incarnation, under _arrival_lock (see _log_arrivals)
        self._queued_pos = 0
        # The bytes of the lines on the inbound queue, in a non-durable
        # program, and what a reader thread waits on while they are over
        # INBOUND_QUEUE_MAX_BYTES; the brain thread takes each line off the
        # count as it dequeues it (see _wait_for_room_in_inbound_queue)
        self._inbound_bytes = 0
        self._inbound_sizes = {}
        self._inbound_room = threading.Condition(self._arrival_lock)
        # Position of the envelope that the brain thread is processing, 0 before
        # the first one. Only the brain thread reads or writes it.
        self._current_pos = 0
        # Identity of the thread that is inside process_data() right now, None
        # between calls (see send_data).
        self._handler_thread = None

        # Set once an epoch closes with halt=True: keeps a trigger from
        # opening another round in this incarnation (see _on_trigger); the
        # marker of a peer still opens one. Never itself stops a thread.
        self._halted = threading.Event()
        # Set by run() once the handler of SIGTERM has noted a stop (see
        # _wait_for_stop): the actual "stop now" signal that run() waits
        # on, decided entirely outside this node, typically by an external
        # tool once every node's halted marker has gone past its baseline
        # (see "Ordered shutdown" and "`debasher_stop_resident`" in
        # doc/design_doc_resident.md).
        self._stop_requested = threading.Event()
        # Whether the node is replaying its input log (see
        # _replay_input_log). Internal: a module never sees it, so that
        # neither its node state nor what it sends can depend on it; sleep()
        # and set_notice() are what use it.
        self._replaying = False
        # The notice of the node as its notice file holds it, {"level",
        # "text"}, or None without one, and what a replay asked for last,
        # applied once it ends (_NO_NOTICE_REQUEST while it asked nothing).
        # The comparison with it, the write of the file and its rename go
        # under _notice_lock, so that the file always holds the notice that
        # was set last, whatever thread set it.
        self._notice = None
        self._replayed_notice = _NO_NOTICE_REQUEST
        self._notice_lock = threading.Lock()

    def _parse_port_field(self, attribute, items):
        """
        Takes the name of a port attribute and the items of its field;
        returns the value of the attribute: a list of ports, except for
        SUPERVISOR_PORT, a single port or None (see
        _PortWorker._take_ports_from_engine).
        """
        if attribute == "SUPERVISOR_PORT":
            return items[0] if items else None
        return items

    def _get_input_ports(self):
        """Takes nothing; returns a dict from the tag of each input port to
        its option: INPUT_PORTS, each port its own tag."""
        return {port: port for port in self.INPUT_PORTS}

    def _check_declared_ports(self):
        """
        Takes nothing; returns nothing. Raises ValueError when a port is
        missing from the options (see _PortWorker._check_declared_ports),
        or when CONTROL_PORTS or EXTERNAL_PORTS name a port that is not in
        INPUT_PORTS, or SUPERVISOR_PORT one that is not in OUTPUT_PORTS.
        """
        super()._check_declared_ports()
        unknown = [port for port in self.CONTROL_PORTS if port not in self.INPUT_PORTS]
        if unknown:
            raise ValueError(
                f"{type(self).__name__}: CONTROL_PORTS names {unknown}, which are not in INPUT_PORTS "
                f"(got: {list(self.INPUT_PORTS)})"
            )
        unknown = [port for port in self.EXTERNAL_PORTS if port not in self.INPUT_PORTS]
        if unknown:
            raise ValueError(
                f"{type(self).__name__}: EXTERNAL_PORTS names {unknown}, which are not in INPUT_PORTS "
                f"(got: {list(self.INPUT_PORTS)})"
            )
        if self.SUPERVISOR_PORT is not None and self.SUPERVISOR_PORT not in self.OUTPUT_PORTS:
            raise ValueError(
                f"{type(self).__name__}: SUPERVISOR_PORT names {self.SUPERVISOR_PORT!r}, which is "
                f"not in OUTPUT_PORTS (got: {list(self.OUTPUT_PORTS)})"
            )

    def _get_output_ports(self):
        """Takes nothing; returns a dict from the tag of each output port to
        its option: OUTPUT_PORTS, each port its own tag."""
        return {port: port for port in self.OUTPUT_PORTS}

    # -- startup sequence --

    def run(self):
        """
        Takes nothing; returns once the node is told to stop. Runs the node:
        the Python code of the process calls it once, after creating the node.
        In a durable program it restores the node from its latest checkpoint
        with restore_node_state(), calls initialize_runtime(), calls
        process_data() again for every message received since that checkpoint,
        and then processes what arrives. In a non-durable program it calls
        initialize_runtime() and processes what arrives: there is no checkpoint
        and no input log. Raises RuntimeError, which ends the process with an
        error, once a thread of the node has died, unless a stop signal came
        with the death.
        """
        # Full startup sequence: install the SIGTERM handler -> open every
        # FIFO -> find the most recent checkpoint if any ->
        # restore_node_state()/defaults, and the sender counters with it (see
        # _out_seq) -> initialize_runtime() -> open the input log -> start
        # the writer threads, after the restored backlog is queued, so that it
        # reaches a neighbor before what the replay sends again, and so that
        # what the replay sends drains while it replays -> replay what the
        # log holds after the checkpoint (all of it if there is no
        # checkpoint, since the node state is then the default one) ->
        # start_threads() (starts the other threads) -> wait until told to
        # stop (SIGTERM, from outside this process; see _on_stop_signal and
        # _stop_requested), or until a thread dies (see _run_guarded) -> stop
        # every thread, from this (the calling) thread rather than the one
        # that actually delivered the signal. A halt closing its epoch is not
        # part of this wait (see _on_epoch_closed): it behaves like an
        # ordinary snapshot, and this node keeps running until told to stop
        # by signal, whether or not it ever halted.
        #
        # A signal handler can only be installed from the main thread; a
        # node driven by run() on a background thread (every test that does
        # this) has no real SIGTERM to catch anyway, and simulates the stop
        # request by setting _stop_requested directly, the same way other
        # tests simulate an external INTERACT arriving.
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGTERM, self._on_stop_signal)

        if self.GIL_SWITCH_INTERVAL_SECS is not None:
            sys.setswitchinterval(self.GIL_SWITCH_INTERVAL_SECS)

        # The FIFOs are held from the very first moment of the recovery, not
        # from the moment the threads start. Restoring and replaying can take
        # a while, and a FIFO keeps what its neighbors sent only while some
        # process holds it open, which during that time may be the neighbor
        # alone: if it crashed too, everything it had sent would be destroyed.
        self._open_fifos()

        # Each incarnation starts with no notice: one of an earlier
        # incarnation may speak of a fault fixed since.
        self._remove_notice_file()

        # A node that lacks a port its class relies on runs, but does nothing
        # useful: it says so to whoever watches the program
        problem = self._find_wiring_problem()
        if problem is not None:
            self.log.warning("%s", problem)
            self.set_notice(problem, level="warning")

        # A non-durable node has no checkpoint to restore and no log to
        # open or replay: every incarnation starts with the initial state
        # that its constructor gave it, over whatever its process left in
        # its output directory
        if not self._durable:
            self.log.info("non-durable program: no checkpoint and no input log, starting with default values")
            self.initialize_runtime()
            self._start_writer_threads()
        else:
            checkpoint = self._load_latest_checkpoint()
            capture_pos = 0
            if checkpoint is not None:
                capture_pos = checkpoint.capture_pos
                self._restore_checkpoint(checkpoint)
                self.log.info("restored checkpoint for epoch %s", checkpoint.epoch)
            else:
                self.log.info("no checkpoint found, starting with default values")

            self.initialize_runtime()

            self._open_input_log(capture_pos)
            self._start_writer_threads()
            self._replay_input_log(capture_pos)
            # A writer may have died while the log was replayed
            if self._thread_error is not None:
                self._stop_after_dead_thread()

        # A failure while the threads start stops those already started, so
        # that the readers stop between blocks before the process ends
        try:
            self.start_threads()
        except BaseException:
            self.stop_threads(close=False)
            raise
        self._wait_for_stop(self._stop_requested)
        # A thread that died ends the process: the node would otherwise stay
        # up without its part of the work, which only a relaunch brings back.
        # Unless the node was being stopped anyway: then the death is a
        # result of the stop signal, and the stop stays a clean one
        if self._thread_error is not None and not self._is_dead_thread_part_of_stop():
            self._stop_after_dead_thread()
        # A halt is part of an ordered shutdown, which the whole program is
        # resumed from later, not the end of this node. CLOSE is what a writer says when
        # it has finished for good, and a peer that read one at a halt would
        # take this node for a finished one when it comes back. This is why
        # close=False here does not depend on whether this node ever
        # halted: the only way run() ever gets here is an external stop
        # signal, which carries the same "come back later" meaning
        # regardless.
        self.stop_threads(close=False)

    def _restore_checkpoint(self, checkpoint):
        """
        Takes a _Checkpoint; returns nothing. Restores what `checkpoint`
        holds: the node state, through restore_node_state(), its epoch, the
        closed ports, the sequence numbers and the outbound backlog. The
        input log is not touched.
        """
        self.restore_node_state(checkpoint.node_state)
        self._last_epoch = checkpoint.epoch
        self._closed_ports = set(checkpoint.closed_ports)
        self._out_seq = dict(checkpoint.out_seq)
        self._last_seq = dict(checkpoint.last_seq)
        # The reader threads' own counters start at the same point; if the
        # log holds DATA after capture_pos, _replay_input_log advances them
        # past it, to what the reader threads had already accepted before
        # the crash, whether the brain had processed it or not.
        self._accepted_seq = dict(checkpoint.last_seq)
        # What was numbered but not yet written reaches a neighbor before
        # anything process_data() sends again while replaying the log.
        self._restore_out_backlog(checkpoint.out_backlog)

    def _load_latest_checkpoint(self):
        """
        Takes nothing; returns the _Checkpoint of the highest epoch in this
        process's checkpoints directory, or None if there is none yet (a
        brand new process, or one that has never closed an epoch). Raises
        ValueError if its schema version is not this class's, and KeyError
        if a field that it reads is missing.
        """
        # A bad latest checkpoint is a real incompatibility, never papered
        # over by falling back to an older checkpoint or a default value
        checkpoints_dir = self._get_checkpoints_dir()
        if not os.path.isdir(checkpoints_dir):
            return None
        epochs = _list_checkpoint_epochs(checkpoints_dir)
        if not epochs:
            return None

        path = os.path.join(checkpoints_dir, f"{max(epochs)}.json")
        with open(path) as f:
            data = json.load(f)
        try:
            return _Checkpoint.from_dict(data, self.CHECKPOINT_SCHEMA_VERSION, path)
        except ValueError as exc:
            raise ValueError(f"{type(self).__name__}: {exc}") from None

    # -- thread topology --

    def start_threads(self):
        """
        Takes nothing; returns nothing. Starts everything
        _PortWorker.start_threads() already does (reader, writer and brain
        threads), plus the heartbeat thread and, when the class observes,
        the observation thread. Also writes the control ports file of this
        incarnation and its first node info file, and opens the input log
        if it is not open yet.
        """
        # self.opts is enough for the control ports file on its own, with no
        # need to wait for anything below
        self._write_control_ports_file()
        # The input log has to be open before any reader thread runs: run()
        # opens it after recovering a checkpoint, and a node that is driven
        # without run() gets it opened here, empty of any checkpoint
        if self._durable and self._input_log is None:
            self._open_input_log(0)
        self._closed_at_start_ports = frozenset(self._closed_ports)
        super().start_threads()
        self._started_at = time.time()
        # The first node info file, before the heartbeat thread that writes
        # it again is started
        self._report_node_info()
        self._heartbeat_thread = self._start_guarded_thread("heartbeat", self._heartbeat_loop)
        if self._observes():
            self._observe_thread = self._start_guarded_thread("observer", self._observe_loop)

    def _get_control_ports_path(self):
        """Takes nothing; returns the path of the control ports file in the
        directory of this process."""
        return self._get_execdir_entry("control_ports")

    def _write_control_ports_file(self):
        """
        Takes nothing; returns nothing. Writes the control ports file: one
        line per port of CONTROL_PORTS, its fifo path, and an empty file
        when there are none. An external tool with no other knowledge of
        this program finds there where to write a trigger for the node, the
        same way it already finds the PID of a node from its `.id` file (see
        debasher_stop).
        """
        os.makedirs(self._get_execdir(), exist_ok=True)
        path = self._get_control_ports_path()
        # Atomic (temp file + rename), the same pattern _save_checkpoint
        # uses, though nothing here changes after this first write of an
        # incarnation. Written even when there are no control ports, so that
        # its mere absence still means "this incarnation hasn't started yet"
        tmp_path = f"{path}.tmp"
        with open(tmp_path, "w") as f:
            for port in self.CONTROL_PORTS:
                f.write(self.opts[port] + "\n")
        os.replace(tmp_path, path)

    def _get_node_info_path(self):
        """Takes nothing; returns the path of the node info file in the
        directory of this process."""
        return self._get_execdir_entry("node_info")

    def _get_node_info_extra(self):
        """Takes nothing; returns the dict of what a subclass of the runtime
        library adds to the node info file, under names of its own: empty
        here."""
        return {}

    def _write_node_info(self):
        """
        Takes nothing; returns nothing. Writes the node info file: what a
        tool outside the node (see debasher_inspect_resident) needs to know
        of it and cannot read anywhere else, the limits in force, which the
        class and the computational specifications of the process decide,
        and the size of the outbound backlog. Nothing in the node reads it
        back: it is not part of the state of the node. Raises OSError when
        the file cannot be written.
        """
        # The outbound backlog lives only in memory, and its copy in a
        # checkpoint is missing precisely when it grows too large
        with self._out_backlog_lock:
            out_backlog_bytes = dict(self._unwritten_port_bytes)
        info = {
            "runtime_class": self._RUNTIME_CLASS,
            # The mode of the program, which says which of the limits below
            # are in force: the input log and the size of a checkpoint in a
            # durable program, the inbound queue in a non-durable one
            "durability": DURABILITY_DURABLE if self._durable else DURABILITY_NON_DURABLE,
            "started_at": self._started_at,
            "heartbeat_interval_secs": self.HEARTBEAT_INTERVAL_SECS,
            "limits": {
                "input_log_max_bytes": self.INPUT_LOG_MAX_BYTES,
                "out_backlog_max_bytes": self.OUT_BACKLOG_MAX_BYTES,
                "out_backlog_fail_bytes": self.OUT_BACKLOG_FAIL_BYTES,
                "gil_switch_interval_secs": self.GIL_SWITCH_INTERVAL_SECS,
                "inbound_queue_max_bytes": self.INBOUND_QUEUE_MAX_BYTES,
            },
            **self._get_node_info_extra(),
            "updated_at": time.time(),
            "out_backlog_bytes": out_backlog_bytes,
            "checkpoints_skipped_since": self._checkpoints_skipped_since,
        }
        path = self._get_node_info_path()
        # Atomic (temp file + rename), like a checkpoint
        tmp_path = f"{path}.tmp"
        with open(tmp_path, "w") as f:
            json.dump(info, f)
        os.replace(tmp_path, path)

    def _report_node_info(self):
        """Takes nothing; returns nothing. Writes the node info file, when
        the threads start and at every tick of the heartbeat thread; one
        that cannot be written leaves a warning in the log."""
        # A node info file only reports: one that cannot be written is not a
        # reason to stop the node, which goes on while its file goes stale
        try:
            self._write_node_info()
        except OSError as exc:
            self.log.warning("cannot write the node info file: %r", exc)

    def _join_threads(self, deadline, close):
        """
        Takes the `deadline` of the stop and whether to send CLOSE
        (`close`); returns nothing. Stops the observation thread, then the
        threads of _PortWorker, then the heartbeat thread, all by the same
        `deadline`, and closes the input log.
        """
        self._heartbeat_stop.set()
        self._observe_stop.set()
        self._observe_wake.set()
        _join_until(self._observe_thread, deadline)
        super()._join_threads(deadline, close)
        _join_until(self._heartbeat_thread, deadline)
        if self._input_log is not None:
            self._input_log.close()

    def _wake_run(self):
        """Takes nothing; returns nothing. Wakes run() by setting the event
        of a stop request that run() waits on."""
        self._stop_requested.set()

    # -- observation of the outside world --

    def _observes(self):
        """Takes nothing; returns True when the class redefines observe()."""
        return type(self).observe is not FBPProcess.observe

    def _get_observe_port(self):
        """Takes nothing; returns the name under which inject() brings what
        the node observes to process_data, or None if it has none. A
        subclass may decide it from its ports."""
        return self.OBSERVE_PORT

    def _observe_loop(self):
        """Takes nothing; returns once the node stops. Calls observe() every
        OBSERVE_INTERVAL_SECS, or sooner when observe_now() asks for it."""
        while not self._observe_stop.is_set():
            self.observe()
            self._observe_wake.wait(self.OBSERVE_INTERVAL_SECS)
            self._observe_wake.clear()
        self.log.debug("observation thread stopped")

    def observe_now(self):
        """Takes nothing; returns nothing. Makes observe() run now, and not at
        the end of its interval."""
        self._observe_wake.set()

    def inject(self, payload):
        """
        Takes `payload`, something that observe() saw; returns once the message
        is recorded (in a durable program) or queued (in a non-durable one).
        Brings `payload` into the node as a message: process_data() receives it
        with OBSERVE_PORT as its `port_name`. In a durable program the message
        is recorded like any other, so that a replay after a crash receives it
        again without looking at the world again. Raises RuntimeError when
        called from process_data(), since an input made by processing would be
        made again by every replay, or when the class has no OBSERVE_PORT; and
        ValueError when `payload` holds NaN or an infinity, which JSON does not
        have.
        """
        # Writes it to the input log and queues it for the brain thread, as
        # a reader thread does with what it reads from a fifo, in the same
        # order across every port (see _on_arrivals). Returning once it is
        # logged means that whatever observe() records afterwards (that it
        # reported something, for example) never gets ahead of what the
        # node has logged.
        if self._handler_thread == threading.get_ident():
            raise RuntimeError(
                f"{type(self).__name__}: inject() brings in what observe() sees; "
                "process_data() sends with send_data()"
            )
        port = self._get_observe_port()
        if port is None:
            raise RuntimeError(
                f"{type(self).__name__}: inject() needs OBSERVE_PORT, the name under which "
                "what the node observes reaches process_data"
            )
        line = encode_data(payload)
        self._on_arrivals(port, [(decode_envelope(line), line)])

    def _is_closed_at_start(self, tag):
        """Takes the tag of an input port; returns True when the port was
        already closed when the threads started."""
        return tag in self._closed_at_start_ports

    def _drops_after_close(self, tag):
        """Takes the tag of an input port; returns True when its reader drops
        what follows a CLOSE: every port but a control port."""
        # Several writers feed a control port in turn: what one sends after
        # another said CLOSE must be heard.
        return tag not in self.CONTROL_PORTS

    def _get_port_types(self, tag):
        """Takes the tag of an input port; returns the envelope types that
        the port carries: INTERACT on a control port, DATA and BARRIER on
        any other."""
        # A control port carries only commands; a business port, and an
        # external one (whose source may write the marker of a round),
        # messages and markers.
        if tag in self.CONTROL_PORTS:
            return (TYPE_INTERACT,)
        return (TYPE_DATA, TYPE_BARRIER)

    def _on_arrival(self, tag, envelope, line):
        """Takes the tag of a port, an envelope and its line; returns
        nothing. Hands the envelope to _on_arrivals as a block of one."""
        self._on_arrivals(tag, [(envelope, line)])

    def _on_arrivals(self, tag, envelopes):
        """
        Takes the tag of a port and the (envelope, line) pairs of one block
        that its reader thread has taken from its fifo; returns nothing.
        Records the envelopes in the input log, all of them in one write
        (see _log_arrivals), and then queues them for the brain thread.
        Raises RuntimeError when an envelope arrives before the input log is
        open, ValueError on a gap in the sequence numbers or on a CLOSE that
        claims more than was accepted (after logging and queueing what came
        before), and what _log_arrivals raises.
        """
        # The lock keeps the positions in the log in the order in which the
        # brain thread gets the envelopes, across the reader threads of
        # every port
        with self._arrival_lock:
            if self._durable and self._input_log is None:
                raise RuntimeError(
                    f"{type(self).__name__}: an envelope arrived before the input log was opened"
                )
            accepted, close_checks, gap = self._filter_by_seq(tag, envelopes)
            self._wait_for_room_in_inbound_queue()
            positions = self._log_arrivals(tag, accepted)
            self._queue_arrivals(tag, accepted, positions)
            # A CLOSE is checked only now, after it is itself durably logged
            # and queued, unlike a DATA gap: nothing ever sends CLOSE a second
            # time, so losing it here to an early raise would leave this
            # port's writer looking unfinished forever, rather than reporting
            # one lost message and moving on.
            self._check_close_claims(tag, close_checks)
            if gap is not None:
                raise gap

    def _filter_by_seq(self, tag, envelopes):
        """
        Takes the tag of a port and the (envelope, line) pairs of a block;
        returns the pairs of `envelopes` to log, the (CLOSE, number accepted
        by then) pairs to check (see _check_close_claims), and the
        ValueError of a gap in the sequence numbers, or None: a DATA
        numbered above the next one, or a marker whose last_seq is above the
        last one accepted. After a gap the pairs to log are only those that
        came before it. Drops duplicates and advances the accepted numbers.
        """
        # In a non-durable program the numbers say nothing across a relaunch:
        # a relaunched writer numbers from 1 again, a relaunched reader has
        # no number to compare with, and the fifo that a Supervisor held
        # through a crash of both hands the reader the end of the old
        # numbering and then the start of the new one, all of it good data
        # in order. Within one pair of incarnations a fifo loses nothing. So
        # nothing is compared: not a DATA, not a marker, not a CLOSE.
        if not self._durable:
            return list(envelopes), [], None
        accepted_envelopes = []
        close_checks = []
        for envelope, line in envelopes:
            # A DATA with no number (from a source outside the program, or a
            # writer that is a plain _PortWorker) is outside the numbering, and
            # BARRIER and INTERACT carry none.
            if envelope.type == TYPE_DATA and envelope.seq is not None:
                last = self._accepted_seq.get(tag, 0)
                # Not above the last one accepted: a duplicate that a replay
                # of the writer sent again, dropped before it is logged, so
                # that it is never processed twice.
                if envelope.seq <= last:
                    self.log.debug(
                        "reader for %r dropped a duplicate: seq %s is not above %s "
                        "already accepted",
                        tag,
                        envelope.seq,
                        last,
                    )
                    continue
                # Over the next one: a message this channel will never see,
                # never silent. What came before it is logged, as it would be
                # one by one, and the caller raises.
                if envelope.seq > last + 1:
                    gap = ValueError(
                        f"{type(self).__name__}: gap in the sequence numbers on {tag!r}: "
                        f"expected {last + 1}, got {envelope.seq}, "
                        f"missing {_format_missing_numbers(last + 1, envelope.seq - 1)}"
                    )
                    return accepted_envelopes, close_checks, gap
                self._accepted_seq[tag] = envelope.seq
            # A marker says what its writer had sent when it captured its
            # state, all of it ahead of the marker on the channel: more than
            # was accepted is a loss that no later DATA may reveal, the last
            # messages of a channel that goes quiet. Refused as a DATA after
            # a gap, before it is logged, so that the round never closes on
            # a cut that lacks them.
            if envelope.type == TYPE_BARRIER:
                claimed = envelope.payload.get("last_seq")
                last = self._accepted_seq.get(tag, 0)
                if claimed is not None and claimed > last:
                    gap = ValueError(
                        f"{type(self).__name__}: gap in the sequence numbers on {tag!r}: "
                        f"the marker of round {envelope.payload['epoch']} follows "
                        f"{claimed} messages, but only {last} arrived, "
                        f"missing {_format_missing_numbers(last + 1, claimed)}"
                    )
                    return accepted_envelopes, close_checks, gap
            if envelope.type == TYPE_CLOSE:
                close_checks.append((envelope, self._accepted_seq.get(tag, 0)))
            accepted_envelopes.append((envelope, line))
        return accepted_envelopes, close_checks, None

    def _log_arrivals(self, tag, accepted):
        """
        Takes the tag of a port and the (envelope, line) pairs `accepted`;
        returns their positions in the input log, after writing them there
        in one write. Raises LogCapReached at the size cap of the log, after
        queueing the envelopes logged before it, and OSError when the write
        fails (RuntimeError on every write after it), with none of them
        queued.
        """
        # The records are in the file before the brain thread can see them.
        # An exception here ends the reader thread, which is how the
        # heartbeat notices
        # In a non-durable program nothing is written: the positions come
        # from a counter of this incarnation, so that the brain thread and
        # a launcher node still see each envelope numbered in its order
        if not self._durable:
            positions = list(range(self._queued_pos + 1, self._queued_pos + 1 + len(accepted)))
            self._queued_pos += len(accepted)
            return positions
        # Every envelope of the block goes in one write, so that none of them
        # waits in memory for the others to be logged: what a reader has taken
        # from its fifo and not yet logged is lost if the process dies (see the
        # Contract's limits). A write cut short by the death of the process
        # leaves the records it wrote whole and a torn tail, which recovery
        # ignores.
        try:
            return self._input_log.append_many([(tag, line) for _, line in accepted])
        except LogCapReached as exc:
            self._queue_arrivals(tag, accepted, exc.positions)
            skipped_since = self._checkpoints_skipped_since
            if skipped_since is None:
                raise
            # Rounds do close here, but none has written a checkpoint
            # for a while, so nothing has been pruned: the real cause is
            # a reader of this node that is not keeping up.
            raise LogCapReached(
                f"{exc}; the cause here: no checkpoint has been "
                f"written since epoch {skipped_since}, because the outbound backlog "
                f"is over OUT_BACKLOG_MAX_BYTES ({self.OUT_BACKLOG_MAX_BYTES}): a "
                "reader of this node is not keeping up with it",
                exc.positions,
            ) from None

    def _queue_arrivals(self, tag, accepted, positions):
        """Takes the tag of a port, the (envelope, line) pairs `accepted`
        and the `positions` given to them; returns nothing. Queues for the
        brain thread the envelopes that were given `positions`, in a
        non-durable program counting the size of each line."""
        for pos, (envelope, line) in zip(positions, accepted):
            # The size is counted by position, which the brain thread takes
            # off the count when it dequeues the envelope
            if not self._durable:
                self._inbound_bytes += len(line)
                self._inbound_sizes[pos] = len(line)
            self._inbound_queue.put((pos, tag, envelope.type, envelope.payload, envelope.seq))

    def _wait_for_room_in_inbound_queue(self):
        """
        Takes nothing; returns once the lines on the inbound queue weigh
        less than INBOUND_QUEUE_MAX_BYTES, at once in a durable program, or
        once the node is stopping. Called under _arrival_lock.
        """
        # In a durable program the cap of the input log bounds what the node
        # has read and not yet processed
        if self._durable:
            return
        # Waiting keeps that bounded here: the fifo of the waiting reader
        # fills, and then the backlog of its writer
        warned = False
        while self._inbound_bytes >= self.INBOUND_QUEUE_MAX_BYTES and not self._stopping.is_set():
            if not warned:
                self.log.warning(
                    "the inbound queue holds %d bytes, over INBOUND_QUEUE_MAX_BYTES (%d): "
                    "waiting for the brain thread to catch up",
                    self._inbound_bytes,
                    self.INBOUND_QUEUE_MAX_BYTES,
                )
                warned = True
            self._inbound_room.wait(self._INBOUND_POLL_SECS)

    def _check_close_claims(self, tag, close_checks):
        """Takes the tag of a port and its (CLOSE, number accepted by then)
        pairs; returns nothing. Raises ValueError if a CLOSE claims to have
        sent more than was accepted."""
        for envelope, accepted in close_checks:
            claimed = envelope.payload.get("last_seq")
            if claimed is not None and claimed > accepted:
                raise ValueError(
                    f"{type(self).__name__}: {tag!r} closed for good after sending up "
                    f"to {claimed}, but only {accepted} was ever accepted here, "
                    f"missing {_format_missing_numbers(accepted + 1, claimed)}"
                )

    def _brain_loop(self):
        """Takes nothing; returns once it dequeues the stop. Processes each
        queued envelope in order: a DATA through process_data(), a BARRIER,
        an INTERACT or a CLOSE through the round logic."""
        while True:
            queued = self._inbound_queue.get()
            if queued is _STOP:
                break
            pos, port_name, envelope_type, payload, seq = queued
            if not self._durable:
                # Room for the readers that wait on the bound of the queue
                with self._inbound_room:
                    self._inbound_bytes -= self._inbound_sizes.pop(pos, 0)
                    self._inbound_room.notify_all()
            self._current_pos = pos
            if envelope_type == TYPE_DATA:
                if seq is not None:
                    self._last_seq[port_name] = seq
                if self._round is not None and port_name in self._round.pending:
                    # A barrier round is open and this port's marker for
                    # it hasn't arrived yet: this DATA was sent before
                    # its sender's own snapshot and arrives after this
                    # node's, so it is in transit at the cut and part of
                    # the round's channel state. Only a copy is recorded
                    # here (taken now, so that process_data() cannot
                    # alter it through the packet it is handed): the
                    # message itself is still processed right below,
                    # like any other and in arrival order.
                    self._round.capture.channel_state[port_name].append(
                        copy.deepcopy(payload)
                    )
                self._run_process_data(port_name, payload)
            elif envelope_type == TYPE_BARRIER:
                self._on_barrier(port_name, payload)
            elif envelope_type == TYPE_INTERACT:
                self._on_interact(payload)
            elif envelope_type == TYPE_CLOSE:
                self._on_close(port_name)
        self.log.debug("brain thread stopped")

    def _run_process_data(self, port_name, packet):
        """
        Takes the name of a port and a packet; returns nothing. Calls
        process_data() for that message, on the calling thread, and marks
        that thread as the one that may send while the call lasts (see
        send_data).
        """
        # Both the brain thread and the thread that replays the input log go
        # through here
        self._handler_thread = threading.get_ident()
        try:
            self.process_data(port_name, packet)
        finally:
            self._handler_thread = None

    def sleep(self, seconds):
        """
        Takes a number of `seconds`; returns once they have passed. Waits, from
        process_data(), to set the pace of a node that emits on its own through
        a self-loop. It does not wait while the node replays its input log
        after a crash, where the pace would only delay the recovery, and it
        returns early once the node is told to stop. Use it instead of
        time.sleep(): it changes only when the next step comes, never the node
        state or what is sent.
        """
        if self._replaying:
            return
        self._stop_requested.wait(seconds)

    # -- the notice --

    def set_notice(self, text, level="info"):
        """
        Takes the `text` of a notice and its `level`; returns nothing. Leaves a
        notice for whoever watches the program, such as that the configuration
        file of the node is missing. A node has at most one notice, and a new
        one replaces the one it had. `level` is "info" or "warning"; a text
        longer than NOTICE_MAX_CHARS is cut, with a warning in the log. It may
        be called from any hook and any thread. The notice is not part of the
        node state, and each incarnation of the node starts without one, so a
        notice that follows from the node state is set again in
        restore_node_state(). A notice that cannot be written leaves a warning
        in the log and does not stop the node. debasher_inspect_resident shows
        it, and the web interface marks the node that has one. Raises
        ValueError for a `level` other than "info" or "warning".
        """
        # It goes to the notice file of the node. While the node replays its
        # input log only the last request counts, applied once the replay
        # ends.
        if level not in self.NOTICE_LEVELS:
            raise ValueError(
                f"{type(self).__name__}: the level of a notice is one of {list(self.NOTICE_LEVELS)}, "
                f"not {level!r}"
            )
        text = str(text)
        if len(text) > self.NOTICE_MAX_CHARS:
            self.log.warning(
                "the text of a notice has %d characters, cut at NOTICE_MAX_CHARS (%d)",
                len(text),
                self.NOTICE_MAX_CHARS,
            )
            text = text[: self.NOTICE_MAX_CHARS]
        self._request_notice({"level": level, "text": text})

    def clear_notice(self):
        """Takes nothing; returns nothing. Takes away the notice of the node,
        if it has one (see set_notice)."""
        self._request_notice(None)

    def _request_notice(self, notice):
        """Takes a notice, or None to take it away; returns nothing. Writes
        the notice file, or, while the input log replays, keeps the request
        for the end of the replay."""
        with self._notice_lock:
            if self._replaying:
                self._replayed_notice = notice
                return
            self._write_notice(notice)

    def _apply_replayed_notice(self):
        """Takes nothing; returns nothing. Applies the last notice request of
        the replay that just ended, if it made any."""
        # Only the last request counts: a long replay costs one write
        with self._notice_lock:
            notice, self._replayed_notice = self._replayed_notice, _NO_NOTICE_REQUEST
            if notice is not _NO_NOTICE_REQUEST:
                self._write_notice(notice)

    def _get_notice_path(self):
        """Takes nothing; returns the path of the notice file in the
        directory of this process."""
        return self._get_execdir_entry("notice")

    def _write_notice(self, notice):
        """
        Takes a notice, or None; returns nothing. Makes the notice file hold
        `notice`, or removes the file for None, unless the file already
        does. A file that cannot be written leaves a warning in the log.
        Called with _notice_lock held.
        """
        if notice == self._notice:
            return
        path = self._get_notice_path()
        # A file that cannot be written is not a reason to stop the node: a
        # notice only reports. The copy in memory then stays as it was, so
        # asking for this notice again tries the write again
        try:
            if notice is None:
                self._remove_if_present(path)
            else:
                os.makedirs(self._get_execdir(), exist_ok=True)
                # Atomic (temp file + rename), like the node info file
                tmp_path = f"{path}.tmp"
                with open(tmp_path, "w") as f:
                    json.dump({**notice, "set_at": time.time()}, f)
                os.replace(tmp_path, path)
        except OSError as exc:
            self.log.warning("cannot write the notice file: %r", exc)
            return
        self._notice = notice

    @staticmethod
    def _remove_if_present(path):
        """Takes a path; returns nothing. Removes the file at `path`, if
        there is one. Raises OSError when the file cannot be removed."""
        try:
            os.remove(path)
        except FileNotFoundError:
            pass

    def _find_wiring_problem(self):
        """
        Takes nothing; returns what the ports of the node lack for its class
        to do its work, as a text, or None. A class of the runtime library
        that relies on a port by the name it gives it (DirectoryWatcher,
        ProgramLauncher) redefines it.
        """
        return None

    def _remove_notice_file(self):
        """Takes nothing; returns nothing. Removes the notice file and
        forgets the notice; a file that cannot be removed leaves a warning
        in the log."""
        with self._notice_lock:
            try:
                self._remove_if_present(self._get_notice_path())
            except OSError as exc:
                self.log.warning("cannot remove the notice file: %r", exc)
            self._notice = None

    def send_data(self, tag, payload):
        """
        Takes an output port `tag` and a `payload`, any value that JSON can
        serialize; returns nothing. Sends `payload` on the port `tag`. Raises
        ValueError when `payload` holds NaN or an infinity, which JSON does not
        have (a float result that can be one is sent as None or as a string),
        and when `tag` is not one of its output ports. A node acts only in
        reaction to what it receives, so it may be called only from
        process_data(), and raises RuntimeError anywhere else. It also raises
        RuntimeError when the message alone is larger than
        OUT_BACKLOG_FAIL_BYTES, and when what the node has not yet written into
        its FIFOs would go over that limit; while the node replays its input
        log, it waits for room instead in that second case. When it raises,
        nothing is sent.
        """
        # The message is numbered with this channel's next sequence number
        # (see _out_seq). "Only from process_data()"
        # means on the thread that is running it: the brain thread, or the
        # thread that called run() while it replays the input log. That
        # keeps the messages a node sends, and the state it captures, in the
        # order in which it processed what it received, which is what a
        # replay reproduces: restored from the same checkpoint, it renumbers
        # what it sends again exactly the same way.
        if self._handler_thread != threading.get_ident():
            raise RuntimeError(
                f"{type(self).__name__}: send_data() called outside process_data(), "
                "or from a thread other than the one running it: a node sends only "
                "in reaction to a message that it receives"
            )
        if tag not in self._outbound_queues:
            raise ValueError(
                f"{type(self).__name__}: send_data() on {tag!r}, which is not one of "
                f"its output ports: {sorted(self._outbound_queues)}"
            )
        seq = self._out_seq.get(tag, 0) + 1
        line = encode_data(payload, seq=seq)
        # A message that would never fit raises at once, live and in a
        # replay, rather than wait for the backlog to drain: the node fails
        # either way, and no relaunch gets past this message.
        if len(line) > self.OUT_BACKLOG_FAIL_BYTES:
            raise RuntimeError(
                f"{type(self).__name__}: a message of {len(line)} bytes on {tag!r} is larger "
                f"than OUT_BACKLOG_FAIL_BYTES ({self.OUT_BACKLOG_FAIL_BYTES} bytes), so it "
                "never fits in the outbound backlog: raise the limit (out_backlog_fail_mb) "
                "or send smaller messages"
            )
        if self._replaying:
            self._wait_for_room_in_backlog(len(line))
        with self._out_backlog_lock:
            if self._unwritten_bytes + len(line) > self.OUT_BACKLOG_FAIL_BYTES:
                # The limit is one for all the ports together, so the port
                # that fills the backlog, the one whose reader is not reading,
                # need not be the port of this message.
                fullest, fullest_bytes = max(
                    self._unwritten_port_bytes.items(), key=lambda item: item[1]
                )
                raise RuntimeError(
                    f"{type(self).__name__}: the outbound backlog would go over "
                    f"OUT_BACKLOG_FAIL_BYTES ({self.OUT_BACKLOG_FAIL_BYTES} bytes) with this "
                    f"message on {tag!r}; the port that holds the most not yet written "
                    f"is {fullest!r}, with {fullest_bytes} bytes: its reader is not "
                    "reading (it was stopped, is down or stuck, or is slower than this "
                    "node)"
                )
            self._add_to_out_backlog(tag, seq, line)
        self._out_seq[tag] = seq
        self._outbound_queues[tag].put(line)

    def _wait_for_room_in_backlog(self, size):
        """
        Takes the `size` in bytes of a message, no larger than
        OUT_BACKLOG_FAIL_BYTES; returns once the message fits in the
        outbound backlog under that limit, or once the node is told to stop.
        """
        # The replay runs on the main thread before run() waits for a stop,
        # so a stop signal is looked at here too
        while not (self._stop_requested.is_set() or self._stop_signaled):
            with self._out_backlog_lock:
                if self._unwritten_bytes + size <= self.OUT_BACKLOG_FAIL_BYTES:
                    return
            if not self._replay_wait_warned:
                self._replay_wait_warned = True
                self.log.warning(
                    "the replay of the input log waits for room in the outbound backlog, "
                    "over OUT_BACKLOG_FAIL_BYTES (%d bytes): a reader of this node is not "
                    "keeping up with it",
                    self.OUT_BACKLOG_FAIL_BYTES,
                )
            self._stop_requested.wait(self._BACKLOG_POLL_SECS)

    def _on_written(self, tag, line):
        """
        Takes the tag of an output port and a `line` that its writer thread
        has finished writing; returns nothing. Takes the line out of the
        outbound backlog when it is the numbered DATA line that send_data is
        still waiting to see written; a BARRIER, an INTERACT or a CLOSE line
        changes nothing.
        """
        # A crash from here on no longer loses the line, since it already
        # reached the fifo (see the Contract's limits on that)
        with self._out_backlog_lock:
            backlog = self._unwritten.get(tag)
            # The line awaited is always the oldest one queued for `tag`,
            # since a queue is FIFO and _unwritten is only ever appended to
            # in that same order
            if backlog and backlog[0][1] == line:
                backlog.pop(0)
                self._unwritten_bytes -= len(line)
                self._unwritten_port_bytes[tag] -= len(line)

    def _add_to_out_backlog(self, tag, seq, line):
        """Takes the tag of an output port, a sequence number and its DATA
        line; returns nothing. Appends the line to the outbound backlog of
        `tag`, keeping its sizes up to date. The caller holds
        _out_backlog_lock."""
        self._unwritten.setdefault(tag, []).append((seq, line))
        self._unwritten_bytes += len(line)
        self._unwritten_port_bytes[tag] = self._unwritten_port_bytes.get(tag, 0) + len(line)

    def _get_close_payload(self, tag):
        """
        Takes the tag of an output port; returns the `last_seq` that its
        CLOSE carries: `_out_seq[tag]`, 0 if this port never sent anything.
        """
        # By the time a writer thread is about to send CLOSE, the brain
        # thread has already stopped, so nothing can bump this again and
        # reading it here needs no lock
        return self._out_seq.get(tag, 0)

    def _restore_out_backlog(self, out_backlog):
        """
        Takes the outbound backlog of a checkpoint, {tag: [{"seq":,
        "payload":}, ...]}; returns nothing. Queues again, with their
        original numbers, the DATA that a round's capture found still
        unwritten (see _snapshot_out_backlog): what send_data had already
        numbered before the crash but the writer thread had not yet gotten
        to.
        """
        # Bypasses send_data itself: its numbering has already happened, and
        # this does not run from inside process_data()
        for tag, entries in out_backlog.items():
            for entry in entries:
                seq = entry["seq"]
                line = encode_data(entry["payload"], seq=seq)
                with self._out_backlog_lock:
                    self._add_to_out_backlog(tag, seq, line)
                self._outbound_queues[tag].put(line)

    def _snapshot_out_backlog(self):
        """
        Takes nothing; returns a copy of the outbound backlog for the
        capture of a round (see _open_round): {tag: [{"seq":, "payload":},
        ...]}, with a port that has nothing unwritten left out.
        """
        # Each payload is decoded fresh from its line rather than kept as the
        # line itself, so the checkpoint holds plain values, not escaped JSON
        # text
        with self._out_backlog_lock:
            return {
                tag: [{"seq": seq, "payload": decode_envelope(line).payload} for seq, line in entries]
                for tag, entries in self._unwritten.items()
                if entries
            }

    def _heartbeat_loop(self):
        """Takes nothing; returns once the node stops. At every
        HEARTBEAT_INTERVAL_SECS, while no thread has died, sends a heartbeat
        to the Supervisor, if there is one, and writes the node info file."""
        # The first heartbeat goes out one interval after the threads start,
        # not at once: a heartbeat resets the relaunch budget of the node at
        # the Supervisor, so it has to show that the node has run for a
        # while, not only that it started. A node whose reader fails on
        # the first live message after every relaunch (a gap in the sequence
        # numbers that no relaunch can fill) must use up its budget.
        # A thread that dies ends the process (see _run_guarded), so a
        # heartbeat only says that the process runs, which is what the
        # Supervisor cannot tell from its PID alone: a node suspended, kept
        # off the CPU or inside a call that keeps the GIL sends none. A
        # Supervisor is optional (SUPERVISOR_PORT is None if there is
        # none). None goes out once a thread has died,
        # while run() stops the others: it would reset the count of
        # relaunches of a node that dies again after every relaunch.
        while not self._heartbeat_stop.wait(self.HEARTBEAT_INTERVAL_SECS):
            self.log.debug("heartbeat tick")
            if self._thread_error is not None:
                continue
            if self.SUPERVISOR_PORT is not None:
                self._send_interact(self.SUPERVISOR_PORT, "heartbeat")
            self._report_node_info()
        self.log.debug("heartbeat thread stopped")

    def _on_barrier(self, port_name, payload):
        """
        Takes the port of a marker and its payload; returns nothing. The
        marker settles its port in the round it belongs to, and the round
        closes once no port is pending. A marker of another round opens that
        round, if _may_round_open allows it, replacing the round that is
        open; otherwise it is ignored.
        """
        epoch = payload["epoch"]
        halt = payload["halt"]

        # A non-durable node takes part in no round: it has nothing to
        # checkpoint, and it forwards no marker, so the round goes no further
        if not self._durable:
            self.log.warning(
                "ignoring the marker of round %s on port %r: a non-durable program has no rounds",
                epoch,
                port_name,
            )
            return

        if self._round is not None and epoch == self._round.epoch:
            self._round.pending.discard(port_name)
        elif self._may_round_open(
            epoch, halt, f"the marker of round {epoch} on port {port_name!r}"
        ):
            self._switch_to_round(epoch, halt, arrived_port=port_name)
        else:
            return

        if not self._round.pending:
            self._close_round()

    def _may_round_open(self, epoch, halt, what):
        """
        Takes the `epoch` of a round other than the open one, whether it is
        a halt, and `what` brought it; returns True when the round may open,
        replacing the open round if there is one. When the answer is no, the
        reason is logged, `what` naming what brought the round.
        """
        # Rounds do not overlap on a node: a newer round replaces an older
        # one (see _abandon_round), unless the older one is a halt and the
        # newer one is not, since a halt is never given up for a snapshot. A
        # round older than the open one, or one that this node has closed or
        # abandoned, is stale
        if self._round is None:
            if epoch <= self._last_epoch:
                self.log.warning("ignoring %s: that round is over", what)
                return False
        elif epoch < self._round.epoch:
            self.log.warning("ignoring %s: round %s replaced it", what, self._round.epoch)
            return False
        elif self._round.halt and not halt:
            self.log.warning("ignoring %s: the halt of round %s is open", what, self._round.epoch)
            return False
        return True

    def _switch_to_round(self, epoch, halt, arrived_port):
        """Takes an `epoch`, whether its round is a halt and the port of the
        marker that opens it, or None; returns nothing. Abandons the open
        round, if any, and opens the round of `epoch`."""
        if self._round is not None:
            self._abandon_round(replaced_by=epoch)
        self._open_round(epoch, halt, arrived_port)

    def _on_close(self, port_name):
        """
        Takes the input port whose writer has finished for good; returns
        nothing. Marks the port closed, except a control port, which a CLOSE
        leaves as it was. If a round is open and the port was still pending,
        the port stops being so, and the round closes if it was the last
        one.
        """
        # No marker will ever come from the port. What was already recorded
        # for the port stays in the round's channel state; ports that are
        # closed when a round opens are left out of it altogether (see
        # _open_round)
        if port_name in self.CONTROL_PORTS:
            self.log.debug("the writer of control port %r said CLOSE, which changes nothing", port_name)
            return
        self._closed_ports.add(port_name)
        self.log.debug("port %r was closed by its writer", port_name)
        if self._round is not None and port_name in self._round.pending:
            self._round.pending.discard(port_name)
            if not self._round.pending:
                self._close_round()

    def _on_interact(self, payload):
        """Takes the payload of an INTERACT; returns nothing. Hands a
        start_snapshot or a shutdown to _on_trigger, and ignores, with a
        warning, any other command or an epoch that is not an integer."""
        command = payload["command"]
        if command in ("start_snapshot", "shutdown"):
            args = payload.get("args")
            epoch = args.get("epoch") if isinstance(args, dict) else None
            if epoch is not None and (not isinstance(epoch, int) or isinstance(epoch, bool)):
                self.log.warning("ignoring a trigger: its epoch %r is not an integer", epoch)
                return
            self._on_trigger(halt=command == "shutdown", epoch=epoch)
        else:
            # The command catalog is deliberately open-ended: an
            # unrecognized command is a forward-compatibility concern,
            # not a reason to abort an otherwise-healthy process.
            self.log.warning("ignoring unrecognized INTERACT command: %r", command)

    def _on_trigger(self, halt, epoch=None):
        """
        Takes whether a trigger is a shutdown (`halt`) and the `epoch` it
        carries, or None; returns nothing. Opens the round of `epoch`, or of
        a number of its own when the trigger carries none (see
        _get_own_round_epoch), replacing the open round when the rules of
        rounds allow it, and closes it at once when no port is pending.
        Ignores the trigger once the node has halted, and in a non-durable
        program.
        """
        if not self._durable:
            self.log.warning(
                "ignoring a %s trigger: a non-durable program has no rounds",
                "shutdown" if halt else "start_snapshot",
            )
            return
        if self._halted.is_set():
            self.log.warning("ignoring a trigger: this node has already halted")
            return

        if epoch is None:
            epoch = self._get_own_round_epoch(halt)
            if epoch is None:
                return
        elif self._round is not None and epoch == self._round.epoch:
            # In a cycle, the marker of another initiator can get here before
            # the trigger of the same round.
            self.log.warning("ignoring the trigger of round %s: that round is already open", epoch)
            return
        # A numbered trigger was numbered outside the node, the same for every
        # initiator it reaches, so it follows the rule of a marker: ignoring a
        # newer one would leave this initiator alone on an older round while
        # the others open the new one.
        elif not self._may_round_open(epoch, halt, f"the trigger of round {epoch}"):
            return

        self._switch_to_round(epoch, halt, arrived_port=None)
        if not self._round.pending:
            self._close_round()

    def _get_own_round_epoch(self, halt):
        """
        Takes whether the trigger is a shutdown (`halt`, which does not
        change the answer); returns the epoch
        of the round that a trigger without an epoch starts, the one after
        the last this node closed, abandoned or has open, or None, with a
        warning, if the trigger is to be ignored because a halt is open.
        """
        if self._round is None:
            return self._last_epoch + 1
        # A halt is never given up, and a second one adds nothing
        if self._round.halt:
            self.log.warning("ignoring a trigger: the halt of round %s is open", self._round.epoch)
            return None
        # The trigger replaces an open snapshot, so that an initiator whose
        # marker was lost, and whose round would otherwise stay open for
        # ever, gets out of it at its next trigger; the number has to be
        # above the open one for the nodes that have that round open to
        # replace it too
        return self._round.epoch + 1

    def _open_round(self, epoch, halt, arrived_port):
        """
        Takes an `epoch`, whether its round is a halt, and `arrived_port`,
        the port of the marker that opens the round, or None; returns
        nothing. Opens the round of `epoch` at this node: captures the node
        state and the bookkeeping, forwards the marker, and waits for the
        pending ports (never `arrived_port`).
        """
        # The node state is copied: it is taken now and written when the round
        # closes, and process_data goes on changing the objects of the node in
        # between, which the hook may have returned as they are.
        capture = _Checkpoint(
            epoch=epoch,
            node_state=copy.deepcopy(self.capture_node_state()),
            capture_pos=self._current_pos,
            closed_ports=frozenset(self._closed_ports),
            out_seq=dict(self._out_seq),
            last_seq=dict(self._last_seq),
            out_backlog=self._snapshot_out_backlog(),
        )
        for out_port in self.OUTPUT_PORTS:
            # The supervisor channel never sees a BARRIER: it doesn't
            # take part in the barrier protocol, only in INTERACT.
            if out_port == self.SUPERVISOR_PORT:
                continue
            # What the capture counts as sent on the port, all of it queued
            # before the marker, so that the reader can tell whether it
            # accepted every message of the cut
            self._send_barrier(out_port, epoch, halt=halt, last_seq=capture.out_seq.get(out_port, 0))

        # A control port carries no markers, a port fed only from outside the
        # program carries none either (unless its source knows the protocol,
        # in which case _on_barrier accepts it like any other), and a port
        # whose writer has finished sends no more, so the round does not
        # wait for any of the three. The brain thread's own set decides, in
        # the order of the input log: a CLOSE that the reader threads have
        # already logged but that comes after this envelope does not count yet.
        pending = set(self.INPUT_PORTS) - set(self.CONTROL_PORTS) - set(self.EXTERNAL_PORTS)
        pending.discard(arrived_port)
        pending -= self._closed_ports
        capture.channel_state = {port: [] for port in pending}
        self._round = _Round(halt=halt, pending=pending, capture=capture)

    def _abandon_round(self, replaced_by):
        """
        Takes the epoch of the round that `replaced_by` the open one;
        returns nothing. Drops the round in progress, with a warning: what
        it had captured is discarded and no checkpoint is written for its
        epoch, which this node will not use again.
        """
        # The markers that the round already sent stay sent; the nodes
        # downstream drop the round the same way when the newer marker
        # reaches them
        self.log.warning(
            "abandoning round %s: round %s reached this node while it was open",
            self._round.epoch,
            replaced_by,
        )
        self._last_epoch = max(self._last_epoch, self._round.epoch)
        self._round = None

    def _close_round(self):
        """Takes nothing; returns nothing. Closes the open round and hands
        what it captured to _on_epoch_closed."""
        closed = self._round
        self._last_epoch = max(self._last_epoch, closed.epoch)
        self._round = None
        self._on_epoch_closed(closed.capture, closed.halt)

    def _on_epoch_closed(self, checkpoint, halt):
        """
        Takes the _Checkpoint of a closed round and whether the round was a
        halt; returns nothing. Writes the checkpoint and tells the
        Supervisor; on a halt, also sets _halted and writes the halted
        marker.
        """
        epoch = checkpoint.epoch
        path = self._save_checkpoint(checkpoint)
        if path is None:
            # Over OUT_BACKLOG_MAX_BYTES: _save_checkpoint already warned and
            # wrote nothing. The round still closed as far as the rest of the
            # program is concerned (its markers were sent when it opened);
            # only this node's own persistence of it falls back to whatever
            # its previous checkpoint was, plus a longer replay later.
            if self._checkpoints_skipped_since is None:
                self._checkpoints_skipped_since = epoch
        else:
            self._checkpoints_skipped_since = None
            self.log.info("checkpoint saved for epoch %s at %s", epoch, path)
            if self.SUPERVISOR_PORT is not None:
                self._send_interact(
                    self.SUPERVISOR_PORT, "checkpoint_saved", {"epoch": epoch, "path": path}
                )

        if halt:
            # A halt round closing has no effect of its own: this node keeps
            # running, exactly like after any other round (see run()).
            # _halted keeps a trigger from opening another round (see
            # _on_trigger); the marker of a peer still opens one, which
            # rewrites the halted marker if it is a halt too. Actually
            # stopping is up to whoever sends this process a SIGTERM later.
            self._halted.set()
            self._write_halted_marker(epoch)
            self.log.info(
                "epoch %s closed with halt=True, no trigger will open another round; "
                "waiting for an external stop signal",
                epoch,
            )

    def _get_checkpoints_dir(self):
        """Takes nothing; returns the path of the checkpoints directory in
        the directory of this process."""
        return self._get_execdir_entry("checkpoints")

    def _get_halted_marker_path(self):
        """Takes nothing; returns the path of the halted marker in the
        directory of this process."""
        return self._get_execdir_entry("halted")

    def _write_halted_marker(self, epoch):
        """
        Takes the `epoch` of a halt round that closed; returns nothing.
        Writes the halted marker, whose content is the epoch: an external
        tool notices there, with no other knowledge of this node's state,
        that this incarnation closed a halt round. The marker is never
        cleared: nothing here ever reads it back.
        """
        # The epoch lets a tool that recorded the epoch on disk before it
        # triggered a round tell this apart from a marker left over from an
        # earlier halt this node has since been resumed from
        os.makedirs(self._get_execdir(), exist_ok=True)
        path = self._get_halted_marker_path()
        # Atomic (temp file + rename), same as a checkpoint; unlike one, it
        # is not schema-versioned or pruned, since only its latest content
        # is ever meaningful
        tmp_path = f"{path}.tmp"
        with open(tmp_path, "w") as f:
            f.write(str(epoch))
        os.replace(tmp_path, path)

    def _save_checkpoint(self, checkpoint):
        """
        Takes a _Checkpoint; returns the path of the checkpoint file
        written, and prunes the old ones. Returns None, with a warning and
        nothing written, when the outbound backlog that the checkpoint would
        carry is over OUT_BACKLOG_MAX_BYTES. Raises OSError when the file
        cannot be written, and RuntimeError when the pruning cannot read the
        oldest kept checkpoint (see _prune_input_log).
        """
        # Skipping rather than writing a checkpoint whose own file could grow
        # without bound: whatever checkpoint this node had before stays the
        # latest one on disk, and its own replay of the input log, next time
        # it starts, only grows longer, never wrong
        epoch = checkpoint.epoch
        backlog_bytes = sum(
            len(json.dumps(entry))
            for entries in checkpoint.out_backlog.values()
            for entry in entries
        )
        if backlog_bytes > self.OUT_BACKLOG_MAX_BYTES:
            self.log.warning(
                "epoch %s: the outbound backlog is %d bytes, over OUT_BACKLOG_MAX_BYTES "
                "(%d); not writing this checkpoint, the previous one plus a longer "
                "replay will cover it",
                epoch,
                backlog_bytes,
                self.OUT_BACKLOG_MAX_BYTES,
            )
            return None

        checkpoints_dir = self._get_checkpoints_dir()
        os.makedirs(checkpoints_dir, exist_ok=True)

        final_path = os.path.join(checkpoints_dir, f"{epoch}.json")
        tmp_path = f"{final_path}.tmp"
        with open(tmp_path, "w") as f:
            json.dump(checkpoint.to_dict(self.CHECKPOINT_SCHEMA_VERSION), f)
        os.replace(tmp_path, final_path)

        self._prune_old_checkpoints(checkpoints_dir)

        return final_path

    def _prune_old_checkpoints(self, checkpoints_dir):
        """Takes the checkpoints directory; returns nothing. Deletes all but
        the CHECKPOINT_RETENTION newest checkpoints, and the segments of the
        input log that the kept ones do not need. Raises what
        _prune_input_log raises."""
        epochs =sorted(_list_checkpoint_epochs(checkpoints_dir), reverse=True)
        for old_epoch in epochs[self.CHECKPOINT_RETENTION :]:
            os.remove(os.path.join(checkpoints_dir, f"{old_epoch}.json"))

        self._prune_input_log(checkpoints_dir, epochs[: self.CHECKPOINT_RETENTION])

    # -- input log --
    #
    # The log lives in this process's own directory and is written by its own
    # reader threads as envelopes arrive, never by the neighbor that sent them:
    # the process that ever needs to replay it is the one relaunched after a
    # crash, itself, so there is no reason for it to live anywhere else. See
    # _InputLog for the format.

    def _open_input_log(self, capture_pos):
        """
        Takes `capture_pos`, the position that the restored checkpoint
        reflects (0 if there is none); returns nothing. Opens the input log
        and recovers what earlier incarnations left in it. Raises ValueError
        if the log does not reach `capture_pos` (see _InputLog.recover).
        """
        # The log of a node with a checkpoint always reaches its capture_pos:
        # the envelope at that position was logged before the brain thread saw
        # it, recover deletes only a segment with no complete record, and
        # pruning never deletes the last segment. One that does not was lost or
        # cut, and starting from the checkpoint would silently lose what the
        # node processed after it.
        # Pruning deletes only segments that are closed, so the cap has to
        # hold several of them: a segment larger than the cap would never
        # close, and nothing would ever be pruned however many rounds close.
        log = _InputLog(
            self._get_execdir_entry("log"),
            self.INPUT_LOG_MAX_BYTES,
            min(self.INPUT_LOG_SEGMENT_BYTES, self.INPUT_LOG_MAX_BYTES // 4),
        )
        log.recover(must_reach=capture_pos)
        self._input_log = log

    def _replay_input_log(self, capture_pos):
        """
        Takes the `capture_pos` of the restored checkpoint; returns nothing.
        Runs process_data() again on every DATA record of the input log
        above `capture_pos`, in log order, and restores the closed ports and
        the counters of sequence numbers to what they were before the crash.
        Raises ValueError on a DATA on a port already closed, or if the log
        cannot be trusted (see _InputLog.replay).
        """
        # The log order is the order in which the brain thread processed the
        # records. The replay reads from disk only
        replayed = 0
        self._replaying = True
        try:
            for record in self._input_log.replay(capture_pos):
                # A writer that died ends the process (see run()), and the
                # rest of the replay would be lost with it
                if self._thread_error is not None:
                    break
                if record.envelope.type == TYPE_CLOSE:
                    # It only closes its port; a control port is never closed.
                    if record.port not in self.CONTROL_PORTS:
                        self._closed_ports.add(record.port)
                    continue
                # A BARRIER or an INTERACT acted on a round, which is not node
                # state: a round that closed after the checkpoint is over for
                # the program, and one open at the crash is lost with it (see
                # the Contract's limits).
                if record.envelope.type != TYPE_DATA:
                    continue
                # Nothing is logged after a CLOSE, so this means that the log
                # or the checkpoint is corrupt.
                if record.port in self._closed_ports:
                    raise ValueError(
                        f"{type(self).__name__}: the input log holds a DATA record at position "
                        f"{record.pos} on port {record.port!r}, which had already received CLOSE; "
                        "nothing is logged after a CLOSE, so the log or the checkpoint is corrupt"
                    )
                self._current_pos = record.pos
                # Records reach the log in accepted order (_on_arrivals,
                # _filter_by_seq), so a plain overwrite restores the counters.
                if record.envelope.seq is not None:
                    self._last_seq[record.port] = record.envelope.seq
                    self._accepted_seq[record.port] = record.envelope.seq
                self._run_process_data(record.port, record.envelope.payload)
                replayed += 1
        finally:
            self._replaying = False
        self._apply_replayed_notice()
        if replayed:
            self.log.info(
                "replayed %d records of the input log after position %s", replayed, capture_pos
            )
        if self._closed_ports:
            self.log.info("input ports closed by their writers: %s", sorted(self._closed_ports))

    def _prune_input_log(self, checkpoints_dir, kept_epochs):
        """
        Takes the checkpoints directory and the epochs of the kept
        checkpoints; returns nothing. Deletes the segments of the input log
        that no kept checkpoint needs: those whose records all lie at or
        below the capture_pos of the oldest kept checkpoint. Without an open
        log there is nothing to prune. Raises RuntimeError, before deleting
        anything, if that checkpoint cannot be read.
        """
        if self._input_log is None or not kept_epochs:
            return
        # Read from the file, not kept in memory: the node would otherwise
        # have to keep the positions of its kept checkpoints in step with the
        # files that hold them, for a value needed once per round.
        path = os.path.join(checkpoints_dir, f"{min(kept_epochs)}.json")
        try:
            with open(path) as f:
                capture_pos = json.load(f)["capture_pos"]
        except (OSError, ValueError, KeyError) as exc:
            raise RuntimeError(
                f"{type(self).__name__}: cannot read {path} to learn how far the input log "
                f"can be pruned: {exc!r}"
            ) from exc
        with self._arrival_lock:
            self._input_log.prune(capture_pos)

    # -- subclass extension points --

    def process_data(self, port_name, packet):
        """
        Takes the input port `port_name` (or OBSERVE_PORT, for what observe()
        brings in) and the message `packet` received on it; returns nothing.
        Processes the message. `packet` is the value that the sender gave to
        send_data(), or that observe() gave to inject(), already decoded from
        JSON. It is the only place from which the node sends, with send_data().
        In a durable program it must be deterministic: given the same node
        state and the same messages, it makes the same new state and sends the
        same messages, since a replay after a crash calls it again for every
        message received since the latest checkpoint. It must not then depend
        on the time, on randomness or on reads from outside the program, and
        whatever it does outside its FIFOs (writing a file, calling a service)
        may be done more than once. In a non-durable program nothing is
        replayed, and none of this is required. An exception that it raises
        ends the node with an error; in a durable program the replay at the
        relaunch calls it again on the same message: drop, with a warning, a
        message that the node cannot use, rather than raise.
        """
        raise NotImplementedError

    def capture_node_state(self):
        """
        Takes nothing; returns the node state: everything that process_data()
        keeps from one message to the next, as a value that JSON can serialize.
        It is called when a round opens, and what it returns is saved in a
        checkpoint of the node. The runtime copies it at once, so it may return
        the objects of the node themselves. Never called in a non-durable
        program, which a node need not write it for.
        """
        raise NotImplementedError

    def restore_node_state(self, node_state):
        """
        Takes `node_state`, what capture_node_state() returned; returns
        nothing. Sets the node state from `node_state` when the node starts
        from a checkpoint. It must rebuild the state exactly. It is not called
        when the node starts with no checkpoint, so the constructor sets the
        initial state, and never in a non-durable program, which a node need
        not write it for. It cannot send.
        """
        raise NotImplementedError

    def initialize_runtime(self):
        """
        Takes nothing; returns nothing. Opens what the node uses and is not
        part of its state, such as a connection or an open file, before it
        processes any message. It is called at every start of the node, after
        restore_node_state(). It cannot send.
        """
        raise NotImplementedError

    def observe(self):
        """
        Optional. Takes nothing; returns nothing. Looks at the outside world (a
        directory, a queue, the batch runs of a launcher node) and brings what
        it sees into the node with inject(). It runs on a thread of its own,
        every OBSERVE_INTERVAL_SECS or when observe_now() is called, only while
        the node is running, never while it replays its input log. What it sees
        is different every time, so it cannot happen in process_data(): it
        enters as an input, which a replay receives again. After a crash,
        observe() may bring in again what it had already brought in, so
        process_data() keeps in the node state what it has acted on, and drops
        a repetition; in a non-durable program that memory is lost with the
        crash, and what is still there to observe is brought in again. If
        observe() raises, the node ends with an error, as a node that crashed
        does, and a Supervisor relaunches it: raise only for a failure that a
        relaunch mends, such as a stalled connection.
        """
