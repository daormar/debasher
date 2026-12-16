import asyncio
import json
import os
import stat
import sys
import time

import pytest

# The routes under test import fastapi, which the system Python used by
# `make check` may not have (see test_fs_browse.py).
pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

from fastapi import HTTPException  # noqa: E402
from starlette.websockets import WebSocket  # noqa: E402

from api import claude_sessions, serve  # noqa: E402
from api.claude_sessions import (  # noqa: E402
    CLOSE_BAD_TICKET,
    CLOSE_TAKEN_OVER,
    Registry,
    SessionInUse,
    TerminalSession,
    build_claude_command,
    make_session_env,
)
from api.persistence import METADATA_DIRNAME, PROGRAM_FILENAME  # noqa: E402
from api.routers import claude  # noqa: E402
from api.topology import TOPOLOGY_FILENAME  # noqa: E402
from api.routers.claude import SessionRequest, request_session, relay_terminal  # noqa: E402
from api.routers.webui import CLAUDE_CODE_ENV_VAR  # noqa: E402
from api.token_auth import HOST_ENV_VAR, PORT_ENV_VAR, TOKEN_ENV_VAR  # noqa: E402

# How long a test waits for the session to answer before it fails.
WAIT = 10.0

# A launcher that stands in for debasher_claude, in Python rather than Bash,
# which takes a terminal on its standard input for its controlling one by
# itself: it writes down its arguments, its environment, whether it has a
# controlling terminal and its PID, and answers what it reads, a line at a
# time, until it is told to end or reads nothing for a while. Some lines make it
# behave as a process that is hard to end: "deaf" reads nothing more, "flood"
# writes without end, "stubborn" takes a moment to end at a SIGHUP, "immune"
# ignores it, "goodbye" writes more than the terminal holds at a SIGHUP before it
# ends, and "child" starts another process.
FAKE_LAUNCHER = r"""
import fcntl, os, select, signal, struct, subprocess, sys, termios, time, tty

out = os.environ["FAKE_DIR"]
def note(name, text):
    with open(os.path.join(out, name), "w") as f:
        f.write(text)

note("args", "\n".join(sys.argv[1:]) + "\n")
note("env", "".join(f"{k}={v}\n" for k, v in os.environ.items()))
try:
    os.close(os.open("/dev/tty", os.O_RDWR))
    note("tty", "controlling")
except OSError:
    note("tty", "none")
note("pid", str(os.getpid()))

attrs = termios.tcgetattr(0)
attrs[3] &= ~termios.ECHO
termios.tcsetattr(0, termios.TCSANOW, attrs)
def say(text):
    os.write(1, (text + "\r\n").encode())

def end_late(signum, frame):
    note("hangup", "SIGHUP")
    time.sleep(0.5)
    os._exit(0)

def end_with_a_goodbye(signum, frame):
    os.write(1, b"x" * 200_000)
    note("goodbye", "written")
    os._exit(0)

say("READY")
line = b""
while select.select([0], [], [], 20)[0]:
    data = os.read(0, 1024)
    if not data:
        break
    line += data
    while b"\n" in line:
        text, line = line.split(b"\n", 1)
        text = text.decode().strip()
        if text == "size":
            rows, cols = struct.unpack("HHHH", fcntl.ioctl(0, termios.TIOCGWINSZ, bytes(8)))[:2]
            say(f"size:{rows} {cols}")
        elif text.startswith("exit"):
            sys.exit(int(text.split()[1]))
        elif text == "deaf":
            # Not a line at a time any more: a full terminal then blocks
            # whoever writes to it, instead of dropping what it is given
            tty.setraw(0)
            say("deaf")
            time.sleep(60)
        elif text == "flood":
            written = 0
            while True:
                written += os.write(1, b"x" * 4096)
                note("written", str(written))
        elif text == "stubborn":
            signal.signal(signal.SIGHUP, end_late)
            say("stubborn")
        elif text == "immune":
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
            say("immune")
        elif text == "goodbye":
            signal.signal(signal.SIGHUP, end_with_a_goodbye)
            say("goodbye")
        elif text == "child":
            note("child", str(subprocess.Popen(["sleep", "60"]).pid))
            say("child")
        else:
            say(f"got:{text}")
"""

