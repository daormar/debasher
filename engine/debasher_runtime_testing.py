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
import ast
import contextlib
import json
import linecache
import os
import re
import subprocess
import sys
import tempfile
import types

from debasher_node_source import is_node_start, is_run_line
from debasher_runtime_envelope import decode_envelope
from debasher_runtime_fbp import FBPProcess
from debasher_runtime_launcher import ProgramLauncher
from debasher_runtime_supervisor import Supervisor
from debasher_runtime_transport import DURABILITY_DURABLE, DURABILITY_NON_DURABLE
from debasher_runtime_watcher import DirectoryWatcher


################
# Node harness #
################
#
# Builds a node of a resident program without the engine, so that a node
# test (a pytest test of the business logic of the node, run by
# debasher_test) can feed it packets and look at what it sends and at its
# node state (see "Testing a node without the engine" in
# doc/design_doc_resident.md). No FIFO is opened and no thread started:
# the test calls the hooks of the node on its own thread.
#
# The harness reaches into the internals of FBPProcess (the thread allowed
# to send, the outbound queues and backlog), so that a node test does not
# have to, and those internals can change without breaking the tests of
# the programs.

# The node kinds that the harness does not build: what makes them what
# they are (launching general programs, supervising the nodes) is not
# driven by process_data and observe() alone
_REFUSED_KINDS = (Supervisor, ProgramLauncher)

# The heredoc of each process, by program file and process name, taken
# once per test session: loading the module is what costs time
_source_cache = {}


def load_node(process, opts=None, inputs=(), outputs=(), durable=None):
    """
    Takes the name of a `process` of the program file that DEBASHER_TEST_PFILE
    names, the `opts` of its node, the input and output ports, `inputs` and
    `outputs`, that the test feeds and reads, and `durable`; returns the node
    of the process, built, as a NodeUnderTest. Raises RuntimeError when
    DEBASHER_TEST_PFILE or DEBASHER_LIBEXECDIR is not set or the code of the
    process cannot be read, and ValueError when that code is not the code of a
    node that the harness can build. An error that the constructor of the node
    or its initialize_runtime() raises comes through as it is.

    `durable` says whether the node runs as in a durable program (True) or in a
    non-durable one (False, where nothing is replayed and restart() and
    check_replay() do not apply). Left None, it is what the program declares,
    which debasher_test exports as DEBASHER_PROGRAM_DURABILITY.

    `opts` gives the options of the node, by name with or without the leading
    dash; a value True is a flag. `inputs` and `outputs` are named as their
    options without the dash. A port that the test leaves out is not a port of
    the node under test. The node gets a placeholder for the option of each
    port, whose FIFO is never opened, and initialize_runtime() is called, as
    run() does before any thread starts. The directory of the program file is
    the directory of the module of the node, against which a relative path,
    such as the -watchdir of a DirectoryWatcher, is resolved.
    """
    pfile = os.environ.get("DEBASHER_TEST_PFILE")
    if not pfile:
        raise RuntimeError(
            "load_node: DEBASHER_TEST_PFILE is not set: run the tests with "
            "debasher_test, or set it to the program file"
        )
    node_class = _load_node_class(process, _get_node_source(pfile, process))
    module_dir = os.path.dirname(os.path.abspath(pfile))
    if durable is None:
        durable = os.environ.get("DEBASHER_PROGRAM_DURABILITY", DURABILITY_DURABLE) != DURABILITY_NON_DURABLE
    under_test = NodeUnderTest(node_class, opts or {}, list(inputs), list(outputs), module_dir, durable)
    with under_test._use_node_env():
        under_test.node.initialize_runtime()
    return under_test


def _get_node_source(pfile, process):
    """
    Takes the path `pfile` of a module and the name of one of its
    processes; returns the text of the Python heredoc of the process, as the
    engine runs it. Raises RuntimeError when DEBASHER_LIBEXECDIR is not set
    or debasher_get_node_source fails.
    """
    key = (pfile, process)
    if key not in _source_cache:
        libexecdir = os.environ.get("DEBASHER_LIBEXECDIR")
        if not libexecdir:
            raise RuntimeError(
                "load_node: DEBASHER_LIBEXECDIR is not set: run the tests with "
                "debasher_test, which sets it"
            )
        result = subprocess.run(
            [os.path.join(libexecdir, "debasher_get_node_source"), pfile, process],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"load_node: cannot get the code of the process {process!r} of "
                f"{pfile}:\n{result.stderr}"
            )
        _source_cache[key] = result.stdout
    return _source_cache[key]


