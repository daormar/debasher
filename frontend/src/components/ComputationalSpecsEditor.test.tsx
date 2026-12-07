import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import ComputationalSpecsEditor from "./ComputationalSpecsEditor";
import { ProgramProvider, useProgram } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";
import { createProcess } from "../models/process";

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

});
