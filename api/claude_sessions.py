"""
The sessions of Claude Code that the backend runs for the terminal panel of
the editor (see "Claude Code in the page" in doc/design_doc_webui.md): the
registry of sessions, which gives a home directory one session at most, the
tickets that open them, and the pseudo-terminal that carries each one between
`debasher_claude` and the WebSocket of its tab.
"""

import asyncio
import fcntl
import json
import os
import pty
import secrets
import signal
import struct
import sys
import termios
import time
from dataclasses import dataclass
from typing import Callable, Literal

from starlette.websockets import WebSocket

from .token_auth import TOKEN_ENV_VAR

Start = Literal["new", "continue", "resume"]

# How long a ticket waits for its WebSocket, which the page opens as soon as it
# gets the ticket. A pending session that no page opens holds its program as long.
TICKET_SECONDS = 5.0

# How long a session that is hung up has to end before it is killed.
HANG_UP_SECONDS = 3.0

# How long the output of a process that ended may take to reach the page.
DRAIN_SECONDS = 0.5

# How long the last messages to a page may take, before the session ends
# without them.
CLOSE_SECONDS = 1.0

# The terminal that the terminal panel emulates (xterm.js).
TERM = "xterm-256color"

# The color theme of Claude Code in the page, for the light terminal of the
# panel; the user's own setting, for their own terminal, stays as it is.
THEME = "light"

# Closing codes of the WebSocket: a ticket that is unknown or expired, and a
# session that another tab took over.
CLOSE_BAD_TICKET = 1008
CLOSE_TAKEN_OVER = 4001

# What follows the options of debasher_claude for each way of starting the
# conversation: Claude Code takes them after `--`.
START_ARGS: dict[str, list[str]] = {
    "new": [],
    "continue": ["--", "--continue"],
    "resume": ["--", "--resume"],
}

# Makes the pseudo-terminal on its standard input the controlling terminal of
# the new process session, then runs the command. A terminal that a process
# only inherits as a file descriptor is not its controlling terminal, and the
# hangup of a backend that dies would never reach it.
_ACQUIRE_TERMINAL = (
    "import fcntl, os, sys, termios; "
    "fcntl.ioctl(0, termios.TIOCSCTTY, 0); "
    "os.execvp(sys.argv[1], sys.argv[1:])"
)


def build_claude_command(launcher: str, home_dir: str, url: str, start: Start) -> list[str]:
    """Takes the path of debasher_claude, the home directory of the program,
    the URL of the backend and the way the conversation starts; returns the
    command of a session: debasher_claude on the program, in the theme of the
    panel."""
    # Nothing that the page could choose but the way the conversation starts
    return [launcher, "--home-dir", home_dir, "--url", url, "--theme", THEME, *START_ARGS[start]]


def make_session_env(base: dict[str, str]) -> dict[str, str]:
    """
    Takes the environment of the backend; returns the environment of a
    session: the backend's own, with the terminal that the terminal panel
    emulates and without the token.
    """
    # The MCP server of the session reads the token from the token file
    env = {name: value for name, value in base.items() if name != TOKEN_ENV_VAR}
    env["TERM"] = TERM
    return env


def set_terminal_size(fd: int, cols: int, rows: int) -> None:
    """Takes the master end of a pseudo-terminal, a number of columns and a
    number of rows; returns nothing. Gives the pseudo-terminal that size,
    which the kernel tells the process of the session about (SIGWINCH)."""
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


@dataclass
class PendingSession:
    """A session asked for whose WebSocket has not come yet: the ticket that
    opens it, the home directory of its program, its command, the size of its
    terminal, and when it expires."""

    ticket: str
    home_dir: str
    command: list[str]
    cols: int
    rows: int
    expires: float


class SessionInUse(Exception):
    """The program has a session in the page, in another tab."""