@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A backend that offers sessions in the page, with the stand-in
    launcher, a fresh registry and a saved program."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    launcher = bin_dir / "debasher_claude"
    launcher.write_text(f"#!{sys.executable}\n{FAKE_LAUNCHER}")
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)

    home_dir = tmp_path / "program"
    (home_dir / METADATA_DIRNAME).mkdir(parents=True)
    (home_dir / METADATA_DIRNAME / PROGRAM_FILENAME).write_text("{}")

    fake_dir = tmp_path / "fake"
    fake_dir.mkdir()

    monkeypatch.setenv("DEBASHER_WEBUI_BIN_DIR", str(bin_dir))
    monkeypatch.setenv(PORT_ENV_VAR, "8000")
    monkeypatch.setenv(HOST_ENV_VAR, "127.0.0.1")
    monkeypatch.setenv(TOKEN_ENV_VAR, "s3cret")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))
    token_file = serve.get_token_file_path(8000)
    assert serve.prepare_private_dir(token_file.parent)
    serve.write_token_file(token_file, "s3cret", os.getpid(), "started")
    monkeypatch.setenv("FAKE_DIR", str(fake_dir))
    monkeypatch.delenv(CLAUDE_CODE_ENV_VAR, raising=False)
    monkeypatch.setattr(claude, "registry", Registry())

    class Fake:
        home = home_dir
        dir = fake_dir
        bin = launcher

        def args(self):
            return (fake_dir / "args").read_text().splitlines()

        def env(self):
            lines = (fake_dir / "env").read_text().splitlines()
            return dict(line.split("=", 1) for line in lines if "=" in line)

        def pid(self):
            return int((fake_dir / "pid").read_text())

    return Fake()


class Peer:
    """The page at the other end of the WebSocket of a session."""

    def __init__(self, room: int = 0) -> None:
        """Takes how many messages of the backend wait to be read before the
        backend has to wait to send another (0: any number)."""
        self.to_app: asyncio.Queue = asyncio.Queue()
        self.from_app: asyncio.Queue = asyncio.Queue(room)
        self.to_app.put_nowait({"type": "websocket.connect"})
        self.output = b""

    def websocket(self, ticket: str) -> WebSocket:
        scope = {
            "type": "websocket",
            "path": claude.TERMINAL_PATH,
            "query_string": f"ticket={ticket}".encode(),
            "headers": [],
        }
        return WebSocket(scope, self.to_app.get, self.from_app.put)

    async def next(self) -> dict:
        return await asyncio.wait_for(self.from_app.get(), WAIT)

    async def read_until(self, marker: bytes) -> bytes:
        while marker not in self.output:
            message = await self.next()
            if message["type"] == "websocket.accept":
                continue
            assert message["type"] == "websocket.send", message
            self.output += message.get("bytes") or b""
        return self.output

    def type(self, text: str) -> None:
        self.to_app.put_nowait({"type": "websocket.receive", "bytes": text.encode()})

    def control(self, value: dict) -> None:
        self.to_app.put_nowait({"type": "websocket.receive", "text": json.dumps(value)})

    def disconnect(self) -> None:
        self.to_app.put_nowait({"type": "websocket.disconnect", "code": 1001})

    async def expect_refusal(self) -> None:
        """Checks that the WebSocket was accepted and closed at once as that
        of a bad ticket: the page learns the code only of a WebSocket that
        opened."""
        assert (await self.next())["type"] == "websocket.accept"
        closing = await self.next()
        assert (closing["type"], closing["code"]) == ("websocket.close", CLOSE_BAD_TICKET)

    async def closing(self) -> dict:
        """The message that ends the session for the page: the exit status
        and the close, or the close alone."""
        ending = {}
        while True:
            message = await self.next()
            if message["type"] == "websocket.send" and message.get("text"):
                ending.update(json.loads(message["text"]))
            elif message["type"] == "websocket.close":
                ending["code"] = message.get("code", 1000)
                return ending


async def _open(home_dir, room=0, **request):
    """A session on `home_dir`: its page, with that room for messages, and the
    task of its WebSocket, once the launcher is ready."""
    answer = await request_session(SessionRequest(homeDir=str(home_dir), **request))
    peer = Peer(room)
    task = asyncio.create_task(relay_terminal(peer.websocket(answer.ticket), answer.ticket))
    await peer.read_until(b"READY")
    return peer, task


def is_alive(pid: int) -> bool:
    """Takes a PID; returns True while that process exists."""
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


async def _gone(pid: int) -> bool:
    deadline = time.monotonic() + WAIT
    while time.monotonic() < deadline:
        if not is_alive(pid):
            return True
        await asyncio.sleep(0.05)
    return False


