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
import signal
import subprocess
import threading
import time

from debasher_runtime_envelope import TYPE_CLOSE, TYPE_INTERACT
from debasher_runtime_transport import _PortWorker, _STOP, _join_until


#####################
# Supervisor        #
#####################
#
# A class of its own, distinct from FBPProcess: it does not take part in
# the barrier protocol as a business node, so it shares only
# _PortWorker's generic thread-per-port plumbing, none of FBPProcess's
# barrier/checkpoint/input-log logic. Watches a fixed set of nodes
# (NODE_PORTS) for heartbeat/checkpoint_saved INTERACT traffic, detects
# failure (heartbeat timeout, or a dead PID as a faster, certain
# shortcut; a live PID is never, by itself, evidence of health),
# relaunches a downed node up to a bounded number of times, and can
# trigger snapshot/shutdown on one or more configured initiators,
# including an escalation to a hard kill of the whole program if a
# permanently failed node leaves part of the graph unreachable by an
# ordinary ordered shutdown.

# Tag for the (optional) external manual-trigger input port in the
# shared inbound queue, distinct from any real node name in NODE_PORTS
# by construction (Python identifiers can't contain spaces).
_MANUAL_TRIGGER_TAG = "manual trigger"

# The directory of the output directory of a program where the engine
# creates every fifo (DEBASHER_FIFOS_DIRNAME in the engine).
_FIFOS_DIRNAME = "__fifos__"

# The flag that tells a Supervisor not to hold the fifos of the business
# channels (see Supervisor._open_held_fifos).
_NO_HOLD_FIFOS_FLAG = "no-hold-fifos"


