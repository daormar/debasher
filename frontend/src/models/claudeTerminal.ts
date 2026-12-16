// What the terminal panel says about a session of Claude Code in the page
// (see "The terminal panel" in doc/design_doc_webui.md), from the answer of
// the request for a session and from how its WebSocket closed.

// "none" while the editor has no panel: before its first session, and once
// the user ended or closed one; "ended" keeps the panel, with why the session
// ended on its own.
export type TerminalPhase = "none" | "starting" | "running" | "ended";

// Takes the phase of the session and the notice of how it ended; returns what
// the editor says of the session, null when there is nothing to say.
export function describePhase(phase: TerminalPhase, notice: string | null): string | null {
  switch (phase) {
    case "starting":
      return "Starting...";
    case "running":
      return "Running";
    default:
      return notice;
  }
}

// Closing codes of the WebSocket that the backend gives: the end of the
// process, after the message with its exit status; a ticket that is unknown
// or expired; a session that another tab took over.
export const CLOSE_NORMAL = 1000;
export const CLOSE_BAD_TICKET = 1008;
export const CLOSE_TAKEN_OVER = 4001;

// Takes a text message of the backend; returns the exit status of the process
// that the message carries (sent just before the WebSocket closes), or null
// for any other message.
export function readExitStatus(text: string): number | null {
  try {
    const message = JSON.parse(text);
    return typeof message?.exit === "number" ? message.exit : null;
  } catch {
    return null;
  }
}

// Takes a number of columns and of rows; returns the control message of the
// page that gives the terminal that size.
export function buildResizeMessage(cols: number, rows: number): string {
  return JSON.stringify({ resize: [cols, rows] });
}

// Takes the closing code of the WebSocket and the exit status that the
// backend gave before (null if it gave none); returns why the session ended,
// in words.
export function describeEnding(code: number, exitStatus: number | null): string {
  if (code === CLOSE_TAKEN_OVER) {
    return "The session was opened in another page.";
  }
  if (code === CLOSE_BAD_TICKET) {
    return "The session could not open: another page may have taken this program over.";
  }
  if (exitStatus !== null) {
    if (exitStatus === 0) {
      return "Claude Code ended.";
    }
    return exitStatus < 0
      ? `Claude Code ended, killed by signal ${-exitStatus}.`
      : `Claude Code ended with exit status ${exitStatus}.`;
  }
  return "The connection to the backend was lost: it may have stopped.";
}

// Takes the status and the detail of a refused request for a session; returns
// what the panel says to the user.
export function describeRefusal(status: number, detail: string): string {
  switch (status) {
    case 404:
      return "Claude Code works on a program saved in its home directory: save this one first.";
    case 409:
      return "Claude Code is already open on this program in another page.";
    case 503:
      // The backend words why.
      return detail ? `${detail}.` : "Claude Code cannot run in the page here.";
    default:
      return detail
        ? `The session could not start (${status}): ${detail}.`
        : `The session could not start (${status}).`;
  }
}

// Takes whether the program has unsaved changes and whether a session in the
// page is active; returns what "Close" of the program asks before it leaves
// the editor, or null when it has nothing to lose.
export function composeCloseQuestion(unsavedChanges: boolean, sessionActive: boolean): string | null {
  if (unsavedChanges && sessionActive) {
    return "Close the program? The changes made since it was last saved are lost, and the session of Claude Code ends.";
  }
  if (unsavedChanges) {
    return "Close the program? The changes made since it was last saved are lost.";
  }
  if (sessionActive) {
    return "Close the program? The session of Claude Code ends.";
  }
  return null;
}
