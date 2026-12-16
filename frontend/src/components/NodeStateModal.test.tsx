import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import NodeStateModal from "./NodeStateModal";
import type { InputLogView, NodeCheckpoint, NodeSummary } from "../models/nodeState";
import { createOption } from "../models/option";
import type { ProgramProcess } from "../models/process";
import type { Program } from "../models/program";
import { createEmptyProgram } from "../storage/programStorage";

// The program of the store, and the reads of the engine tool, set by each test
const store = vi.hoisted(() => ({ current: {} as Record<string, unknown> }));
const api = vi.hoisted(() => ({ inspectNode: vi.fn() }));

vi.mock("../store/ProgramContext", () => ({ useProgram: () => store.current }));
vi.mock("../api/executionApi", () => ({ inspectNode: api.inspectNode }));

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.resetAllMocks();
});

// A node with an external input and an input connected inside the program
const sink = {
  id: "sink",
  name: "Sink",
  nodeKind: "FBPProcess",
  optionsHandler: { mode: "standard" },
  options: [
    createOption("ext", "-ext", { channel: "fifo", fifoTag: "external" }),
    createOption("in", "--in", {}),
  ],
} as unknown as ProgramProcess;

// Takes the summary of a node; returns it with what the tests do not look at.
function makeSummary(fields: Partial<NodeSummary> = {}): NodeSummary {
  return {
    task_state: "alive",
    checkpoints: [{ epoch: 7, written_at: null }, { epoch: 9, written_at: null }],
    capture_pos: 4,
    halted_epoch: null,
    input_log: { bytes: 10, max_bytes: null, segments: 1, first_pos: 1, last_pos: 6, to_replay: 2 },
    node_info: null,
    notice: null,
    ...fields,
  };
}

function makeCheckpoint(epoch: number): NodeCheckpoint {
  return { epoch, path: `/out/cp_${epoch}`, written_at: null, schema_version: 1, readable: true, capture_pos: 4 };
}

// Takes the durability mode; opens the modal on Sink of a resident program
// in that mode.
function openModal(durability: "durable" | "non-durable" = "durable") {
  const program: Program = {
    ...createEmptyProgram("p", "resident", durability),
    processes: [sink],
    edges: [{ id: "e", sourceProcessId: "src", sourceOptionId: "out", targetProcessId: "sink", targetOptionId: "in" }],
  };
  store.current = { programOfRun: program };
  render(<NodeStateModal process={sink} onClose={() => {}} />);
}

// Answers each read of the engine tool from the given summary, checkpoints by
// epoch, and log.
function answerReads(summary: NodeSummary, log: InputLogView = { capture_pos: 4, records: [] }) {
  api.inspectNode.mockImplementation(async (_program, _process, _task, command) => {
    if (command.command === "summary") {
      return { result: summary, error: null };
    }
    if (command.command === "checkpoint") {
      return { result: makeCheckpoint(command.epoch), error: null };
    }
    return { result: log, error: null };
  });
}

const commandsRead = () => api.inspectNode.mock.calls.map(call => call[3]);

describe("NodeStateModal", () => {

  it("shows a node of a non-durable program its summary alone", async () => {
    answerReads(makeSummary({ checkpoints: [] }));
    openModal("non-durable");

    expect(await screen.findByText("Durability")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Summary" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Checkpoints" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Input log" })).toBeNull();
  });

  it("shows the latest retained checkpoint, and the one chosen while it is still retained", async () => {
    let summary = makeSummary();
    api.inspectNode.mockImplementation(async (_program, _process, _task, command) =>
      command.command === "summary"
        ? { result: summary, error: null }
        : { result: makeCheckpoint(command.epoch), error: null }
    );
    openModal();
    fireEvent.click(await screen.findByRole("button", { name: "Checkpoints" }));
    expect(await screen.findByText("Path: /out/cp_9")).toBeInTheDocument();

    fireEvent.change(screen.getByRole("combobox"), { target: { value: "7" } });
    expect(await screen.findByText("Path: /out/cp_7")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByText("Path: /out/cp_7")).toBeInTheDocument();

    // Epoch 7 is no longer retained: the latest is shown again
    summary = makeSummary({ checkpoints: [{ epoch: 9, written_at: null }, { epoch: 10, written_at: null }] });
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByText("Path: /out/cp_10")).toBeInTheDocument();
  });

  it("highlights the records above the capture_pos, every record without a checkpoint", async () => {
    const records = [
      { pos: 3, port: "ext", type: "DATA", seq: null, payload: "old" },
      { pos: 5, port: "ext", type: "DATA", seq: null, payload: "new" },
    ];
    answerReads(makeSummary(), { capture_pos: 4, records });
    openModal();
    fireEvent.click(await screen.findByRole("button", { name: "Input log" }));

    const rowOf = async (payload: string) => (await screen.findByText(JSON.stringify(payload))).closest("tr")!;
    expect((await rowOf("old")).style.background).toBe("");
    expect((await rowOf("new")).style.background).not.toBe("");
    cleanup();

    answerReads(makeSummary(), { capture_pos: null, records });
    openModal();
    fireEvent.click(await screen.findByRole("button", { name: "Input log" }));
    expect((await rowOf("old")).style.background).not.toBe("");
  });

  it("offers to filter by the ports of the model and those of the records read", async () => {
    answerReads(makeSummary(), {
      capture_pos: 4,
      records: [{ pos: 5, port: "control", type: "INTERACT", seq: null, payload: {} }],
    });
    openModal();
    fireEvent.click(await screen.findByRole("button", { name: "Input log" }));
    await screen.findByText(JSON.stringify({}));

    const offered = screen.getAllByRole("option").map(option => option.textContent);
    expect(offered).toEqual(["every port", "control", "ext", "in"]);
  });

  it("shows only the answer of the latest read", async () => {
    let answerFirst: (value: unknown) => void = () => {};
    api.inspectNode
      .mockImplementationOnce(() => new Promise(resolve => { answerFirst = resolve; }))
      .mockResolvedValueOnce({ result: { capture_pos: 4, records: [] }, error: null })
      .mockResolvedValueOnce({ result: makeSummary({ notice: { level: "info", text: "newer", set_at: null } }), error: null });
    openModal();

    fireEvent.click(screen.getByRole("button", { name: "Input log" }));
    await screen.findByText("No records.");
    fireEvent.click(screen.getByRole("button", { name: "Summary" }));
    expect(await screen.findByText(/newer/)).toBeInTheDocument();

    // The first read, of the summary, answers last
    await act(async () => {
      answerFirst({ result: makeSummary({ notice: { level: "info", text: "older", set_at: null } }), error: null });
    });

    expect(screen.queryByText(/older/)).toBeNull();
    expect(screen.getByText(/newer/)).toBeInTheDocument();
  });

  it("reads when it opens and on Refresh, never on its own", async () => {
    vi.useFakeTimers();
    answerReads(makeSummary());
    openModal();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(commandsRead()).toEqual([{ command: "summary" }]);

    await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
    expect(api.inspectNode).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(api.inspectNode).toHaveBeenCalledTimes(2);
  });

});
