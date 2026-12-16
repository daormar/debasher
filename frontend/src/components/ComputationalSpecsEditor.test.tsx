import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import ComputationalSpecsEditor from "./ComputationalSpecsEditor";
import { ProgramProvider, useProgram } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";
import { createProcess } from "../models/process";
import type { ComputationalSpecs } from "../models/process";

afterEach(cleanup);

// Shows the specifications of the process that the store holds, as JSON for
// the test to read.
function StoredSpecs() {
  const { program } = useProgram();
  return <pre data-testid="stored">{JSON.stringify(program.processes[0].computationalSpecs)}</pre>;
}

// Takes the CPUs and the memory to type; types them into the dialog of a new
// process and saves it, and returns what closes the dialog.
function typeAndSave(cpus: string, mem: string) {
  const process = createProcess("w", "work", {}, () => "o");
  const onClose = vi.fn();
  render(
    <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), processes: [process] }}>
      <ComputationalSpecsEditor process={process} onClose={onClose} />
      <StoredSpecs />
    </ProgramProvider>
  );
  const [cpusInput, memInput] = screen.getAllByRole("spinbutton");
  fireEvent.change(cpusInput, { target: { value: cpus } });
  fireEvent.change(memInput, { target: { value: mem } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  return onClose;
}

describe("ComputationalSpecsEditor", () => {

  it("saves CPUs and memory that are positive whole numbers", () => {
    const onClose = typeAndSave("4", "512");

    expect(onClose).toHaveBeenCalled();
    expect(JSON.parse(screen.getByTestId("stored").textContent ?? "")).toMatchObject({ cpus: 4, mem: 512 });
  });

  it("refuses a decimal, and keeps the dialog open and the process as it was", () => {
    const onClose = typeAndSave("0.5", "512");

    expect(screen.getByRole("alert").textContent).toBe('CPUs: "0.5" is not a positive whole number.');
    expect(onClose).not.toHaveBeenCalled();
    expect(JSON.parse(screen.getByTestId("stored").textContent ?? "")).toMatchObject({ cpus: 1, mem: 256 });
  });

  // Takes the label of a specification of a node and a text; types the text
  // into it in the dialog of a ProgramLauncher and saves, and returns what
  // closes the dialog.
  function typeInNodeAndSave(label: string, text: string) {
    const process = { ...createProcess("l", "Launch", {}, () => "o"), nodeKind: "ProgramLauncher" as const };
    const onClose = vi.fn();
    render(
      <ProgramProvider initialProgram={{ ...createEmptyProgram("p", "resident"), processes: [process] }}>
        <ComputationalSpecsEditor process={process} onClose={onClose} />
        <StoredSpecs />
      </ProgramProvider>
    );
    const input = screen.getByText(label).parentElement!.querySelector("input")!;
    fireEvent.change(input, { target: { value: text } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    return onClose;
  }

  it.each([
    ["Batch runs at a time", "1.5", "a positive whole number"],
    ["Startup deadline (s)", "-3", "a positive number"],
    ["Input log cap (MiB)", "0", "a positive number"],
  ])("refuses %s given as %s, as the engine would", (label, text, rule) => {
    const onClose = typeInNodeAndSave(label, text);

    expect(screen.getByRole("alert").textContent).toBe(`${label}: "${text}" is not ${rule}.`);
    expect(onClose).not.toHaveBeenCalled();
  });

  it("opens on a node loaded from disk, whose unset specifications come as null", () => {
    const loaded = { cpus: 1, mem: 256, time: "01:00:00", heartbeat_timeout_s: null, startup_timeout_s: 30 };
    const process = {
      ...createProcess("s", "Sup", {}, () => "o"), nodeKind: "Supervisor" as const,
      computationalSpecs: loaded as unknown as ComputationalSpecs,
    };
    render(
      <ProgramProvider initialProgram={{ ...createEmptyProgram("p", "resident"), processes: [process] }}>
        <ComputationalSpecsEditor process={process} onClose={() => {}} />
      </ProgramProvider>
    );

    expect(screen.getAllByRole("spinbutton").map(input => (input as HTMLInputElement).value)).toEqual(["1", "256", "", "30"]);
  });

  it("takes a limit of a node with decimals", () => {
    const onClose = typeInNodeAndSave("Startup deadline (s)", "0.5");

    expect(onClose).toHaveBeenCalled();
    expect(JSON.parse(screen.getByTestId("stored").textContent ?? "")).toMatchObject({ startup_timeout_s: 0.5 });
  });

});
