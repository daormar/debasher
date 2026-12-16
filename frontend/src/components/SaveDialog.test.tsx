import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SaveDialog from "./SaveDialog";
import { ProgramProvider } from "../store/ProgramContext";
import type { TerminalPhase } from "../store/ClaudeTerminalContext";
import { createEmptyProgram } from "../storage/programStorage";

// The phase of the session of Claude Code in the page of the program.
const session = vi.hoisted(() => ({ phase: "none" as string }));

vi.mock("../store/ClaudeTerminalContext", async importOriginal => ({
  ...(await importOriginal<typeof import("../store/ClaudeTerminalContext")>()),
  useClaudeTerminal: () => ({ phase: session.phase as TerminalPhase }),
}));

// The backend lists a directory under its real path: /link/wc, the home
// directory of the program, is a symbolic link to /data/wc.
vi.mock("../api/fsApi", () => ({
  listDirs: async (path: string) => ({
    path: path.replace("/link/", "/data/").replace(/\/+$/, ""), parent: "/data", entries: [],
  }),
}));

async function openDialog() {
  render(
    <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), id: "p", homeDir: "/link/wc", digest: "2" }}>
      <SaveDialog onClose={vi.fn()} />
    </ProgramProvider>
  );
  await waitFor(() => expect(screen.getByDisplayValue("/data/wc")).toBeInTheDocument());
}

function pick(path: string) {
  fireEvent.change(screen.getByRole("textbox"), { target: { value: path } });
}

function saveButton() {
  return screen.getByRole("button", { name: "Save" });
}

describe("SaveDialog", () => {

  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ digest: "2" }))));
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    session.phase = "none";
  });

  it.each(["starting", "running"])("saves into no other directory while a session is %s", async phase => {
    session.phase = phase;
    await openDialog();

    pick("/data/other");

    expect(saveButton()).toBeDisabled();
    expect(screen.getByText(/End\s+the session to save the program into another directory/))
      .toHaveTextContent("in /link/wc,");
  });

  it("saves into the directory of the program, however it is written, while a session runs", async () => {
    session.phase = "running";
    await openDialog();
    // As the dialog opens: the real path of the directory
    expect(saveButton()).toBeEnabled();

    pick("/link/wc/");
    expect(saveButton()).toBeEnabled();
    expect(screen.queryByText(/End\s+the session/)).toBeNull();
  });

  it.each(["none", "ended"])("saves into another directory when the session is %s", async phase => {
    session.phase = phase;
    await openDialog();

    pick("/data/other");

    expect(saveButton()).toBeEnabled();
  });

});