def test_the_command_is_debasher_claude_on_the_program_and_how_it_starts():
    base = ["claude_launcher", "--home-dir", "/p", "--url", "http://127.0.0.1:8000", "--theme", "light"]

    assert build_claude_command("claude_launcher", "/p", "http://127.0.0.1:8000", "new") == base
    assert build_claude_command("claude_launcher", "/p", "http://127.0.0.1:8000", "continue") == [
        *base, "--", "--continue"
    ]
    assert build_claude_command("claude_launcher", "/p", "http://127.0.0.1:8000", "resume") == [
        *base, "--", "--resume"
    ]


def test_the_session_has_the_environment_of_the_backend_without_the_token():
    env = make_session_env({"PATH": "/bin", TOKEN_ENV_VAR: "s3cret", "TERM": "dumb"})

    assert env == {"PATH": "/bin", "TERM": "xterm-256color"}


def test_a_ticket_opens_a_session_of_debasher_claude_in_a_terminal(fake):
    async def scenario():
        peer, task = await _open(fake.home, cols=100, rows=40)

        assert fake.args() == [
            "--home-dir", os.path.realpath(fake.home), "--url", "http://127.0.0.1:8000",
            "--theme", "light",
        ]
        # The terminal is the controlling one, so that the hangup of a backend
        # that dies reaches the process.
        assert (fake.dir / "tty").read_text() == "controlling"
        assert TOKEN_ENV_VAR not in fake.env()
        assert fake.env()["TERM"] == "xterm-256color"

        peer.type("size\n")
        assert b"size:40 100" in await peer.read_until(b"size:")

        peer.type("exit 0\n")
        await peer.closing()
        await task

    asyncio.run(scenario())


def test_what_is_typed_reaches_the_process_and_its_output_the_page(fake):
    async def scenario():
        peer, task = await _open(fake.home)

        peer.type("hello\n")
        assert b"got:hello" in await peer.read_until(b"got:hello")

        peer.type("exit 0\n")
        await peer.closing()
        await task

    asyncio.run(scenario())


def test_a_resize_reaches_the_terminal_and_bad_controls_are_ignored(fake):
    async def scenario():
        peer, task = await _open(fake.home)

        peer.control({"resize": [120, 30]})
        peer.control({"resize": ["wide", 30]})
        peer.control({"other": 1})
        peer.to_app.put_nowait({"type": "websocket.receive", "text": "not json"})
        peer.type("size\n")
        assert b"size:30 120" in await peer.read_until(b"size:")

        peer.type("exit 0\n")
        await peer.closing()
        await task

    asyncio.run(scenario())


def test_the_end_of_the_process_is_reported_and_frees_the_program(fake):
    async def scenario():
        peer, task = await _open(fake.home)

        peer.type("exit 3\n")
        assert await peer.closing() == {"exit": 3, "code": 1000}
        await task

        assert not claude.registry.has_session(os.path.realpath(fake.home))

    asyncio.run(scenario())


def test_a_closed_websocket_ends_the_process_and_frees_the_program(fake):
    async def scenario():
        peer, task = await _open(fake.home)
        pid = fake.pid()

        peer.disconnect()
        await asyncio.wait_for(task, WAIT)

        assert await _gone(pid)
        assert not claude.registry.has_session(os.path.realpath(fake.home))

    asyncio.run(scenario())


def test_a_ticket_serves_once(fake):
    async def scenario():
        answer = await request_session(SessionRequest(homeDir=str(fake.home)))
        peer = Peer()
        task = asyncio.create_task(relay_terminal(peer.websocket(answer.ticket), answer.ticket))
        await peer.read_until(b"READY")

        again = Peer()
        await relay_terminal(again.websocket(answer.ticket), answer.ticket)
        await again.expect_refusal()

        peer.type("exit 0\n")
        await peer.closing()
        await task

    asyncio.run(scenario())


def test_an_unknown_ticket_opens_nothing(fake):
    async def scenario():
        peer = Peer()
        await relay_terminal(peer.websocket("forged"), "forged")
        await peer.expect_refusal()

    asyncio.run(scenario())


