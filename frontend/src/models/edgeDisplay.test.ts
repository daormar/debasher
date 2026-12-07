import { describe, expect, it } from "vitest";

import type { ProgramEdge } from "./edge";
import { TARGET_STUB_SPACING, computeTargetStubShift, describeSourceStub, listEdgeDisplayActions } from "./edgeDisplay";
import type { ProgramOption } from "./option";
import type { ProgramProcess } from "./process";
import type { Program } from "./program";
import { createEmptyProgram } from "../storage/programStorage";

function option(id: string, label: string): ProgramOption {
  return {
    id,
    label,
    direction: label.startsWith("-out") ? "output" : "input",
    dataType: "string",
    channel: "none",
    mirror: false,
    description: "",
    value: "",
    commandLine: false,
    mandatory: false,
    fromProcessSpec: false,
  };
}

function process(name: string, options: ProgramOption[]): ProgramProcess {
  return {
    id: name,
    name,
    description: "",
    position: { x: 0, y: 0 },
    options,
    optionsHandler: { mode: "standard" },
    language: "bash",
    code: "",
    computationalSpecs: {},
    additionalSpecs: { force: false },
    additionalMethods: {},
  };
}

function edge(id: string, target: string, display?: "line" | "label"): ProgramEdge {
  return { id, sourceProcessId: "a", sourceOptionId: "a-out", targetProcessId: target, targetOptionId: `${target}-in`, display };
}

function programWith(edges: ProgramEdge[]): Program {
  return {
    ...createEmptyProgram("p"),
    processes: [
      process("a", [option("a-out", "-out")]),
      process("b", [option("b-in", "-in")]),
      process("c", [option("c-in", "-in")]),
    ],
    edges,
  };
}

const labels = (actions: ReturnType<typeof listEdgeDisplayActions>) => actions.map(action => action.label);

describe("listEdgeDisplayActions", () => {

  it("offers the other way of drawing a lone edge, and nothing for its output", () => {
    expect(listEdgeDisplayActions(programWith([edge("e1", "b")]), "e1")).toEqual([
      { label: "Show as label", edgeIds: ["e1"], display: "label" },
    ]);
    expect(labels(listEdgeDisplayActions(programWith([edge("e1", "b", "label")]), "e1"))).toEqual(["Show as line"]);
  });

  it("offers to draw every edge of the output one way when one of them is drawn the other", () => {
    const mixed = programWith([edge("e1", "b"), edge("e2", "c", "label")]);
    expect(listEdgeDisplayActions(mixed, "e1")).toEqual([
      { label: "Show as label", edgeIds: ["e1"], display: "label" },
      { label: "Show the 2 edges of a -out as labels", edgeIds: ["e1", "e2"], display: "label" },
      { label: "Show the 2 edges of a -out as lines", edgeIds: ["e1", "e2"], display: "line" },
    ]);
    const allLabels = programWith([edge("e1", "b", "label"), edge("e2", "c", "label")]);
    expect(labels(listEdgeDisplayActions(allLabels, "e2"))).toEqual(["Show as line", "Show the 2 edges of a -out as lines"]);
  });

  it("offers only the actions on the output from a source stub shared by several edges", () => {
    const allLabels = programWith([edge("e1", "b", "label"), edge("e2", "c", "label")]);
    expect(labels(listEdgeDisplayActions(allLabels, "e1", true))).toEqual(["Show the 2 edges of a -out as lines"]);
  });

  it("offers to draw every edge into an input with fan-in the other way, those edges being drawn alike", () => {
    const fanIn = {
      ...programWith([edge("e1", "b", "label"), { ...edge("e2", "b", "label"), sourceProcessId: "c", sourceOptionId: "c-out" }]),
    };
    fanIn.processes = [...fanIn.processes.slice(0, 2), process("c", [option("c-out", "-outc")])];
    expect(listEdgeDisplayActions(fanIn, "e1")[0]).toEqual(
      { label: "Show the 2 edges into b -in as lines", edgeIds: ["e1", "e2"], display: "line" }
    );
  });

  it("offers nothing for an edge that is not in the program", () => {
    expect(listEdgeDisplayActions(programWith([]), "wiring:hb:x")).toEqual([]);
  });

});

describe("the stubs of a label edge", () => {

  it("put the target stubs of one input side by side, centred on its handle", () => {
    expect(computeTargetStubShift(0, 1)).toBe(0);
    expect([0, 1].map(index => computeTargetStubShift(index, 2))).toEqual([-TARGET_STUB_SPACING / 2, TARGET_STUB_SPACING / 2]);
    expect([0, 1, 2].map(index => computeTargetStubShift(index, 3))).toEqual([-TARGET_STUB_SPACING, 0, TARGET_STUB_SPACING]);
  });

  it("name the one input of a source stub, which selects its edge", () => {
    expect(describeSourceStub({ targetTexts: ["sink -in"] })).toEqual({
      text: "sink -in",
      title: "To sink -in. Double-click to bring it into view.",
      isShared: false,
    });
  });

  it("count the inputs of a source stub that several label edges share, which selects none", () => {
    expect(describeSourceStub({ targetTexts: ["b -in", "c -in", "d -in"] })).toEqual({
      text: "3 inputs",
      title: "To b -in, c -in, d -in. Double-click to bring them into view.",
      isShared: true,
    });
  });

});

