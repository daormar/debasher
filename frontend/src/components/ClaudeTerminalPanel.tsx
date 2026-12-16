import { useEffect, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";

import { describePhase } from "../models/claudeTerminal";
import { useClaudeTerminal, type ClaudeTerminal } from "../store/ClaudeTerminalContext";

// The terminal panel: at the bottom of the editor, across its whole width,
// the terminal of the session of Claude Code in the page (see "The terminal
// panel" in doc/design_doc_webui.md). Its upper edge changes its height; a
// hidden panel keeps its session, and its terminal, and leaves a mini window
// on the canvas (ClaudeTerminalMini) to show it again. "End", or "Close" once
// the session ended, takes it away: a new session starts from the Help menu.

const DEFAULT_HEIGHT = 320;
const MIN_HEIGHT = 120;
// What the panel leaves above it, for the toolbar and some canvas.
const ROOM_ABOVE = 200;

// Light, as the canvas above it, which a dark terminal stood out from too
// much. The backend starts Claude Code with its light theme to match.
const TERMINAL_THEME = {
  background: "#ffffff",
  foreground: "#1e1e1e",
  cursor: "#1e1e1e",
  cursorAccent: "#ffffff",
  selectionBackground: "#add6ff",
};

const encoder = new TextEncoder();

// Takes nothing; shows the panel of the session of the editor, or nothing
// while the editor has no panel.
export default function ClaudeTerminalPanel() {

  const terminal = useClaudeTerminal();
  const { phase, visible, notice, takeOverOffered } = terminal;

  // Kept in the tab only.
  const [height, setHeight] = useState(DEFAULT_HEIGHT);

  if (phase === "none") {
    return null;
  }

  // Takes the press on the upper edge; returns nothing. Follows the pointer
  // to change the height, until it is released.
  function startResize(event: ReactPointerEvent<HTMLDivElement>) {
    event.preventDefault();
    const startY = event.clientY;
    // The height that shows, which a small window makes less than the kept one
    const startHeight = Math.min(height, getMaxHeight());
    function onMove(move: PointerEvent) {
      setHeight(Math.min(getMaxHeight(), Math.max(MIN_HEIGHT, startHeight + startY - move.clientY)));
    }
    function onUp() {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    }
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  // While the session runs, its terminal says it all
  const status = phase === "running" ? null : describePhase(phase, notice);

  return (

    <section
      aria-label="Claude Code terminal"
      // The canvas (React Flow) leaves alone the keys pressed in here, such as
      // the one that deletes the selected process
      className="nokey"
      // Takes the focus when the user presses its head: the browser would give
      // it to the page, and the next key would reach the canvas
      tabIndex={-1}
      style={{
        outline: "none",
        display: visible ? "flex" : "none",
        flexDirection: "column",
        height,
        // The same limit as getMaxHeight, which the browser keeps when the
        // window shrinks
        maxHeight: `max(${MIN_HEIGHT}px, calc(100vh - ${ROOM_ABOVE}px))`,
        flexShrink: 0,
        borderTop: "1px solid #ccc",
        background: TERMINAL_THEME.background,
      }}
    >

      <div
        role="separator"
        aria-orientation="horizontal"
        aria-label="Resize the Claude Code terminal"
        onPointerDown={startResize}
        style={{ height: 5, cursor: "ns-resize", background: "#ddd", flexShrink: 0 }}
      />

      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
          padding: "4px 8px",
          background: "#f3f3f3",
          fontSize: 13,
          flexShrink: 0,
        }}
      >

        <strong>Claude Code</strong>

        {status && <span style={{ color: "#555" }}>{status}</span>}

        <div style={{ marginLeft: "auto", display: "flex", gap: 8, alignItems: "center" }}>

          {phase === "ended" && takeOverOffered && (
            <button onClick={() => terminal.start("continue", true)}>
              Bring it here
            </button>
          )}

          <button onClick={() => terminal.setVisible(false)}>Hide</button>

          <button onClick={terminal.end}>
            {phase === "ended" ? "Close" : "End"}
          </button>

        </div>

      </div>

      <TerminalView />

    </section>

  );

}

// Takes nothing; returns the greatest height of the panel in the window of the
// browser as it is now.
function getMaxHeight(): number {
  return Math.max(MIN_HEIGHT, window.innerHeight - ROOM_ABOVE);
}

// Takes nothing; shows the terminal itself, made once for the editor and
// given to the session.
function TerminalView() {

  const { attach, type, resize, phase, visible } = useClaudeTerminal();

  const containerRef = useRef<HTMLDivElement>(null);
  const termRef = useRef<Terminal | null>(null);

  // xterm.js draws into an element of the page, so the terminal opens once the
  // element is there, and closes with the panel.
  useEffect(() => {
    if (!containerRef.current) {
      return;
    }
    const { term, close } = openTerminal(containerRef.current, { attach, type, resize });
    termRef.current = term;
    return () => {
      close();
      termRef.current = null;
    };
  }, [attach, type, resize]);

  // The keys go to the terminal once the session runs and shows.
  useEffect(() => {
    if (phase === "running" && visible) {
      termRef.current?.focus();
    }
  }, [phase, visible]);

  return (
    <div
      ref={containerRef}
      style={{ flex: 1, minHeight: 0, padding: "2px 4px" }}
    />
  );

}

// Takes the element to draw into and the functions of the session; returns a
// terminal joined to the session, and the function that closes it.
function openTerminal(
  container: HTMLDivElement,
  { attach, type, resize }: Pick<ClaudeTerminal, "attach" | "type" | "resize">,
): { term: Terminal; close: () => void } {

  const term = new Terminal({
    cursorBlink: true,
    // Named fonts before the generic one: the terminal measures its
    // characters in this font, and draws nothing where the browser maps
    // the generic `monospace` to no font.
    fontFamily: 'ui-monospace, "SF Mono", Menlo, Consolas, "Liberation Mono", "DejaVu Sans Mono", monospace',
    fontSize: 13,
    theme: TERMINAL_THEME,
  });

  // The add-on that gives the terminal the columns and rows that fit in the
  // element. A hidden panel has no size to fit.
  const fit = new FitAddon();
  term.loadAddon(fit);
  term.open(container);
  const fitIfShown = () => {
    if (container.offsetWidth > 0 && container.offsetHeight > 0) {
      fit.fit();
    }
  };
  fitIfShown();

  // From the session to the terminal: what the session may ask of it
  const detach = attach({
    write: data => term.write(data),
    size: () => ({ cols: term.cols, rows: term.rows }),
    reset: () => term.reset(),
  });

  // From the terminal to the session: the keys, the reports of the mouse,
  // which come as a string of bytes, and the size
  const typed = term.onData(data => type(encoder.encode(data)));
  const binary = term.onBinary(data => type(Uint8Array.from(data, ch => ch.charCodeAt(0))));
  const resized = term.onResize(({ cols, rows }) => resize(cols, rows));

  // A change of size of the element (the panel dragged or shown again, the
  // window of the browser) fits the terminal, which calls onResize above
  const observer = new ResizeObserver(fitIfShown);
  observer.observe(container);

  function close() {
    observer.disconnect();
    resized.dispose();
    binary.dispose();
    typed.dispose();
    detach();
    term.dispose();
  }

  return { term, close };

}
