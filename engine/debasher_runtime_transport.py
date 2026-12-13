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
import sys
import os
import json
import logging
import queue
import resource
import select
import threading
import time

from debasher_runtime_envelope import (
    TYPE_CLOSE,
    TYPE_HELLO,
    decode_envelope,
    encode_barrier,
    encode_close,
    encode_data,
    encode_hello,
    encode_interact,
)


#####################
# _PortWorker       #
#####################
#
# Thread-per-port plumbing shared by FBPProcess and Supervisor: argv
# parsing into self.opts, a logger, one reader thread per declared input
# port pushing tagged envelopes onto a single shared inbound queue, one
# writer thread per declared output port with its own outbound queue,
# and start_threads()/stop_threads() to manage all of it. Carries no
# barrier, checkpoint or input-log logic: that is FBPProcess-
# specific, layered on top by it alone; Supervisor does not take part in
# the barrier protocol at all, but reuses this same base.

# Sentinel put on a queue to tell its consumer thread to stop, rather
# than reusing e.g. None (a legitimate DATA payload).
_STOP = object()

# The durability modes of a resident program (see "The non-durable mode" in
# doc/design_doc_resident.md), as the engine exports the one of the program
# in DEBASHER_PROGRAM_DURABILITY.
DURABILITY_DURABLE = "durable"
DURABILITY_NON_DURABLE = "non-durable"


def _read_durability():
    """
    Takes nothing; returns the durability mode of the program, read from
    DEBASHER_PROGRAM_DURABILITY. Raises ValueError for a value that is not
    a durability mode, which the engine never exports.
    """
    # Durable when the variable is not set or empty (a process built without
    # the engine)
    durability = os.environ.get("DEBASHER_PROGRAM_DURABILITY") or DURABILITY_DURABLE
    if durability not in (DURABILITY_DURABLE, DURABILITY_NON_DURABLE):
        raise ValueError(
            f"DEBASHER_PROGRAM_DURABILITY is {durability!r}: the durability mode of a "
            f"program is {DURABILITY_DURABLE!r} or {DURABILITY_NON_DURABLE!r}"
        )
    return durability


def _get_deadline(timeout):
    """Takes `timeout`, in seconds or None; returns the time.monotonic() by
    which a wait of `timeout` seconds ends, or None, for a wait with no end,
    if `timeout` is None."""
    return None if timeout is None else time.monotonic() + timeout


def _join_until(thread, deadline):
    """Takes a thread or None and a deadline (see _get_deadline); returns
    nothing. Joins `thread`, if it is not None, until `deadline`, at once if
    the deadline has passed."""
    if thread is None:
        return
    if deadline is None:
        thread.join()
    else:
        thread.join(max(0.0, deadline - time.monotonic()))


def _parse_opts(argv, flags=()):
    """
    Takes `argv`, in the raw sys.argv shape that a Python heredoc receives,
    and `flags`, the names of the options given with no value; returns a
    dict from option name, without its leading dashes, to value, True for a
    flag. Raises ValueError when an item is not an option name, or when an
    option that is not a flag misses its value.
    """
    # The shape that debasher::_create_heredoc_func_body gives: element 0 is
    # "-c" (python's own placeholder for a "-c script" invocation), followed
    # eventually by a "--" marker and then the actual option pairs;
    # everything up to and including that marker is ignored. Without the
    # marker (a plain sys.argv, or a hand-built argv missing it), element 0
    # alone is skipped
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = argv[1:]

    # DeBasher's own "-optname value" CLI convention (see
    # debasher_lib_args.sh): one or two leading dashes, both stripped, so
    # "-inf" and "--inf" both become the key "inf"
    opts = {}
    it = iter(argv)
    for name in it:
        if not name.startswith("-"):
            raise ValueError(f"expected an option name starting with '-', got {name!r}")
        # A flag (define_flag) is given with no value
        if name.lstrip("-") in flags:
            opts[name.lstrip("-")] = True
            continue
        try:
            value = next(it)
        except StopIteration:
            raise ValueError(f"option {name!r} is missing its value") from None
        opts[name.lstrip("-")] = value
    return opts


def _open_fifo_reader(path):
    """
    Takes the path of a fifo; returns the pair (real read end, ghost write
    end) of the process that reads the fifo, opened without blocking
    whatever the state of its peer.
    """
    # With O_NONBLOCK a read-only open returns at once even with no writer
    # around. O_RDWR is not used: POSIX leaves it undefined for fifos.
    rfd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        # Finds the reader just opened, so it does not block either. Holding
        # a write end of its own, the reader never sees EOF, whether its peer
        # finished or crashed: a fifo has no signal that tells the two apart,
        # and the liveness of the peer is decided elsewhere (heartbeats,
        # CLOSE). The engine never writes through it.
        gfd = os.open(path, os.O_WRONLY)
    except BaseException:
        os.close(rfd)
        raise
    os.set_blocking(rfd, True)
    return rfd, gfd


