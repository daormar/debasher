import { describe, expect, it } from "vitest";

import { expandFanoutOptions } from "./fanoutExpansion";
import { createOption } from "./option";

const workers = createOption("w", "-w", { value: "2" });

describe("expandFanoutOptions", () => {

  it("gives a family one row per index, as many as the count source received", () => {
    const outputs = createOption("o", "-outf-ith", { direction: "output", countSourceOptionId: "w" });

    const { options, families } = expandFanoutOptions([workers, outputs], { "-w": "3" });

    expect(options.map(o => [o.id, o.label])).toEqual([
      ["w", "-w"], ["o:0", "-outf0"], ["o:1", "-outf1"], ["o:2", "-outf2"],
    ]);
    expect(families).toEqual([]);
  });

  it("takes the count from the value in the model when the task did not receive it", () => {
    const outputs = createOption("o", "-outf-ith", { direction: "output", countSourceOptionId: "w" });

    const { options } = expandFanoutOptions([workers, outputs], {});

    expect(options.map(o => o.label)).toEqual(["-w", "-outf0", "-outf1"]);
  });

  it("counts a family without a count source by the members that the task received", () => {
    const inputs = createOption("i", "-ind-ith");

    const { options } = expandFanoutOptions([inputs], { "-ind0": "a", "-ind1": "b", "-ind3": "d" });

    expect(options.map(o => o.label)).toEqual(["-ind0", "-ind1"]);
  });

  it("lists up to ten members, and makes a larger family a single row", () => {
    const ten = createOption("o", "-outf-ith", { direction: "output", countSourceOptionId: "w" });

    expect(expandFanoutOptions([workers, ten], { "-w": "10" }).options).toHaveLength(11);

    const { options, families } = expandFanoutOptions([workers, ten], { "-w": "11" });
    expect(options.map(o => o.label)).toEqual(["-w"]);
    expect(families).toEqual([{ option: ten, baseLabel: "-outf", count: 11 }]);
  });

  it("keeps the template of a family whose count is unknown", () => {
    const lost = createOption("o", "-outf-ith", { direction: "output", countSourceOptionId: "gone" });
    const unresolved = createOption("p", "-outp-ith", { direction: "output", countSourceOptionId: "w" });

    const { options } = expandFanoutOptions([workers, lost, unresolved], { "-w": "many" });

    expect(options.map(o => o.label)).toEqual(["-w", "-outf-ith", "-outp-ith"]);
  });

});
