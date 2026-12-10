import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ExecutionOptionsEditor from "./ExecutionOptionsEditor";
import { ProgramProvider, useProgram } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";

// The schedulers that the backend finds on this machine, set by each test
const requests = vi.hoisted(() => ({ listSchedulers: vi.fn() }));

vi.mock("../api/executionApi", () => requests);

beforeEach(() => {
  requests.listSchedulers.mockResolvedValue(["BUILTIN", "SLURM"]);
});

afterEach(cleanup);

// The durability mode of the program in the store, for the test to read.
function SavedDurability() {
  return <span data-testid="durability">{useProgram().program.durability}</span>;
}

describe("ExecutionOptionsEditor", () => {

  it("keeps the scheduler of the program when this machine does not have it", async () => {
    requests.listSchedulers.mockResolvedValue(["BUILTIN"]);
    const program = createEmptyProgram("p");
    render(
      <ProgramProvider initialProgram={{ ...program, executionOptions: { ...program.executionOptions, scheduler: "SLURM" } }}>
        <ExecutionOptionsEditor onClose={() => {}} />
      </ProgramProvider>
    );

    await screen.findByRole("option", { name: "SLURM (not found on this machine)" });
    expect((screen.getByRole("combobox") as HTMLSelectElement).value).toBe("SLURM");
  });

  it("does not say that the scheduler of the program is missing when the list could not be asked", async () => {
    requests.listSchedulers.mockRejectedValue(new Error("Failed to list schedulers."));
    render(
      <ProgramProvider initialProgram={createEmptyProgram("p")}>
        <ExecutionOptionsEditor onClose={() => {}} />
      </ProgramProvider>
    );

    await screen.findByText("Failed to list schedulers.");
    expect(screen.getByRole("option", { name: "BUILTIN" })).toBeInTheDocument();
  });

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

  // Takes a resident program of the given mode; renders the dialog on it.
  function renderResident(durability: "durable" | "non-durable") {
    render(
      <ProgramProvider initialProgram={createEmptyProgram("p", "resident", durability)}>
        <ExecutionOptionsEditor onClose={() => {}} />
      </ProgramProvider>
    );
  }

  it("offers a resident program the limits of the built-in scheduler and no other field of the run", () => {
    renderResident("durable");

    expect(screen.getByText("Built-in scheduler CPUs (blank = unlimited)")).toBeInTheDocument();
    expect(screen.getByText("Built-in scheduler memory (blank = unlimited)")).toBeInTheDocument();
    for (const absent of [
      "Scheduler",
      "Default nodes (blank = scheduler default)",
      "Default job array throttle (blank = unthrottled)",
      "Rerun processes with outdated code",
      "Enable conda support",
      "Enable docker support",
    ]) {
      expect(screen.queryByText(absent)).toBeNull();
    }
    expect(requests.listSchedulers).not.toHaveBeenCalled();
  });

  it("offers no snapshot period to a non-durable program, which takes no snapshots", () => {
    renderResident("non-durable");
    expect(screen.queryByText(/Snapshot period in seconds/)).toBeNull();
    cleanup();

    renderResident("durable");
    expect(screen.getByText(/Snapshot period in seconds/)).toBeInTheDocument();
  });

  it.each([
    ["", true],
    ["30", true],
    [" 30 ", true],
    ["0", false],
    ["-5", false],
    ["abc", false],
    ["1.5", false],
  ])("lets save a snapshot period of %j: %s", (period, savable) => {
    renderResident("durable");
    const field = screen.getByPlaceholderText("e.g. 300");

    fireEvent.change(field, { target: { value: period } });

    expect((screen.getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(!savable);
    expect(screen.queryByText("The period must be a positive number of seconds.") === null).toBe(savable);
  });

});