# How much a reader thread takes from its fifo at a time: a pipe's
# capacity on Linux, so that one read can empty a full pipe.
_READ_BLOCK_BYTES = 65536

# How long a reader thread waits for data before it looks again whether its
# node is stopping: the longest a stop waits for a reader of a quiet fifo.
_READER_POLL_MS = 200
# How long run() waits on its event before it looks whether a stop signal
# arrived (see _PortWorker._wait_for_stop)
_STOP_POLL_SECS = 0.2


def _open_fifo_writer(path):
    """
    Takes the path of a fifo; returns the pair (real write end, ghost read
    end) of the process that writes the fifo, opened without blocking
    whatever the state of its peer.
    """
    # The same order as _open_fifo_reader. Holding a read end of its own, the
    # writer never gets EPIPE: while its peer is down, what it writes waits
    # in the pipe, which the ghost end keeps alive, and the writer only
    # blocks once the pipe is full, until a reader comes back.
    gfd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        wfd = os.open(path, os.O_WRONLY)
    except BaseException:
        os.close(gfd)
        raise
    return wfd, gfd


def _write_all(fd, text):
    """
    Takes a blocking fd and `text`, a str or bytes that are already encoded;
    returns nothing. Writes the whole text to the fd.
    """
    data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    # os.write may write only part of the data
    while data:
        data = data[os.write(fd, data) :]


class _ReaderState:
    """What the reader thread of a port remembers from one line to the next."""

    def __init__(self, closed):
        # Of the stream: the unparsable line that a HELLO has yet to excuse,
        # if any (see _decode_line).
        self.fragment = None
        # Of the port: set once its writer has said CLOSE, in a class that
        # drops what follows (see _drops_after_close).
        self.closed = closed
        # Of the port: whether the first line after the CLOSE has warned.
        self.warned = False


