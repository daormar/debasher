import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import ExecutionOptionsEditor from "./ExecutionOptionsEditor";
import { ProgramProvider, useProgram } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";

vi.mock("../api/executionApi", () => ({
  listSchedulers: async () => ["BUILTIN", "SLURM"],
}));

afterEach(cleanup);

// The durability mode of the program in the store, for the test to read.
function SavedDurability() {
  return <span data-testid="durability">{useProgram().program.durability}</span>;
}

describe("ExecutionOptionsEditor", () => {

  it("keeps the fields of every scheduler in place, showing only those of the one chosen", async () => {
    render(
      <ProgramProvider initialProgram={createEmptyProgram("p")}>
        <ExecutionOptionsEditor onClose={() => {}} />
      </ProgramProvider>
    );
    const scheduler = await screen.findByRole("combobox");
    await screen.findByRole("option", { name: "SLURM" });

    fireEvent.change(scheduler, { target: { value: "BUILTIN" } });
    expect(screen.getByPlaceholderText("e.g. 4")).toBeVisible();
    expect(screen.getByPlaceholderText("e.g. node01,node02 or node[01-04]")).not.toBeVisible();

    fireEvent.change(scheduler, { target: { value: "SLURM" } });
    expect(screen.getByPlaceholderText("e.g. 4")).not.toBeVisible();
    expect(screen.getByPlaceholderText("e.g. node01,node02 or node[01-04]")).toBeVisible();
  });

  it("saves the durability mode of a resident program, chosen as in a new program", async () => {
    render(
      <ProgramProvider initialProgram={createEmptyProgram("p", "resident", "durable")}>
        <ExecutionOptionsEditor onClose={() => {}} />
        <SavedDurability />
      </ProgramProvider>
    );

    expect(screen.getByRole("radio", { name: /^Durable/ })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: /Non-durable.*not worth keeping/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByTestId("durability")).toHaveTextContent(/^non-durable$/);
  });

});
