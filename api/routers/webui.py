import os

from fastapi import APIRouter
from pydantic import BaseModel

from ..paths import find_bin_tool
from ..serve import get_token_file_path, holds_token
from ..token_auth import (
    HOST_ENV_VAR,
    PORT_ENV_VAR,
    TOKEN_ENV_VAR,
    format_url_host,
    is_every_address,
    is_loopback,
)

router = APIRouter(prefix="/api/webui", tags=["webui"])

# Set to "no" where Claude Code cannot work on the programs that this web UI
# saves, as where the directories of the backend are not those of the machine
# where debasher_claude would run.
CLAUDE_CODE_ENV_VAR = "DEBASHER_WEBUI_CLAUDE_CODE"

# What the command that starts Claude Code is run through, to run it where the
# backend runs: the Docker image sets it to the `docker compose exec` of its
# container, since the directories and the token file of the backend are
# there.
CLAUDE_CODE_PREFIX_ENV_VAR = "DEBASHER_WEBUI_CLAUDE_CODE_PREFIX"

# The command that installs Claude Code there, where it is not installed with
# the rest: the Docker image gives the one of its install-claude-code.
CLAUDE_CODE_INSTALL_ENV_VAR = "DEBASHER_WEBUI_CLAUDE_CODE_INSTALL"


class WebuiInfoResponse(BaseModel):
    claudeCode: bool
    claudeCodePrefix: str | None
    claudeCodeInstall: str | None
    backendUrl: str | None
    claudeCodeInPage: bool


def get_backend_url() -> str | None:
    """
    Takes nothing; returns the URL of the backend from its own machine,
    where debasher_claude runs: the address and port that the backend listens
    on, or the local machine when it listens on every address. Returns None
    for a backend that uvicorn started by hand.
    """
    # A backend that uvicorn started by hand does not know its port
    port = os.environ.get(PORT_ENV_VAR)
    if not port:
        return None
    host = os.environ.get(HOST_ENV_VAR, "")
    # A backend on every address is reached from its own machine through the
    # loopback address 127.0.0.1, whatever that machine resolves localhost to.
    # A backend on "::" in a system whose IPv6 sockets take no IPv4
    # (bindv6only) is not reached there, and the user corrects the URL in the
    # dialog.
    return f"http://{'127.0.0.1' if is_every_address(host) else format_url_host(host)}:{port}"


def find_claude_in_page_refusal() -> str | None:
    """
    Takes nothing; returns why this backend offers no session of Claude Code
    in the page, or None when it does.
    """
    if os.environ.get(CLAUDE_CODE_ENV_VAR) == "no":
        return f"This web UI does not offer Claude Code ({CLAUDE_CODE_ENV_VAR} is no)"

    # The MCP server of a session has to reach the backend, or every tool of
    # the session would fail. First it needs the URL of the backend, which one
    # that uvicorn started by hand does not know
    if get_backend_url() is None:
        return (
            "This backend does not know its own address: start it with "
            "debasher_webui to run Claude Code in the page"
        )
    # It sends the token only to a loopback address
    host = os.environ.get(HOST_ENV_VAR, "")
    if not is_every_address(host) and not is_loopback(host):
        return (
            f"This backend listens on {host} alone, and the MCP server sends the "
            "token only to a loopback address: start it with --host 127.0.0.1 or "
            "0.0.0.0 to run Claude Code in the page"
        )
    # And it reads the token from the token file of the port, which the backend
    # may not have written, or another backend on that port may have replaced
    token_file = get_token_file_path(int(os.environ[PORT_ENV_VAR]))
    if not holds_token(token_file, os.environ.get(TOKEN_ENV_VAR, "")):
        return (
            f"The token of this backend is not in {token_file}, where the MCP "
            "server reads it: start debasher_webui again, which says why when it "
            "cannot write it"
        )

    if find_bin_tool("debasher_claude") is None:
        return "debasher_claude is not installed with this backend"
    return None


@router.get("/info", response_model=WebuiInfoResponse)
def get_webui_info() -> WebuiInfoResponse:
    """
    Takes nothing; returns what this web UI offers that depends on where it
    runs: whether the Help menu gives the command that starts Claude Code on
    a program, what that command is run through, the command that installs
    Claude Code there, the URL of the backend that the command names, and
    whether the backend runs Claude Code in the page.
    """
    return WebuiInfoResponse(
        claudeCode=os.environ.get(CLAUDE_CODE_ENV_VAR) != "no",
        claudeCodePrefix=os.environ.get(CLAUDE_CODE_PREFIX_ENV_VAR) or None,
        claudeCodeInstall=os.environ.get(CLAUDE_CODE_INSTALL_ENV_VAR) or None,
        backendUrl=get_backend_url(),
        claudeCodeInPage=find_claude_in_page_refusal() is None,
    )
