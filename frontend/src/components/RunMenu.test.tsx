import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import RunMenu from "./RunMenu";
import { createEmptyProgram } from "../storage/programStorage";

// What the store gives the menu, set by each test
const store = vi.hoisted(() => ({ current: {} as Record<string, unknown> }));

vi.mock("../store/ProgramContext", () => ({ useProgram: () => store.current }));

afterEach(cleanup);

// Opens the Run menu of a general program with a home and an output
// directory, in the run phase `runPhase`, with or without a run in progress;
// returns the actions that it does not offer.
function findDisabledActions(runPhase: string, isRunInProgress: boolean): string[] {
  store.current = {
    program: { ...createEmptyProgram("p"), homeDir: "/home/p", outputDir: "/out" },
    runPhase,
    isRunInProgress,
    residentPhase: "new",
  };
  render(<RunMenu />);
  fireEvent.click(screen.getByRole("button", { name: "Run" }));
  return screen.getAllByRole("button")
    .filter(button => button.textContent !== "Run" && (button as HTMLButtonElement).disabled)
    .map(button => button.textContent ?? "");
}

describe("RunMenu", () => {

  it("offers nothing that saves or clears the program during a run, whoever launched it", () => {
    expect(findDisabledActions("idle", true)).toEqual([
      "Set output directory",
      "Check program options",
      "Validate program",
      "Run tests",
      "Run program",
      "Reset output directory",
    ]);
  });

  it.each(["launching", "stopping"])("offers no action on the program while %s", runPhase => {
    expect(findDisabledActions(runPhase, false)).toEqual([
      "Set output directory",
      "Check program options",
      "Validate program",
      "Run tests",
      "Run program",
      "Stop program",
      "Reset output directory",
      "Talk to FIFOs",
    ]);
  });

  it("offers stopping and talking to FIFOs only during a run", () => {
    expect(findDisabledActions("idle", false)).toEqual(["Stop program", "Talk to FIFOs"]);
  });

});