class TerminalSession:
    """
    One session in the page: the process of debasher_claude in a
    pseudo-terminal, carried by the WebSocket of one tab, from its start to
    its end, whichever ends first. `is_ending` is True from the moment that the
    session has no page any more, while its process may still take a while to
    end.
    """

    def __init__(self) -> None:
        self.is_ending = False
        self._taken_over = asyncio.Event()
        self._ended = asyncio.Event()

    async def take_over(self) -> None:
        """Takes nothing; returns nothing. Ends the session for another tab
        and waits until the process of the session is gone."""
        self._taken_over.set()
        # Once the process is gone, its conversation is complete on disk
        await self._ended.wait()

    async def run(
        self,
        websocket: WebSocket,
        pending: PendingSession,
        env: dict[str, str],
        on_end: Callable[[], None],
    ) -> None:
        """
        Takes the WebSocket of a tab, the pending session that its ticket
        opened, the environment of the process and a callback `on_end`;
        returns nothing. Accepts `websocket`, runs the command of `pending` in
        a pseudo-terminal and carries it over the WebSocket until the process
        ends, the WebSocket closes or another tab takes the session over,
        then calls `on_end`, which takes the session out of the registry.
        """
        master = None
        process = None
        tasks: list[asyncio.Task] = []
        try:
            await websocket.accept()

            # The process gets the slave end as its terminal, and the backend
            # keeps the master end, through which it reads and writes
            master, slave = pty.openpty()
            set_terminal_size(master, pending.cols, pending.rows)
            try:
                process = await asyncio.create_subprocess_exec(
                    sys.executable, "-c", _ACQUIRE_TERMINAL, *pending.command,
                    stdin=slave, stdout=slave, stderr=slave,
                    env=env, start_new_session=True,
                )
            finally:
                # With the copy of the backend closed, only the process and
                # its children hold the slave end, so the output ends with them
                os.close(slave)
            # A read with nothing to read must not stop the whole backend
            os.set_blocking(master, False)

            # Five things go on at once: what the process writes, the messages
            # of the page, the writing of what the user types, the end of the
            # process and a takeover. The messages and the writing are apart,
            # since a process that stopped reading holds up the writing, and
            # the close of the WebSocket must be noticed all the same
            to_type: asyncio.Queue[bytes] = asyncio.Queue()
            output = asyncio.create_task(_send_output_to_page(master, websocket))
            messages = asyncio.create_task(_handle_page_messages(master, websocket, to_type))
            typing = asyncio.create_task(_write_typed(master, to_type))
            exited = asyncio.create_task(process.wait())
            taken_over = asyncio.create_task(self._taken_over.wait())
            tasks = [output, messages, typing, exited, taken_over]
            # The first of three ends the session: `messages` ends when the
            # WebSocket closes. `output` is left out: it can end just before
            # the process does, whose exit status the page still has to get
            done, _ = await asyncio.wait(
                {messages, exited, taken_over}, return_when=asyncio.FIRST_COMPLETED
            )
            self.is_ending = True

            # A WebSocket that closed needs no word to the page
            if exited in done:
                # The last output still has to reach the page
                await asyncio.wait({output}, timeout=DRAIN_SECONDS)
                messages.cancel()
                await _close(websocket, json.dumps({"exit": process.returncode}), 1000)
            elif taken_over in done:
                messages.cancel()
                await _close(websocket, None, CLOSE_TAKEN_OVER)
        finally:
            # However the session ended, also by an error: the program can
            # have another session only once the process is gone
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if process is not None:
                # The process may still write while it ends. With nobody to
                # read it, it would wait for room in a full terminal, and on
                # macOS not even a SIGKILL ends a process whose terminal holds
                # output to read
                discard = asyncio.create_task(_discard_output(master))
                await _hang_up(process)
                discard.cancel()
                await asyncio.gather(discard, return_exceptions=True)
            if master is not None:
                os.close(master)
            on_end()
            self._ended.set()


