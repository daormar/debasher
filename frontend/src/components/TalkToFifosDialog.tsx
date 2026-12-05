import { useEffect, useId, useRef, useState } from "react";

import { isFanoutOption, type ProgramOption } from "../models/option";
import type { ProgramProcess } from "../models/process";
import { getProcessTasks, readFifo, writeFifo, type FifoRef } from "../api/executionApi";
import { useProgram } from "../store/ProgramContext";
import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  onClose: () => void;
}

interface FifoCandidate {
  // The id of the option, followed by ":<task index>" for a task of a process
  // that runs as several.
  id: string;
  processName: string;
  option: ProgramOption;
  taskIndex?: number;
}

// Takes the processes of the program, its connections and a direction; returns
// the FIFOs of that direction that the dialog may open, one per option. A
// FIFO is left out when the program itself writes or reads it, since the
// dialog would compete with that process for the data.
function collectCandidates(
  processes: ProgramProcess[],
  edges: { sourceOptionId: string; targetOptionId: string }[],
  direction: "input" | "output"
): FifoCandidate[] {

  const candidates: FifoCandidate[] = [];

  for (const process of processes) {
    for (const option of process.options) {

      if (option.channel !== "fifo" || option.direction !== direction) {
        continue;
      }
      // A fanout family is connected to the tasks at its other end
      if (isFanoutOption(option.label)) {
        continue;
      }

      const isConnected = direction === "input"
        ? edges.some(e => e.targetOptionId === option.id)
        : edges.some(e => e.sourceOptionId === option.id);

      if (isConnected) {
        continue;
      }

      candidates.push({ id: option.id, processName: process.name, option });

    }
  }

  return candidates;

}

// Takes the candidates of one direction and the task indices of the processes
// that run as several tasks, by name; returns the candidates with one entry for
// each task of such a process, whose FIFOs have a name of their own per task.
function expandCandidatesByTask(
  candidates: FifoCandidate[],
  taskIndices: Record<string, number[]>
): FifoCandidate[] {
  return candidates.flatMap(candidate => {
    const indices = taskIndices[candidate.processName] ?? [];
    if (indices.length === 0) {
      return [candidate];
    }
    return indices.map(taskIndex => ({ ...candidate, id: `${candidate.option.id}:${taskIndex}`, taskIndex }));
  });
}

// Takes a candidate; returns the FIFO that it names, as the backend takes it.
function getFifoRef(candidate: FifoCandidate): FifoRef {
  return { processName: candidate.processName, optionLabel: candidate.option.label, taskIndex: candidate.taskIndex };
}

// Takes a candidate; returns how the dialog names it.
function describeCandidate(candidate: FifoCandidate): string {
  const task = candidate.taskIndex === undefined ? "" : ` (task ${candidate.taskIndex})`;
  return `${candidate.processName}${task}: ${candidate.option.label}`;
}

// A choice among the FIFOs of one direction, by the id of its option, "" for
// none.
function FifoSelect({ label, placeholder, candidates, value, onChange }: {
  label: string;
  placeholder: string;
  candidates: FifoCandidate[];
  value: string;
  onChange: (optionId: string) => void;
}) {
  const selectId = useId();
  return (
    <>
      <label htmlFor={selectId}>
        {label}
      </label>
      <select
        id={selectId}
        value={value}
        onChange={event => onChange(event.target.value)}
        style={{ width: "100%" }}
      >
        <option value="">
          {placeholder}
        </option>
        {candidates.map(candidate => (
          <option key={candidate.id} value={candidate.id}>
            {describeCandidate(candidate)}
          </option>
        ))}
      </select>
    </>
  );
}

