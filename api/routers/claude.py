import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, WebSocket
from pydantic import BaseModel, Field

from .. import persistence
from ..claude_sessions import (
    CLOSE_BAD_TICKET,
    Registry,
    SessionInUse,
    Start,
    TerminalSession,
    build_claude_command,
    make_session_env,
)
from ..paths import find_bin_tool
from .webui import get_backend_url, find_claude_in_page_refusal

router = APIRouter(prefix="/api/claude", tags=["claude"])

# The WebSocket of a session, which carries a ticket instead of the token.
TERMINAL_PATH = "/api/claude/terminal"

registry = Registry()


class SessionRequest(BaseModel):
    homeDir: str
    start: Start = "new"
    cols: int = Field(default=80, gt=0, le=1000)
    rows: int = Field(default=24, gt=0, le=1000)
    takeOver: bool = False


class SessionTicket(BaseModel):
    ticket: str


@router.post("/session", response_model=SessionTicket)
async def request_session(request: SessionRequest) -> SessionTicket:
    """
    Takes the request of a session; returns a ticket that opens a session of
    Claude Code in the page on the program saved in `homeDir`: a secret
    random text that serves once, within TICKET_SECONDS, under which the
    registry keeps the pending session (see "The ticket and the pending
    session" and "Opening a session in the page" in doc/design_doc_webui.md).
    Raises HTTPException 503 when this backend offers no session in the page,
    400 for an empty `homeDir`, 404 when no program is saved there and 409
    when another tab holds the session and the request does not take it over.
    """
    refusal = find_claude_in_page_refusal()
    # The address and the launcher are asked again for the command; with no
    # refusal both exist, and the check only tells the type checker so
    url = get_backend_url()
    launcher = find_bin_tool("debasher_claude")
    if refusal is not None or url is None or launcher is None:
        raise HTTPException(status_code=503, detail=refusal)

    if not request.homeDir.strip():
        raise HTTPException(status_code=400, detail="homeDir must not be empty")
    home_dir = os.path.realpath(Path(request.homeDir).expanduser())
    if not persistence.is_program_saved(home_dir):
        raise HTTPException(
            status_code=404, detail=f"No program is saved in {request.homeDir!r}"
        )

    # The command of the session is fixed here, from the program and the way
    # its conversation starts; a takeover ends the session of another tab and
    # always starts with the last conversation
    start = "continue" if request.takeOver else request.start
    command = build_claude_command(str(launcher), home_dir, url, start)
    try:
        ticket = await registry.issue_ticket(
            home_dir, command, request.cols, request.rows, request.takeOver
        )
    except SessionInUse:
        raise HTTPException(
            status_code=409,
            detail="Claude Code is already open on this program in another page",
        )
    return SessionTicket(ticket=ticket)


@router.websocket("/terminal")
async def relay_terminal(websocket: WebSocket, ticket: str = "") -> None:
    """
    Takes the WebSocket and a ticket of /session, which serves once; returns
    nothing, once the session ends. Relays the terminal of a session in the
    page: the bytes of the terminal both ways, and the control messages in
    JSON (see "The pseudo-terminal" in doc/design_doc_webui.md). For a ticket
    that is unknown or expired, accepts the WebSocket only to close it with
    CLOSE_BAD_TICKET.
    """
    session = TerminalSession()
    pending = registry.redeem_ticket(ticket, session)
    if pending is None:
        # A browser tells the page the closing code only of a WebSocket that
        # opened: refused before it is accepted, it would read as a lost
        # connection
        await websocket.accept()
        await websocket.close(code=CLOSE_BAD_TICKET)
        return
    await session.run(
        websocket,
        pending,
        make_session_env(dict(os.environ)),
        on_end=lambda: registry.remove_session(pending.home_dir, session),
    )
