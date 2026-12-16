import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

import { requestClaudeSession, buildTerminalUrl } from "../api/claudeTerminalApi";
import type { ClaudeConversation } from "../models/claudeCommand";
import { describeEnding, readExitStatus, describeRefusal, buildResizeMessage } from "../models/claudeTerminal";

// The session of Claude Code in the page of the open program (see "Claude
// Code in the page" in doc/design_doc_webui.md): one per editor, which lives
// as long as its WebSocket, and which the terminal panel shows. The provider
// owns the WebSocket; the panel gives it a terminal to write into.

// "none" while the editor has no panel: before its first session, and once
// the user ended or closed one; "ended" keeps the panel, with why the session
// ended on its own.
export type TerminalPhase = "none" | "starting" | "running" | "ended";

// The terminal of the panel, as the session sees it.
export interface TerminalSink {
  write: (data: Uint8Array) => void;
  size: () => { cols: number; rows: number };
  reset: () => void;
}

export interface ClaudeTerminal {
  phase: TerminalPhase;
  // Whether the panel shows; a hidden panel keeps its session.
  visible: boolean;
  // Why the session ended, or why it could not start.
  notice: string | null;
  // Whether the program has a session in another page, which this one can
  // take over.
  takeOverOffered: boolean;
  start: (conversation: ClaudeConversation, takeOver?: boolean) => void;
  // Ends the session, if any, and takes the panel away: a new one starts
  // from the Help menu.
  end: () => void;
  setVisible: (visible: boolean) => void;
  attach: (sink: TerminalSink) => () => void;
  type: (data: Uint8Array<ArrayBuffer>) => void;
  resize: (cols: number, rows: number) => void;
}

// The size of a terminal that the panel has not measured yet.
const DEFAULT_SIZE = { cols: 80, rows: 24 };

const NO_TERMINAL: ClaudeTerminal = {
  phase: "none",
  visible: false,
  notice: null,
  takeOverOffered: false,
  start: () => {},
  end: () => {},
  setVisible: () => {},
  attach: () => () => {},
  type: () => {},
  resize: () => {},
};

const ClaudeTerminalContext = createContext<ClaudeTerminal>(NO_TERMINAL);

// Takes nothing; returns the session of the editor, or one that does nothing
// outside an editor (a dialog tested on its own).
export function useClaudeTerminal(): ClaudeTerminal {
  return useContext(ClaudeTerminalContext);
}

// Takes a phase; returns true when the session is starting or running.
export function isSessionActive(phase: TerminalPhase): boolean {
  return phase === "starting" || phase === "running";
}

interface Props {
  // The home directory of the program, empty while it was never saved.
  homeDir: string;
  children: ReactNode;
}

