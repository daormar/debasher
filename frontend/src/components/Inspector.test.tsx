import { useEffect } from "react";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import Inspector from "./Inspector";
import { ProgramProvider, useProgram } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";
import { createProcess, type ProgramProcess } from "../models/process";
import { createOption } from "../models/option";
import type { ProgramEdge } from "../models/edge";

afterEach(cleanup);

// Selects the only process on mount, as a click on its node does, and
// shows it as the store holds it, as JSON for the test to read.
function SelectedProcess() {
  const { program, selectProcess } = useProgram();
  useEffect(() => selectProcess(program.processes[0].id), []);
  return <pre data-testid="saved">{JSON.stringify(program.processes[0])}</pre>;
}

function saved(): ProgramProcess {
  return JSON.parse(screen.getByTestId("saved").textContent ?? "");
}

// Selects the process "sink" on mount, and shows the edges of the program
// as JSON for the test to read.
function SinkSelected() {
  const { program, selectProcess } = useProgram();
  useEffect(() => selectProcess("sink"), []);
  return <pre data-testid="edges">{JSON.stringify(program.edges)}</pre>;
}

function savedEdges(): ProgramEdge[] {
  return JSON.parse(screen.getByTestId("edges").textContent ?? "");
}

const sink: ProgramProcess = {
  ...createProcess("sink", "sink", {}, () => "o"),
  options: [createOption("in", "-inf")],
};

const count: ProgramProcess = {
  ...createProcess("count", "count", {}, () => "o"),
  options: [createOption("out", "-outf")],
};

describe("Inspector", () => {

  it("sets the language of the options handler back to Bash when the manual mode is chosen", async () => {
    const process: ProgramProcess = {
      ...createProcess("w", "work", {}, () => "o"),
      optionsHandler: { mode: "array", arrayCode: "def tasks(run):\n    pass\n", language: "python" },
    };
    render(
      <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), processes: [process] }}>
        <Inspector />
        <SelectedProcess />
      </ProgramProvider>
    );

    // The option definition of a manual process is a Bash function, which
    // script generation refuses in Python
    const mode = await screen.findByDisplayValue("array");
    fireEvent.change(mode, { target: { value: "manual" } });

    expect(saved().optionsHandler.mode).toBe("manual");
    expect(saved().optionsHandler.language).toBe("bash");
  });

  it("adds an option with the label typed, without the spaces around it", async () => {
    render(
      <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), processes: [createProcess("w", "work", {}, () => "o")] }}>
        <Inspector />
        <SelectedProcess />
      </ProgramProvider>
    );

    // The engine would keep the spaces as part of the label
    fireEvent.change(await screen.findByPlaceholderText("Option label"), { target: { value: " -in " } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(saved().options.map(option => option.label)).toEqual(["-in"]);
  });

  it("offers to connect an input by name only when some output can be connected to it", async () => {
    render(
      <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), processes: [sink] }}>
        <Inspector />
        <SinkSelected />
      </ProgramProvider>
    );

    await screen.findByText("-inf");
    expect(screen.queryByRole("button", { name: "Connect" })).toBeNull();
  });

  it("connects an input to the output typed in its dialog", async () => {
    render(
      <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), processes: [count, sink] }}>
        <Inspector />
        <SinkSelected />
      </ProgramProvider>
    );

    fireEvent.click(await screen.findByRole("button", { name: "Connect" }));
    const dialog = within(screen.getByRole("dialog", { name: "Connect sink -inf to" }));
    fireEvent.change(dialog.getByRole("combobox"), { target: { value: "count -outf" } });
    fireEvent.click(dialog.getByRole("button", { name: "Connect" }));

    expect(savedEdges()).toMatchObject([
      { sourceProcessId: "count", sourceOptionId: "out", targetProcessId: "sink", targetOptionId: "in", display: "label" },
    ]);
  });

});