class Registry:
    """
    The registry of sessions: the one session of each home directory, pending
    until its ticket is used or expires, then running until it ends.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        # The pending sessions by ticket, and the session, pending or running,
        # of each home directory
        self._pending: dict[str, PendingSession] = {}
        self._sessions: dict[str, PendingSession | TerminalSession] = {}

    def _drop_expired(self) -> None:
        """Takes nothing; returns nothing. Forgets the pending sessions
        that expired."""
        now = self._clock()
        for pending in list(self._pending.values()):
            if pending.expires <= now:
                self._forget(pending)

    def _forget(self, pending: PendingSession) -> None:
        """Takes a pending session; returns nothing. Drops it, so that its
        ticket opens nothing and its program has no session, unless the
        program already has another."""
        self._pending.pop(pending.ticket, None)
        if self._sessions.get(pending.home_dir) is pending:
            del self._sessions[pending.home_dir]

    async def issue_ticket(
        self, home_dir: str, command: list[str], cols: int, rows: int, take_over: bool
    ) -> str:
        """
        Takes the home directory of the program, the command of the session,
        the size of its terminal and whether the request takes over the
        session that the program has; returns the ticket of a new pending
        session. Raises SessionInUse when the program has a session, pending or
        running, and `take_over` is false, unless that session is ending: the
        ticket is then given once it has ended. With `take_over`, that session
        is dropped if pending, or ended if running, before the new ticket is
        given.
        """
        # First the program must have no session. A loop, since another tab may
        # get one while this request waits: look again
        while True:
            self._drop_expired()
            current = self._sessions.get(home_dir)
            if current is None:
                break
            # No page has a session that is ending, so there is none to take
            # the program from: its end is only waited for
            ending = isinstance(current, TerminalSession) and current.is_ending
            if not take_over and not ending:
                raise SessionInUse(home_dir)
            if isinstance(current, PendingSession):
                # Not started yet: dropping it is enough
                self._forget(current)
            else:
                # Returns once the process of the session is gone
                await current.take_over()

        # Nothing is awaited from the check above to the end, so no other
        # request can give the program a session in between
        pending = PendingSession(
            ticket=secrets.token_urlsafe(32),
            home_dir=home_dir,
            command=command,
            cols=cols,
            rows=rows,
            expires=self._clock() + TICKET_SECONDS,
        )
        self._pending[pending.ticket] = pending
        self._sessions[home_dir] = pending
        return pending.ticket

    def redeem_ticket(self, ticket: str, session: TerminalSession) -> PendingSession | None:
        """Takes a ticket and the session that redeems it; returns the pending
        session that the ticket opens, now replaced by `session`, or None
        for a ticket that is unknown or expired. A ticket serves once."""
        self._drop_expired()
        pending = self._pending.pop(ticket, None)
        if pending is None:
            return None
        self._sessions[pending.home_dir] = session
        return pending

    def remove_session(self, home_dir: str, session: TerminalSession) -> None:
        """Takes a home directory and a session that ended; returns nothing.
        Removes the session, unless the program already has another."""
        if self._sessions.get(home_dir) is session:
            del self._sessions[home_dir]

    def has_session(self, home_dir: str) -> bool:
        """Takes a home directory; returns True when its program has a
        session, pending or running."""
        self._drop_expired()
        return home_dir in self._sessions


async def _wait_ready(fd: int, writing: bool) -> None:
    """Takes a file descriptor and whether to wait to write (else to read);
    returns nothing, once the event loop sees the descriptor ready."""
    loop = asyncio.get_running_loop()
    ready = loop.create_future()

    def wake() -> None:
        """Takes nothing; returns nothing. Resolves `ready` once."""
        if not ready.done():
            ready.set_result(None)

    if writing:
        loop.add_writer(fd, wake)
    else:
        loop.add_reader(fd, wake)
    try:
        await ready
    finally:
        if writing:
            loop.remove_writer(fd)
        else:
            loop.remove_reader(fd)


async def _read_output(master: int) -> bytes:
    """Takes the master end of the pseudo-terminal; returns the next bytes
    that the process writes, or none once no process holds the
    pseudo-terminal."""
    while True:
        try:
            return os.read(master, 65536)
        except BlockingIOError:
            await _wait_ready(master, writing=False)
        except OSError:
            # EIO: no process holds the pseudo-terminal any longer.
            return b""


async def _send_output_to_page(master: int, websocket: WebSocket) -> None:
    """Takes the master end of the pseudo-terminal and the WebSocket;
    returns nothing, once no process holds the pseudo-terminal. Sends what
    the process writes to the page."""
    while data := await _read_output(master):
        # The next read waits for the send, so a slow page slows the process
        # down
        await websocket.send_bytes(data)


async def _discard_output(master: int) -> None:
    """Takes the master end of the pseudo-terminal; returns nothing, once no
    process holds the pseudo-terminal. Reads what the process writes, for
    nobody."""
    while await _read_output(master):
        # A process that writes without end always has output to read: let the
        # backend do its other work, the SIGKILL of that process included
        await asyncio.sleep(0)


async def _handle_page_messages(
    master: int, websocket: WebSocket, to_type: asyncio.Queue[bytes]
) -> None:
    """Takes the master end of the pseudo-terminal, the WebSocket and a
    queue; returns nothing, once the WebSocket closes. Puts what the user
    types in the queue and applies the control messages of the page."""
    while True:
        message = await websocket.receive()
        if message["type"] == "websocket.disconnect":
            return
        if message.get("bytes"):
            to_type.put_nowait(message["bytes"])
        elif message.get("text"):
            _apply_control_message(master, message["text"])


async def _write_typed(master: int, to_type: asyncio.Queue[bytes]) -> None:
    """Takes the master end of the pseudo-terminal and the queue of what the
    user types; never returns. Writes to the process what the queue holds, as
    fast as the process reads it."""
    while True:
        await _write_all(master, await to_type.get())


def _apply_control_message(master: int, text: str) -> None:
    """Takes the master end of the pseudo-terminal and a control message of
    the page; returns nothing. Applies a resize; a message that is not
    understood is ignored."""
    try:
        cols, rows = json.loads(text)["resize"]
        if isinstance(cols, int) and isinstance(rows, int) and cols > 0 and rows > 0:
            set_terminal_size(master, cols, rows)
    except (ValueError, TypeError, KeyError, struct.error):
        pass


async def _write_all(fd: int, data: bytes) -> None:
    """Takes a non-blocking file descriptor and bytes; returns nothing, once
    all the bytes are written."""
    while data:
        try:
            written = os.write(fd, data)
        except BlockingIOError:
            await _wait_ready(fd, writing=True)
            continue
        data = data[written:]


async def _close(websocket: WebSocket, last_text: str | None, code: int) -> None:
    """Takes a WebSocket, a last text to send before closing (or None) and a
    closing code; returns nothing, after CLOSE_SECONDS at most. Closes the
    WebSocket, which the page may have closed already."""
    async def send_ending() -> None:
        """Takes nothing; returns nothing. Sends the last text and the close."""
        if last_text is not None:
            await websocket.send_text(last_text)
        await websocket.close(code=code)

    try:
        # A page that stopped reading, with output on its way, leaves no room
        # to send anything
        await asyncio.wait_for(send_ending(), CLOSE_SECONDS)
    except (RuntimeError, OSError, asyncio.TimeoutError):
        pass


def _signal_group(pgid: int, signum: int) -> None:
    """Takes a process group and a signal; returns nothing. Sends the signal
    to the group, if the group still exists and may be signalled."""
    try:
        os.killpg(pgid, signum)
    # PermissionError only when no process of the group may be signalled, so
    # the process of the session is gone: what is left belongs to another
    # user (a sudo in the terminal) or the number went to another group
    except (ProcessLookupError, PermissionError):
        pass


async def _hang_up(process: asyncio.subprocess.Process) -> None:
    """
    Takes the process of a session in the page; returns nothing, once the
    process has ended. Ends the process session as a closed terminal does:
    SIGHUP to its group, then SIGKILL if the process still lives a few
    seconds later.
    """
    # A process that already ended may leave others of its group behind,
    # which get the hangup too
    _signal_group(process.pid, signal.SIGHUP)
    if process.returncode is not None:
        return
    try:
        await asyncio.wait_for(process.wait(), HANG_UP_SECONDS)
    except asyncio.TimeoutError:
        _signal_group(process.pid, signal.SIGKILL)
        await process.wait()
