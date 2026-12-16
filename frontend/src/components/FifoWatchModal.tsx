import { useEffect, useRef, useState } from "react";
import type { Program } from "../models/program";
import { getFifoMirror } from "../api/executionApi";
import { usePolling } from "../utils/usePolling";
import Dialog, { DialogButtons } from "./Dialog";

// Fast enough to feel "live" for an interactive debugging panel, unlike
// the coarser status polling in useProgramRun.ts (PROCESS_STATUS_POLL_
// INTERVAL_MS): there's no streaming/SSE infra in this codebase, so a
// plain re-fetch-and-replace poll is the whole mechanism (see
// api/routers/execution.py's /fifo-mirror, which just cats the mirror
// log file each time).
const FIFO_WATCH_POLL_INTERVAL_MS = 2000;

interface Props {
  title: string;
  program: Program;
  processName: string;
  // The label of the mirrored option: the backend takes the name of the FIFO
  // from what the task gave the option.
  optionLabel: string;
  taskIndex?: number;
  onClose: () => void;
}

// Takes the mirrored option of a process, with the program, and what to do
// when the dialog closes; shows what goes through the FIFO of that option,
// read again every two seconds while the page is visible.
export default function FifoWatchModal({
  title,
  program,
  processName,
  optionLabel,
  taskIndex,
  onClose,
}: Props) {

  const [output, setOutput] =
    useState("");

  const [error, setError] =
    useState<string | null>(null);

  const textareaRef =
    useRef<HTMLTextAreaElement>(null);

  // The readings of the mirror log while the dialog is open, the first one at
  // once. A reading sends the program as it is now; only what names the FIFO
  // starts the readings over, and not the other edits of the program.
  usePolling(async isCancelled => {
    try {
      const result = await getFifoMirror(program, { processName, optionLabel, taskIndex });
      if (!isCancelled()) {
        setOutput(result);
        setError(null);
      }
    } catch (err) {
      // The text shown until then stays
      if (!isCancelled()) {
        setError(err instanceof Error ? err.message : "Failed to get mirrored fifo output.");
      }
    }
  }, {
    intervalMs: FIFO_WATCH_POLL_INTERVAL_MS,
    enabled: true,
    immediate: true,
    resetKey: JSON.stringify([
      program.outputDir, program.envVars.DEBASHER_MOD_DIR, processName, optionLabel, taskIndex,
    ]),
  });

  // Keeps the view pinned to the newest lines as they arrive, matching
  // what a `tail -f` reader of this fifo would expect to see.
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.scrollTop = textareaRef.current.scrollHeight;
    }
  }, [output]);

  return (

    <Dialog title={title} style={{ width: "60%", maxWidth: 720, maxHeight: "80vh" }}>

      {error && (
        <p style={{ margin: 0, color: "#c0392b", fontSize: 13 }}>
          {error}
        </p>
      )}

      <textarea

        ref={textareaRef}

        readOnly

        value={output || "No output yet."}

        style={{
          width: "100%",
          height: "50vh",
          margin: 0,
          padding: 8,
          background: "#f5f5f5",
          border: "1px solid #ddd",
          borderRadius: 4,
          fontFamily: "ui-monospace, Consolas, monospace",
          fontSize: 13,
          whiteSpace: "pre-wrap",
          overflow: "auto",
          boxSizing: "border-box",
          resize: "vertical",
        }}

      />

      <DialogButtons>

        <button onClick={onClose}>
          Close
        </button>

      </DialogButtons>

    </Dialog>

  );

}
