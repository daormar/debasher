"""
Starts the backend of the web UI for debasher_webui, so that the token file
follows the backend that owns the port: the address is bound first, the token
file written only then, the bound socket handed to uvicorn, and the token file
removed, when uvicorn stops, before the port is released.

The token file (webui-<port>.token, in the user's private runtime directory)
holds the token of the backend for debasher_mcp to read by itself, with the PID
of the backend and the time at which it started, so that a token file left by
a backend that died is not taken for that of a live one.
"""

import argparse
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
from pathlib import Path

import uvicorn

from .token_auth import (
    DEFAULT_HOST,
    HOST_ENV_VAR,
    PORT_ENV_VAR,
    TOKEN_ENV_VAR,
    format_url_host,
    is_every_address,
)

DEFAULT_PORT = 8000


def get_token_dir() -> Path:
    """Takes nothing; returns the directory of the token files:
    $XDG_RUNTIME_DIR/debasher, or ~/.debasher/run without XDG_RUNTIME_DIR."""
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
    if runtime_dir:
        return Path(runtime_dir) / "debasher"
    return Path.home() / ".debasher" / "run"


def get_token_file_path(port: int) -> Path:
    """Takes a port; returns the path of the token file of the backend that
    listens on that port."""
    return get_token_dir() / f"webui-{port}.token"


def get_process_start_time(pid: int) -> str:
    """
    Takes a PID; returns the time at which the process `pid` started, as
    `ps -o lstart=` prints it, or an empty string when that cannot be told
    (as where there is no ps, in a slim container image).
    """
    # debasher_mcp compares the time with the same command: the C locale and
    # UTC make both read the same text whatever their environment.
    env = {**os.environ, "LC_ALL": "C", "TZ": "UTC"}
    try:
        result = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(pid)],
            capture_output=True, text=True, env=env, check=False,
        )
    except OSError:
        return ""
    return result.stdout.strip()


def prepare_private_dir(directory: Path) -> bool:
    """
    Takes a directory; returns True when the directory is fit for the token
    file: the user's own, with no access for anyone else. Creates
    `directory`, readable only by the user, if it is missing.
    """
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = directory.stat()
    except OSError:
        return False
    return info.st_uid == os.getuid() and info.st_mode & 0o077 == 0