// Takes the home directory of the program and the children; gives them the
// session of Claude Code in the page of that program, and owns its WebSocket.
export function ClaudeTerminalProvider({ homeDir, children }: Props) {

  const [phase, setPhase] = useState<TerminalPhase>("none");
  const [visible, setVisible] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [takeOverOffered, setTakeOverOffered] = useState(false);

  const socketRef = useRef<WebSocket | null>(null);
  const sinkRef = useRef<TerminalSink | null>(null);
  // What the session wrote before the panel gave it a terminal.
  const pendingRef = useRef<Uint8Array[]>([]);
  // Each start supersedes the ones before it.
  const attemptRef = useRef(0);
  // Whether the request of the latest start waits for its answer.
  const requestingRef = useRef(false);

  // Takes bytes of the session; writes them to the terminal of the panel, or
  // keeps them until the panel gives one.
  const write = useCallback((data: Uint8Array) => {
    if (sinkRef.current) {
      sinkRef.current.write(data);
    } else {
      pendingRef.current.push(data);
    }
  }, []);

  // Takes a ticket; returns nothing. Opens the WebSocket of the session that
  // the ticket opens, and follows the session until the WebSocket closes.
  const openSocket = useCallback((ticket: string) => {
    const socket = new WebSocket(buildTerminalUrl(ticket));
    // The bytes of the terminal come as an ArrayBuffer, read at once, and not
    // as a Blob, which is read later
    socket.binaryType = "arraybuffer";
    socketRef.current = socket;
    // The exit status comes in a message of its own, before the close
    let exitStatus: number | null = null;

    socket.onopen = () => {
      setPhase("running");
      // The panel may have changed size while the session started
      const measured = sinkRef.current?.size();
      if (measured) {
        socket.send(buildResizeMessage(measured.cols, measured.rows));
      }
    };
    socket.onmessage = event => {
      // A text controls the session; anything else is output of the terminal
      if (typeof event.data === "string") {
        exitStatus = readExitStatus(event.data) ?? exitStatus;
      } else {
        write(new Uint8Array(event.data));
      }
    };
    socket.onclose = event => {
      // The user ended this session, and maybe started another, meanwhile
      if (socketRef.current !== socket) {
        return;
      }
      socketRef.current = null;
      setPhase("ended");
      setNotice(describeEnding(event.code, exitStatus));
    };
  }, [write]);

  // Takes how the conversation starts and whether to take the session over;
  // returns nothing. Asks for a ticket and opens the WebSocket of the session,
  // or records why the request was refused. Does nothing without a saved
  // program, or while a request or a session is under way.
  const start = useCallback(async (conversation: ClaudeConversation, takeOver = false) => {
    if (!homeDir || requestingRef.current || socketRef.current) {
      return;
    }
    const attempt = ++attemptRef.current;

    // Show the panel, with nothing left of the session before
    setVisible(true);
    setPhase("starting");
    setNotice(null);
    setTakeOverOffered(false);
    pendingRef.current = [];
    sinkRef.current?.reset();

    // Ask for the ticket
    const size = sinkRef.current?.size() ?? DEFAULT_SIZE;
    let answer;
    requestingRef.current = true;
    try {
      answer = await requestClaudeSession({ homeDir, start: conversation, ...size, takeOver });
    } catch {
      if (attempt === attemptRef.current) {
        setPhase("ended");
        setNotice("The backend did not answer.");
      }
      return;
    } finally {
      // After "End", another start may have its own request under way
      if (attempt === attemptRef.current) {
        requestingRef.current = false;
      }
    }

    // The user pressed "End", or left the editor, while the request waited
    if (attempt !== attemptRef.current) {
      return;
    }

    // With the ticket, open the WebSocket of the session; without it, say why
    // the backend refused
    if ("ticket" in answer) {
      openSocket(answer.ticket);
    } else {
      setPhase("ended");
      setNotice(describeRefusal(answer.status, answer.detail));
      // 409: the program has a session in another page
      setTakeOverOffered(answer.status === 409);
    }
  }, [homeDir, openSocket]);

  // Takes nothing; returns nothing. Ends the session, if any, and takes the
  // panel away.
  const end = useCallback(() => {
    // A request still waiting for its answer opens nothing once it comes, and
    // holds up no other start
    attemptRef.current++;
    requestingRef.current = false;
    const socket = socketRef.current;
    socketRef.current = null;
    socket?.close();
    pendingRef.current = [];
    setPhase("none");
    setVisible(false);
    setNotice(null);
    setTakeOverOffered(false);
  }, []);

  // Takes the terminal of the panel; returns the function that detaches it.
  // Writes into it what the session wrote before.
  const attach = useCallback((sink: TerminalSink) => {
    sinkRef.current = sink;
    for (const data of pendingRef.current) {
      sink.write(data);
    }
    pendingRef.current = [];
    return () => {
      if (sinkRef.current === sink) {
        sinkRef.current = null;
      }
    };
  }, []);

  // Takes the bytes that the user typed; returns nothing. Sends them to the
  // session while its WebSocket is open.
  const type = useCallback((data: Uint8Array<ArrayBuffer>) => {
    const socket = socketRef.current;
    if (socket?.readyState === WebSocket.OPEN) {
      socket.send(data);
    }
  }, []);

  // Takes the size of the terminal; returns nothing. Sends it to the session
  // while its WebSocket is open.
  const resize = useCallback((cols: number, rows: number) => {
    const socket = socketRef.current;
    if (socket?.readyState === WebSocket.OPEN) {
      socket.send(buildResizeMessage(cols, rows));
    }
  }, []);

  // Leaving the editor ends its session.
  useEffect(() => () => {
    attemptRef.current++;
    socketRef.current?.close();
    socketRef.current = null;
  }, []);

  const value = useMemo<ClaudeTerminal>(() => ({
    phase,
    visible,
    notice,
    takeOverOffered,
    start,
    end,
    setVisible,
    attach,
    type,
    resize,
  }), [phase, visible, notice, takeOverOffered, start, end, attach, type, resize]);

  return (
    <ClaudeTerminalContext.Provider value={value}>
      {children}
    </ClaudeTerminalContext.Provider>
  );

}
