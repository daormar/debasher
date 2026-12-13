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
import fnmatch
import os

from debasher_runtime_fbp import FBPProcess


#####################
# DirectoryWatcher  #
#####################
#
# A node that watches a directory and sends a request for each new file
# that arrives there, once the file is complete (see "Observing the outside
# world" in doc/design_doc_resident.md). Its observe() looks at the
# directory and brings each complete file in as an input; its process_data
# sends the request, once per file, whatever a crash makes observe() bring
# in again.

# The option of the process, without its dash, that gives the directory to
# watch.
_WATCH_DIR_OPTION = "watchdir"


class DirectoryWatcher(FBPProcess):
    """
    A node that watches a directory and sends a request for each file that
    arrives there, typically to a launcher node (see ProgramLauncher). A
    module declares it with a subclass that sets, if needed, PATTERN.

    The option -watchdir of the process, required, gives the directory to
    watch: an absolute path, or one relative to the directory of the module
    that declares the node. A module that always watches the same directory
    fixes -watchdir in the define_opts of its process.

    The files are those whose name matches PATTERN, never one whose name
    starts with a dot, which is how a file that is still being written is
    often named.

    A file is complete once its size and its modification time have stayed
    the same for STABLE_OBSERVATIONS observations in a row, OBSERVE_INTERVAL_SECS
    apart. A module whose files are complete in another way (a companion file,
    a rename at the end of a copy) redefines is_complete().

    For each complete file, the node sends on REQUESTS_PORT what
    request_for() makes of its path: by default a request for a launcher node
    (see ProgramLauncher), with the path as the value of FILE_OPTION and the
    name of the file without its extension as the name of the run.

    A file is known by its path until a clean start of the program: one that
    arrives again under the same name, with other contents, gets no request,
    so the directory has to receive names that do not repeat and, with the
    default request, that differ in more than their extension. The node state
    keeps one path per file brought in, also of those that are gone, so a
    checkpoint grows with them; debasher_reset_resident forgets them.
    """

    #: The pattern, in the syntax of the shell, that the name of a file has to
    #: match.
    PATTERN = "*"
    #: How many observations in a row the size and modification time of a
    #: file have to stay the same for the file to be complete.
    STABLE_OBSERVATIONS = 2
    OBSERVE_PORT = "arrivals"
    #: The output port on which the requests are sent.
    REQUESTS_PORT = "outrequests"
    #: The option of the general program to launch that receives the path of
    #: the file, in the default request.
    FILE_OPTION = "-infile"
    _RUNTIME_CLASS = "DirectoryWatcher"

    def __init__(self, argv=None, opts=None):
        super().__init__(argv, opts)
        self._watch_dir = self._find_watch_dir()
        # The node state: the files for which a request has been sent, so
        # that a file brought in again is requested once. This is what
        # decides whether a file was attended, by its path and until a clean
        # start of the program.
        self._requested = set()
        # What observe() remembers between two observations, in this
        # incarnation only; a relaunched node starts it empty, brings the
        # complete files in again, and process_data drops them.
        #
        # Whether a file is complete, never whether it is new: for each file
        # now in the directory, what was observed of it (its size and
        # modification time) and how many observations in a row have seen
        # that same thing.
        self._file_observations = {}
        # The files for which inject() has returned: it only spares injecting
        # the same file at every observation.
        self._brought_in = set()

    def _find_watch_dir(self):
        """
        Takes nothing; returns the directory to watch, from the option of
        the process, resolved against the directory of the module when
        relative. Raises ValueError when the option is missing or empty, and
        RuntimeError when a relative directory cannot be resolved because
        DEBASHER_PROCESS_MODULE_DIR is not set.
        """
        watch_dir = self.opts.get(_WATCH_DIR_OPTION)
        if not watch_dir:
            raise ValueError(
                f"{type(self).__name__}: no directory to watch: the process has no option "
                f"-{_WATCH_DIR_OPTION}, or an empty one: give it the directory as its value (in "
                "the define_opts of the process), or define it as a command line option"
            )
        if not os.path.isabs(watch_dir):
            module_dir = os.environ.get("DEBASHER_PROCESS_MODULE_DIR")
            if not module_dir:
                raise RuntimeError(
                    f"{type(self).__name__}: DEBASHER_PROCESS_MODULE_DIR is not set in the "
                    "environment, cannot resolve the directory to watch against the directory "
                    "of the module (only set by the engine's builtin scheduler when it launches "
                    "a process)"
                )
            watch_dir = os.path.join(module_dir, watch_dir)
        return watch_dir

    def _find_wiring_problem(self):
        """Takes nothing; returns, as a text, the lack of the output port for
        the requests, or None when the port is there or the class sends no
        requests."""
        if self.REQUESTS_PORT and self.REQUESTS_PORT not in self.OUTPUT_PORTS:
            return (
                f"no output port {self.REQUESTS_PORT}: the files that the node sees are sent "
                f"nowhere (add the output option -{self.REQUESTS_PORT})"
            )
        return None

    # -- node hooks --

    def initialize_runtime(self):
        """Takes nothing; returns nothing. Opens nothing: the watcher holds no
        connection or open file."""
        pass

    def capture_node_state(self):
        """Takes nothing; returns the node state: the files requested."""
        return {"requested": sorted(self._requested)}

    def restore_node_state(self, node_state):
        """Takes the node state; returns nothing. Restores the files
        requested."""
        self._requested = set(node_state["requested"])

    def process_data(self, port_name, packet):
        """
        Takes a port and a message; returns nothing. Ignores any port but
        OBSERVE_PORT; for a complete file that observe() brought in, sends its
        request_for() on REQUESTS_PORT once per path, until a clean start of
        the program.
        """
        if port_name != self.OBSERVE_PORT:
            return
        path = packet.get("file") if isinstance(packet, dict) else None
        if path is None:
            self.log.error("dropping an arrival with no file: %r", packet)
            return
        if path in self._requested:
            return
        self._requested.add(path)
        if self.REQUESTS_PORT in self.OUTPUT_PORTS:
            self.send_data(self.REQUESTS_PORT, self.request_for(path))

    # -- what a module may redefine --

    def request_for(self, path):
        """Takes the `path` of a complete file; returns the request sent for
        it: by default `{"opts": {FILE_OPTION: path}, "run": <name of the
        file without its extension>}`. A module redefines it to send
        something else."""
        name = os.path.splitext(os.path.basename(path))[0]
        return {"opts": {self.FILE_OPTION: path}, "run": name}

    def is_complete(self, path, stable_observations):
        """
        Takes the `path` of a file and `stable_observations`, the number of
        observations in a row in which its size and modification time have not
        changed; returns True when the file is complete, False otherwise. By
        default a file is complete once `stable_observations` reaches
        STABLE_OBSERVATIONS; a module redefines it for files complete in
        another way (a companion file, a rename at the end of a copy).
        """
        return stable_observations >= self.STABLE_OBSERVATIONS

    # -- the observation of the directory --

    def observe(self):
        """
        Takes nothing; returns nothing. Brings in with inject() each regular
        file of the directory whose name matches PATTERN and does not start
        with a dot, once is_complete() says it is complete, and once in each
        incarnation of the node while the file stays in the directory.
        """
        try:
            names = sorted(os.listdir(self._watch_dir))
        except FileNotFoundError:
            self.log.warning("the directory to watch, %s, does not exist yet", self._watch_dir)
            return
        present = set()
        for name in names:
            if name.startswith(".") or not fnmatch.fnmatch(name, self.PATTERN):
                continue
            path = os.path.join(self._watch_dir, name)
            try:
                st = os.stat(path)
            except FileNotFoundError:
                continue
            if not os.path.isfile(path):
                continue
            present.add(path)
            signature = (st.st_size, st.st_mtime_ns)
            previous = self._file_observations.get(path)
            # Observations in a row that found it unchanged: a file still
            # being written starts again from one.
            stable = previous[1] + 1 if previous is not None and previous[0] == signature else 1
            self._file_observations[path] = (signature, stable)
            # A file already brought in is still looked at, so that one that
            # disappears is forgotten below.
            if path not in self._brought_in and self.is_complete(path, stable):
                self.inject({"file": path})
                self._brought_in.add(path)
        # What is gone is forgotten, so that this memory holds only what the
        # directory holds now; the two others keep its path.
        for path in list(self._file_observations):
            if path not in present:
                del self._file_observations[path]
