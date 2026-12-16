import { useEffect, useRef, useState } from "react";

import { readResidentFifo, writeResidentFifo } from "../api/executionApi";
import {
  parseDraftPayload,
  formatTranscriptEntry,
  listTalkCandidates,
  type TalkCandidate,
  type TalkEntry,
  type TalkMode,
} from "../models/residentTalk";
import { useProgram } from "../store/ProgramContext";
import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  onClose: () => void;
}

// Takes a FIFO offered; returns its name in the transcript: process and label.
function formatPortName(candidate: TalkCandidate): string {
  return `${candidate.processName} ${candidate.option.label}`;
}

// Takes the id of the element, the id of the FIFO chosen, the FIFOs offered
// and what to do on a choice; shows a list of the FIFOs, with "(none)" first.
function FifoSelect({ id, value, candidates, onChange }: {
  id: string;
  value: string;
  candidates: TalkCandidate[];
  onChange: (id: string) => void;
}) {
  return (
    <select id={id} value={value} onChange={e => onChange(e.target.value)}>
      <option value="">(none)</option>
      {candidates.map(c => (
        <option key={c.id} value={c.id}>{formatPortName(c)}</option>
      ))}
    </select>
  );
}

// Takes what to do on close; shows "Talk to FIFOs" for a resident program
// (see "The FIFOs of a live program" in doc/design_doc_webui.md): the user
// writes DATA envelopes into an external input, and a loop reads the
// envelopes of a business output with no reader while the dialog is open and
// reading is not paused. Both go into one transcript, in the order in which
// they happened.
export default function ResidentTalkDialog({ onClose }: Props) {

  // The program of the run as it was when the dialog opened, as in
  // NodeStateModal.
  const { programOfRun } = useProgram();
  const [program] = useState(programOfRun);

  const { inputs, outputs } = listTalkCandidates(program);

  const [inputId, setInputId] = useState(inputs[0]?.id ?? "");
  const [outputId, setOutputId] = useState(outputs[0]?.id ?? "");
  const [mode, setMode] = useState<TalkMode>("json");
  const [draft, setDraft] = useState("");
  const [transcript, setTranscript] = useState<TalkEntry[]>([]);
  const [isPaused, setPaused] = useState(false);
  const [isWriting, setWriting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const transcriptRef = useRef<HTMLPreElement>(null);
  // The read in flight, if any: a new reading loop waits for it, so that two
  // reads never take from the same FIFO at once.
  const readInFlight = useRef<Promise<unknown> | null>(null);

  const input = inputs.find(c => c.id === inputId);
  const output = outputs.find(c => c.id === outputId);

  useEffect(() => {
    if (transcriptRef.current) {
      transcriptRef.current.scrollTop = transcriptRef.current.scrollHeight;
    }
  }, [transcript]);

  // The reading loop. Pausing or closing stops it after the read in flight,
  // whose answer, when the dialog is still open, is shown all the same, since
  // that read has already taken the message from the channel.
  useEffect(() => {

    if (!output || isPaused) {
      return;
    }

    let stopped = false;
    const port = formatPortName(output);

    void (async () => {
      await readInFlight.current;
      while (!stopped) {
        const reading = readResidentFifo(program, { processName: output.processName, optionLabel: output.option.label });
        readInFlight.current = reading;
        let read;
        try {
          read = await reading;
        } catch (err) {
          read = { error: err instanceof Error ? err.message : "Failed to read." };
        }
        if (read.error) {
          setError(read.error);
          setPaused(true);
          return;
        }
        if (!read.timedOut) {
          setTranscript(current => [...current, { kind: "read", port, read }]);
        }
      }
    })();

    return () => {
      stopped = true;
    };

  }, [program, output, isPaused]);

  async function send() {

    if (!input || isWriting || !draft.trim()) {
      return;
    }

    const payload = parseDraftPayload(draft, mode);
    if (payload === undefined) {
      setError("Not JSON, nothing was written. Switch to text mode to send it as a string.");
      return;
    }

    setWriting(true);
    setError(null);

    try {
      const result = await writeResidentFifo(program, { processName: input.processName, optionLabel: input.option.label }, draft, mode);
      if (result.ok) {
        setTranscript(current => [...current, { kind: "written", port: formatPortName(input), payload }]);
        setDraft("");
      } else {
        setError(result.error ?? "Failed to write.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to write.");
    } finally {
      setWriting(false);
    }

  }

  function handleDraftKeyDown(event: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      void send();
    }
  }

  return (

    <Dialog title="Talk to FIFOs" style={{ width: "60%", maxWidth: 760, maxHeight: "85vh" }}>

      <div style={{ display: "grid", gridTemplateColumns: "auto 1fr auto", gap: 8, alignItems: "center", fontSize: 14 }}>

        <label htmlFor="talk-input">Write into</label>
        <FifoSelect id="talk-input" value={inputId} candidates={inputs} onChange={setInputId} />
        <span />

        <label htmlFor="talk-output">Read from</label>
        <FifoSelect id="talk-output" value={outputId} candidates={outputs} onChange={setOutputId} />
        <button onClick={() => { setError(null); setPaused(paused => !paused); }} disabled={!output}>
          {isPaused ? "Resume reading" : "Pause reading"}
        </button>

      </div>

      {inputs.length === 0 && outputs.length === 0 && (
        <p style={{ margin: 0, fontSize: 13, color: "#888" }}>
          The program has no external input and no business output without a connection.
        </p>
      )}

      <div style={{ fontSize: 13, color: "#666" }}>
        {describeReadingState(output, isPaused)}
      </div>

      <pre
        ref={transcriptRef}
        data-testid="talk-transcript"
        style={{
          margin: 0,
          height: "40vh",
          padding: 8,
          background: "#f5f5f5",
          border: "1px solid #ddd",
          borderRadius: 4,
          fontFamily: "ui-monospace, Consolas, monospace",
          fontSize: 13,
          whiteSpace: "pre-wrap",
          overflow: "auto",
        }}
      >
        {transcript.map(formatTranscriptEntry).join("\n")}
      </pre>

      {error && (
        <p style={{ margin: 0, color: "#c0392b", fontSize: 13 }}>
          {error}
        </p>
      )}

      <div style={{ display: "flex", gap: 12, fontSize: 13 }}>
        <label>
          <input type="radio" name="talk-mode" checked={mode === "json"} onChange={() => setMode("json")} />
          {" "}JSON: any JSON value, received with its type
        </label>
        <label>
          <input type="radio" name="talk-mode" checked={mode === "text"} onChange={() => setMode("text")} />
          {" "}Text: sent as a string
        </label>
      </div>

      <div style={{ display: "flex", gap: 8 }}>

        <textarea
          value={draft}
          onChange={event => setDraft(event.target.value)}
          onKeyDown={handleDraftKeyDown}
          disabled={!input}
          rows={3}
          placeholder={input ? "Ctrl+Enter to send; Enter starts a new line" : "Choose an input to write into"}
          style={{
            flex: 1,
            resize: "vertical",
            fontFamily: "ui-monospace, Consolas, monospace",
            fontSize: 13,
            padding: 8,
            boxSizing: "border-box",
          }}
        />

        <button onClick={() => void send()} disabled={!input || isWriting || !draft.trim()}>
          {isWriting ? "Writing..." : "Send"}
        </button>

      </div>

      <DialogButtons>
        <button onClick={onClose}>
          Close
        </button>
      </DialogButtons>

    </Dialog>

  );

}

// Takes the output chosen to read, if any, and whether the reading is
// paused; returns the line that says what the dialog is reading.
function describeReadingState(output: TalkCandidate | undefined, isPaused: boolean): string {
  if (!output) {
    return "Not reading.";
  }
  return isPaused
    ? "Reading paused: nothing is taken from the output."
    : `Reading ${formatPortName(output)}: each message read is taken from the channel.`;
}
