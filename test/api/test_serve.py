import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

# The backend that api/serve.py starts needs the dependencies of the API.
pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

from api import serve, token_auth  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_the_token_file_is_private_and_holds_the_backend(tmp_path):
    directory = tmp_path / "debasher"
    assert serve.prepare_private_dir(directory)
    path = directory / "webui-8000.token"

    serve.write_token_file(path, "tok", os.getpid(), serve.get_process_start_time(os.getpid()))

    assert directory.stat().st_mode & 0o777 == 0o700
    assert path.stat().st_mode & 0o777 == 0o600
    content = json.loads(path.read_text())
    assert content["token"] == "tok"
    assert content["pid"] == os.getpid()
    assert content["started"] == serve.get_process_start_time(os.getpid()) != ""
    assert [p.name for p in directory.iterdir()] == ["webui-8000.token"]


def test_a_directory_open_to_others_is_not_private(tmp_path):
    directory = tmp_path / "debasher"
    directory.mkdir(mode=0o755)
    directory.chmod(0o755)

    assert not serve.prepare_private_dir(directory)


def test_the_token_file_of_another_backend_is_not_removed(tmp_path):
    path = tmp_path / "webui-8000.token"
    serve.write_token_file(path, "theirs", os.getpid(), "Sat Oct  3 16:14:33 2026")

    serve.remove_token_file(path, "mine")
    assert path.exists()

    serve.remove_token_file(path, "theirs")
    assert not path.exists()


def test_no_start_time_is_told_without_ps(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))

    assert serve.get_process_start_time(os.getpid()) == ""


def test_the_backend_listens_only_on_the_local_machine_unless_told_otherwise():
    # It speaks plain HTTP and runs every tool as its user: a default that
    # listened on every interface would expose it to the network
    assert serve.parse_args([]).host == "127.0.0.1"
    assert serve.parse_args(["--host", "0.0.0.0"]).host == "0.0.0.0"


@pytest.mark.parametrize(
    "args, complaint",
    [
        (["--prot", "9000"], "unrecognized arguments: --prot 9000"),
        # Not taken for --port
        (["--po", "9000"], "unrecognized arguments: --po 9000"),
        (["--host"], "argument --host: expected one argument"),
        (["--port", "abc"], "argument --port: invalid int value: 'abc'"),
    ],
)
def test_an_option_that_is_not_understood_is_refused(capsys, args, complaint):
    with pytest.raises(SystemExit) as refused:
        serve.parse_args(args)

    assert refused.value.code == 2
    error = capsys.readouterr().err
    assert complaint in error
    # The usage is that of debasher_webui, with the option that it keeps
    assert "[--token <string>]" in error


@pytest.mark.parametrize(
    "host, shown",
    [
        ("127.0.0.1", "127.0.0.1"),
        ("127.0.0.2", "127.0.0.2"),
        ("localhost", "localhost"),
        ("::1", "[::1]"),
        ("192.168.1.5", "192.168.1.5"),
        ("0.0.0.0", "localhost"),
        ("::", "localhost"),
    ],
)
def test_the_token_url_names_a_host_that_a_browser_opens_and_the_backend_accepts(host, shown):
    assert serve.make_token_url(host, 8001, "t") == f"http://{shown}:8001/#token=t"

    allowed = token_auth.get_allowed_hosts(host)
    # None: the backend checks no host
    assert allowed is None or token_auth.parse_host_name(f"{shown}:8001") in allowed


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _get(url, token=None):
    request = urllib.request.Request(url)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as err:
        return err.code
    except urllib.error.URLError:
        # Not listening yet.
        return None


def _start(port, env):
    return subprocess.Popen(
        [sys.executable, "-m", "api.serve", "--port", str(port)],
        cwd=REPO_ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )


def _wait_for(condition, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.1)
    return False


def test_a_backend_owns_its_token_file_from_bind_to_stop(tmp_path):
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir(mode=0o700)
    env = {**os.environ, "XDG_RUNTIME_DIR": str(runtime_dir)}
    env.pop("DEBASHER_WEBUI_TOKEN", None)
    port = _free_port()
    path = runtime_dir / "debasher" / f"webui-{port}.token"

    backend = _start(port, env)
    try:
        assert _wait_for(lambda: path.exists() and _get(f"http://127.0.0.1:{port}/") == 200)
        token = json.loads(path.read_text())["token"]

        assert _get(f"http://127.0.0.1:{port}/api/webui/info") == 401
        assert _get(f"http://127.0.0.1:{port}/api/webui/info", token) == 200

        # A second backend on the same port ends without touching the file.
        second = _start(port, env)
        assert second.wait(timeout=20) == 1
        assert json.loads(path.read_text())["token"] == token

        backend.send_signal(signal.SIGTERM)
        output, _ = backend.communicate(timeout=20)
    finally:
        if backend.poll() is None:
            backend.kill()

    assert f"http://127.0.0.1:{port}/#token={token}" in output
    assert not path.exists()


@pytest.mark.parametrize(
    "signum, status",
    [
        # Ctrl+C
        (signal.SIGINT, 128 + signal.SIGINT),
        (signal.SIGTERM, 128 + signal.SIGTERM),
        # A closed terminal, which the backend takes as a SIGTERM
        (signal.SIGHUP, 128 + signal.SIGTERM),
    ],
)
def test_a_backend_that_a_signal_stops_removes_its_token_file(tmp_path, signum, status):
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir(mode=0o700)
    port = _free_port()
    path = runtime_dir / "debasher" / f"webui-{port}.token"

    backend = _start(port, {**os.environ, "XDG_RUNTIME_DIR": str(runtime_dir)})
    try:
        assert _wait_for(lambda: path.exists() and _get(f"http://127.0.0.1:{port}/") == 200)

        backend.send_signal(signum)
        backend.communicate(timeout=20)
    finally:
        if backend.poll() is None:
            backend.kill()

    assert backend.returncode == status
    assert not path.exists()


def test_a_backend_without_ps_starts_with_no_token_file(tmp_path):
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir(mode=0o700)
    no_programs = tmp_path / "bin"
    no_programs.mkdir()
    env = {
        **os.environ,
        "XDG_RUNTIME_DIR": str(runtime_dir),
        "PATH": str(no_programs),
        "DEBASHER_WEBUI_TOKEN": "tok",
    }
    port = _free_port()

    backend = _start(port, env)
    try:
        assert _wait_for(lambda: _get(f"http://127.0.0.1:{port}/api/webui/info", "tok") == 200)
        assert not (runtime_dir / "debasher").exists()

        backend.send_signal(signal.SIGTERM)
        output, _ = backend.communicate(timeout=20)
    finally:
        if backend.poll() is None:
            backend.kill()

    assert "no token file written" in output
