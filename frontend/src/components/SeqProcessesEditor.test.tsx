import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SeqProcessesEditor from "./SeqProcessesEditor";
import Toolbar from "./Toolbar";
import { fetchProcessNameProblem } from "../api/processApi";
import { ProgramProvider, useProgram } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";
import { createSeqProcess, type SeqProcess } from "../models/seqProcess";
import type { Program } from "../models/program";

// Whether the engine takes a name is a question for the backend
vi.mock("../api/processApi", async importOriginal => ({
  ...(await importOriginal<typeof import("../api/processApi")>()),
  fetchProcessNameProblem: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(fetchProcessNameProblem).mockReset();
  vi.mocked(fetchProcessNameProblem).mockResolvedValue(null);
});

afterEach(cleanup);

// Shows the sequential processes that the store holds, as JSON for the test
// to read.
function StoredSeqProcesses() {
  const { program } = useProgram();
  return <pre data-testid="stored">{JSON.stringify(program.seqProcesses)}</pre>;
}

function stored(): SeqProcess[] {
  return JSON.parse(screen.getByTestId("stored").textContent ?? "");
}

// Takes the sequential processes of a program; renders the dialog on it and
// returns what closes the dialog.
function renderDialog(seqProcesses: SeqProcess[]) {
  const onClose = vi.fn();
  render(
    <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), seqProcesses }}>
      <SeqProcessesEditor onClose={onClose} />
      <StoredSeqProcesses />
    </ProgramProvider>
  );
  return onClose;
}

function rename(name: string) {
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: name } });
}

describe("SeqProcessesEditor", () => {

  it("changes nothing in the program until Save, and nothing when cancelled", () => {
    const onClose = renderDialog([createSeqProcess("step", "s1")]);

    rename("count");
    expect(stored().map(seqProcess => seqProcess.name)).toEqual(["step"]);

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onClose).toHaveBeenCalled();
    expect(stored().map(seqProcess => seqProcess.name)).toEqual(["step"]);
  });

  it("hands the draft to the program on Save, the code following a new name", async () => {
    const onClose = renderDialog([createSeqProcess("step", "s1")]);

    rename("count");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(stored()).toMatchObject([{ id: "s1", name: "count", code: "count()\n{\n    :\n}" }]);
  });

  it("asks the backend only about the names that are new or changed", async () => {
    const onClose = renderDialog([createSeqProcess("step", "s1"), createSeqProcess("other", "s2")]);

    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(vi.mocked(fetchProcessNameProblem).mock.calls).toEqual([["step3"]]);
  });

  it("keeps the dialog open, and the program as it was, when the backend refuses a name", async () => {
    vi.mocked(fetchProcessNameProblem).mockResolvedValue('it ends in "_post", the suffix of a method of a process: choose a name that does not end in it.');
    const onClose = renderDialog([createSeqProcess("step", "s1")]);

    rename("count");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    // The reason of the backend, after the name
    expect((await screen.findByRole("alert")).textContent).toBe(
      '"count" cannot name a sequential process, which takes the rules of a process name: ' +
      'it ends in "_post", the suffix of a method of a process: choose a name that does not end in it.'
    );
    expect(onClose).not.toHaveBeenCalled();
    expect(stored().map(seqProcess => seqProcess.name)).toEqual(["step"]);
  });

  it("keeps the fields of the specifications as typed, one character after another, and reads them on Save", async () => {
    const onClose = renderDialog([createSeqProcess("step", "s1")]);

    // Takes the label of a field and a text; types the text into the field
    // one character at a time, as a user does, and returns what the field
    // shows at the end
    function typeInto(label: string, text: string): string {
      for (const character of text) {
        const input = screen.getByLabelText(label) as HTMLInputElement;
        fireEvent.change(input, { target: { value: input.value + character } });
      }
      return (screen.getByLabelText(label) as HTMLInputElement).value;
    }

    expect(typeInto("CPUs", "2")).toBe("2");
    expect(typeInto("Option map of the alias", "-a:-b,-c:-d")).toBe("-a:-b,-c:-d");
    expect(typeInto("External alias", "my dir/x.py")).toBe("my dir/x.py");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(stored()[0]).toMatchObject({
      computationalSpecs: { cpus: 2 },
      additionalSpecs: { externalAlias: "my dir/x.py", aliasOptMap: [{ fromLabel: "-a", toLabel: "-b" }, { fromLabel: "-c", toLabel: "-d" }] },
    });
  });

  it("shows a decimal as typed, and refuses it on Save rather than change it", () => {
    const onClose = renderDialog([createSeqProcess("step", "s1")]);

    for (const text of ["0", "0.", "0.5"]) {
      fireEvent.change(screen.getByLabelText("CPUs"), { target: { value: text } });
      expect((screen.getByLabelText("CPUs") as HTMLInputElement).value).toBe(text);
    }
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(screen.getByRole("alert").textContent).toBe('CPUs of "step": "0.5" is not a positive whole number.');
    expect(onClose).not.toHaveBeenCalled();
    expect(stored()[0].computationalSpecs).toEqual({});
  });

  it("shows a note in place of the code of a sequential process that is an alias", () => {
    const aliased = { ...createSeqProcess("step", "s1"), additionalSpecs: { alias: "other" } };
    renderDialog([aliased, createSeqProcess("plain", "s2")]);

    expect(screen.getByText("An alias runs the code it names: its own code is not used.")).toBeTruthy();
    expect(document.querySelector(".cm-editor")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "plain" }));
    expect(screen.queryByText("An alias runs the code it names: its own code is not used.")).toBeNull();
    expect(document.querySelector(".cm-editor")).not.toBeNull();
  });

});

describe("the Sequential processes button of the toolbar", () => {

  function renderToolbar(program: Program) {
    render(
      <ProgramProvider initialProgram={program}>
        <Toolbar onClose={vi.fn()} />
      </ProgramProvider>
    );
  }

  it("is offered in a general program", () => {
    renderToolbar(createEmptyProgram("p"));
    expect(screen.getByRole("button", { name: "Sequential processes" })).toBeTruthy();
  });

  it("is not offered in a resident program, which has no sequential processes", () => {
    renderToolbar(createEmptyProgram("p", "resident"));
    expect(screen.queryByRole("button", { name: "Sequential processes" })).toBeNull();
  });

});
