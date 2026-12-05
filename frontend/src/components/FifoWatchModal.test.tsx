import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import FifoWatchModal from "./FifoWatchModal";
import type { Program } from "../models/program";
import { createEmptyProgram } from "../storage/programStorage";

const requests = vi.hoisted(() => ({ getFifoMirror: vi.fn() }));

vi.mock("../api/executionApi", () => requests);
vi.mock("../api/apiFetch", () => ({ isTokenRefused: () => false }));

beforeEach(() => {
  vi.useFakeTimers();
  requests.getFifoMirror.mockResolvedValue("1\n");
});

afterEach(() => {
  cleanup();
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

});
