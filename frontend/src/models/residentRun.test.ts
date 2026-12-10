import { describe, expect, it } from "vitest";
import type { ProgramProcess } from "./process";
import {
  describeHardKillConsequences,
  isDurable,
  offersRelaunchNode,
  offersRestartNode,
  describeStopOutcome,
  describeRelaunchOutcome,
  getResidentRunPhase,
  buildRestartNodeWarning,
  restartsWithBothEnds,
  describeSnapshotOutcome,
  describeAbruptStop,
  hasStoppedInOrder,
  describeStopInOrder,
} from "./residentRun";

describe("getResidentRunPhase", () => {
  it("is new with no program state and nothing in progress", () => {
    expect(getResidentRunPhase({}, false, false, null)).toBe("new");
    expect(getResidentRunPhase({ A: "FINISHED" }, false, false, null)).toBe("new");
  });

  it("is live while some process is in progress, whoever launched it", () => {
    expect(getResidentRunPhase({ A: "IN-PROGRESS", B: "UNFINISHED" }, true, false, null)).toBe("live");
    expect(getResidentRunPhase({ A: "IN-PROGRESS" }, false, false, null)).toBe("live");
  });

  it("is stopped with program state and nothing in progress", () => {
    expect(getResidentRunPhase({ A: "FINISHED" }, true, false, null)).toBe("stopped");
    expect(getResidentRunPhase({ A: "UNFINISHED" }, true, false, null)).toBe("stopped");
  });

  it("is launching while a run is in progress with no process in progress yet, whoever launched it", () => {
    expect(getResidentRunPhase({ A: "FINISHED" }, true, true, null)).toBe("launching");
    expect(getResidentRunPhase({}, false, true, null)).toBe("launching");
    expect(getResidentRunPhase({ A: "IN-PROGRESS" }, true, true, null)).toBe("live");
  });

  it("follows a request of this tab until it is answered", () => {
    expect(getResidentRunPhase({}, false, false, "launching")).toBe("launching");
    expect(getResidentRunPhase({ A: "IN-PROGRESS" }, true, false, "stopping")).toBe("stopping");
  });
});

describe("hasStoppedInOrder", () => {
  it("holds only when every process finished", () => {
    expect(hasStoppedInOrder({ A: "FINISHED", B: "FINISHED" })).toBe(true);
    expect(hasStoppedInOrder({ A: "FINISHED", B: "UNFINISHED" })).toBe(false);
    expect(hasStoppedInOrder({ A: "FINISHED", B: "UNFINISHED_BUT_RUNNABLE" })).toBe(false);
    expect(hasStoppedInOrder({})).toBe(false);
  });
});

describe("describeStopOutcome", () => {
  it("never takes a hard kill for an orderly stop", () => {
    expect(describeStopOutcome(0)).toMatch(/^Stopped in order/);
    expect(describeStopOutcome(2)).toMatch(/fell back to the hard kill/);
    expect(describeStopOutcome(2)).not.toMatch(/^Stopped in order/);
    expect(describeStopOutcome(1)).toMatch(/error of usage or setup/);
    expect(describeStopOutcome(7)).toMatch(/exit code 7/);
  });
});

describe("the texts of a non-durable program", () => {
  it("say that the next launch starts afresh, and never promise a resume", () => {
    expect(describeStopOutcome(0, false)).toMatch(/^Stopped\. Every node ended, with no halt/);
    expect(describeStopOutcome(0, false)).toMatch(/starts every node with its initial state/);
    expect(describeStopOutcome(0, false)).not.toMatch(/resumes/);
    expect(describeStopOutcome(2, false)).toMatch(/fell back to the hard kill/);
    expect(describeStopOutcome(2, false)).not.toMatch(/checkpoint/);
    expect(describeStopInOrder(false)).toMatch(/starts every node with its initial state/);
    expect(describeAbruptStop(false)).toMatch(/^Program stopped abruptly/);
    expect(describeAbruptStop(false)).not.toMatch(/checkpoint/);
    expect(describeHardKillConsequences(false)).toMatch(/nothing reports it/);
    expect(describeHardKillConsequences(true)).toMatch(/last checkpoint/);
  });

  it("are those of a durable program unless the program says non-durable", () => {
    expect(isDurable({ durability: "non-durable" })).toBe(false);
    expect(isDurable({ durability: "durable" })).toBe(true);
    expect(isDurable({})).toBe(true);
    expect(describeStopInOrder(true)).toMatch(/resumes it with nothing lost/);
  });
});

