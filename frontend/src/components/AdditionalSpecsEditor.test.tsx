import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import AdditionalSpecsEditor from "./AdditionalSpecsEditor";
import { ProgramProvider, useProgram } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";
import { createProcess } from "../models/process";
import type { AdditionalSpecs } from "../models/process";

afterEach(cleanup);

// Shows the specifications of the process that the store holds, as JSON for
// the test to read.
function StoredSpecs() {
  const { program } = useProgram();
  return <pre data-testid="stored">{JSON.stringify(program.processes[0].additionalSpecs)}</pre>;
}

// Takes the specifications of a process; opens the dialog on it and saves it
// as it is. Returns what closes the dialog.
function openAndSave(additionalSpecs: AdditionalSpecs) {
  const process = { ...createProcess("w", "work", {}, () => "o"), additionalSpecs };
  const onClose = vi.fn();
  render(
    <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), processes: [process] }}>
      <AdditionalSpecsEditor process={process} onClose={onClose} />
      <StoredSpecs />
    </ProgramProvider>
  );
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  return onClose;
}

const readStored = () => JSON.parse(screen.getByTestId("stored").textContent ?? "");

describe("AdditionalSpecsEditor", () => {

  const whole = { fromLabel: "-in", toLabel: "-inf" };

  it.each([
    { fromLabel: "-out", toLabel: " " },
    { fromLabel: "", toLabel: "-outf" },
  ])("refuses a row of the option map with one half blank, and keeps the dialog open", half => {
    const specs = { force: false, alias: "other", aliasOptMap: [whole, half] };

    const onClose = openAndSave(specs);

    expect(screen.getByRole("alert").textContent).toMatch(/^Option rename map: row 2 has only one of its two options/);
    expect(onClose).not.toHaveBeenCalled();
    expect(readStored()).toEqual(specs);
  });

  it("leaves out a row with both halves blank", () => {
    const onClose = openAndSave({
      force: false, alias: "other", aliasOptMap: [{ fromLabel: "", toLabel: "" }, whole],
    });

    expect(onClose).toHaveBeenCalled();
    expect(readStored().aliasOptMap).toEqual([whole]);
  });

  it("does not look at the option map of a process with no alias, which has none", () => {
    const onClose = openAndSave({ force: false, aliasOptMap: [{ fromLabel: "-out", toLabel: "" }] });

    expect(onClose).toHaveBeenCalled();
    expect(readStored().aliasOptMap).toBeUndefined();
  });

});
