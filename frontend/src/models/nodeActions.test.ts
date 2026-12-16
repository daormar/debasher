import { describe, expect, it } from "vitest";

import { getNodeActions } from "./nodeActions";
import type { ProgramProcess } from "./process";

const step = { id: "step", name: "step", nodeKind: null } as unknown as ProgramProcess;

describe("getNodeActions", () => {

  it("offers stopping a process of a general program only during a run", () => {
    const general = { programType: "general" as const, processes: [step] };

    expect(getNodeActions(general, step, "new", true)).toEqual([
      { label: "Stop process", action: "stop", disabled: false, destructive: true },
    ]);
    expect(getNodeActions(general, step, "new", false)[0].disabled).toBe(true);
  });

  const node = { id: "node", name: "node", nodeKind: "FBPProcess" } as unknown as ProgramProcess;
  const supervisor = { id: "sup", name: "sup", nodeKind: "Supervisor" } as unknown as ProgramProcess;
  const labelsOf = (actions: ReturnType<typeof getNodeActions>) => actions.map(action => action.label);

  it("offers on a node of a resident program with a Supervisor only Restart node, and nothing on the Supervisor", () => {
    const supervised = { programType: "resident" as const, processes: [node, supervisor] };

    expect(labelsOf(getNodeActions(supervised, node, "live", true))).toEqual(["Restart node"]);
    expect(getNodeActions(supervised, supervisor, "live", true)).toEqual([]);
  });

  it("offers Relaunch node and Restart node on a node of a resident program without a Supervisor", () => {
    const unsupervised = { programType: "resident" as const, processes: [node] };

    expect(labelsOf(getNodeActions(unsupervised, node, "live", true))).toEqual(["Relaunch node", "Restart node"]);
  });

  it("offers nothing on a process that the run does not have", () => {
    const added = { ...node, id: "added" };

    expect(getNodeActions({ programType: "resident", processes: [node] }, added, "live", true)).toEqual([]);
    expect(getNodeActions({ programType: "general", processes: [step] }, added, "new", true)).toEqual([]);
  });

  it.each(["new", "stopped", "launching", "stopping"] as const)(
    "offers the actions on a node disabled while the program is %s",
    phase => {
      const unsupervised = { programType: "resident" as const, processes: [node] };

      expect(getNodeActions(unsupervised, node, phase, true).every(action => action.disabled)).toBe(true);
      expect(getNodeActions(unsupervised, node, "live", true).some(action => action.disabled)).toBe(false);
    }
  );

});
