"""The sessions in the page through a real backend, as a page reaches them: the
requests and the WebSocket go through uvicorn, the middleware and the routes."""

import json
import os
import signal
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

# The backend needs the dependencies of the API, and the page that the tests
# play opens a WebSocket (see test_fs_browse.py).
pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")
pytest.importorskip("websockets.sync.client")

from websockets.exceptions import ConnectionClosed  # noqa: E402
from websockets.sync.client import connect  # noqa: E402

from api.claude_sessions import CLOSE_BAD_TICKET  # noqa: E402
from api.routers.claude import TERMINAL_PATH  # noqa: E402
from api.topology import TOPOLOGY_FILENAME  # noqa: E402
from test_claude_sessions import FAKE_LAUNCHER, WAIT, is_alive  # noqa: E402
from test_serve import _free_port, _wait_for  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]

TOKEN = "s3cret"


class Backend:
    """A backend started with api/serve.py on a free port, with the stand-in
    launcher of test_claude_sessions.py and a saved program."""

    def __init__(self, tmp_path: Path) -> None:
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        launcher = bin_dir / "debasher_claude"
        launcher.write_text(f"#!{sys.executable}\n{FAKE_LAUNCHER}")
        launcher.chmod(0o755)
        self.fake_dir = tmp_path / "fake"
        self.fake_dir.mkdir()
        runtime_dir = tmp_path / "runtime"
        runtime_dir.mkdir(mode=0o700)
        self.home = tmp_path / "program"
        self.home.mkdir()
        (self.home / TOPOLOGY_FILENAME).write_text("name: p\n")

        self.port = _free_port()
        self.process = subprocess.Popen(
            [sys.executable, "-m", "api.serve", "--port", str(self.port)],
            cwd=REPO_ROOT,
            env={
                **os.environ,
                "DEBASHER_WEBUI_BIN_DIR": str(bin_dir),
                "DEBASHER_WEBUI_TOKEN": TOKEN,
                "FAKE_DIR": str(self.fake_dir),
                "XDG_RUNTIME_DIR": str(runtime_dir),
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def ask_session(self, **request) -> tuple[int, dict]:
        """Takes the fields of a request for a session on the program, over
        its home directory; returns the status and the body of the answer.
        Raises URLError while the backend does not listen."""
        http_request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/claude/session",
            json.dumps({"homeDir": str(self.home), **request}).encode(),
            {"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"},
        )
        try:
            with urllib.request.urlopen(http_request, timeout=WAIT) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as err:
            return err.code, json.load(err)

    def is_listening(self) -> bool:
        """Returns True once the backend answers."""
        try:
            self.ask_session(homeDir="")
            return True
        except urllib.error.URLError:
            return False

    def open_websocket(self, ticket: str):
        """Takes a ticket; returns the WebSocket opened with it."""
        return connect(
            f"ws://127.0.0.1:{self.port}{TERMINAL_PATH}?ticket={ticket}", open_timeout=WAIT
        )

    def stop(self) -> None:
        """Stops the backend, if it still runs."""
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:
                self.process.wait(WAIT)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()


@pytest.fixture
def backend(tmp_path):
    started = Backend(tmp_path)
    try:
        assert _wait_for(started.is_listening)
        yield started
    finally:
        started.stop()


def _read_until(websocket, marker: bytes) -> bytes:
    """Takes a WebSocket and some bytes; returns what the session wrote, once
    it holds those bytes."""
    output = b""
    while marker not in output:
        output += websocket.recv(timeout=WAIT)
    return output


def test_a_request_that_does_not_fit_gets_no_session(backend, tmp_path):
    assert backend.ask_session(homeDir="  ")[0] == 400
    assert backend.ask_session(homeDir=str(tmp_path / "nothing"))[0] == 404
    assert backend.ask_session(cols=0)[0] == 422
    assert backend.ask_session(rows=1001)[0] == 422
    # A way of starting that is none of the three, such as a shell
    assert backend.ask_session(start="shell")[0] == 422
    assert not (backend.fake_dir / "args").exists()


def test_the_ticket_of_a_request_opens_the_session(backend):
    status, answer = backend.ask_session()
    assert status == 200

    with backend.open_websocket(answer["ticket"]) as websocket:
        assert b"READY" in _read_until(websocket, b"READY")


def test_the_page_learns_that_its_ticket_was_refused(backend):
    with backend.open_websocket("forged") as websocket:
        with pytest.raises(ConnectionClosed) as closed:
            websocket.recv(timeout=WAIT)

    assert closed.value.rcvd.code == CLOSE_BAD_TICKET


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGKILL])
def test_no_session_outlives_its_backend(backend, signum):
    _, answer = backend.ask_session()
    with backend.open_websocket(answer["ticket"]) as websocket:
        _read_until(websocket, b"READY")
        # A process that reads nothing does not notice by itself that its
        # terminal is gone: only a signal ends it
        websocket.send(b"deaf\n")
        _read_until(websocket, b"deaf")
        pid = int((backend.fake_dir / "pid").read_text())

        backend.process.send_signal(signum)
        backend.process.wait(WAIT)

        assert _wait_for(lambda: not is_alive(pid))