def test_the_ticket_of_a_pending_session_taken_over_opens_nothing(fake):
    async def scenario():
        first = await request_session(SessionRequest(homeDir=str(fake.home)))
        second = await request_session(SessionRequest(homeDir=str(fake.home), takeOver=True))

        # The page of the first one comes late with its ticket
        late = Peer()
        await asyncio.wait_for(relay_terminal(late.websocket(first.ticket), first.ticket), WAIT)
        await late.expect_refusal()

        # The ticket of the second one still opens its session
        peer = Peer()
        task = asyncio.create_task(relay_terminal(peer.websocket(second.ticket), second.ticket))
        await peer.read_until(b"READY")
        peer.type("exit 0\n")
        await peer.closing()
        await task

    asyncio.run(scenario())


def test_a_ticket_expires_and_frees_the_program():
    now = [100.0]
    registry = Registry(clock=lambda: now[0])

    async def scenario():
        ticket = await registry.issue_ticket("/p", ["cmd"], 80, 24, take_over=False)
        assert registry.has_session("/p")

        now[0] += claude_sessions.TICKET_SECONDS
        assert registry.redeem_ticket(ticket, TerminalSession()) is None
        assert not registry.has_session("/p")

    asyncio.run(scenario())


def test_a_second_session_on_a_program_is_refused(fake):
    async def scenario():
        await request_session(SessionRequest(homeDir=str(fake.home)))
        with pytest.raises(HTTPException) as refused:
            await request_session(SessionRequest(homeDir=str(fake.home)))
        assert refused.value.status_code == 409

        # The first session is still pending: take it over.
        peer, task = await _open(fake.home, takeOver=True)
        with pytest.raises(HTTPException) as refused:
            await request_session(SessionRequest(homeDir=str(fake.home)))
        assert refused.value.status_code == 409

        peer.type("exit 0\n")
        await peer.closing()
        await task

    asyncio.run(scenario())


def test_a_take_over_ends_the_other_session_and_continues_its_conversation(fake):
    async def scenario():
        first, first_task = await _open(fake.home)
        first_pid = fake.pid()

        second, second_task = await _open(fake.home, start="new", takeOver=True)

        assert await first.closing() == {"code": CLOSE_TAKEN_OVER}
        await first_task
        assert await _gone(first_pid)
        assert fake.args()[-2:] == ["--", "--continue"]

        second.type("exit 0\n")
        await second.closing()
        await second_task

    asyncio.run(scenario())


def test_a_take_over_waits_for_the_process_of_the_other_session(fake):
    async def scenario():
        first, first_task = await _open(fake.home)
        first_pid = fake.pid()
        first.type("stubborn\n")
        await first.read_until(b"stubborn")

        await request_session(SessionRequest(homeDir=str(fake.home), takeOver=True))

        # Asked as soon as the ticket is there, with no time to end since
        assert not is_alive(first_pid)
        # And it had its chance to end in order, before any SIGKILL
        assert (fake.dir / "hangup").exists()
        await first_task

    asyncio.run(scenario())


def test_a_request_waits_for_a_session_that_no_page_has_any_more(fake):
    async def scenario():
        first, first_task = await _open(fake.home)
        first_pid = fake.pid()
        first.type("stubborn\n")
        await first.read_until(b"stubborn")
        first.disconnect()
        # The process got its SIGHUP, and takes a moment to end
        while not (fake.dir / "hangup").exists():
            await asyncio.sleep(0.01)
        assert is_alive(first_pid)

        second, second_task = await _open(fake.home, start="resume")

        assert not is_alive(first_pid)
        # The conversation starts as asked, unlike that of a takeover
        assert fake.args()[-2:] == ["--", "--resume"]
        await first_task
        second.type("exit 0\n")
        await second.closing()
        await second_task

    asyncio.run(asyncio.wait_for(scenario(), 2 * WAIT))


def test_a_closed_websocket_ends_a_process_that_reads_nothing(fake):
    async def scenario():
        peer, task = await _open(fake.home)
        pid = fake.pid()
        peer.type("deaf\n")
        await peer.read_until(b"deaf")

        # More than the pseudo-terminal holds, so that the writing waits
        peer.type("y" * 200_000)
        await asyncio.sleep(0.1)
        peer.disconnect()
        await asyncio.wait_for(task, WAIT)

        assert await _gone(pid)
        assert not claude.registry.has_session(os.path.realpath(fake.home))

    asyncio.run(scenario())