def write_token_file(path: Path, token: str, pid: int, started: str) -> None:
    """
    Takes the path of the token file, the token, the PID of the backend and
    the time at which it started; returns nothing. Writes the token file
    atomically, readable only by the user.
    """
    # A new temporary file, readable only by the user from the start, then
    # takes the name of the token file, so that a reader never sees half of it.
    content = json.dumps({"token": token, "pid": pid, "started": started})
    temp_path = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
    fd = os.open(temp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(content)
        os.replace(temp_path, path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def holds_token(path: Path, token: str) -> bool:
    """Takes the path of a token file and a token; returns True when the file
    holds that token, and False for a file that holds another one, is not a
    token file or does not exist."""
    try:
        return json.loads(path.read_text()).get("token") == token
    except (OSError, ValueError, AttributeError):
        return False


def remove_token_file(path: Path, token: str) -> None:
    """Takes the path of the token file and the token; returns nothing.
    Removes the token file if it still holds `token`, and not another's."""
    if holds_token(path, token):
        try:
            path.unlink()
        except OSError:
            pass


def bind(host: str, port: int) -> socket.socket:
    """
    Takes a host and a port; returns a socket bound to them and listening.
    Raises OSError when the address cannot be bound.
    """
    # Never SO_REUSEPORT, which would let another process bind the same port.
    family, kind, proto, _, address = socket.getaddrinfo(
        host or None, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE
    )[0]
    sock = socket.socket(family, kind, proto)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(address)
        sock.listen(2048)
    except BaseException:
        sock.close()
        raise
    return sock


def make_token_url(host: str, port: int, token: str) -> str:
    """Takes the host and port that the backend listens on and the token;
    returns the address of the web UI that holds the token."""
    # No browser opens the address of every address: the local machine does,
    # by the name that a person knows it by. The page keeps the token in the
    # storage of its origin, so the user opens the web UI by this name again.
    shown = "localhost" if is_every_address(host) else format_url_host(host)
    return f"http://{shown}:{port}/#token={token}"


def exit_on_signal(signum, frame):
    """
    Takes a signal number and a frame, as a signal handler; returns nothing.
    Raises SystemExit(128 + signum), so that the backend ends through the
    cleanup of main.
    """
    # uvicorn stops on SIGTERM and SIGINT and then raises the signal again
    # with the handler found before it, and the default one of SIGTERM would
    # end the process before the token file is removed.
    raise SystemExit(128 + signum)


def stop_on_hangup(signum, frame):
    """
    Takes a signal number and a frame, as the handler of SIGHUP; returns
    nothing. Sends SIGTERM to the backend itself, so that the backend stops
    as on SIGTERM when its terminal closes.
    """
    # uvicorn leaves SIGHUP alone: through SIGTERM the backend ends in order
    # and removes the token file.
    signal.raise_signal(signal.SIGTERM)


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Takes the command line arguments; returns them parsed: `host` and
    `port`. Ends with SystemExit(2) and the usage on an unknown argument or a
    value that is missing or does not fit."""
    # debasher_webui passes on all its arguments but --token and --help, so the
    # usage is that of debasher_webui. An abbreviated option would make a
    # misspelt one work by chance
    parser = argparse.ArgumentParser(
        prog="debasher_webui",
        usage="debasher_webui [--host <string>] [--port <int>] [--token <string>] [--help]",
        allow_abbrev=False,
    )
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Takes the command line arguments; returns the exit status: 1 when the
    address cannot be bound, else 0 once uvicorn stops. Runs the backend; a
    failure of uvicorn ends it through SystemExit, with the status of
    uvicorn, after the token file is removed."""
    args = parse_args(argv)

    signal.signal(signal.SIGTERM, exit_on_signal)
    signal.signal(signal.SIGHUP, stop_on_hangup)

    token = os.environ.get(TOKEN_ENV_VAR) or secrets.token_hex(24)
    os.environ[TOKEN_ENV_VAR] = token
    os.environ[HOST_ENV_VAR] = args.host
    os.environ[PORT_ENV_VAR] = str(args.port)

    try:
        sock = bind(args.host, args.port)
    except OSError as err:
        print(f"debasher_webui: cannot listen on {args.host}:{args.port}: {err}", file=sys.stderr)
        return 1

    # A copy of the socket keeps the port bound after uvicorn closes its own,
    # until the token file is removed.
    held = sock.dup()
    path = get_token_file_path(args.port)
    try:
        # Without the time at which the backend started, debasher_mcp could
        # not tell it from a process that took its PID after it died.
        started = get_process_start_time(os.getpid())
        if not started:
            print(
                "debasher_webui: cannot tell when this process started (is ps "
                "installed?): no token file written, so debasher_mcp will not "
                "find the token",
                file=sys.stderr,
            )
        elif prepare_private_dir(path.parent):
            write_token_file(path, token, os.getpid(), started)
        else:
            print(
                f"debasher_webui: {path.parent} is not private to you: no token file "
                "written, so debasher_mcp will not find the token",
                file=sys.stderr,
            )

        print(
            "Open the web interface at this address, which holds its token:\n\n"
            f"    {make_token_url(args.host, args.port, token)}\n",
            file=sys.stderr,
        )

        config = uvicorn.Config("api.main:app", host=args.host, port=args.port)
        uvicorn.Server(config).run(sockets=[sock])
    finally:
        remove_token_file(path, token)
        held.close()
        sock.close()
    # Reached only when uvicorn stopped normally: it reports a failure by
    # exiting (a module that cannot be imported, a failed startup).
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(128 + signal.SIGINT)