def _load_node_class(process, source):
    """
    Takes the name of a process and `source`, the text of its heredoc;
    returns the class of the node, after running the heredoc as a Python
    module of its own, without the line that would start the node. Raises
    ValueError when the heredoc starts its node in a form not recognized,
    defines other than one class derived from a class of the runtime
    library, or defines a kind of node that the harness refuses.
    """
    filename = f"<heredoc of {process}>"
    tree = ast.parse(source, filename=filename)
    class_names = {stmt.name for stmt in tree.body if isinstance(stmt, ast.ClassDef)}
    tree.body = [stmt for stmt in tree.body if not is_run_line(stmt, class_names)]
    for stmt in tree.body:
        if is_node_start(stmt):
            raise ValueError(
                f"load_node: the heredoc of {process!r} starts its node at line "
                f"{stmt.lineno} in a form the harness does not recognize: end it "
                f"with the line <Name>().run(), alone, or put that line under "
                f'if __name__ == "__main__":'
            )

    # A real module, registered under its name, so that what looks a class
    # up by its __module__ (dataclasses, pickle, typing) finds it; the
    # source goes into linecache, so that a traceback shows its lines
    module_name = "debasher_node_under_test_" + re.sub(r"\W", "_", process)
    module = types.ModuleType(module_name)
    module.__file__ = filename
    sys.modules[module_name] = module
    linecache.cache[filename] = (len(source), None, source.splitlines(True), filename)
    exec(compile(tree, filename, "exec"), module.__dict__)

    classes = [
        value
        for value in vars(module).values()
        if isinstance(value, type)
        and value.__module__ == module_name
        and issubclass(value, (FBPProcess, Supervisor))
    ]
    if len(classes) != 1:
        raise ValueError(
            f"load_node: the heredoc of {process!r} defines {len(classes)} classes "
            "that derive from a class of the runtime library, where a node has one"
        )
    node_class = classes[0]
    for kind in _REFUSED_KINDS:
        if issubclass(node_class, kind):
            raise ValueError(
                f"load_node: {node_class.__name__} is a {kind.__name__}: the harness "
                "builds a subclass of FBPProcess or of DirectoryWatcher"
            )
    return node_class


def _round_trip_through_json(value):
    """Takes a value that JSON can encode; returns the value as a JSON
    reader gets it: a tuple becomes a list, a number used as a key a
    string."""
    return json.loads(json.dumps(value))


