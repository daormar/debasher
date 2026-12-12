import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import NodeCodeEditor from "./NodeCodeEditor";
import { getInheritedHooks, getNodeReference } from "../api/processApi";
import { makeEmptyNodeCode, type NodeKind } from "../models/node";
import { createProcess, type ProgramProcess } from "../models/process";
import { ProgramProvider, useProgram } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";

// The editor of a part as a plain text area, which the tests can write in.
vi.mock("@uiw/react-codemirror", () => ({
  default: ({ value, onChange }: { value: string; onChange: (value: string) => void }) => (
    <textarea aria-label="code" value={value} onChange={event => onChange(event.target.value)} />
  ),
}));

// The backend, which reads the runtime library
vi.mock("../api/processApi", async importOriginal => ({
  ...(await importOriginal<typeof import("../api/processApi")>()),
  getInheritedHooks: vi.fn(),
  getNodeReference: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(getInheritedHooks).mockReset();
  vi.mocked(getNodeReference).mockReset();
});

afterEach(cleanup);

// Takes the name and the node kind of a node; returns the node, with its
// code empty but for the class body.
function node(name: string, kind: NodeKind): ProgramProcess {
  return {
    ...createProcess(name, name, {}, () => "o"),
    language: "python",
    nodeKind: kind,
    nodeCode: { ...makeEmptyNodeCode(), classBody: "STEP = 1" },
  };
}

// The code of the node as the store holds it, shown as JSON for the test to
// read.
function SavedCode() {
  const { program } = useProgram();
  return <pre data-testid="saved">{JSON.stringify(program.processes[0].nodeCode)}</pre>;
}

// Takes a node; renders its node code editor in a resident program; returns
// the mock that the editor calls to close.
function renderEditor(process: ProgramProcess) {
  const onClose = vi.fn();
  render(
    <ProgramProvider initialProgram={{ ...createEmptyProgram("p", "resident"), processes: [process] }}>
      <NodeCodeEditor process={process} onClose={onClose} />
      <SavedCode />
    </ProgramProvider>
  );
  return onClose;
}

const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

describe("NodeCodeEditor", () => {

  it("shows, read only, the code that a node inherits under the hook that replaces it", async () => {
    vi.mocked(getInheritedHooks).mockResolvedValue({ hooks: { processData: "self._register(packet)" }, error: null });
    renderEditor(node("launch", "ProgramLauncher"));

    click(/^process_data/);

    expect(await screen.findByText("self._register(packet)")).toBeTruthy();
    expect(screen.getByRole("button", { name: /^process_data/ }).textContent).toContain("overrides that of ProgramLauncher");
  });

  it("says why the inherited code could not be read", async () => {
    vi.mocked(getInheritedHooks).mockResolvedValue({ hooks: {}, error: "debasher_runtime_launcher.py not found" });
    renderEditor(node("launch", "ProgramLauncher"));

    click(/^process_data/);

    expect((await screen.findByTestId("inherited-code")).textContent)
      .toBe("The inherited code could not be read: debasher_runtime_launcher.py not found");
  });

  it("shows above a part what script generation writes before it", () => {
    renderEditor(node("count_words", "FBPProcess"));

    click(/^process_data/);
    expect(screen.getByText(/class CountWords\(FBPProcess\):/).textContent)
      .toBe("class CountWords(FBPProcess):\n    def process_data(self, port_name, packet):");

    click(/^Node preamble/);
    expect(screen.getByText("from debasher_runtime_lib import FBPProcess")).toBeTruthy();
    // A business node inherits nothing, and does not ask for it
    expect(getInheritedHooks).not.toHaveBeenCalled();
  });

  it("saves the parts into the store, the part written and the others as they were", () => {
    const onClose = renderEditor(node("count", "FBPProcess"));

    click(/^process_data/);
    fireEvent.change(screen.getByLabelText("code"), { target: { value: "self.send_data('out', packet)" } });
    click("Save");

    const saved = JSON.parse(screen.getByTestId("saved").textContent ?? "");
    expect(saved.processData).toBe("self.send_data('out', packet)");
    expect(saved.classBody).toBe("STEP = 1");
    expect(onClose).toHaveBeenCalled();
  });

});

describe("the prompt panel of NodeCodeEditor", () => {

  const promptButton = () => screen.queryByRole("button", { name: /AI prompt/ });
  const prompt = () => (screen.getByLabelText(/^Prompt, to copy/) as HTMLTextAreaElement).value;

  it("is not offered for a Supervisor, whose code script generation writes", () => {
    renderEditor(node("sup", "Supervisor"));
    expect(promptButton()).toBeNull();
  });

  it("reads the node reference once, when the panel first opens, and shows that it is reading it", async () => {
    let answer: (value: { reference: string; error: string | null }) => void = () => undefined;
    vi.mocked(getNodeReference).mockReturnValue(new Promise(resolve => { answer = resolve; }));
    renderEditor(node("count", "FBPProcess"));
    expect(getNodeReference).not.toHaveBeenCalled();

    fireEvent.click(promptButton()!);
    expect(prompt()).toBe("Reading the runtime library...");
    answer({ reference: "### FBPProcess\n\nThe class of a node.", error: null });
    await waitFor(() => expect(prompt()).toContain("### FBPProcess\n\nThe class of a node."));

    fireEvent.click(promptButton()!);
    fireEvent.click(promptButton()!);
    expect(prompt()).toContain("### FBPProcess");
    expect(getNodeReference).toHaveBeenCalledTimes(1);
  });

  it("carries into the code prompt why the node reference could not be read", async () => {
    vi.mocked(getNodeReference).mockRejectedValue(new Error("debasher_runtime_fbp.py not found"));
    renderEditor(node("count", "FBPProcess"));

    fireEvent.click(promptButton()!);

    await waitFor(() => expect(prompt()).toContain(
      "The reference of the runtime library could not be read (debasher_runtime_fbp.py not found)."
    ));
  });

  it("composes the code prompt from the drafts of the moment", async () => {
    vi.mocked(getNodeReference).mockResolvedValue({ reference: "ref", error: null });
    renderEditor(node("count", "FBPProcess"));
    fireEvent.click(promptButton()!);
    await waitFor(() => expect(prompt()).toContain("ref"));

    click(/^process_data/);
    fireEvent.change(screen.getByLabelText("code"), { target: { value: "self.send_data('out', packet)" } });

    expect(prompt()).toContain("self.send_data('out', packet)");
  });

});
