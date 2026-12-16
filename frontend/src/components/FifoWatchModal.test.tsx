import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import FifoWatchModal from "./FifoWatchModal";
import { markTokenRefused, unmarkTokenRefused } from "../api/apiFetch";
import type { Program } from "../models/program";
import { createEmptyProgram } from "../storage/programStorage";

const requests = vi.hoisted(() => ({ getFifoMirror: vi.fn() }));

vi.mock("../api/executionApi", () => requests);

beforeEach(() => {
  vi.useFakeTimers();
  requests.getFifoMirror.mockResolvedValue("1\n");
});

afterEach(() => {
  cleanup();
  unmarkTokenRefused();
  vi.useRealTimers();
  vi.resetAllMocks();
});

// Renders the dialog on the program `program`; returns what render returns.
function renderWatch(program: Program) {
  return render(
    <FifoWatchModal title="w" program={program} processName="Step" optionLabel="-outf" onClose={() => {}} />
  );
}

describe("FifoWatchModal", () => {

  it("does not read again when an edit leaves the output directory as it was", async () => {
    const program = { ...createEmptyProgram("p"), outputDir: "/out" };
    const { rerender } = renderWatch(program);
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(requests.getFifoMirror).toHaveBeenCalledTimes(1);

    rerender(
      <FifoWatchModal
        title="w" program={{ ...program, description: "edited" }} processName="Step" optionLabel="-outf" onClose={() => {}}
      />
    );
    await act(() => vi.advanceTimersByTimeAsync(0));

    expect(requests.getFifoMirror).toHaveBeenCalledTimes(1);
  });

  it("reads again for another FIFO, and drops what the reading of the one before brings late", async () => {
    let answerLate: (text: string) => void = () => {};
    requests.getFifoMirror.mockImplementationOnce(() => new Promise(resolve => { answerLate = resolve; }));
    const program = { ...createEmptyProgram("p"), outputDir: "/out" };
    const { rerender, getByRole } = renderWatch(program);

    requests.getFifoMirror.mockResolvedValue("of the other\n");
    rerender(
      <FifoWatchModal title="w" program={program} processName="Other" optionLabel="-outf" onClose={() => {}} />
    );
    await act(() => vi.advanceTimersByTimeAsync(0));
    await act(async () => answerLate("of the first\n"));

    expect(getByRole("textbox")).toHaveValue("of the other\n");
  });

  it("stops reading once the backend refuses the token of the tab", async () => {
    renderWatch({ ...createEmptyProgram("p"), outputDir: "/out" });
    await act(() => vi.advanceTimersByTimeAsync(2000));
    expect(requests.getFifoMirror).toHaveBeenCalledTimes(2);

    act(() => markTokenRefused());
    await act(() => vi.advanceTimersByTimeAsync(10000));

    expect(requests.getFifoMirror).toHaveBeenCalledTimes(2);
  });

});
