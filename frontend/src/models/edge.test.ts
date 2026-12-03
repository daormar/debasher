import { describe, expect, it } from "vitest";

import { findEdgeEnds, type ProgramEdge } from "./edge";
import { createOption } from "./option";
import { createProcess } from "./process";
import { createEmptyProgram } from "../storage/programStorage";

const out = createOption("out", "-outf", { direction: "output" });
const inp = createOption("inp", "-inf");
const writer = { ...createProcess("w", "writer", {}, () => "o"), options: [out] };
const reader = { ...createProcess("r", "reader", {}, () => "o"), options: [inp] };
const program = { ...createEmptyProgram("p"), processes: [writer, reader] };

const edge: ProgramEdge = {
  id: "e", sourceProcessId: "w", sourceOptionId: "out", targetProcessId: "r", targetOptionId: "inp",
};

describe("findEdgeEnds", () => {

  it("gives the process and the option at each end", () => {
    expect(findEdgeEnds(program, edge)).toEqual({
      sourceProcess: writer, sourceOption: out, targetProcess: reader, targetOption: inp,
    });
  });

  it("gives undefined for an end that the program does not have", () => {
    expect(findEdgeEnds(program, { ...edge, sourceProcessId: "gone", targetOptionId: "gone" })).toEqual({
      sourceProcess: undefined, sourceOption: undefined, targetProcess: reader, targetOption: undefined,
    });
  });

});