class Supervisor(_PortWorker):
    """
    The optional process of a resident program, at most one, that watches
    its nodes. Every node sends it heartbeats; when they stop, or the
    process of a node is gone, the Supervisor relaunches the node, and it
    gives up on a node that keeps failing, stopping the rest of the program
    in order. It relays to the initiators the triggers that start a
    snapshot or a shutdown, written into its manual trigger port from
    outside the program. It also holds open the FIFO of every channel
    between two nodes, so that what a FIFO holds outlives the crash of both
    of them, unless the process is given the flag `-no-hold-fifos`.

    A module declares it with an empty subclass,
    `class Sup(Supervisor): pass`, and runs it with the line
    `Sup().run()`. The engine gives it its ports, like those of a node.
    It keeps no state: a Supervisor relaunched by hand
    starts afresh.
    """

    # Its ports are NODE_PORTS = {node: option_name} (one entry per
    # supervised node's heartbeat channel), where node is either a string
    # (the name of a process with one task) or a (process_name, task_idx)
    # tuple (one task of a process with several), INITIATOR_PORTS (a list of
    # output option names, one per initiator to send start_snapshot/shutdown
    # to) and MANUAL_TRIGGER_PORT (a single input option name for an
    # external manual trigger, relayed to every initiator port with an
    # epoch added to it, see _stamp_epoch). A Supervisor run by the engine takes
    # them from the options of its module (see
    # _PortWorker._take_ports_from_engine); one built without the engine,
    # as the unit tests build them, declares them in the class attributes
    # below.
    #
    # It also holds open the fifo of every business channel of the program,
    # HOLD_FIFOS, through a read end that it never reads (see
    # _open_held_fifos), so that what a fifo holds outlives the crash of both
    # nodes of its channel, unless it is given the flag -no-hold-fifos, which
    # its module may offer as an option of the command line of the program.

    NODE_PORTS = {}
    INITIATOR_PORTS = []
    MANUAL_TRIGGER_PORT = None
    # The fifos of the business channels, those without a tag between two
    # nodes: the engine gives them relative to the fifo directory of the
    # program, as <owner process>/<fifo>; a Supervisor built without the
    # engine lists absolute paths.
    HOLD_FIFOS = []

    #: How long, in seconds, a node may go without sending a heartbeat
    #: before it is declared down. A program sets it with the computational
    #: specification `heartbeat_timeout_s` of the Supervisor.
    HEARTBEAT_TIMEOUT_SECS = 30
    #: How often, in seconds, the Supervisor checks the heartbeats.
    HEARTBEAT_CHECK_INTERVAL_SECS = 5
    #: How many of the last lines of the scheduler output of a node the
    #: Supervisor copies into its own log before it relaunches the node.
    NODE_OUTPUT_TAIL_LINES = 20
    # The startup deadline: how long a node has, from each launch, to send
    # its first heartbeat, which comes only after it has restored its
    # checkpoint, run initialize_runtime() and replayed its input log.
    # NODE_STARTUP_TIMEOUT_SECS = {node: seconds} gives it for a node, and
    # STARTUP_TIMEOUT_SECS for the others; never shorter than
    # HEARTBEAT_TIMEOUT_SECS, which is also what it is when neither says.
    #: How long, in seconds, a node has, from each launch, to send its first
    #: heartbeat, which comes once it has restored its checkpoint and replayed
    #: its input log; never shorter than HEARTBEAT_TIMEOUT_SECS. A program
    #: sets it with the computational specification `startup_timeout_s`, of
    #: the Supervisor for every node, or of a node for that node.
    STARTUP_TIMEOUT_SECS = None
    NODE_STARTUP_TIMEOUT_SECS = {}
    # The computational specifications that set HEARTBEAT_TIMEOUT_SECS and
    # STARTUP_TIMEOUT_SECS for the Supervisor of a program (see
    # _PortWorker._apply_comp_specs). The engine takes the startup_timeout_s
    # of each node from its own specifications, into
    # NODE_STARTUP_TIMEOUT_SECS (see _PORT_FIELDS).
    _COMP_SPEC_ATTRS = {
        "heartbeat_timeout_s": ("HEARTBEAT_TIMEOUT_SECS", 1),
        "startup_timeout_s": ("STARTUP_TIMEOUT_SECS", 1),
    }
    #: How many times in a row a node is relaunched without sending a
    #: heartbeat before the Supervisor gives up on it.
    MAX_RELAUNCH_ATTEMPTS = 3
    #: How long, in seconds, the stop of the program that follows giving up
    #: on a node may take before the program is killed.
    FORCE_STOP_TIMEOUT_SECS = 60

    # The field of DEBASHER_PROCESS_PORTS that gives each of the class
    # attributes above that name ports (see
    # _PortWorker._take_ports_from_engine).
    _PORT_FIELDS = {
        "nodes": "NODE_PORTS",
        "initiators": "INITIATOR_PORTS",
        "manual_trigger": "MANUAL_TRIGGER_PORT",
        "startup": "NODE_STARTUP_TIMEOUT_SECS",
        "hold": "HOLD_FIFOS",
    }

    _OWN_FLAGS = (_NO_HOLD_FIFOS_FLAG,)

    def __init__(self, argv=None, opts=None):
        super().__init__(argv, opts)

        if self.opts.get(_NO_HOLD_FIFOS_FLAG):
            if self.HOLD_FIFOS:
                self.log.warning(
                    "not holding the fifos of the %d business channels (-%s): what a "
                    "fifo holds is lost if both nodes of its channel are down at once",
                    len(self.HOLD_FIFOS),
                    _NO_HOLD_FIFOS_FLAG,
                )
            self.HOLD_FIFOS = []

        self._lock = threading.Lock()
        # Every time kept here to measure silence is on the monotonic clock,
        # never the wall clock: a wall clock that jumps forward (an NTP
        # correction, a machine coming back from suspend) would make every
        # node look silent at once.
        now = time.monotonic()
        # Seeded to "now", not 0: a node that simply hasn't had time yet
        # to send its first heartbeat must not be declared down before its
        # startup deadline has genuinely elapsed.
        self._last_heartbeat = {node: now for node in self.NODE_PORTS}
        self._relaunch_attempts = {node: 0 for node in self.NODE_PORTS}
        # The nodes launched and not heard from since: their silence is
        # measured against their startup deadline (see _get_silence_limit).
        self._starting = set(self.NODE_PORTS)
        self._down = set()
        self._done = set()
        self._given_up = set()
        # Set while an escalation runs (see on_node_permanently_failed): it
        # suspends failure detection and keeps run() from ending. At most
        # one runs, since no node is declared down meanwhile.
        self._escalating = threading.Event()
        # What the .id of each node held when it was last declared down: until
        # the relaunch replaces it, the .id names the dead incarnation (see
        # _check_node)
        self._id_when_down = {}
        # The epoch put on the last trigger relayed (see _stamp_epoch).
        self._last_stamped_epoch = -1
        # The read end of every fifo of HOLD_FIFOS, by path (see
        # _open_held_fifos).
        self._held_fds = {}

        self._checker_thread = None
        self._checker_stop = threading.Event()
        # What run() waits on: set once every node is resolved (done, or
        # given up on) and no escalation runs, by run() itself on a stop
        # signal (see _wait_for_stop), and by _wake_run when a thread of its
        # own dies, which run() tells apart by _thread_error (and a death
        # that comes with a stop signal from the stop itself). Not acted
        # on by the checker thread itself, which would deadlock joining its
        # own thread from inside stop_threads().
        self._all_resolved = threading.Event()

    def _parse_port_field(self, attribute, items):
        """
        Takes the name of a port attribute, `attribute`, and the items of its
        field in DEBASHER_PROCESS_PORTS (see
        _PortWorker._take_ports_from_engine); returns the value of the
        attribute: for NODE_PORTS and NODE_STARTUP_TIMEOUT_SECS, a dict by
        node; for MANUAL_TRIGGER_PORT, a single port or None; for
        INITIATOR_PORTS and HOLD_FIFOS, the list of items. Raises ValueError
        when a startup timeout is not a number.
        """
        # NODE_PORTS items are `<node>=<option>`, NODE_STARTUP_TIMEOUT_SECS
        # items `<node>=<seconds>`, where a node is a process name or, for a
        # task of an array, `<process>:<idx>`
        if attribute in ("NODE_PORTS", "NODE_STARTUP_TIMEOUT_SECS"):
            by_node = {}
            for item in items:
                label, _, value = item.rpartition("=")
                if attribute == "NODE_STARTUP_TIMEOUT_SECS":
                    value = float(value)
                by_node[self._parse_node_name(label)] = value
            return by_node
        if attribute == "MANUAL_TRIGGER_PORT":
            return items[0] if items else None
        return items

    @staticmethod
    def _parse_node_name(label):
        """Takes the name of a node in DEBASHER_PROCESS_PORTS, `label`: a
        process name, or `<process>:<idx>` for a task of an array; returns
        the node, the process name or a (process_name, task_idx) tuple."""
        process_name, sep, task_idx = label.rpartition(":")
        if sep and task_idx.isdigit():
            return (process_name, int(task_idx))
        return label

    def _check_declared_ports(self):
        """Takes nothing; returns nothing. Raises ValueError when a key of
        NODE_PORTS is not a node, or when the option of a declared port is
        not among the options of the process."""
        self._check_node_names()
        super()._check_declared_ports()

    def _check_node_names(self):
        """Takes nothing; returns nothing. Raises ValueError when a key of
        NODE_PORTS is neither a process name (str) nor a (process_name,
        task_idx) tuple with a natural task_idx."""
        for node in self.NODE_PORTS:
            if isinstance(node, str):
                continue
            is_task = (
                isinstance(node, tuple)
                and len(node) == 2
                and isinstance(node[0], str)
                and isinstance(node[1], int)
                and not isinstance(node[1], bool)
                and node[1] >= 0
            )
            if not is_task:
                raise ValueError(
                    f"{type(self).__name__}: NODE_PORTS key {node!r} must be a process "
                    "name (str) or a (process_name, task_idx) tuple with a natural "
                    "task_idx"
                )

    def _get_input_ports(self):
        """Takes nothing; returns the input ports, a dict {tag: option_name}:
        the heartbeat port of every node, tagged by the node, and the manual
        trigger port, if any."""
        ports = dict(self.NODE_PORTS)
        if self.MANUAL_TRIGGER_PORT is not None:
            ports[_MANUAL_TRIGGER_TAG] = self.MANUAL_TRIGGER_PORT
        return ports

    def _get_output_ports(self):
        """Takes nothing; returns the output ports, a dict {tag: option_name}:
        one per port of INITIATOR_PORTS, tagged by its own name."""
        return {port: port for port in self.INITIATOR_PORTS}

    # -- startup sequence --

    def run(self):
        """
        Takes nothing; returns nothing. Starts fresh, with no state of its
        own to restore, holds the fifos of the business channels (see
        _open_held_fifos) before it can relaunch any node, and runs until
        every supervised node is resolved (cleanly done, or given up on
        after exhausting its relaunch budget) and no shutdown escalation is
        still in flight, or until told to stop by signal (see
        _on_stop_signal).
        """
        # Only the main thread may install a handler, and a run() driven on
        # another thread, as by the tests, has no SIGTERM to catch.
        # debasher_stop_resident, when it finds a Supervisor, stops it first,
        # before touching any node it watches, precisely so that the
        # Supervisor cannot relaunch a node out from under it
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGTERM, self._on_stop_signal)

        # The held fifos are opened here, by _open_fifos, before the checker
        # thread that relaunches nodes starts
        self.start_threads()
        self._wait_for_stop(self._all_resolved)
        # Nothing supervises the Supervisor, so it must not live on without
        # a thread of its own, deaf to the heartbeats or blind to the nodes
        # that go down: the run fails, unless it was being stopped anyway.
        if self._thread_error is not None and not self._is_dead_thread_part_of_stop():
            self._stop_after_dead_thread()
        # No CLOSE on the initiator ports: the stop of a Supervisor is no end
        # for good, since another one, of a resumed program, writes into the
        # same ports.
        self.stop_threads(close=False)

    def start_threads(self):
        """Takes nothing; returns nothing. Opens the fifos and starts the
        threads of every process (see _PortWorker.start_threads), then the
        checker thread."""
        super().start_threads()
        self._checker_thread = self._start_guarded_thread("checker", self._check_loop)

    def _join_threads(self, deadline, close):
        """Takes a deadline and `close` (see _PortWorker._join_threads);
        returns nothing. Stops and waits for the threads of every process and
        the checker thread until `deadline`, then closes the held fifos."""
        self._checker_stop.set()
        super()._join_threads(deadline, close)
        _join_until(self._checker_thread, deadline)
        self._close_held_fifos()

    # -- the fifos of the business channels --

    def _get_held_fifo_paths(self):
        """Takes nothing; returns the paths of HOLD_FIFOS, a relative one
        resolved against the fifo directory of the program."""
        paths = []
        for name in self.HOLD_FIFOS:
            if not os.path.isabs(name):
                name = os.path.join(self._get_program_outdir(), _FIFOS_DIRNAME, name)
            paths.append(name)
        return paths

    def _count_fds_needed(self):
        """Takes nothing; returns how many descriptors this process needs
        open at once: those of its ports (see _PortWorker._count_fds_needed)
        and one per held fifo."""
        return super()._count_fds_needed() + len(self.HOLD_FIFOS)

    def _open_fifos(self):
        """
        Takes nothing; returns nothing. Opens the fifos of the ports of this
        Supervisor (see _PortWorker._open_fifos), then holds those of the
        business channels (see _open_held_fifos).
        """
        # Opening a port never blocks, so the order only has to put the held
        # fifos before the checker thread, which start_threads starts after
        # this; the limit of descriptors, raised by _PortWorker._open_fifos,
        # counts them too (see _count_fds_needed)
        super()._open_fifos()
        self._open_held_fifos()

    def _open_held_fifos(self):
        """
        Takes nothing; returns nothing. Opens a read end of every fifo of
        HOLD_FIFOS that is not open yet, without blocking, and never reads
        from it. Raises FileNotFoundError for a fifo that is missing.
        """
        for path in self._get_held_fifo_paths():
            if path not in self._held_fds:
                self._held_fds[path] = os.open(path, os.O_RDONLY | os.O_NONBLOCK)

    def _close_held_fifos(self):
        """Takes nothing; returns nothing. Closes the read end of every held
        fifo, ignoring a failure to close one."""
        for fd in self._held_fds.values():
            try:
                os.close(fd)
            except OSError:
                pass
        self._held_fds.clear()

    # -- brain loop: heartbeat/checkpoint_saved from nodes, manual trigger --

    def _wake_run(self):
        """Takes nothing; returns nothing. Wakes run() by setting the event
        it waits on."""
        self._all_resolved.set()

    def _brain_loop(self):
        """Takes nothing; returns nothing. The body of the brain thread (see
        _dispatch_loop)."""
        self._dispatch_loop()

    def _get_port_types(self, tag):
        """Takes an input port `tag`; returns the envelope types it carries
        besides HELLO and CLOSE: INTERACT only."""
        # Every channel of a Supervisor, a node's heartbeat or the manual
        # trigger, carries only commands.
        return (TYPE_INTERACT,)

    def _dispatch_loop(self):
        """Takes nothing; returns nothing. Hands every INTERACT of the inbound
        queue to _on_manual_trigger or _on_node_interact, by its port, and
        ignores a CLOSE, until the queue yields _STOP."""
        while True:
            queued = self._inbound_queue.get()
            if queued is _STOP:
                break
            tag, envelope_type, payload = queued
            if envelope_type == TYPE_CLOSE:
                self.log.debug("%r closed its channel", tag)
                continue

            if tag == _MANUAL_TRIGGER_TAG:
                self._on_manual_trigger(payload)
            else:
                self._on_node_interact(tag, payload)
        self.log.debug("brain thread stopped")

    def _on_manual_trigger(self, payload):
        """Takes the payload of an INTERACT from the manual trigger port;
        returns nothing. Relays its command, its args stamped with an epoch,
        to every port of INITIATOR_PORTS, or drops it with a warning in a
        non-durable program."""
        # A relay: Supervisor does not validate or interpret `command`,
        # matching the deliberately open-ended INTERACT catalog
        # convention used everywhere else in this design; the real safety
        # net is the initiator's own _on_interact, one hop further down
        # (unrecognized command logged and ignored, never aborts). The one
        # thing it adds is the epoch, the same for every initiator, which
        # a command that does not start a round simply never reads: every
        # initiator then opens a round with the same number, so a node that
        # the rounds of several initiators reach waits for markers of one
        # epoch, not of several.
        command = payload["command"]
        # The nodes of a non-durable program take part in no round and would
        # ignore the trigger one by one: it is dropped here, once, with the
        # reason in the log of the Supervisor
        if not self._durable:
            self.log.warning(
                "dropping a %r trigger from the manual trigger port: a non-durable program has no rounds",
                command,
            )
            return
        args = self._stamp_epoch(payload.get("args"))
        for port in self.INITIATOR_PORTS:
            self._send_interact(port, command, args)

    def _stamp_epoch(self, args):
        """
        Takes the args of a trigger, `args`, or None for none; returns them
        with an "epoch" added (a new dict, {} standing for None), or as they
        are when they already have one or are not a JSON object.
        """
        if args is None:
            args = {}
        # An epoch already there is that of whoever wrote the trigger, who
        # numbered it; args that are not an object have nowhere to put one
        if not isinstance(args, dict) or "epoch" in args:
            return args
        # The time in milliseconds needs no state to survive a relaunch of
        # this Supervisor and stays above the epochs that initiators number
        # themselves (the last one plus one); the max keeps it strictly
        # increasing when two triggers fall on the same millisecond
        epoch = max(time.time_ns() // 1_000_000, self._last_stamped_epoch + 1)
        self._last_stamped_epoch = epoch
        return {**args, "epoch": epoch}

    def _on_node_interact(self, node_name, payload):
        """Takes a node, `node_name`, and the payload of an INTERACT it sent;
        returns nothing. Records a heartbeat, logs a saved checkpoint and
        ignores any other command with a warning."""
        command = payload["command"]
        if command == "heartbeat":
            self._on_heartbeat(node_name)
        elif command == "checkpoint_saved":
            self.log.info("node %r saved a checkpoint: %s", node_name, payload.get("args"))
        else:
            self.log.warning(
                "ignoring unrecognized INTERACT command from node %r: %r", node_name, command
            )

    def _on_heartbeat(self, node_name):
        """Takes a node, `node_name`; returns nothing. Records its heartbeat
        now, takes it out of the down and starting nodes and resets its
        relaunch attempts."""
        with self._lock:
            self._last_heartbeat[node_name] = time.monotonic()
            self._down.discard(node_name)
            self._starting.discard(node_name)
            # A real heartbeat is proof of actual recovery (unlike a
            # merely-live PID, see _is_node_pid_alive). This is what
            # distinguishes a node crash-looping right after every
            # relaunch (never reaches here, budget keeps draining) from
            # one that fails rarely over a long run and always recovers.
            self._relaunch_attempts[node_name] = 0

    # -- failure detection --

    def _check_loop(self):
        """Takes nothing; returns nothing. The body of the checker thread:
        checks every node each HEARTBEAT_CHECK_INTERVAL_SECS until told to
        stop."""
        last_tick = time.monotonic()
        while not self._checker_stop.wait(self.HEARTBEAT_CHECK_INTERVAL_SECS):
            now = time.monotonic()
            self._credit_own_stall(now - last_tick)
            last_tick = now
            self._check_once()

    def _credit_own_stall(self, since_last_tick):
        """
        Takes the time since the previous tick of the checker thread,
        `since_last_tick`; returns nothing. When the tick came more than one
        HEARTBEAT_CHECK_INTERVAL_SECS late, moves the last heartbeat of every
        node forward by as much as the tick was late, and logs a warning.
        """
        # A tick that late means that this Supervisor itself did not run for
        # that long (starved of CPU, stopped, paused): the heartbeats that the
        # nodes sent meanwhile may still be waiting, unread, in its fifos, and
        # the checker may well run before the threads that read them
        stall = since_last_tick - self.HEARTBEAT_CHECK_INTERVAL_SECS
        if stall <= self.HEARTBEAT_CHECK_INTERVAL_SECS:
            return
        # So that time is not counted against any node. A node whose process
        # is gone is still declared down at once (see _is_node_pid_alive),
        # which does not depend on elapsed time
        with self._lock:
            for node_name in self._last_heartbeat:
                self._last_heartbeat[node_name] += stall
        self.log.warning(
            "this Supervisor did not run for %.1f s; that time is not counted "
            "against the heartbeats of any node",
            stall,
        )

    def _check_once(self):
        """Takes nothing; returns nothing. Checks every node once (see
        _check_node), then ends the run if every node is resolved."""
        for node_name in self.NODE_PORTS:
            self._check_node(node_name)
        self._end_run_if_all_resolved()

    def _check_node(self, node_name):
        """Takes a node, `node_name`; returns nothing. Marks it done when its
        .finished exists, else, unless an escalation runs, declares it down
        when its process is gone or it has been silent past its silence
        limit (see _get_silence_limit)."""
        with self._lock:
            if node_name in self._done or node_name in self._given_up:
                return

        # Checked unconditionally, every tick, regardless of "down"
        # status: cheap (one stat() call), and this is what lets a
        # node's clean completion be noticed within one
        # HEARTBEAT_CHECK_INTERVAL_SECS rather than waiting for a full
        # HEARTBEAT_TIMEOUT_SECS, and what keeps an intentional ordered
        # shutdown from ever looking like a crash.
        if self._resolve_if_finished(node_name):
            return

        with self._lock:
            # An escalation already in flight (on_node_permanently_failed,
            # via debasher_stop_resident) is itself asking every reachable
            # node to stop, gracefully, right now: declaring one of them
            # "down" here over a heartbeat gap that stopping naturally
            # produces would relaunch a node the escalation just told to
            # leave, racing its own graceful stop signal. Suspending
            # failure detection for every node, not just the ones the
            # escalation targets, is deliberate: a genuinely unrelated
            # failure during this window is left for the next tick once
            # the escalation itself has ended (gracefully, or by falling
            # back to debasher_stop, which ends the whole program anyway).
            if self._escalating.is_set():
                return
            already_down = node_name in self._down
            last_seen = self._last_heartbeat[node_name]
            silence_limit = self._get_silence_limit(node_name)
            id_when_down = self._id_when_down.get(node_name)
        if already_down:
            # Already declared down and (by default) already being
            # relaunched: declared again, and counted against
            # MAX_RELAUNCH_ATTEMPTS, once its startup deadline passes with no
            # heartbeat, or at once when its new incarnation has died. Its
            # PID counts only once the relaunch has written another .id:
            # until then the .id names the incarnation already declared down
            relaunched = self._read_node_id(node_name) not in (None, id_when_down)
            new_incarnation_died = relaunched and not self._is_node_pid_alive(node_name)
            if new_incarnation_died or time.monotonic() - last_seen > silence_limit:
                self._declare_down_unless_finished(node_name)
            return

        # A node whose process is gone, as one that crashes in its replay,
        # is declared down at once; only a live, silent node waits for its
        # silence limit
        if not self._is_node_pid_alive(node_name):
            self._declare_down_unless_finished(node_name)
            return

        if time.monotonic() - last_seen > silence_limit:
            self._declare_down_unless_finished(node_name)

    def _resolve_if_finished(self, node_name):
        """
        Takes a node, `node_name`; returns True when its .finished exists,
        after marking it done, False otherwise.
        """
        if not os.path.exists(self._get_node_filename(node_name, "finished")):
            return False
        with self._lock:
            self._done.add(node_name)
            self._down.discard(node_name)
        self.log.info("node %r finished cleanly", node_name)
        return True

    def _declare_down_unless_finished(self, node_name):
        """
        Takes a node, `node_name`; returns nothing. Declares the node down
        (again, if it already is), unless its .finished exists, in which case
        it marks the node done.
        """
        # The script of the task writes the .finished and then exits: both
        # may have happened since the look at the start of the tick, and a
        # node that ended cleanly is never relaunched
        if self._resolve_if_finished(node_name):
            return
        with self._lock:
            self._down.discard(node_name)
        self._declare_down(node_name)

    def _get_silence_limit(self, node_name):
        """
        Takes a node, `node_name`; returns how long the node may go without
        a heartbeat before it is declared down: HEARTBEAT_TIMEOUT_SECS, or
        its startup deadline while it has not sent one since it was launched
        (see STARTUP_TIMEOUT_SECS). Called with the lock held.
        """
        if node_name not in self._starting:
            return self.HEARTBEAT_TIMEOUT_SECS
        startup = self.NODE_STARTUP_TIMEOUT_SECS.get(node_name, self.STARTUP_TIMEOUT_SECS)
        return max(self.HEARTBEAT_TIMEOUT_SECS, startup or 0)

    def _declare_down(self, node_name):
        """Takes a node, `node_name`; returns nothing. Unless the node is
        already down, marks it down and counts a relaunch attempt, then calls
        on_node_down, or, past MAX_RELAUNCH_ATTEMPTS, gives up on the node and
        calls on_node_permanently_failed."""
        with self._lock:
            if node_name in self._down:
                return
            self._down.add(node_name)
            self._id_when_down[node_name] = self._read_node_id(node_name)
            self._starting.add(node_name)
            self._relaunch_attempts[node_name] += 1
            attempts = self._relaunch_attempts[node_name]
            # A fresh grace period starts now, the same reasoning as
            # __init__'s own seeding: the incarnation on_node_down is
            # about to start has its startup deadline to send its
            # first heartbeat before _check_node treats it as down
            # again, instead of being stuck "down" forever if it never
            # does.
            self._last_heartbeat[node_name] = time.monotonic()

        if attempts > self.MAX_RELAUNCH_ATTEMPTS:
            with self._lock:
                self._given_up.add(node_name)
            # The scheduler output of its last attempt, which no relaunch
            # follows to truncate it, holds the cause
            self.log.error(
                "node %r exceeded %s relaunch attempts, giving up; the cause is in "
                "its scheduler output: %s",
                node_name,
                self.MAX_RELAUNCH_ATTEMPTS,
                self._format_node_log_command(node_name),
            )
            self.on_node_permanently_failed(node_name)
        else:
            # The relaunch truncates the scheduler output of the node, where
            # the cause of the crash is, so its tail is kept here first
            tail = self._read_node_output_tail(node_name)
            if tail is None:
                self.log.warning(
                    "node %r is down (attempt %s/%s), relaunching",
                    node_name,
                    attempts,
                    self.MAX_RELAUNCH_ATTEMPTS,
                )
            else:
                self.log.warning(
                    "node %r is down (attempt %s/%s), relaunching; the last lines "
                    "of its scheduler output:\n%s",
                    node_name,
                    attempts,
                    self.MAX_RELAUNCH_ATTEMPTS,
                    tail,
                )
            self.on_node_down(node_name)

    def _end_run_if_all_resolved(self):
        """Takes nothing; returns nothing. Wakes run() to end when every node
        is resolved (done, or given up on) and no escalation runs."""
        with self._lock:
            resolved = len(self._done) + len(self._given_up) == len(self.NODE_PORTS)
            no_escalation_pending = not self._escalating.is_set()
        if resolved and no_escalation_pending:
            self._all_resolved.set()

    # -- paths shared with the engine's own conventions --

    def _get_program_exec_dir(self):
        """Takes nothing; returns the __exec__ directory of the program."""
        # DEBASHER_PROCESS_EXECDIR is this Supervisor's own
        # __exec__/<name>/ directory; every sibling node's own directory
        # hangs off the same __exec__ parent, one level up.
        return os.path.dirname(self._get_execdir())

    def _get_program_outdir(self):
        """Takes nothing; returns the output directory of the program."""
        # The output directory of the program, which debasher_stop -d and
        # the other tools take, is the parent of __exec__ (see
        # debasher::_get_prg_exec_dir_given_basedir:
        # <dirname>/__exec__/<processname>)
        return os.path.dirname(self._get_program_exec_dir())

    # A node is identified by a NODE_PORTS key that is either a plain
    # string (the name of a process with one task) or a (process_name,
    # task_idx) tuple (one task of a process with several).

    @staticmethod
    def _get_node_process_name(node):
        """Takes a node, `node`; returns the name of its process."""
        return node if isinstance(node, str) else node[0]

    @staticmethod
    def _get_node_task_idx(node):
        """Takes a node, `node`; returns its task index, or None for the node
        of a process with one task."""
        return None if isinstance(node, str) else node[1]

    def _format_node_for_stop_resident(self, node):
        """Takes a node, `node`; returns its name as the -x option of
        debasher_stop_resident takes it."""
        # How debasher_stop_resident's -x names a node: "<process>:<idx>"
        # for one task of a process with several, so that the other tasks
        # are still stopped, plain "<process>" otherwise.
        idx = self._get_node_task_idx(node)
        name = self._get_node_process_name(node)
        return name if idx is None else f"{name}:{idx}"

    def _get_node_exec_dir(self, node):
        """Takes a node, `node`; returns the exec directory of its process."""
        return os.path.join(self._get_program_exec_dir(), self._get_node_process_name(node))

    def _get_node_filename(self, node, extension):
        """
        Takes a node, `node`, and an `extension` ("id", "finished",
        "sched_out"); returns the path of the engine's file of the node with
        that extension: <execdir>/<process>_<idx>.<extension> for a task of a
        process with several tasks, <execdir>/<process>.<extension>
        otherwise.
        """
        # Same naming as the engine's own per-task files
        # (debasher::_get_array_taskid_filename,
        # debasher::_get_task_finished_filename)
        idx = self._get_node_task_idx(node)
        name = self._get_node_process_name(node)
        stem = name if idx is None else f"{name}_{idx}"
        return os.path.join(self._get_node_exec_dir(node), f"{stem}.{extension}")

    def _get_launch_process_command(self, node):
        """Takes a node, `node`; returns the command, a list of words, that
        launches the node with debasher_launch_process. Raises RuntimeError
        when DEBASHER_LIBEXECDIR is not set."""
        libexecdir = os.environ.get("DEBASHER_LIBEXECDIR")
        if not libexecdir:
            raise RuntimeError(
                f"{type(self).__name__}: DEBASHER_LIBEXECDIR is not set in the "
                "environment, cannot locate debasher_launch_process (only set by "
                "the engine's builtin scheduler when it launches a process)"
            )
        command = [
            os.path.join(libexecdir, "debasher_launch_process"),
            "-d",
            self._get_program_outdir(),
            "-p",
            self._get_node_process_name(node),
        ]
        idx = self._get_node_task_idx(node)
        if idx is not None:
            command += ["-t", str(idx)]
        return command

    def _read_node_output_tail(self, node_name):
        """
        Takes a node, `node_name`; returns the last NODE_OUTPUT_TAIL_LINES
        lines of its scheduler output, or None when it has none.
        """
        # Only the end of the file is read: a node may have written a lot
        path = self._get_node_filename(node_name, "sched_out")
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 64 * 1024))
                data = f.read()
        except FileNotFoundError:
            return None
        lines = data.decode("utf-8", errors="replace").splitlines()[-self.NODE_OUTPUT_TAIL_LINES:]
        return "\n".join(lines) if lines else None

    def _read_node_id(self, node_name):
        """
        Takes a node, `node_name`; returns what its .id holds, "<pid>@<start
        time>", or None when the .id does not exist.
        """
        try:
            with open(self._get_node_filename(node_name, "id")) as f:
                return f.read().strip()
        except FileNotFoundError:
            return None

    def _format_node_log_command(self, node):
        """Takes a node, `node`; returns the command, a string, that shows its
        scheduler output."""
        command = (
            f"debasher_get_sched_out -d {self._get_program_outdir()} "
            f"-p {self._get_node_process_name(node)}"
        )
        idx = self._get_node_task_idx(node)
        return command if idx is None else f"{command} -t {idx}"

    def _is_node_pid_alive(self, node_name):
        """
        Takes a node, `node_name`; returns False only when its .id holds a
        readable PID whose process is gone, True otherwise.
        """
        # The .id holds "<pid>@<start time>" (see
        # debasher::_builtin_sched_launch_id_info); only the PID is read
        try:
            with open(self._get_node_filename(node_name, "id")) as f:
                pid = int(f.read().strip().split("@", 1)[0])
        except (FileNotFoundError, ValueError):
            # Not launched yet, or an unreadable .id: no proof of death
            return True

        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            # The PID exists, owned by another user: a PID reused since
            return True
        # Alive, or a PID that another process got since: the heartbeat
        # still judges the node, a live PID is never taken for health
        return True

    def _drops_after_close(self, tag):
        """
        Takes an input port `tag`; returns False: a reader of a Supervisor
        delivers what follows a CLOSE.
        """
        # A node that wrote CLOSE (none of the engine does) may crash later or
        # be relaunched, and must still be heard; whether a node is done for
        # good is decided from its own .finished file (see _check_node), and
        # the manual trigger channel is written by an external actor that
        # opens, writes and closes per message
        return False

    # -- subclass extension points --

    def on_node_down(self, node_name):
        """
        Takes the node `node_name`, just declared down; returns nothing. By
        default relaunches the node exactly as the program first launched it,
        without waiting for the launch. A subclass may redefine it for a node
        that needs something else. Raises RuntimeError when
        DEBASHER_LIBEXECDIR is not set.
        """
        # Default: relaunch the node through debasher_launch_process, an
        # installed engine tool that calls the built-in scheduler's own
        # launch function (debasher_builtin_sched::_launch), so a relaunch
        # is identical to the original launch: it sets the per-launch
        # variables (which .id file to write, which task index) for the
        # process being launched and puts it in its own process group.
        # Merely re-executing the generated script instead would inherit
        # this Supervisor's own values of those variables, so the
        # relaunched node would write its PID into the Supervisor's .id
        # file, never its own. Overridable for a node that needs something
        # non-standard.
        #
        # A missing DEBASHER_LIBEXECDIR fails the Supervisor on purpose,
        # through its guarded checker thread: the engine always exports it,
        # so without it no node could ever be relaunched
        command = self._get_launch_process_command(node_name)
        # Non-blocking, so the checker thread keeps watching the other
        # nodes; a short-lived thread waits for the launcher itself (it
        # returns as soon as the relaunched process has written its PID
        # file, not when that process ends) to reap it and report a
        # failure to launch.
        #
        # stdout/stderr also go to DEVNULL, not just stdin: left alone,
        # Popen has them inherit this Supervisor's own (its .stdout file
        # and its log, see debasher::_execute_task), and the relaunch
        # command, and in turn the resident process it backgrounds, would
        # hold them open and write into them for as long as the relaunched
        # node keeps running, long after the Supervisor's own process has
        # exited.
        proc = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        threading.Thread(
            target=self._wait_for_launcher,
            args=(node_name, proc),
            name=f"launcher:{node_name}",
            daemon=True,
        ).start()

    def _wait_for_launcher(self, node_name, proc):
        """
        Takes a node, `node_name`, and `proc`, the process of
        debasher_launch_process that relaunches the node; returns nothing.
        Waits for `proc` and logs an error naming the node and the exit code
        if it failed.
        """
        # Waited for so that it does not stay a zombie; the tool ends once the
        # node has started, not when the node ends
        returncode = proc.wait()
        if returncode != 0:
            self.log.error(
                "launching node %r failed (debasher_launch_process exit code %s)",
                node_name,
                returncode,
            )

    def on_node_permanently_failed(self, node_name):
        """
        Takes the node `node_name`, given up on after MAX_RELAUNCH_ATTEMPTS
        relaunches; returns nothing, without waiting for the escalation. By
        default kills that node, if it still runs, and stops the rest of the
        program in order with debasher_stop_resident, which kills the whole
        program, this Supervisor included, if that takes longer than
        FORCE_STOP_TIMEOUT_SECS.
        """
        # On a thread of its own, so that the checker thread goes on seeing
        # the other nodes end meanwhile (see _escalate_shutdown)
        self._escalating.set()
        thread = threading.Thread(
            target=self._escalate_shutdown, args=(node_name,), name=f"escalate:{node_name}"
        )
        thread.start()

    def _get_stop_resident_command(self):
        """Takes nothing; returns the path of debasher_stop_resident. Raises
        RuntimeError when DEBASHER_BINDIR is not set."""
        # PATH need not hold the bin directory of the engine: the scheduler
        # exports it (see debasher_builtin_sched::_launch)
        bindir = os.environ.get("DEBASHER_BINDIR")
        if not bindir:
            raise RuntimeError(
                f"{type(self).__name__}: DEBASHER_BINDIR is not set in the "
                "environment, cannot locate debasher_stop_resident (only set by "
                "the engine's builtin scheduler when it launches a process)"
            )
        return os.path.join(bindir, "debasher_stop_resident")

    def _escalate_shutdown(self, node_name):
        """
        Takes the node given up on, `node_name`; returns nothing. Runs
        debasher_stop_resident on the program, leaving the node out of the
        stop in order and killing it, and this Supervisor running; logs an
        error if the tool fails or cannot be run. Ends the escalation either
        way.
        """
        node = self._format_node_for_stop_resident(node_name)
        self.log.warning(
            "stopping the rest of the program after %r's permanent failure "
            "(debasher_stop_resident -x %s --kill %s)",
            node_name,
            node,
            node,
        )
        try:
            # -x leaves the node out of the halt, which it could never
            # make, and --kill kills it, since a node given up on in its
            # startup may still hang there holding its FIFOs.
            # --keep-supervisor: this Supervisor waits for the tool, so the
            # tool must not wait for it to stop; it ends by itself once every
            # node it watches is resolved.
            #
            # A session of its own: if the graceful stop does not end within
            # its timeout, the tool falls back to debasher_stop, which kills
            # the process group of this Supervisor; in this group, the tool
            # and debasher_stop would die with it, before reaching the other
            # nodes. Its stderr is the log of this Supervisor, so that its
            # warning, written before the fallback, stays there although
            # this Supervisor is killed; the tool ends soon, unlike the node
            # of a relaunch, so it does not keep the log open for long.
            result = subprocess.run(
                [
                    self._get_stop_resident_command(),
                    "-d",
                    self._get_program_outdir(),
                    "-x",
                    node,
                    "--kill",
                    node,
                    "--keep-supervisor",
                    "--timeout",
                    str(self.FORCE_STOP_TIMEOUT_SECS),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                start_new_session=True,
            )
            if result.returncode != 0:
                self.log.error(
                    "debasher_stop_resident exited with code %s while escalating "
                    "the shutdown after %r's permanent failure",
                    result.returncode,
                    node_name,
                )
        # This thread is not guarded: an error left to end it would not reach
        # this log, and the rest of the program, not stopped, would give no
        # reason why
        except (RuntimeError, OSError) as err:
            self.log.error(
                "cannot run debasher_stop_resident to escalate the shutdown "
                "after %r's permanent failure: %s",
                node_name,
                err,
            )
        finally:
            self._escalating.clear()
            self._end_run_if_all_resolved()