describe("Restart node", () => {
  function processOf(name: string, nodeKind: ProgramProcess["nodeKind"], mode: "standard" | "array" = "standard"): ProgramProcess {
    return {
      id: name,
      name,
      description: "",
      position: { x: 0, y: 0 },
      options: [],
      optionsHandler: { mode },
      language: "python",
      code: "",
      computationalSpecs: {},
      additionalSpecs: { force: false },
      additionalMethods: {},
      nodeKind,
    } as ProgramProcess;
  }

  const count = processOf("Count", "FBPProcess");
  const sup = processOf("Sup", "Supervisor");

  it("is offered on every node of a resident program but the Supervisor", () => {
    expect(offersRestartNode({ programType: "resident" }, count)).toBe(true);
    expect(offersRestartNode({ programType: "resident" }, sup)).toBe(false);
    expect(offersRestartNode({ programType: "general" }, count)).toBe(false);
  });

  it("offers Relaunch node only where no Supervisor relaunches the nodes", () => {
    expect(offersRelaunchNode({ programType: "resident", processes: [count] })).toBe(true);
    expect(offersRelaunchNode({ programType: "resident", processes: [count, sup] })).toBe(false);
    expect(offersRelaunchNode({ programType: "general", processes: [count] })).toBe(false);
  });

  it("finds a channel whose two ends restart together", () => {
    const loop = { id: "l", sourceProcessId: "Count", sourceOptionId: "o", targetProcessId: "Count", targetOptionId: "i" };
    const out = { id: "e", sourceProcessId: "Count", sourceOptionId: "o", targetProcessId: "Sink", targetOptionId: "i" };
    expect(restartsWithBothEnds([loop, out], "Count")).toBe(true);
    expect(restartsWithBothEnds([out], "Count")).toBe(false);
  });

  it("warns of every task of an array and of -no-hold-fifos only when they apply", () => {
    const plain = buildRestartNodeWarning(count, true, false, true).join(" ");
    expect(plain).toMatch(/the Supervisor relaunches it/);
    expect(plain).not.toMatch(/Every task/);
    expect(plain).not.toMatch(/-no-hold-fifos/);
    expect(plain).toMatch(/gives up on it/);

    const array = buildRestartNodeWarning(processOf("Work", "FBPProcess", "array"), true, true, true).join(" ");
    expect(array).toMatch(/Every task of the node restarts/);
    expect(array).toMatch(/launched with -no-hold-fifos/);
  });

  it("says who relaunches the node, and what may be lost, without a Supervisor", () => {
    const warning = buildRestartNodeWarning(count, false, true, true).join(" ");
    expect(warning).toMatch(/the web UI relaunches it/);
    expect(warning).toMatch(/no Supervisor to hold it/);
    expect(warning).not.toMatch(/-no-hold-fifos/);
    expect(warning).not.toMatch(/heartbeat/);
  });

  it("says from what the node restarts, in each durability mode", () => {
    const durable = buildRestartNodeWarning(count, true, false, true).join(" ");
    expect(durable).toMatch(/restarts from its last checkpoint and replays its input log/);
    const nonDurable = buildRestartNodeWarning(count, true, false, false).join(" ");
    expect(nonDurable).toMatch(/restarts with its initial state, so its node state is lost/);
    expect(nonDurable).not.toMatch(/checkpoint|input log/);

    expect(describeRelaunchOutcome(["Work"], 0, true)).toBe("Relaunched Work, from its last checkpoint and its input log.");
    expect(describeRelaunchOutcome(["Work"], 0, false)).toBe("Relaunched Work, with its initial state.");
  });

  it("says what was relaunched", () => {
    expect(describeRelaunchOutcome(["Work:0", "Work:3"], 0, true)).toMatch(/^Relaunched Work:0, Work:3/);
    expect(describeRelaunchOutcome([], 0, true)).toMatch(/No task of the node was down/);
    expect(describeRelaunchOutcome(["Work:0"], 1, true)).toMatch(/exit code 1, after relaunching Work:0/);
    expect(describeRelaunchOutcome([], 1, true)).toMatch(/exit code 1, and relaunched nothing/);
  });
});

describe("describeSnapshotOutcome", () => {
  it("shows the epoch of a round that closed, and names the nodes of one that did not", () => {
    expect(describeSnapshotOutcome(0, 1759000000123, [])).toMatch(/^Round 1759000000123 closed at every node/);
    expect(describeSnapshotOutcome(2, 1759000000123, ["Sink", "Relay:1"])).toMatch(/did not close at Sink, Relay:1\./);
    expect(describeSnapshotOutcome(2, null, [])).toMatch(/^The round did not close at some node/);
    expect(describeSnapshotOutcome(1, null, [])).toMatch(/error of usage or setup/);
  });
});
