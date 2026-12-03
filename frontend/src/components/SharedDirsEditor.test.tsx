import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import SharedDirsEditor from "./SharedDirsEditor";
import { ProgramProvider } from "../store/ProgramContext";
import { createEmptyProgram, getReachableSharedDirs } from "../storage/programStorage";

vi.mock("../storage/programStorage", async importOriginal => ({
  ...(await importOriginal<typeof import("../storage/programStorage")>()),
  getReachableSharedDirs: vi.fn(),
}));

afterEach(cleanup);

function renderEditor() {
  render(
    <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), sharedDirs: ["own"] }}>
      <SharedDirsEditor onClose={() => {}} />
    </ProgramProvider>
  );
}

describe("SharedDirsEditor", () => {

  it("shows the shared directories of the loaded modules apart from those of the program", async () => {
    vi.mocked(getReachableSharedDirs).mockResolvedValue(["own", "inherited"]);
    renderEditor();

    expect(await screen.findByDisplayValue("inherited")).toHaveAttribute("readonly");
    expect(screen.getByDisplayValue("own")).not.toHaveAttribute("readonly");
  });

  it("shows why those of the loaded modules cannot be had", async () => {
    vi.mocked(getReachableSharedDirs).mockRejectedValue(new Error("module missing not found"));
    renderEditor();

    expect(await screen.findByDisplayValue("module missing not found")).toBeInTheDocument();
  });

});