class _PortWorker:
    """
    A subclass supplies _get_input_ports()/_get_output_ports(), each returning a
    dict {tag: option_name}. The tag is whatever identity the subclass's
    own dispatch logic actually cares about: a port name for FBPProcess
    (its barrier logic treats every input port interchangeably), a node
    name for Supervisor (its detection/relaunch logic acts on a specific
    supervised node, not "which port").
    """

    DEFAULT_LOG_LEVEL = "INFO"

    # The computational specifications of a process (see
    # add_debasher_process) that set class attributes of a subclass for that
    # process of a program, over what its class says: name -> (attribute,
    # factor from the unit of the specification to the unit of the
    # attribute). Each subclass lists its own; the engine checks, when it
    # loads the program, that each one given is a positive number
    # (DEBASHER_RESIDENT_COMP_SPEC_NAMES).
    _COMP_SPEC_ATTRS = {}

    # The field of DEBASHER_PROCESS_PORTS that gives each class attribute of
    # a subclass that names ports (see _take_ports_from_engine). Each
    # subclass lists its own.
    _PORT_FIELDS = {}

    # The options of the process that are flags, given with no value
    # (explain_flag, define_flag), which _parse_opts takes as True, named
    # like the ports, without the dash: a module lists those that it
    # defines, and each class of the framework adds its own in _OWN_FLAGS.
    FLAGS = ()
    _OWN_FLAGS = ()

    def __init__(self, argv=None, opts=None):
        # The durability mode of the program, which its module declares and
        # the engine exports; durable when nothing exports it, as for a
        # node built without the engine
        self._durable = _read_durability() == DURABILITY_DURABLE
        # Before anything reads the ports: the checks below, and the queue
        # built for each output port
        self._take_ports_from_engine(os.environ.get("DEBASHER_PROCESS_PORTS", ""))
        if opts is not None:
            # Direct injection, mainly for tests: skips argv parsing
            # entirely, so a test doesn't need to build a realistic
            # fake argv just to get a usable instance.
            self.opts = dict(opts)
        else:
            self.opts = _parse_opts(
                list(sys.argv) if argv is None else argv, (*self.FLAGS, *self._OWN_FLAGS)
            )

        self._check_declared_ports()
        self.log = self._make_logger()
        self._apply_comp_specs(os.environ.get("DEBASHER_PROCESS_COMP_SPECS", ""))

        # Shared inbound queue: every reader thread pushes onto this one,
        # the brain thread is its only consumer. One outbound queue per
        # output port instead: a slow/stalled neighbor on one port must
        # only block that port's own writer thread, never the others or
        # the brain.
        self._inbound_queue = queue.Queue()
        self._outbound_queues = {tag: queue.Queue() for tag in self._get_output_ports()}

        self._reader_threads = {}
        self._writer_threads = {}
        self._brain_thread = None
        # Set by the handler of SIGTERM, a plain attribute and not an event,
        # whose set() would take a lock (see _on_stop_signal)
        self._stop_signaled = False

        # The fifo file descriptors of every port, opened by start_threads()
        # and closed by stop_threads() once the thread using them is gone:
        # tag -> (real end, ghost end).
        self._reader_fds = {}
        self._writer_fds = {}
        self._stopping = threading.Event()
        # Whether the writers say CLOSE when they stop, decided by stop_threads().
        self._close_on_stop = True
        # The first thread of this process that died, and what ended it,
        # set by _run_guarded: run() ends the process with it.
        self._dead_thread_name = None
        self._thread_error = None
        self._thread_error_lock = threading.Lock()

    def _apply_comp_specs(self, comp_specs):
        """
        Takes `comp_specs`, the computational specifications of the process
        as the engine exports them in DEBASHER_PROCESS_COMP_SPECS (fields
        `name=value` separated by ";" or, in the legacy form, by blanks);
        returns nothing. Sets, on this instance, over what the class says,
        the attributes that they give (see _COMP_SPEC_ATTRS). Raises
        ValueError when a numeric specification is not a positive number.
        """
        separator = ";" if ";" in comp_specs else None
        for field in comp_specs.split(separator):
            name, _, value = field.strip().partition("=")
            # A field that this class does not read: for the scheduler, or
            # for another class of the runtime library.
            target = self._COMP_SPEC_ATTRS.get(name)
            if target is None:
                continue
            attribute, factor = target
            # A value taken as text, which the engine checked when it loaded
            # the program.
            if factor is None:
                setattr(self, attribute, value)
                continue
            # A node built without the engine gets here unchecked, so a
            # number is checked again; what is not a number is refused like
            # one that is not positive.
            try:
                number = float(value)
            except ValueError:
                number = float("nan")
            if not 0 < number < float("inf"):
                raise ValueError(
                    f"{type(self).__name__}: the computational specification "
                    f"{name}={value!r} is not a positive number"
                )
            # To the unit of the attribute: a size in bytes is a whole number.
            scaled = number * factor
            setattr(self, attribute, int(scaled) if attribute.endswith("_BYTES") else scaled)

    def _take_ports_from_engine(self, ports):
        """
        Takes `ports`, as the engine exports them in DEBASHER_PROCESS_PORTS
        (fields `name=value` separated by ";", see _PORT_FIELDS, each value a
        list separated by ","); returns nothing. Sets each port attribute on
        this instance from its field (see _parse_port_field). Raises
        ValueError when a subclass declares the ports that the engine gives,
        or for an unknown field.
        """
        # Empty when the engine does not run the process: the class
        # attributes are then its ports
        if not ports:
            return
        # When the engine gives the ports, the class must not declare any, so
        # that the options of the module are the only place that says what
        # the ports of a process are
        mro = type(self).__mro__
        # The class that lists the fields, FBPProcess or Supervisor: its own
        # attributes are the defaults, those of its subclasses a declaration
        base = next(cls for cls in reversed(mro) if vars(cls).get("_PORT_FIELDS"))
        subclasses = mro[: mro.index(base)]
        declared = [
            attribute
            for attribute in self._PORT_FIELDS.values()
            if any(attribute in vars(cls) for cls in subclasses)
        ]
        if declared:
            raise ValueError(
                f"{type(self).__name__}: the engine gives this process its ports, from "
                f"the options of its module, so the class must not declare them: remove "
                f"{', '.join(declared)}"
            )
        for field in ports.split(";"):
            name, _, value = field.partition("=")
            attribute = self._PORT_FIELDS.get(name)
            if attribute is None:
                raise ValueError(
                    f"{type(self).__name__}: unknown field {name!r} in the ports that the "
                    f"engine gave: {ports!r}"
                )
            items = [item for item in value.split(",") if item]
            setattr(self, attribute, self._parse_port_field(attribute, items))

    def _parse_port_field(self, attribute, items):
        """
        Takes the name of a class attribute that names ports, `attribute`,
        and the items of its field in DEBASHER_PROCESS_PORTS (see
        _take_ports_from_engine); returns the value of the attribute. Each
        subclass implements it.
        """
        raise NotImplementedError

    def _get_input_ports(self):
        """Takes nothing; returns the input ports, a dict {tag: option_name}.
        Each subclass implements it."""
        raise NotImplementedError

    def _get_output_ports(self):
        """Takes nothing; returns the output ports, a dict {tag: option_name}.
        Each subclass implements it."""
        raise NotImplementedError

    def _check_declared_ports(self):
        """Takes nothing; returns nothing. Raises ValueError when the option of
        a declared port is not among the options of the process."""
        option_names = [
            *self._get_input_ports().values(),
            *self._get_output_ports().values(),
        ]
        for option_name in option_names:
            if option_name not in self.opts:
                raise ValueError(
                    f"{type(self).__name__}: port option {option_name!r} is declared "
                    f"but there is no -{option_name} option (got: {sorted(self.opts)})"
                )

    def _make_logger(self):
        """Takes nothing; returns the logger of this class, which writes to
        stderr at the level of the -log-level option (DEFAULT_LOG_LEVEL when
        it is not given)."""
        level_name = self.opts.get("log-level", self.DEFAULT_LOG_LEVEL).upper()
        logger = logging.getLogger(type(self).__name__)
        logger.setLevel(level_name)
        if not logger.handlers:
            handler = logging.StreamHandler(sys.stderr)
            handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)-8s [%(threadName)s] %(message)s")
            )
            logger.addHandler(handler)
        logger.propagate = False
        return logger

    # -- thread topology --

    # How long stop_threads() waits for each writer thread when it is not
    # given a timeout of its own. A writer only fails to finish in time when
    # its peer is down and the fifo is full, since a write then blocks until a
    # reader comes back; writer threads are daemons, so abandoning one never
    # keeps the process alive.
    WRITER_STOP_TIMEOUT_SECS = 5

    # How long run() waits, in all, for the other threads to stop once a
    # thread of the process has died, before it ends the process all the
    # same (see _stop_after_dead_thread).
    DEAD_THREAD_STOP_TIMEOUT_SECS = 5

    # The descriptors a process may need beyond those of its fifos: the
    # standard streams, its log files, a checkpoint being written, the pipes
    # of a subprocess it launches and the interpreter's own.
    FD_MARGIN = 64

    def _count_fds_needed(self):
        """
        Takes nothing; returns how many descriptors this process needs open
        at once: both ends of the fifo of every port (see _open_fifo_reader
        and _open_fifo_writer), and FD_MARGIN.
        """
        return 2 * (len(self._get_input_ports()) + len(self._get_output_ports())) + self.FD_MARGIN

    def _raise_fd_limit(self):
        """
        Takes nothing; returns nothing. Lifts the soft limit of open
        descriptors (RLIMIT_NOFILE) of this process to what it needs (see
        _count_fds_needed). Raises RuntimeError when the hard limit is lower
        than what it needs, or when the limit cannot be raised.
        """
        # What it needs grows with the number of its ports, and so with the
        # options of the program for a fan-in node or a Supervisor
        needed = self._count_fds_needed()
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft == resource.RLIM_INFINITY or soft >= needed:
            return
        # A process may raise its soft limit only up to its hard limit: past
        # it, the process stops with an error that says both, before it opens
        # anything
        if hard != resource.RLIM_INFINITY and hard < needed:
            raise RuntimeError(
                f"{type(self).__name__}: needs {needed} open descriptors, for the "
                f"fifos of its ports, but the hard limit of this process "
                f"(RLIMIT_NOFILE, ulimit -Hn) is {hard}: raise it for the session "
                f"that launches the program"
            )
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (needed, hard))
        except (ValueError, OSError) as exc:
            raise RuntimeError(
                f"{type(self).__name__}: needs {needed} open descriptors, for the "
                f"fifos of its ports, but could not raise its limit (RLIMIT_NOFILE) "
                f"from {soft}: {exc}"
            ) from exc

    def _open_fifos(self):
        """
        Takes nothing; returns nothing. Opens the fifo of every declared port
        that is not open yet, so a second call opens only what is missing,
        after raising the limit of open descriptors if the ports need it.
        Raises RuntimeError when that limit cannot be raised (see
        _raise_fd_limit).
        """
        self._raise_fd_limit()
        for tag, option_name in self._get_input_ports().items():
            if tag not in self._reader_fds:
                self._reader_fds[tag] = _open_fifo_reader(self.opts[option_name])
        for tag, option_name in self._get_output_ports().items():
            if tag not in self._writer_fds:
                self._writer_fds[tag] = _open_fifo_writer(self.opts[option_name])

    def _on_stop_signal(self, signum, frame):
        """
        Takes the number and frame of the signal; returns nothing. The
        handler of SIGTERM that run() installs: notes that a stop was asked
        for, and nothing else.
        """
        # A handler runs on the main thread between any two instructions,
        # also while that thread holds the lock of an Event in wait() or
        # set(): calling set() here would then wait for ever on that lock. So
        # it takes no lock, and run() acts on the stop on its own thread (see
        # _wait_for_stop).
        self._stop_signaled = True

    def _wait_for_stop(self, event):
        """
        Takes an event; returns nothing. Waits until `event` is set, or until
        a stop signal arrives, and then sets `event` itself, so that whatever
        else waits on the event wakes.
        """
        # A stop signal is seen at most one _STOP_POLL_SECS after it arrives
        while not event.wait(_STOP_POLL_SECS):
            if self._stop_signaled:
                event.set()

    def start_threads(self):
        """
        Takes nothing; returns nothing. Opens every fifo that is not open yet
        (see _open_fifos), then starts one reader thread per declared input
        port, one writer thread per declared output port, and the brain
        thread, each a daemon that runs through _run_guarded. Waits for no
        peer.
        """
        # Nothing here waits for a peer: every endpoint holds both ends of its
        # fifo (see _open_fifo_reader and _open_fifo_writer), so the channel
        # outlives the crash of either process and the processes can start in
        # any order
        self._open_fifos()

        for tag, option_name in self._get_input_ports().items():
            self._reader_threads[tag] = self._start_guarded_thread(
                f"reader:{tag}", self._reader_loop, tag, option_name
            )

        self._start_writer_threads()

        self._brain_thread = self._start_guarded_thread("brain", self._brain_loop)

    def _start_writer_threads(self):
        """Takes nothing; returns nothing. Starts the writer thread of every
        output port that has none yet."""
        for tag, option_name in self._get_output_ports().items():
            if tag in self._writer_threads:
                continue
            self._writer_threads[tag] = self._start_guarded_thread(
                f"writer:{tag}", self._writer_loop, tag, option_name
            )

    def _start_guarded_thread(self, name, loop, *args):
        """Takes a thread name, a loop and its arguments; returns the daemon
        thread, already started, named `name`, that runs `loop(*args)`
        through _run_guarded."""
        # A daemon, so that a thread blocked for ever (a writer whose peer is
        # down, a brain stuck in process_data) never keeps the process from
        # ending once run() returns or raises: the interpreter would wait for
        # it at its exit. A normal stop joins every thread all the same (see
        # stop_threads).
        thread = threading.Thread(
            target=self._run_guarded, args=(loop, *args), name=name, daemon=True
        )
        thread.start()
        return thread

    def _run_guarded(self, loop, *args):
        """
        Takes `loop`, the body of a thread of this process, and its
        arguments; returns nothing. Runs `loop(*args)`. If the loop raises, or
        returns before the process is stopping, the thread has died: logs
        why, records the first such death for run() (see
        _stop_after_dead_thread) and wakes run() (see _wake_run).
        """
        try:
            loop(*args)
        except BaseException as exc:
            self.log.exception("thread %r died", threading.current_thread().name)
            self._record_dead_thread(exc)
            return
        # No loop of a thread ends of its own while the process runs, so one
        # that does has stopped doing its part of the work as surely as one
        # that raised
        if not self._stopping.is_set():
            self.log.error(
                "thread %r ended before the process was told to stop",
                threading.current_thread().name,
            )
            self._record_dead_thread(
                RuntimeError(f"thread {threading.current_thread().name!r} ended on its own")
            )

    def _record_dead_thread(self, exc):
        """Takes `exc`, what ended the current thread; returns nothing.
        Records `exc`, unless another thread died first, and wakes run()."""
        with self._thread_error_lock:
            if self._thread_error is None:
                self._dead_thread_name = threading.current_thread().name
                self._thread_error = exc
        self._wake_run()

    def _wake_run(self):
        """Takes nothing; returns nothing. Wakes run(), which then ends the
        process because a thread died (see _stop_after_dead_thread). Each
        class sets the event its run() waits on."""
        raise NotImplementedError

    def _stop_after_dead_thread(self):
        """
        Takes nothing; never returns. Stops every thread, without CLOSE,
        waiting for them at most DEAD_THREAD_STOP_TIMEOUT_SECS in all, and
        raises a RuntimeError that carries what ended the thread that died.
        Called by run() once a thread has died.
        """
        # Without CLOSE: the process is relaunched, and its peers must not
        # take it for one that has finished for good. The wait is bounded,
        # since a thread may be blocked for ever, and what is left of it is
        # ended with the process, which is a crash: that loses nothing that a
        # relaunch does not bring back. The readers stop between blocks, so
        # nothing that they have taken from a fifo is lost before it is logged.
        self.stop_threads(timeout=self.DEAD_THREAD_STOP_TIMEOUT_SECS, close=False)
        raise RuntimeError(
            f"{type(self).__name__}: a thread of its own died ({self._dead_thread_name!r}), "
            f"so the process ends: {self._thread_error!r}"
        ) from self._thread_error

    def _is_dead_thread_part_of_stop(self):
        """
        Takes nothing; returns True when a stop signal arrived before a
        thread of this process died, or within one _STOP_POLL_SECS after.
        Called by run() once a thread has died: on True, run() stops as it
        does for the signal, not as for a crash.
        """
        # The stop signal goes to the whole process group, so it also ends
        # the children of the node. A thread that watches such a child can
        # see it die before the handler of this process has run: the signal
        # is given one step to show up
        if not self._stop_signaled:
            time.sleep(_STOP_POLL_SECS)
        return self._stop_signaled

    def stop_threads(self, timeout=None, close=True):
        """
        Takes `timeout`, in seconds for the whole stop or None for no limit,
        and `close`; returns nothing. Tells every thread to stop and waits for
        them, a writer at most WRITER_STOP_TIMEOUT_SECS. With close=True each
        writer sends CLOSE after what is queued; with close=False it sends
        nothing more. Then closes the descriptors of every port whose thread
        has ended.
        """
        # First, so that a thread that a class stops before these, such as
        # the observation thread, is not taken for one that ended on its own
        self._stopping.set()
        self._join_threads(_get_deadline(timeout), close)

    def _join_threads(self, deadline, close):
        """
        Takes a deadline (see _get_deadline) and `close` (see stop_threads);
        returns nothing. The body of stop_threads(), which waits for the
        threads until `deadline`. A class with threads of its own extends
        this, not stop_threads(), so that one deadline bounds them all.
        """
        self._close_on_stop = close
        # A reader sees _stopping, which stop_threads() has set, within
        # _READER_POLL_MS, without anything written into its fifo; the brain
        # thread and the writers see the sentinel in their queues, after what
        # is already queued.
        self._inbound_queue.put(_STOP)
        for q in self._outbound_queues.values():
            q.put(_STOP)

        for thread in [*self._reader_threads.values(), self._brain_thread]:
            _join_until(thread, deadline)

        # A writer whose peer is down and whose pipe is full cannot finish:
        # it is abandoned, and its descriptors are left open for it.
        for tag, thread in self._writer_threads.items():
            writer_deadline = _get_deadline(self.WRITER_STOP_TIMEOUT_SECS)
            if deadline is not None:
                writer_deadline = min(writer_deadline, deadline)
            _join_until(thread, writer_deadline)
            if thread.is_alive():
                self.log.warning(
                    "writer for %r did not finish in time (its peer is probably "
                    "down and the fifo is full), abandoning it",
                    tag,
                )

        self._close_finished_fifos()

    def _close_finished_fifos(self):
        """Takes nothing; returns nothing. Closes the descriptors of every
        port whose thread has ended."""
        for threads, fds in (
            (self._reader_threads, self._reader_fds),
            (self._writer_threads, self._writer_fds),
        ):
            for tag in list(fds):
                thread = threads.get(tag)
                if thread is not None and thread.is_alive():
                    continue
                for fd in fds.pop(tag):
                    try:
                        os.close(fd)
                    except OSError:
                        pass

    def _drops_after_close(self, tag):
        """
        Takes an input port `tag`; returns True when the reader of `tag`,
        once its writer has sent CLOSE, drops everything that follows (the
        default), False when it delivers it as usual. A subclass overrides it
        for the ports it hears after a CLOSE.
        """
        # CLOSE says that the writer has finished for good: what a later
        # incarnation of it sends can only repeat what was already delivered,
        # or be a fault of its own, and must not reach the node.
        return True

    def _get_port_types(self, tag):
        """
        Takes an input port `tag`; returns the envelope types that `tag`
        carries besides HELLO and CLOSE, or None, the default, for every
        type. A reader drops any other type with a warning.
        """
        # HELLO, which every writer of the engine sends on any channel, and
        # CLOSE, which a writer sends when it has finished for good, go on
        # every port. A plain _PortWorker gives its ports no kind
        return None

    def _is_closed_at_start(self, tag):
        """
        Takes an input port `tag`; returns True when the reader of `tag`
        starts already past a CLOSE, that is, in the mode in which it drops
        what its writer sends (see _drops_after_close). No effect on a class
        that delivers what follows a CLOSE.
        """
        # A node relaunched after its writer had said CLOSE knows it from
        # what it recovered, and asks for it by overriding this
        return False

    def _on_arrival(self, tag, envelope, line):
        """
        Takes an input port `tag`, an envelope that the transport does not
        consume itself (everything but HELLO) and `line`, its text exactly as
        it arrived; returns nothing. Puts (tag, type, payload) on the inbound
        queue, the only way an envelope gets there; called in the order of
        reading. A subclass overrides this, or _on_arrivals, to act on each
        envelope as it arrives, before the thread that processes it sees it.
        """
        self._inbound_queue.put((tag, envelope.type, envelope.payload))

    def _on_arrivals(self, tag, envelopes):
        """
        Takes an input port `tag` and the (envelope, line) pairs of one block
        that its reader thread read from the fifo, in order: every envelope
        of the block that reaches the node; returns nothing. Hands each pair
        to _on_arrival. Given a block at once, so that a subclass can record
        all of them together (see FBPProcess._on_arrivals).
        """
        for envelope, line in envelopes:
            self._on_arrival(tag, envelope, line)

    def _reader_loop(self, tag, option_name):
        """Takes an input port `tag` and its option name; returns nothing.
        The body of the reader thread of `tag`: hands what arrives on its
        fifo to _on_arrivals, a block at a time, until the node stops. Raises
        ValueError on a corrupt stream (see _decode_line)."""
        rfd, _ = self._reader_fds[tag]
        self.log.debug("reader for %r reading %r", tag, self.opts[option_name])

        # The reader takes from the fifo a block at a time, and hands every
        # envelope of a block to _on_arrivals at once: what it has taken from the
        # fifo exists only in this process until it is logged, and is lost if
        # the process dies before, so every envelope of a block is logged
        # together, without waiting for the others one by one (see the
        # Contract's limits). For the same reason a stop does not cut a block:
        # the reader stops only between blocks (see _read_lines_by_block). The
        # descriptor belongs to start_threads()/stop_threads().
        state = _ReaderState(self._is_closed_at_start(tag) and self._drops_after_close(tag))
        for raw_lines in self._read_lines_by_block(rfd):
            envelopes = []
            try:
                for raw_line in raw_lines:
                    # Nothing after a CLOSE is decoded, so that not even a
                    # corrupt line can stop the reader: it goes on reading, so
                    # that a later incarnation of the writer never blocks on a
                    # full pipe, and so that its thread stays alive, which is
                    # what the heartbeat checks.
                    if state.closed:
                        self._warn_dropped_after_close(tag, state)
                        continue
                    decoded = self._decode_line(tag, raw_line, state)
                    if decoded is None:
                        continue
                    envelope, line = decoded
                    if not self._does_port_carry(tag, envelope.type):
                        continue
                    if envelope.type == TYPE_CLOSE and self._drops_after_close(tag):
                        state.closed = True
                    envelopes.append((envelope, line))
            finally:
                # Whatever came before a corrupt line reaches the node before
                # the error ends this thread, as it would line by line.
                if envelopes:
                    self._on_arrivals(tag, envelopes)

        self.log.debug("reader for %r stopped", tag)

    def _read_lines_by_block(self, rfd):
        """
        Takes the read end of a fifo; yields, for each block read, its
        complete lines without their newline. A line cut at the end of a
        block waits for the next one. Ends, before its next read, when the
        node is stopping, or when the fifo has no writer left.
        """
        # The pieces of a line not yet complete: a long message arrives in
        # many reads, and only the read that brings its end is searched and
        # joined, so that reading it costs time in proportion to its size.
        partial = []
        poller = select.poll()
        poller.register(rfd, select.POLLIN)
        while not self._stopping.is_set():
            # Waits a while at a time, so that a stop is seen even on a quiet
            # fifo. poll, not select, which refuses a descriptor above 1024.
            if not poller.poll(_READER_POLL_MS):
                continue
            block = os.read(rfd, _READ_BLOCK_BYTES)
            if block:
                if b"\n" not in block:
                    partial.append(block)
                    continue
                partial.append(block)
                *raw_lines, rest = b"".join(partial).split(b"\n")
                partial = [rest] if rest else []
            else:
                # No writer left (this node holds a write end of its own, so
                # it does not happen while it runs): what is left is the last
                # line.
                raw_lines, partial = [b"".join(partial)], []

            yield raw_lines

            if not block:
                return

    def _warn_dropped_after_close(self, tag, state):
        """Takes an input port `tag` and the state of its reader; returns
        nothing. Logs a line that the reader drops after a CLOSE: a warning
        for the first one, debug for the rest."""
        if state.warned:
            self.log.debug("reader for %r dropped a line sent after CLOSE", tag)
            return
        # A writer that says something after CLOSE is either a new
        # incarnation of it or at fault.
        self.log.warning(
            "reader for %r: its writer sent something after CLOSE (a new "
            "incarnation of it?), dropping everything that follows",
            tag,
        )
        state.warned = True

    def _decode_line(self, tag, raw_line, state):
        """
        Takes an input port `tag`, one line of its stream without its
        newline, and the state of its reader; returns the (envelope, line)
        pair, `line` being its text as it arrived, or None when the line is
        consumed here: a blank line, a HELLO, a fragment kept until the next
        line, or a JSON line that is not an envelope, dropped with a warning.
        Raises ValueError on a
        corrupt stream: an unparsable line not followed by a HELLO.
        """
        if not raw_line:
            return None

        # A line that is not UTF-8 is as unparsable as one that is not JSON:
        # the fragment of a writer killed in the middle of a character is
        # still excused by the HELLO that follows.
        try:
            line = raw_line.decode("utf-8")
            envelope = decode_envelope(line)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._raise_if_fragment(tag, state)
            # Kept until the next line says whether it is what a writer left
            # when it died in the middle of a message (see encode_hello).
            state.fragment = raw_line.decode("utf-8", errors="replace")
            return None
        except ValueError as exc:
            self._raise_if_fragment(tag, state)
            # JSON, but not an envelope: a wrong message from a writer outside
            # the program, not a broken line. Nothing of it can be recovered,
            # and the warning is its only trace.
            self.log.warning("reader for %r dropped a malformed envelope: %s", tag, exc)
            return None

        if envelope.type == TYPE_HELLO:
            # A new incarnation of the writer: the fragment kept, if any, is
            # what the previous one left.
            if state.fragment is not None:
                self.log.warning(
                    "reader for %r dropped %d bytes left by a writer that died "
                    "in the middle of a message",
                    tag,
                    len(state.fragment),
                )
                state.fragment = None
            return None

        self._raise_if_fragment(tag, state)
        return envelope, line

    def _raise_if_fragment(self, tag, state):
        """Takes an input port `tag` and the state of its reader; returns
        nothing. Raises ValueError if the reader keeps an unparsable line,
        which the line that has just arrived does not excuse."""
        if state.fragment is not None:
            raise ValueError(
                f"{type(self).__name__}: unparsable line on {tag!r} not followed "
                f"by HELLO: {state.fragment[:60]!r}"
            )

    def _does_port_carry(self, tag, envelope_type):
        """Takes an input port `tag` and an envelope type; returns True when
        the port carries envelopes of that type, and warns when it does not.
        CLOSE is carried by every port."""
        types = self._get_port_types(tag)
        if envelope_type == TYPE_CLOSE or types is None or envelope_type in types:
            return True
        self.log.warning(
            "reader for %r dropped a %s envelope, which this port does not "
            "carry (only %s)",
            tag,
            envelope_type,
            ", ".join(types),
        )
        return False

    def _writer_loop(self, tag, option_name):
        """Takes an output port `tag` and its option name; returns nothing.
        The body of the writer thread of `tag`: sends a HELLO, then every
        line of its outbound queue until the stop sentinel, and then a CLOSE
        if the stop asks for one."""
        wfd, _ = self._writer_fds[tag]
        out_queue = self._outbound_queues[tag]
        self.log.debug("writer for %r writing %r", tag, self.opts[option_name])

        # The first thing every incarnation of a writer sends, in one write
        # so that it is atomic: a newline, which ends any unterminated
        # fragment a previous incarnation may have left in the fifo, and a
        # HELLO line, which tells the reader that such a leftover is an
        # artifact of a crash and can be dropped (see encode_hello).
        _write_all(wfd, "\n" + encode_hello() + "\n")
        while True:
            line = out_queue.get()
            if line is _STOP:
                if self._close_on_stop:
                    _write_all(wfd, encode_close(self._get_close_payload(tag)) + "\n")
                break
            _write_all(wfd, line + "\n")
            # Neither HELLO nor CLOSE: no subclass ever needs to track them
            self._on_written(tag, line)
        self.log.debug("writer for %r stopped", tag)

    def _on_written(self, tag, line):
        """
        Takes an output port `tag` and a line that its writer thread has
        finished writing; returns nothing. Never called for the leading HELLO
        or a closing CLOSE. The base class has no use for it;
        FBPProcess overrides it to know which of what send_data numbered is
        still only in memory (see _unwritten, the outbound backlog).
        """

    def _get_close_payload(self, tag):
        """
        Takes an output port `tag`; returns the `last_seq` that its own CLOSE
        carries (see encode_close), or None for an empty payload. The base
        class has no counter of its
        own to report; FBPProcess overrides it with `_out_seq[tag]`.
        """
        return None

    def _brain_loop(self):
        """Takes nothing; returns nothing. The body of the brain thread, the
        only consumer of the inbound queue. Each subclass implements it."""
        raise NotImplementedError

    def _get_execdir(self):
        """Takes nothing; returns the directory of this process, from
        DEBASHER_PROCESS_EXECDIR. Raises RuntimeError when the variable is
        not set (only the builtin scheduler of the engine sets it, when it
        launches a process)."""
        execdir = os.environ.get("DEBASHER_PROCESS_EXECDIR")
        if not execdir:
            raise RuntimeError(
                f"{type(self).__name__}: DEBASHER_PROCESS_EXECDIR is not set in the "
                "environment, cannot locate this process's own directory (only set "
                "by the engine's builtin scheduler when it launches a process)"
            )
        return execdir

    def _get_task_idx(self):
        """
        Takes nothing; returns the index of this task, if the process is an
        array of tasks, or None.
        """
        # The engine exports DEBASHER_PROCESS_TASK_IDX only for an array
        task_idx = os.environ.get("DEBASHER_PROCESS_TASK_IDX")
        return int(task_idx) if task_idx else None

    def _get_execdir_entry(self, name):
        """
        Takes `name`; returns the path of `name` inside the directory of this
        process, with the index of the task added for an array process:
        "checkpoints_2" for task 2, "checkpoints" for a process that is not an
        array. Raises RuntimeError as _get_execdir does.
        """
        # The tasks of an array process share that directory, the same way
        # the engine's own files do, so a task adds its index to the name, as
        # in <process>_<idx>.id
        task_idx = self._get_task_idx()
        entry = name if task_idx is None else f"{name}_{task_idx}"
        return os.path.join(self._get_execdir(), entry)

    def send_data(self, tag, payload, seq=None):
        """
        Takes an output port `tag`, a payload and `seq`, the per-channel
        counter of the sender, or None; returns nothing. Enqueues a DATA
        envelope for the writer thread of `tag` to send. FBPProcess.send_data
        assigns `seq`; a plain _PortWorker has no counter of its own and
        leaves it out.
        """
        self._outbound_queues[tag].put(encode_data(payload, seq=seq))

    def _send_barrier(self, tag, epoch, halt=False, last_seq=None):
        """Takes an output port `tag` and the fields of a BARRIER (see
        encode_barrier); returns nothing. Enqueues the BARRIER for the
        writer thread of `tag` to send."""
        self._outbound_queues[tag].put(encode_barrier(epoch, halt=halt, last_seq=last_seq))

    def _send_interact(self, tag, command, args=None):
        """Takes an output port `tag`, a command and its arguments; returns
        nothing. Enqueues an INTERACT envelope (see encode_interact) for the
        writer thread of `tag` to send."""
        self._outbound_queues[tag].put(encode_interact(command, args))
