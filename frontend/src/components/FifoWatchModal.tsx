import { useEffect, useRef, useState } from "react";
import type { Program } from "../models/program";
import { isTokenRefused } from "../api/apiFetch";
import { getFifoMirror } from "../api/executionApi";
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

  // The program as it is now, which a reading sends: the other edits of the
  // program reach the reading through it, without restarting the readings
  const programRef =
    useRef(program);

  useEffect(() => {
    programRef.current = program;
  });

  // The readings of the mirror log, every two seconds while the dialog is
  // open. React runs this effect again only when what names the FIFO changes:
  // the output directory, DEBASHER_MOD_DIR, the process, the option, the task.
  useEffect(() => {

    // Set by the cleanup below, which React calls when the dialog closes and
    // before it runs this effect again: a reading still on its way then
    // changes nothing, and the next round of readings has its own
    let cancelled = false;

    // Takes and returns nothing; shows the mirror log as it is now, or the
    // error of the reading, keeping the text shown until then.
    async function poll() {
      // Against a refused token every poll would only be refused again.
      if (isTokenRefused()) {
        return;
      }
      try {
        const result = await getFifoMirror(programRef.current, { processName, optionLabel, taskIndex });
        if (!cancelled) {
          setOutput(result);
          setError(null);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to get mirrored fifo output.");
        }
      }
    }

    // The first reading at once, not two seconds later
    poll();
    const timer = window.setInterval(poll, FIFO_WATCH_POLL_INTERVAL_MS);

    // The cleanup: stops this round of readings and drops what they still
    // bring
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };

    // Only what names the FIFO restarts the readings (see above): the whole
    // program would restart them at every edit
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [program.outputDir, program.envVars.DEBASHER_MOD_DIR, processName, optionLabel, taskIndex]);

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