class NodeUnderTest:
    """
    A node built by load_node: `feed` calls its process_data, `observe`
    its observe(), `sent` gives what it sent, `restart` builds it again
    from its node state, `check_replay` checks that a replay of its feeds
    gives what it gave without one, and `node` is the instance itself.
    """

    def __init__(self, node_class, opts, inputs, outputs, module_dir=None, durable=True):
        self._node_class = node_class
        self._opts = dict(opts)
        self._inputs = inputs
        self._outputs = outputs
        self._module_dir = module_dir
        # Whether the node runs as in a durable program: in a non-durable
        # one there is no replay, so restart() and check_replay() refuse
        self._durable = durable
        # The execdir of the node, where it may leave a notice: nothing is
        # written into the program directory
        self._tmpdir = tempfile.TemporaryDirectory(prefix="debasher_node_")
        self._sent = {port: [] for port in outputs}

        with self._use_node_env(), self._use_node_argv():
            self.node = node_class()
        # The pace of a node is not business logic
        self.node.sleep = lambda seconds: None
        # What inject() brings in, which in a run goes to the input log and
        # then to the brain thread (see observe below); inject() keeps its
        # own checks
        self._injected = []
        self.node._on_arrivals = lambda port, envelopes: self._injected.extend(
            envelope.payload for envelope, _ in envelopes
        )

    @contextlib.contextmanager
    def _use_node_env(self):
        """
        Takes nothing; returns a context manager that, while the node runs
        code inside it, sets the environment that the engine gives a node:
        its ports, its execdir, and neither computational specifications
        nor a task index. The environment is restored on exit.
        """
        env = {
            "DEBASHER_PROCESS_PORTS": f"input={','.join(self._inputs)};output={','.join(self._outputs)}",
            "DEBASHER_PROCESS_EXECDIR": self._tmpdir.name,
            "DEBASHER_PROCESS_COMP_SPECS": None,
            "DEBASHER_PROCESS_TASK_IDX": None,
            "DEBASHER_PROCESS_MODULE_DIR": self._module_dir,
            "DEBASHER_PROGRAM_DURABILITY": DURABILITY_DURABLE if self._durable else DURABILITY_NON_DURABLE,
        }
        # Restored afterwards, since two nodes under test share the
        # environment of the test
        saved = {name: os.environ.get(name) for name in env}
        try:
            for name, value in env.items():
                _set_env(name, value)
            yield
        finally:
            for name, value in saved.items():
                _set_env(name, value)

    @contextlib.contextmanager
    def _use_node_argv(self):
        """
        Takes nothing; returns a context manager that, inside it, sets
        sys.argv to the argv from which the node parses its options, in the
        shape that the engine gives it, and restores sys.argv on exit.
        """
        # The class of a node takes no argument: its constructor reads
        # sys.argv
        args = {name.lstrip("-"): value for name, value in self._opts.items()}
        for port in self._inputs + self._outputs:
            args.setdefault(port, os.path.join(self._tmpdir.name, "ports", port))
        argv = ["-c", "--"]
        for name, value in args.items():
            if value is True:
                argv.append(f"-{name}")
            elif value is not False and value is not None:
                argv += [f"-{name}", str(value)]
        saved = sys.argv
        sys.argv = argv
        try:
            yield
        finally:
            sys.argv = saved

    def feed(self, port, packet):
        """
        Takes an input `port` and a `packet`; returns nothing. Calls
        process_data(port, packet) on this thread, the one allowed to send
        while the call lasts, as the brain thread is. The packet first
        makes a round trip through JSON, so that the node gets what would
        arrive through a FIFO. `port` is an input port of the node under
        test, or its OBSERVE_PORT, for something that observe() would have
        brought in; any other port raises ValueError.
        """
        observe_port = self.node._get_observe_port()
        if port not in self._inputs and (observe_port is None or port != observe_port):
            raise ValueError(
                f"feed: {port!r} is neither an input port of the node under test "
                f"(inputs: {self._inputs}) nor its observe port ({observe_port})"
            )
        try:
            with self._use_node_env():
                self.node._run_process_data(port, _round_trip_through_json(packet))
        finally:
            self._collect_sent()

    def observe(self):
        """
        Takes nothing; returns what observe() brought in, after the same
        round trip through JSON as a message. Runs observe() once on this
        thread, as the observation thread would at the end of an interval,
        and then calls process_data, in order, with what it brought in with
        inject(), under OBSERVE_PORT, as the brain thread would. Raises
        ValueError when the class does not define observe().
        """
        if not self.node._observes():
            raise ValueError(f"observe: {self._node_class.__name__} does not define observe()")
        self._injected.clear()
        with self._use_node_env():
            self.node.observe()
        injected = list(self._injected)
        try:
            with self._use_node_env():
                for payload in injected:
                    self.node._run_process_data(self.node._get_observe_port(), payload)
        finally:
            self._collect_sent()
        return injected

    def _collect_sent(self):
        """
        Takes off the outbound queues what send_data queued, keeping its
        payloads, and counts each line as written, so that the outbound
        backlog never fills.
        """
        for port, outbound in self.node._outbound_queues.items():
            while not outbound.empty():
                line = outbound.get_nowait()
                self.node._on_written(port, line)
                self._sent[port].append(decode_envelope(line).payload)

    def sent(self, port):
        """Takes an output `port`; returns the payloads that the node has sent
        on `port` since it was built. Raises ValueError when `port` is not
        an output port of the node under test."""
        if port not in self._sent:
            raise ValueError(
                f"sent: {port!r} is not an output port of the node under test "
                f"(outputs: {self._outputs})"
            )
        return list(self._sent[port])

    def restart(self):
        """
        Takes nothing; returns the new NodeUnderTest. Builds the node again
        from its node state, as recovery does: the state makes a round trip
        through JSON, as a checkpoint does, and a new node with the same
        options and ports restores it and then runs initialize_runtime().
        Raises AssertionError when the new node captures a state other than the
        one it was restored from, and RuntimeError for a node of a non-durable
        program, which is never restored from its state.
        """
        self._refuse_if_non_durable("restart")
        with self._use_node_env():
            node_state = _round_trip_through_json(self.node.capture_node_state())
        restarted = NodeUnderTest(
            self._node_class, self._opts, self._inputs, self._outputs, self._module_dir, self._durable
        )
        with restarted._use_node_env():
            restarted.node.restore_node_state(_round_trip_through_json(node_state))
            restarted.node.initialize_runtime()
            recaptured = _round_trip_through_json(restarted.node.capture_node_state())
        if recaptured != node_state:
            raise AssertionError(
                f"restart: {self._node_class.__name__} restored the node state "
                f"{node_state!r} and then captured {recaptured!r}"
            )
        return restarted

    def check_replay(self, feeds, capture_after):
        """
        Takes `feeds`, a list of (port, packet) pairs, and `capture_after`, the
        number of them after which the node is restarted; returns nothing.
        Checks that the node does what a replay needs of it: fed `feeds`, it
        sends the same and ends in the same node state whether or not it is
        restarted (see restart) after the first `capture_after` of them. Both
        runs use new nodes built as this one was, in this process. Raises
        AssertionError at the first port, or at the node state, that differs,
        ValueError when `capture_after` is not between 0 and the number of
        feeds, and RuntimeError for a node of a non-durable program, where
        nothing is replayed.
        """
        self._refuse_if_non_durable("check_replay")
        if not 0 <= capture_after <= len(feeds):
            raise ValueError(
                f"check_replay: capture_after is {capture_after}: give a number "
                f"from 0 to {len(feeds)}, the number of feeds"
            )
        straight = self._build_new()
        for port, packet in feeds:
            straight.feed(port, packet)
        # A replay restores the latest checkpoint and processes again what
        # came after its capture
        before = self._build_new()
        for port, packet in feeds[:capture_after]:
            before.feed(port, packet)
        after = before.restart()
        for port, packet in feeds[capture_after:]:
            after.feed(port, packet)

        for port in self._outputs:
            without = straight.sent(port)
            with_restart = before.sent(port) + after.sent(port)
            if without != with_restart:
                raise AssertionError(
                    f"check_replay: on {port!r}, {self._node_class.__name__} sent "
                    f"{without!r} without a restart and {with_restart!r} with one "
                    f"after {capture_after} feeds"
                )
        with straight._use_node_env():
            state_without = _round_trip_through_json(straight.node.capture_node_state())
        with after._use_node_env():
            state_with = _round_trip_through_json(after.node.capture_node_state())
        if state_without != state_with:
            raise AssertionError(
                f"check_replay: the node state of {self._node_class.__name__} is "
                f"{state_without!r} without a restart and {state_with!r} with one "
                f"after {capture_after} feeds"
            )

    def _build_new(self):
        """Takes nothing; returns a new NodeUnderTest built as this one was,
        initialized as load_node does."""
        new = NodeUnderTest(
            self._node_class, self._opts, self._inputs, self._outputs, self._module_dir, self._durable
        )
        with new._use_node_env():
            new.node.initialize_runtime()
        return new

    def _refuse_if_non_durable(self, what):
        """
        Takes `what`, the name of the method that asks; returns nothing.
        Raises RuntimeError when the node runs as in a non-durable program.
        """
        if not self._durable:
            raise RuntimeError(
                f"{what}: {self._node_class.__name__} runs in a non-durable program, where a node "
                "is never restored from its state and nothing is replayed: there is no replay to check"
            )


def _set_env(name, value):
    """Takes the name of an environment variable and a value; returns
    nothing. Sets the variable to the value, or unsets it when the value is
    None."""
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value
