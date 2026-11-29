import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import EnvVarsEditor from "./EnvVarsEditor";
import { ProgramProvider } from "../store/ProgramContext";
import { createEmptyProgram, getAllEnvVars } from "../storage/programStorage";

vi.mock("../storage/programStorage", async importOriginal => ({
  ...(await importOriginal<typeof import("../storage/programStorage")>()),
  getAllEnvVars: vi.fn(),
}));

afterEach(cleanup);

function renderEditor() {
  render(
    <ProgramProvider initialProgram={createEmptyProgram("p")}>
      <EnvVarsEditor onClose={() => {}} />
    </ProgramProvider>
  );
}

describe("EnvVarsEditor", () => {

  it("shows the variables of the module", async () => {
    vi.mocked(getAllEnvVars).mockResolvedValue({ MY_VAR: "42" });
    renderEditor();

    expect(await screen.findByDisplayValue("MY_VAR=42")).toBeInTheDocument();
  });

  it("shows why the variables of the module can't be listed", async () => {
    // Such as a program that script generation refuses
    vi.mocked(getAllEnvVars).mockRejectedValue(new Error('Failed to get all env vars: Option "bad label" ...'));
    renderEditor();

    expect(
      await screen.findByPlaceholderText(/Failed to get all env vars: .*"bad label"/)
    ).toBeInTheDocument();
  });

});
