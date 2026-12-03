import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import OutputDirEditor from "./OutputDirEditor";
import { useProgram } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";

vi.mock("../store/ProgramContext", () => ({ useProgram: vi.fn() }));

// Takes whether a run is in progress; renders the editor of a program with
// the home directory /home/u/p and the output directory /home/u/out.
async function renderEditor(isRunInProgress = false) {
  vi.mocked(useProgram).mockReturnValue({
    program: { ...createEmptyProgram("p"), homeDir: "/home/u/p", outputDir: "/home/u/out" },
    isRunInProgress,
    setOutputDir: vi.fn(),
  } as unknown as ReturnType<typeof useProgram>);
  await act(async () => {
    render(<OutputDirEditor onClose={() => {}} />);
  });
}

describe("OutputDirEditor", () => {

  beforeEach(() => {
    // The listing of the directories, empty for any path
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
      const { path } = JSON.parse(String(init?.body));
      return new Response(JSON.stringify({ path, parent: null, entries: [] }));
    }));
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("refuses the home directory and takes another one", async () => {
    await renderEditor();
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();

    fireEvent.change(screen.getByRole("textbox"), { target: { value: "/home/u/p" } });

    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByText(/matches the program's save directory/)).toBeInTheDocument();
  });

  it("takes no change while a run is in progress", async () => {
    await renderEditor(true);

    fireEvent.change(screen.getByRole("textbox"), { target: { value: "/home/u/other" } });

    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

});
