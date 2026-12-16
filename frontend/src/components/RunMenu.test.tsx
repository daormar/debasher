import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import RunMenu from "./RunMenu";
import { LaunchRecordConflict } from "../api/executionApi";
import type { LaunchCheckResult } from "../api/executionApi";
import { createEmptyProgram } from "../storage/programStorage";

// What the store gives the menu, set by each test
const store = vi.hoisted(() => ({ current: {} as Record<string, unknown> }));

vi.mock("../store/ProgramContext", () => ({ useProgram: () => store.current }));

// The check of the launch record, answered by each test
const api = vi.hoisted(() => ({ checkLaunch: vi.fn() }));

vi.mock("../api/executionApi", async importOriginal => ({
  ...(await importOriginal<typeof import("../api/executionApi")>()),
  checkLaunch: api.checkLaunch,
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

// Opens the Run menu of a general program with a home and an output
// directory, in the run phase `runPhase`, with or without a run in progress;
// returns the actions that it does not offer.
function findDisabledActions(runPhase: string, isRunInProgress: boolean): string[] {
  store.current = {
    program: { ...createEmptyProgram("p"), homeDir: "/home/p", outputDir: "/out" },
    programOfRun: createEmptyProgram("p"),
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

// Takes what the check of the launch record answers; returns its result,
// with program state and a record that differs unless overridden.
function makeCheck(overrides: Partial<LaunchCheckResult> = {}): LaunchCheckResult {
  return {
    hasProgramState: true,
    hasLaunchRecord: true,
    needsConfirmation: true,
    durabilityChanged: false,
    ...overrides,
  };
}

// Takes the resident run phase and the actions of the store to override;
// renders the Run menu of a resident program with a home and an output
// directory, and opens it. Returns the store given to the menu.
function openResidentMenu(
  residentPhase: string,
  actions: Record<string, unknown> = {}
): Record<string, unknown> {
  store.current = {
    program: { ...createEmptyProgram("p"), programType: "resident", homeDir: "/home/p", outputDir: "/out" },
    programOfRun: createEmptyProgram("p", "resident"),
    runPhase: "idle",
    isRunInProgress: false,
    residentPhase,
    runProgram: vi.fn().mockResolvedValue({ started: true, exitCode: 0, output: "" }),
    resetProgramState: vi.fn().mockResolvedValue({ exitCode: 0, output: "" }),
    ...actions,
  };
  render(<RunMenu />);
  fireEvent.click(screen.getByRole("button", { name: "Run" }));
  return store.current;
}

// Returns the labels of the items of the open menu that are offered.
function listEnabledItems(): string[] {
  return screen.getAllByRole("button")
    .filter(button => button.textContent !== "Run" && !(button as HTMLButtonElement).disabled)
    .map(button => button.textContent ?? "");
}

describe("RunMenu of a resident program", () => {

  it("never offers to reset the output directory, which holds the program state", () => {
    openResidentMenu("stopped");
    expect(screen.queryByRole("button", { name: "Reset output directory" })).toBeNull();
  });

  it("takes snapshots of a program that runs in the durable mode, whatever the tab was changed to", () => {
    const edited = { ...createEmptyProgram("p", "resident"), outputDir: "/out", durability: "non-durable" };
    openResidentMenu("live", { program: edited });
    expect(listEnabledItems()).toContain("Take snapshot");
  });

  it("offers to reset the program state only while the program is stopped", () => {
    openResidentMenu("stopped");
    expect(listEnabledItems()).toContain("Reset program state");
    cleanup();
    for (const phase of ["new", "live", "launching", "stopping"]) {
      openResidentMenu(phase);
      expect(listEnabledItems()).not.toContain("Reset program state");
      cleanup();
    }
  });

  it("launches at once when the check does not ask", async () => {
    api.checkLaunch.mockResolvedValue(makeCheck({ needsConfirmation: false }));
    const actions = openResidentMenu("stopped");
    fireEvent.click(screen.getByRole("button", { name: "Run program" }));
    await waitFor(() => expect(actions.runProgram).toHaveBeenCalledWith(false));
    expect(screen.queryByText("Resume the program state?")).toBeNull();
  });

  it("asks first, and resumes the changed program on Resume", async () => {
    api.checkLaunch.mockResolvedValue(makeCheck());
    const actions = openResidentMenu("stopped");
    fireEvent.click(screen.getByRole("button", { name: "Run program" }));
    fireEvent.click(await screen.findByRole("button", { name: "Resume with this program" }));
    await waitFor(() => expect(actions.runProgram).toHaveBeenCalledWith(true));
    expect(actions.resetProgramState).not.toHaveBeenCalled();
  });

  it("starts afresh by setting the program state aside, then launching", async () => {
    api.checkLaunch.mockResolvedValue(makeCheck());
    const actions = openResidentMenu("stopped");
    fireEvent.click(screen.getByRole("button", { name: "Run program" }));
    fireEvent.click(await screen.findByRole("button", { name: "Reset the program state and start afresh" }));
    await waitFor(() => expect(actions.runProgram).toHaveBeenCalledWith(false));
    expect(actions.resetProgramState).toHaveBeenCalledWith(false);
  });

  it("launches nothing when the reset of a fresh start fails", async () => {
    api.checkLaunch.mockResolvedValue(makeCheck());
    const actions = openResidentMenu("stopped", {
      resetProgramState: vi.fn().mockResolvedValue({ exitCode: 1, output: "cannot reset" }),
    });
    fireEvent.click(screen.getByRole("button", { name: "Run program" }));
    fireEvent.click(await screen.findByRole("button", { name: "Reset the program state and start afresh" }));
    expect(await screen.findByText("cannot reset")).toBeTruthy();
    expect(actions.runProgram).not.toHaveBeenCalled();
  });

  it("offers only a fresh start when the durability mode changed", async () => {
    api.checkLaunch.mockResolvedValue(makeCheck({ durabilityChanged: true }));
    openResidentMenu("stopped");
    fireEvent.click(screen.getByRole("button", { name: "Run program" }));
    expect(await screen.findByRole("button", { name: "Reset the program state and start afresh" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Resume with this program" })).toBeNull();
  });

  it("asks again, with the mode read once more, when another tab launched in between", async () => {
    // The first check does not ask; by the launch, another tab has launched
    // a program in the other mode
    api.checkLaunch
      .mockResolvedValueOnce(makeCheck({ needsConfirmation: false }))
      .mockResolvedValueOnce(makeCheck({ durabilityChanged: true }));
    const actions = openResidentMenu("stopped", {
      runProgram: vi.fn().mockRejectedValue(new LaunchRecordConflict(true)),
    });
    fireEvent.click(screen.getByRole("button", { name: "Run program" }));
    expect(await screen.findByText("Resume the program state?")).toBeTruthy();
    expect(api.checkLaunch).toHaveBeenCalledTimes(2);
    expect(actions.runProgram).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: "Resume with this program" })).toBeNull();
  });

});
