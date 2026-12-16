"""
The token of the backend: every request but those for the page of the web UI
has to carry it in its Authorization header (`Bearer <token>`), since the
backend runs anything as the user who started it. The middleware also checks
the Host header, against a page whose own name was made to point to the local
machine (DNS rebinding).
"""

import ipaddress
import os
import secrets
from pathlib import Path

from starlette.responses import JSONResponse

# The token of the backend, which debasher_webui (api/serve.py) sets, and
# without which the backend does not start.
TOKEN_ENV_VAR = "DEBASHER_WEBUI_TOKEN"

# The address that the backend listens on, which api/serve.py sets; uvicorn
# started by hand listens on its default.
HOST_ENV_VAR = "DEBASHER_WEBUI_HOST"
DEFAULT_HOST = "127.0.0.1"

# The port that the backend listens on, which api/serve.py sets; unknown to a
# backend that uvicorn starts by hand.
PORT_ENV_VAR = "DEBASHER_WEBUI_PORT"

LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "[::1]"})

REFUSED_DETAIL = (
    "The backend refused the request: it carries no valid token. Open the "
    "address with the token (#token=...) that debasher_webui printed when it "
    "started."
)


def read_token_from_env() -> str:
    """Takes nothing; returns the token of the backend, from its environment
    variable. Raises RuntimeError when the variable is not set."""
    token = os.environ.get(TOKEN_ENV_VAR, "")
    if not token:
        raise RuntimeError(
            f"{TOKEN_ENV_VAR} is not set: start the backend with debasher_webui, "
            f"or set {TOKEN_ENV_VAR} to a token of your own"
        )
    return token


def is_every_address(host: str) -> bool:
    """Takes a host to listen on; returns True when the host means every
    address."""
    return host in ("", "0.0.0.0", "::")


def is_loopback(host: str) -> bool:
    """Takes a host; returns True when the host is localhost or a loopback
    address."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def format_url_host(host: str) -> str:
    """Takes a host; returns `host` as the host of a URL: an IPv6 address
    between brackets."""
    return f"[{host}]" if ":" in host else host


def get_allowed_hosts(listen_host: str) -> frozenset[str] | None:
    """
    Takes the host that the backend listens on; returns the hosts that a
    request may name in its Host header, or None when the backend listens on
    every address.
    """
    # A backend on every address cannot know every name that it is reached by.
    if is_every_address(listen_host):
        return None
    if is_loopback(listen_host):
        return LOOPBACK_NAMES
    return LOOPBACK_NAMES | {format_url_host(listen_host).lower()}


def parse_host_name(host_header: str) -> str:
    """Takes a Host header; returns its host, lowercase, without its port."""
    host_header = host_header.strip().lower()
    if host_header.startswith("["):
        return host_header[: host_header.find("]") + 1]
    return host_header.split(":", 1)[0]


def list_page_paths(static_dir: Path | None) -> frozenset[str]:
    """
    Takes the directory of the built frontend (or None); returns the paths of
    the page of the web UI, which a GET or HEAD reaches without the token:
    `/` and the files of the directory.
    """
    # The page is the same for every user and holds none of their data.
    paths = {"/"}
    if static_dir is not None and static_dir.is_dir():
        # The top level is enough: the page is a single file, with its
        # scripts and styles inside, beside the files of frontend/public. A
        # file in a subdirectory would need the token, which the browser
        # does not send for what the page loads itself.
        paths |= {f"/{entry.name}" for entry in static_dir.iterdir() if entry.is_file()}
    return frozenset(paths)


def parse_bearer_token(authorization: str) -> str | None:
    """Takes an Authorization header; returns its bearer token, or None when
    the scheme is not Bearer."""
    scheme, _, token = authorization.partition(" ")
    return token.strip() if scheme.lower() == "bearer" else None


class TokenAuthMiddleware:
    """
    Refuses every request without the token, but those for the page and the
    WebSockets of `ticketed`, whose route checks a ticket instead, since a
    browser cannot give a WebSocket the header of the token.
    """

    def __init__(
        self,
        app,
        token: str,
        hosts: frozenset[str] | None,
        pages: frozenset[str],
        ticketed: frozenset[str] = frozenset(),
    ):
        self.app = app
        self.token = token
        self.hosts = hosts
        self.pages = pages
        self.ticketed = ticketed

    def _has_token(self, headers: dict[bytes, bytes]) -> bool:
        """Takes the headers of a request; returns True when its
        Authorization header carries the token."""
        token = parse_bearer_token(headers.get(b"authorization", b"").decode("latin-1"))
        return token is not None and secrets.compare_digest(
            token.encode(), self.token.encode()
        )

    async def __call__(self, scope, receive, send):
        """Takes a request as ASGI gives it: `scope`, a dict that describes
        the request (its type, method, path and headers), and `receive` and
        `send`, the coroutines that read its body and write the answer;
        returns nothing. Passes the request on to the backend, or refuses it
        for its host (400) or its token (401); a WebSocket refused for either
        gets 403."""
        # What is not a request, such as the start and the stop of the
        # server (lifespan), goes on unchecked
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        # ASGI gives the headers as pairs of bytes, with lowercase names
        headers = dict(scope["headers"])

        # The host first, for every request, the page and the WebSocket of a
        # session included: no hosts to check on a backend on every address
        if self.hosts is not None:
            host = headers.get(b"host")
            if host is None or parse_host_name(host.decode("latin-1")) not in self.hosts:
                await self._refuse(scope, receive, send, 400, "Unknown host")
                return

        # Then the token, which the page and the WebSocket of a session alone
        # are spared: the page holds no data, the WebSocket carries a ticket
        # that its route checks
        is_page = (
            scope["type"] == "http"
            and scope["method"] in ("GET", "HEAD")
            and scope["path"] in self.pages
        )
        is_ticketed = scope["type"] == "websocket" and scope["path"] in self.ticketed
        if is_page or is_ticketed or self._has_token(headers):
            await self.app(scope, receive, send)
            return

        await self._refuse(scope, receive, send, 401, REFUSED_DETAIL)

    async def _refuse(self, scope, receive, send, status: int, detail: str):
        """Takes the ASGI `scope`, `receive` and `send` of a request (see
        __call__), the HTTP status of the refusal and the text of its
        `detail`; returns nothing. Answers an HTTP request with `status` and
        `{"detail": detail}`, and closes a WebSocket before it is accepted,
        which uvicorn answers with 403 whatever the status."""
        if scope["type"] == "websocket":
            # 1008, a policy violation, says it only to whoever reads this
            # code: no closing code reaches a WebSocket that never opened
            await send({"type": "websocket.close", "code": 1008})
            return
        await JSONResponse({"detail": detail}, status_code=status)(scope, receive, send)
