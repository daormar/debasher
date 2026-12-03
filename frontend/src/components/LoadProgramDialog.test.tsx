import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AddProgramDialog from "./AddProgramDialog";
import LoadProgramDialog from "./LoadProgramDialog";
import { createEmptyProgram, loadProgram } from "../storage/programStorage";

vi.mock("../api/fsApi", () => ({
  listDirs: async () => ({ path: "/home/me/wc", parent: "/home/me", entries: [] }),
}));

vi.mock("../storage/programStorage", async importOriginal => ({
  ...(await importOriginal<typeof import("../storage/programStorage")>()),
  loadProgram: vi.fn(),
}));

const LOADED = createEmptyProgram("wc");

beforeEach(() => {
  vi.mocked(loadProgram).mockReset().mockResolvedValue(LOADED);
});

afterEach(cleanup);

// Clicks the button that loads, once the dialog has read the directory it
// opens at.
async function clickLoad(name: string) {
  const button = screen.getByRole("button", { name });
  await waitFor(() => expect(button).toBeEnabled());
  fireEvent.click(button);
}

describe("LoadProgramDialog", () => {

  it("loads the program of the directory shown", async () => {
    const onLoad = vi.fn();
    render(<LoadProgramDialog onLoad={onLoad} onClose={() => {}} />);

    expect(screen.getByRole("dialog", { name: "Load program" })).toBeInTheDocument();
    await clickLoad("Load");

    await waitFor(() => expect(onLoad).toHaveBeenCalled());
    expect(loadProgram).toHaveBeenCalledWith("/home/me/wc");
    expect(onLoad.mock.calls[0][0]).toBe(LOADED);
  });

  it("shows why a program cannot be loaded, line by line, and stays open", async () => {
    vi.mocked(loadProgram).mockRejectedValue(new Error("Invalid program data:\nname\n  Field required"));
    const onLoad = vi.fn();
    render(<LoadProgramDialog onLoad={onLoad} onClose={() => {}} />);

    await clickLoad("Load");

    expect(await screen.findByText(/Invalid program data/)).toHaveStyle({ whiteSpace: "pre-wrap" });
    expect(onLoad).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Load" })).toBeEnabled();
  });

});

describe("AddProgramDialog", () => {

  it("adds the program of the directory shown, with the directory, and closes", async () => {
    const onAdd = vi.fn();
    const onClose = vi.fn();
    render(<AddProgramDialog onAdd={onAdd} onClose={onClose} />);

    expect(screen.getByRole("dialog", { name: "Add program" })).toHaveTextContent(/as a group/);
    await clickLoad("Add");

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(onAdd).toHaveBeenCalledWith(LOADED, "/home/me/wc");
  });

  it("shows why a program cannot be added, and stays open", async () => {
    const onClose = vi.fn();
    const onAdd = () => { throw new Error("a process is already named count"); };
    render(<AddProgramDialog onAdd={onAdd} onClose={onClose} />);

    await clickLoad("Add");

    expect(await screen.findByText("a process is already named count")).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

});
