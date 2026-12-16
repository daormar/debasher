import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AddTestDialog from "./AddTestDialog";
import { getFileContent, writeFileContent } from "../api/programFilesApi";
import { createProcess } from "../models/process";
import { buildTestSkeleton } from "../models/testSkeleton";
import { createEmptyProgram } from "../storage/programStorage";

// The program files of the backend
vi.mock("../api/programFilesApi", async importOriginal => ({
  ...(await importOriginal<typeof import("../api/programFilesApi")>()),
  getFileContent: vi.fn(),
  writeFileContent: vi.fn(),
}));

const work = createProcess("w", "work", {}, () => "o");
const program = { ...createEmptyProgram("p"), homeDir: "/home/p", processes: [work] };

const missing = { kind: "missing" as const };
const existing = { kind: "file" as const, content: "@test", truncated: false, replaced: false, version: "1" };

beforeEach(() => {
  vi.mocked(getFileContent).mockReset();
  vi.mocked(writeFileContent).mockReset().mockResolvedValue([]);
});

afterEach(cleanup);

// Renders "Add test" for the process work; returns the mock that it calls to
// open a file.
async function renderDialog() {
  const onOpen = vi.fn();
  render(<AddTestDialog program={program} process={work} onOpen={onOpen} onClose={() => undefined} />);
  // The check of the proposed name, made when the dialog opens
  await act(async () => undefined);
  return onOpen;
}

const button = (name: string) => screen.queryByRole("button", { name }) as HTMLButtonElement | null;

describe("AddTestDialog", () => {

  it("proposes the name of a process test and says what the skeleton is", async () => {
    vi.mocked(getFileContent).mockResolvedValue(missing);
    await renderDialog();

    expect(screen.getByRole("textbox")).toHaveValue("work.bats");
    expect(screen.getByText(/Writes a first test for work: a process test \(bats\)/)).toBeTruthy();
    expect(button("Create")!.disabled).toBe(false);
  });

  it("refuses, before writing, a name that the test runner would not run", async () => {
    vi.mocked(getFileContent).mockResolvedValue(missing);
    await renderDialog();

    fireEvent.change(screen.getByRole("textbox"), { target: { value: "work.sh" } });

    expect(button("Create")!.disabled).toBe(true);
    expect(screen.getByText(/A process test is a file <name>\.bats/)).toBeTruthy();
  });

  it("offers to open a file that exists when the dialog opens, and writes nothing", async () => {
    vi.mocked(getFileContent).mockResolvedValue(existing);
    const onOpen = await renderDialog();

    expect(screen.getByText(/test\/work\.bats already exists/)).toBeTruthy();
    expect(button("Create")).toBeNull();
    fireEvent.click(button("Open")!);

    expect(onOpen).toHaveBeenCalledWith("test/work.bats");
    expect(writeFileContent).not.toHaveBeenCalled();
  });

  it("checks again on Create, and writes nothing over a file that appeared meanwhile", async () => {
    vi.mocked(getFileContent).mockResolvedValueOnce(missing).mockResolvedValue(existing);
    const onOpen = await renderDialog();

    await act(async () => {
      fireEvent.click(button("Create")!);
    });

    expect(button("Open")).toBeTruthy();
    expect(writeFileContent).not.toHaveBeenCalled();
    expect(onOpen).not.toHaveBeenCalled();
  });

  it("writes the skeleton and opens it with the line that says what to do", async () => {
    vi.mocked(getFileContent).mockResolvedValue(missing);
    const onOpen = await renderDialog();

    await act(async () => {
      fireEvent.click(button("Create")!);
    });

    await waitFor(() => expect(onOpen).toHaveBeenCalled());
    expect(writeFileContent).toHaveBeenCalledWith("/home/p", "p", "test/work.bats", buildTestSkeleton(program, work), true);
    expect(onOpen).toHaveBeenCalledWith(
      "test/work.bats",
      "Created test/work.bats: fill in its TODOs, then remove the line that makes each test fail.",
    );
  });

});