def test_a_page_that_reads_nothing_holds_up_the_process_but_not_a_take_over(fake):
    async def scenario():
        peer, task = await _open(fake.home, room=4)
        pid = fake.pid()
        peer.type("flood\n")

        # The process stops writing: nobody keeps what the page does not read
        written = fake.dir / "written"
        await asyncio.sleep(0.5)
        before = written.read_text()
        await asyncio.sleep(0.5)
        assert written.read_text() == before

        request = SessionRequest(homeDir=str(fake.home), takeOver=True)
        answer = await asyncio.wait_for(request_session(request), WAIT)
        assert answer.ticket
        assert not is_alive(pid)
        await task

    asyncio.run(scenario())


def test_a_process_may_write_while_it_ends(fake):
    async def scenario():
        peer, task = await _open(fake.home)
        peer.type("goodbye\n")
        await peer.read_until(b"goodbye")

        peer.disconnect()
        await asyncio.wait_for(task, WAIT)

        # It ended on its own, and not at the SIGKILL, waiting for a page that
        # reads nothing any more
        assert (fake.dir / "goodbye").exists()

    asyncio.run(scenario())


def test_a_process_that_ignores_the_hangup_and_writes_without_end_is_killed(fake, monkeypatch):
    monkeypatch.setattr(claude_sessions, "HANG_UP_SECONDS", 0.3)

    async def scenario():
        peer, task = await _open(fake.home)
        pid = fake.pid()
        peer.type("immune\n")
        await peer.read_until(b"immune")
        peer.type("flood\n")
        await peer.read_until(b"xxx")

        peer.disconnect()
        await asyncio.wait_for(task, WAIT)
        assert not is_alive(pid)

    asyncio.run(scenario())


def test_reading_for_nobody_lets_the_backend_do_its_other_work(monkeypatch):
    # A process that always has output to read, for a while
    left = iter([b"x"] * 1000)

    async def read_output(master):
        return next(left, b"")

    monkeypatch.setattr(claude_sessions, "_read_output", read_output)

    async def scenario():
        discard = asyncio.create_task(claude_sessions._discard_output(0))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert not discard.done()
        await discard

    asyncio.run(scenario())


def test_what_a_process_that_ended_left_behind_ends_too(fake):
    async def scenario():
        peer, task = await _open(fake.home)
        peer.type("child\n")
        await peer.read_until(b"child")
        child = int((fake.dir / "child").read_text())

        peer.type("exit 0\n")
        await peer.closing()
        await task

        assert await _gone(child)

    asyncio.run(scenario())


def test_a_ticket_for_a_program_with_a_session_without_taking_it_over_raises():
    registry = Registry()

    async def scenario():
        await registry.issue_ticket("/p", ["cmd"], 80, 24, take_over=False)
        with pytest.raises(SessionInUse):
            await registry.issue_ticket("/p", ["cmd"], 80, 24, take_over=False)
        await registry.issue_ticket("/q", ["cmd"], 80, 24, take_over=False)

    asyncio.run(scenario())


def test_a_program_saved_as_its_artifact_gets_a_session(fake, tmp_path):
    home_dir = tmp_path / "artifact"
    home_dir.mkdir()
    (home_dir / TOPOLOGY_FILENAME).write_text("name: p\n")

    async def scenario():
        answer = await request_session(SessionRequest(homeDir=str(home_dir)))
        assert answer.ticket

    asyncio.run(scenario())


def test_a_program_that_is_not_saved_gets_no_session(fake, tmp_path):
    async def scenario():
        with pytest.raises(HTTPException) as refused:
            await request_session(SessionRequest(homeDir=str(tmp_path / "nothing")))
        assert refused.value.status_code == 404

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "setting",
    [
        (CLAUDE_CODE_ENV_VAR, "no"),
        (PORT_ENV_VAR, None),
        (HOST_ENV_VAR, "192.168.1.5"),
        (TOKEN_ENV_VAR, "another"),
        ("DEBASHER_WEBUI_BIN_DIR", "/nonexistent"),
    ],
)
def test_a_backend_that_offers_no_session_answers_503(fake, monkeypatch, setting):
    name, value = setting
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    if name == "DEBASHER_WEBUI_BIN_DIR":
        # The lookup falls back to the build and the local install.
        monkeypatch.setattr(claude, "find_bin_tool", lambda name: None)
        monkeypatch.setattr("api.routers.webui.find_bin_tool", lambda name: None)

    async def scenario():
        with pytest.raises(HTTPException) as refused:
            await request_session(SessionRequest(homeDir=str(fake.home)))
        assert refused.value.status_code == 503
        assert refused.value.detail

    asyncio.run(scenario())
