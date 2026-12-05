import { describe, expect, it } from "vitest";

import { getNodeActions } from "./nodeActions";
import type { ProgramProcess } from "./process";

const step = { name: "step", nodeKind: null } as unknown as ProgramProcess;

describe("getNodeActions", () => {

  it("offers stopping a process of a general program only during a run", () => {
    const general = { programType: "general" as const, processes: [step] };

    expect(getNodeActions(general, step, "new", true)).toEqual([
      { label: "Stop process", action: "stop", disabled: false, destructive: true },
    ]);
    expect(getNodeActions(general, step, "new", false)[0].disabled).toBe(true);
  });

});
