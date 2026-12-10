import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import BatchRunsModal from "./BatchRunsModal";
import type { BatchRuns, NodeSummary } from "../models/nodeState";
import type { ProgramProcess } from "../models/process";
import { createEmptyProgram } from "../storage/programStorage";

// The program of the store, and the requests to the backend, set by each test
const store = vi.hoisted(() => ({ current: {} as Record<string, unknown> }));
const api = vi.hoisted(() => ({
  inspectNode: vi.fn(),
  getBatchRunStatus: vi.fn(),
  inspectPath: vi.fn(),
  formatPathInspection: vi.fn(),
}));

vi.mock("../store/ProgramContext", () => ({ useProgram: () => store.current }));
vi.mock("../api/executionApi", () => api);

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.resetAllMocks();
});

const launcher = { id: "l", name: "Launch", nodeKind: "ProgramLauncher", options: [] } as unknown as ProgramProcess;

const RUNS: BatchRuns = {
  runs_root: "/out/Launch/runs",
  runs: [{ pos: 1, run: "r1", run_dir: "/out/Launch/runs/r1", state: "finished", exit_code: 0 }],
};

// Takes the process of the general program that the launcher runs, null for
// a whole program; answers the reads of the runs and of the summary.
function answerReads(launchedProcess: string | null = null) {
  api.inspectNode.mockImplementation(async (_program, _process, _task, command) =>
    command.command === "runs"
      ? { result: RUNS, error: null }
      : { result: { node_info: { launcher: { process: launchedProcess } } } as unknown as NodeSummary, error: null }
  );
}

function openModal() {
  store.current = { program: createEmptyProgram("p", "resident") };
  render(<BatchRunsModal process={launcher} onClose={() => {}} />);
}

const runsRead = () => api.inspectNode.mock.calls.filter(call => call[3].command === "runs").length;

describe("BatchRunsModal", () => {

  it("lists the batch runs when it opens and on Refresh, never on its own", async () => {
    vi.useFakeTimers();
    answerReads();
    openModal();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText("r1")).toBeInTheDocument();
    expect(runsRead()).toBe(1);

    await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
    expect(runsRead()).toBe(1);

    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(runsRead()).toBe(2);
  });

  it("shows the status of a batch run that is a whole general program", async () => {
    answerReads(null);
    api.getBatchRunStatus.mockResolvedValue("PROCESS: a ; STATUS: FINISHED");
    openModal();

    fireEvent.click(await screen.findByRole("button", { name: "Status" }));

    expect(await screen.findByText(/PROCESS: a ; STATUS: FINISHED/)).toBeInTheDocument();
    expect(api.getBatchRunStatus).toHaveBeenCalledWith(expect.anything(), "/out/Launch/runs/r1");
  });

  it("offers no status of a batch run that is a single process of a general program", async () => {
    answerReads("align");
    openModal();

    expect(await screen.findByText("r1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Log" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Status" })).toBeNull();
  });

});