export default function TalkToFifosDialog({ onClose }: Props) {

  const { program } = useProgram();

  const optionCandidates = {
    input: collectCandidates(program.processes, program.edges, "input"),
    output: collectCandidates(program.processes, program.edges, "output"),
  };

  // The task indices of each process with a candidate that runs as several
  // tasks, asked once when the dialog opens; null until they come
  const [taskIndices, setTaskIndices] =
    useState<Record<string, number[]> | null>(null);

  const [tasksError, setTasksError] =
    useState<string | null>(null);

  useEffect(() => {

    // Set when the dialog closes: what comes later changes nothing
    let cancelled = false;

    // A process of one task has FIFOs of one name; one that runs as several
    // gives each task names of its own
    const names = new Set(
      [...optionCandidates.input, ...optionCandidates.output].map(candidate => candidate.processName)
    );
    const severalTasks = program.processes.filter(
      process => names.has(process.name) && process.optionsHandler.mode !== "standard"
    );

    Promise.all(severalTasks.map(async process => [process.name, await getProcessTasks(program, process.name)] as const))
      .then(entries => {
        if (!cancelled) {
          setTaskIndices(Object.fromEntries(entries));
        }
      })
      .catch(err => {
        if (!cancelled) {
          setTasksError(err instanceof Error ? err.message : "Failed to list the tasks of the processes.");
          setTaskIndices({});
        }
      });

    return () => {
      cancelled = true;
    };

    // Asked once, for the program as the dialog opened on it
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const inputCandidates =
    taskIndices === null ? [] : expandCandidatesByTask(optionCandidates.input, taskIndices);

  const outputCandidates =
    taskIndices === null ? [] : expandCandidatesByTask(optionCandidates.output, taskIndices);

  const [inputOptionId, setInputOptionId] =
    useState("");

  const [outputOptionId, setOutputOptionId] =
    useState("");

  const [started, setStarted] =
    useState(false);

  const [transcript, setTranscript] =
    useState<string[]>([]);

  const [draft, setDraft] =
    useState("");

  const [isWaiting, setWaiting] =
    useState(false);

  const [error, setError] =
    useState<string | null>(null);

  const textareaRef =
    useRef<HTMLTextAreaElement>(null);

  const formRef =
    useRef<HTMLFormElement>(null);

  const abortRef =
    useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.scrollTop = textareaRef.current.scrollHeight;
    }
  }, [transcript]);

  const inputCandidate = inputCandidates.find(c => c.id === inputOptionId);
  const outputCandidate = outputCandidates.find(c => c.id === outputOptionId);

  function handleStart() {
    if (inputCandidate && outputCandidate) {
      setStarted(true);
    }
  }

  // One write+read round trip for a single fifo line: called once per
  // line of the (possibly multi-line, Shift+Enter-separated) draft, in
  // order, so a pasted/typed paragraph plays out as one send+response
  // pair per line, same as typing them one at a time would. Returns
  // false to stop processing further lines (write failed, read failed,
  // or the dialog was closed mid-read).
  async function sendLine(text: string): Promise<boolean> {

    setTranscript(current => [...current, `> ${text}`]);

    const writeResult = await writeFifo(
      program, getFifoRef(inputCandidate!), text
    );

    if (!writeResult.ok) {
      setError(writeResult.error ?? "Failed to write to the input fifo.");
      return false;
    }

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      // Each call blocks server-side for a short bounded time (see
      // api/routers/execution.py's _FIFO_READ_TIMEOUT_SECS): a
      // "timedOut" result just means nothing arrived yet, so keep
      // calling until a real line or a real error comes back.
      for (;;) {
        const result = await readFifo(
          program, getFifoRef(outputCandidate!), controller.signal
        );

        if (result.error) {
          setError(result.error);
          return false;
        }

        if (!result.timedOut) {
          setTranscript(current => [...current, result.line ?? ""]);
          return true;
        }
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return false;
      }
      setError(err instanceof Error ? err.message : "Failed to read from the output fifo.");
      return false;
    } finally {
      abortRef.current = null;
    }

  }

  async function handleSubmit(event: React.FormEvent) {

    event.preventDefault();

    if (!inputCandidate || !outputCandidate || isWaiting || !draft.trim()) {
      return;
    }

    // Each line of the textarea (Shift+Enter separates them) is sent
    // (and its response read) as its own turn, in order.
    const lines = draft.split("\n");
    setDraft("");
    setError(null);
    setWaiting(true);

    for (const line of lines) {
      const ok = await sendLine(line);
      if (!ok) {
        break;
      }
    }

    setWaiting(false);

  }

  function handleDraftKeyDown(event: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      formRef.current?.requestSubmit();
    }
  }

  return (

    <Dialog title="Talk to FIFOs" style={{ width: "60%", maxWidth: 720, maxHeight: "80vh" }}>

      {started && inputCandidate && outputCandidate && (
        <div style={{ color: "#888", fontSize: 13 }}>
          <div>
            Input: {inputCandidate.processName} {inputCandidate.option.label}
          </div>
          <div>
            Output: {outputCandidate.processName} {outputCandidate.option.label}
          </div>
        </div>
      )}

      {!started ? (

        <>

          <FifoSelect
            label="Input fifo (what you type is written here)"
            placeholder="(select input fifo)"
            candidates={inputCandidates}
            value={inputOptionId}
            onChange={setInputOptionId}
          />

          <FifoSelect
            label="Output fifo (responses are read from here)"
            placeholder="(select output fifo)"
            candidates={outputCandidates}
            value={outputOptionId}
            onChange={setOutputOptionId}
          />

          {taskIndices === null && (
            <p style={{ fontSize: 13, color: "#888" }}>
              Listing the tasks of the processes...
            </p>
          )}

          {tasksError && (
            <p style={{ margin: 0, color: "#c0392b", fontSize: 13 }}>
              {tasksError}
            </p>
          )}

          {taskIndices !== null && (inputCandidates.length === 0 || outputCandidates.length === 0) && (
            <p style={{ fontSize: 13, color: "#888" }}>
              No unconnected input/output fifo options were found: a fifo only
              qualifies if no edge connects it to another process either way.
            </p>
          )}

          <DialogButtons>
            <button onClick={onClose}>
              Cancel
            </button>
            <button onClick={handleStart} disabled={!inputCandidate || !outputCandidate}>
              Start
            </button>
          </DialogButtons>

        </>

      ) : (

        <>

          <textarea

            ref={textareaRef}

            readOnly

            value={transcript.join("\n")}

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

          {error && (
            <p style={{ margin: 0, color: "#c0392b", fontSize: 13 }}>
              {error}
            </p>
          )}

          <form ref={formRef} onSubmit={handleSubmit} style={{ display: "flex", gap: 8 }}>

            <textarea

              value={draft}

              onChange={(event) => setDraft(event.target.value)}

              onKeyDown={handleDraftKeyDown}

              // Not disabled while waiting (unlike the Send button):
              // disabling a focused element blurs it immediately, so
              // the user would lose focus on every send: the
              // isWaiting guards in handleSubmit/handleDraftKeyDown
              // already prevent overlapping sends without that.
              autoFocus

              rows={3}

              placeholder="Enter to send, Shift+Enter for a new line"

              style={{
                flex: 1,
                resize: "vertical",
                overflow: "auto",
                fontFamily: "inherit",
                fontSize: 13,
                padding: 8,
                boxSizing: "border-box",
              }}

            />

            <button type="submit" disabled={isWaiting || !draft.trim()}>
              {isWaiting ? "Waiting..." : "Send"}
            </button>

          </form>

          <DialogButtons>
            <button onClick={onClose}>
              Close
            </button>
          </DialogButtons>

        </>

      )}

    </Dialog>

  );

}
