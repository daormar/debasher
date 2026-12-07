// @vitest-environment node
// Run without a DOM, which guards that the edits stay usable outside the
// browser.
import { describe, expect, it } from "vitest";

import type { Program } from "./program";
import type { ProgramOption } from "./option";
import type { ProgramProcess } from "./process";
import {
  addGroup,
  applyEdits,
  connect,
  disconnect,
  findGroupsTouchedBy,
  findMergeRefusal,
  normalizeProgram,
  prepareMerge,
  removeOption,
  removeProcess,
  setEdgeDisplay,
  updateProcess,
} from "./programEdits";
import { createSeqProcess } from "./seqProcess";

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
    id: `id-${name}`,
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

function program(): Program {
  return {
    id: "p",
    name: "p",
    programType: "general",
    description: "",
    preamble: "",
    envVars: {},
    homeDir: "",
    outputDir: "",
    importDir: "",
    executionOptions: { scheduler: "BUILTIN" },
    programOptions: {},
    sharedDirs: [],
    seqProcesses: [],
    processes: [process("a", [option("ao", "-outf")]), process("b", [option("bi", "-in")])],
    edges: [],
  };
}

const ab = { id: "e1", sourceProcessId: "id-a", sourceOptionId: "ao", targetProcessId: "id-b", targetOptionId: "bi" };

describe("the edits of a program", () => {

  it("leave the program they are given as it was", () => {
    const original = program();
    const snapshot = structuredClone(original);

    const connected = connect(original, ab);
    disconnect(connected, "e1");
    updateProcess(original, "id-a", { name: "renamed" });
    removeProcess(original, "id-a");

    expect(original).toEqual(snapshot);
  });

  it("connect and disconnect, with the reference in the target", () => {
    const connected = connect(program(), ab);
    expect(connected.processes[1].options[0].value).toBe("[a;-outf]");

    const disconnected = disconnect(connected, "e1");
    expect(disconnected.edges).toEqual([]);
    expect(disconnected.processes[1].options[0].value).toBe("");
  });

  it("set how an edge is drawn, and nothing else of it", () => {
    const connected = connect(program(), ab);
    const labeled = setEdgeDisplay(connected, ["e1"], "label");
    expect(labeled.edges).toEqual([{ ...ab, display: "label" }]);
    expect(labeled.processes).toBe(connected.processes);
    expect(setEdgeDisplay(labeled, ["e1"], "line").edges).toEqual([{ ...ab, display: "line" }]);
  });

  it("draw every edge into an input alike, as the topology file keeps the display of the input", () => {
    const source: Program = {
      ...program(),
      processes: [
        process("a", [option("ao", "-outf")]),
        process("b", [option("bi", "-in"), option("bj", "-in2")]),
        process("c", [option("co", "-outg")]),
      ],
    };
    const cb = { ...ab, id: "e2", sourceProcessId: "id-c", sourceOptionId: "co" };
    const other = { ...ab, id: "e3", targetOptionId: "bj" };
    const fanIn = connect(connect(connect(source, ab), cb), other);

    // The other edge into the same input goes with the one given, and the
    // edge into another input stays
    const labeled = setEdgeDisplay(fanIn, ["e1"], "label");
    expect(labeled.edges.map(edge => [edge.id, edge.display])).toEqual([["e1", "label"], ["e2", "label"], ["e3", undefined]]);
    expect(setEdgeDisplay(labeled, ["e2"], "line").edges.map(edge => edge.display)).toEqual(["line", "line", undefined]);

    // An edge drawn as a line into an input of label edges is drawn as one
    // of them once normalized
    const mixed = { ...fanIn, edges: [{ ...ab, display: "label" as const }, cb, other] };
    expect(normalizeProgram(mixed).edges.map(edge => edge.display)).toEqual(["label", "label", undefined]);
  });

  it("leave the reference to normalizeProgram after a rename", () => {
    const renamed = updateProcess(connect(program(), ab), "id-a", { name: "producer" });
    expect(renamed.processes[1].options[0].value).toBe("[a;-outf]");

    expect(normalizeProgram(renamed).processes[1].options[0].value).toBe("[producer;-outf]");
  });

  it("take the count source option away from the fanout families it counts when it is removed", () => {
    const counted = { ...option("bf", "-in-ith"), countSourceOptionId: "bw" };
    const other = { ...option("bg", "-x-ith"), countSourceOptionId: "by" };
    const source: Program = {
      ...program(),
      processes: [process("a", []), process("b", [option("bw", "-w"), option("by", "-y"), counted, other])],
    };

    const options = removeOption(source, "id-b", "bw").processes[1].options;

    expect(options.map(o => [o.id, o.countSourceOptionId])).toEqual([["by", undefined], ["bf", undefined], ["bg", "by"]]);
  });

  it("take away the edges of a removed output, and the reference of the input that read it", () => {
    const removed = applyEdits(connect(program(), ab), [{ op: "removeOption", processId: "id-a", optionId: "ao" }]);
    expect(removed.edges).toEqual([]);
    expect(removed.processes[1].options[0].value).toBe("");
  });

  it("take away the edges of a removed input, and leave the others", () => {
    const fanIn = { ...ab, id: "e2", targetOptionId: "bj" };
    const source: Program = {
      ...program(),
      processes: [process("a", [option("ao", "-outf")]), process("b", [option("bi", "-in"), option("bj", "-in2")])],
    };
    const removed = removeOption(connect(connect(source, ab), fanIn), "id-b", "bi");
    expect(removed.edges).toEqual([fanIn]);
  });

  it("keep a value between brackets of an input that no edge reaches, a valid Bash word", () => {
    const withValues: Program = {
      ...program(),
      processes: [
        process("a", [option("ao", "-outf")]),
        process("b", [
          { ...option("bi", "-in"), value: "[1,2]" },
          { ...option("bj", "-in2"), value: "[x]" },
          { ...option("bk", "-in3"), value: "[a;-outf]" },
        ]),
      ],
    };
    const values = normalizeProgram(withValues).processes[1].options.map(o => o.value);
    expect(values).toEqual(["[1,2]", "[x]", "[a;-outf]"]);
  });

  it("clear the input that an edge reached when the edge goes with its source", () => {
    const connected = connect(program(), ab);
    expect(removeProcess(connected, "id-a").processes[0].options[0].value).toBe("");
    expect(removeOption(connected, "id-a", "ao").processes[1].options[0].value).toBe("");

    // An output relabeled as an input feeds nothing any more
    const relabeled = applyEdits(connected, [
      { op: "updateOption", processId: "id-a", optionId: "ao", changes: { label: "-inx", direction: "input" } },
    ]);
    expect(relabeled.edges).toEqual([]);
    expect(relabeled.processes[1].options[0].value).toBe("");
  });

  it("keep the value of an input of a fan-in that another edge still reaches", () => {
    const source: Program = {
      ...program(),
      processes: [
        process("a", [option("ao", "-outf")]),
        process("b", [option("bi", "-in")]),
        process("c", [option("co", "-outg")]),
      ],
    };
    const cb = { ...ab, id: "e2", sourceProcessId: "id-c", sourceOptionId: "co" };
    const fanIn = connect(connect(source, ab), cb);

    const disconnected = disconnect(fanIn, "e1");
    expect(disconnected.edges).toEqual([cb]);
    expect(disconnected.processes[1].options[0].value).not.toBe("");
  });

  it("drop, once normalized, an edge that joins no output to an input", () => {
    const dangling = { ...program(), edges: [ab, { ...ab, id: "e2", sourceOptionId: "gone" }] };
    expect(normalizeProgram(dangling).edges).toEqual([ab]);

    // An input relabeled as an output reads nothing any more
    const relabeled = applyEdits(connect(program(), ab), [
      { op: "updateOption", processId: "id-b", optionId: "bi", changes: { label: "-outx", direction: "output" } },
    ]);
    expect(relabeled.edges).toEqual([]);
  });

});

describe("Add program", () => {

  function counter() {
    let next = 0;
    return () => `new-${next++}`;
  }

  function other(): Program {
    return {
      ...program(),
      name: "other",
      processes: [
        { ...process("x", [option("xo", "-outf")]), position: { x: 40, y: 10 } },
        { ...process("y", [option("yi", "-in")]), position: { x: 90, y: 60 } },
      ],
      seqProcesses: [{ ...createSeqProcess("step"), id: "s1" }],
      edges: [{ id: "e9", sourceProcessId: "id-x", sourceOptionId: "xo", targetProcessId: "id-y", targetOptionId: "yi" }],
    };
  }

  it("refuses a name that the program has already, whatever its case", () => {
    const loaded = { ...other(), processes: [process("A", [])] };
    expect(findMergeRefusal(program(), loaded)).toMatch(/named "A"/);
    expect(findMergeRefusal(program(), other())).toBeNull();
  });

  it("brings in copies with new ids, as one group, to the right of the canvas", () => {
    const target = { ...program(), processes: [{ ...process("a", []), position: { x: 300, y: 0 } }] };

    const group = prepareMerge(target, other(), "/src/other", counter());

    const groupSource = { programName: "other", groupId: "new-0", groupSize: 3 };
    expect(group.processes.map(p => [p.name, p.id, p.position, p.groupSource])).toEqual([
      ["x", "new-1", { x: 520, y: 10 }, groupSource],
      ["y", "new-2", { x: 570, y: 60 }, groupSource],
    ]);
    expect(group.seqProcesses.map(s => [s.name, s.id, s.groupSource])).toEqual([["step", "new-3", groupSource]]);
    expect(group.edges).toEqual([
      { id: "new-4", sourceProcessId: "new-1", sourceOptionId: "xo", targetProcessId: "new-2", targetOptionId: "yi" },
    ]);
    expect(group.modDir).toBe("/src/other");
  });

  it("brings the nodes of a resident program one by one, loading nothing from where they came from", () => {
    const resident = (p: Program): Program => ({ ...p, programType: "resident", seqProcesses: [] });

    const group = prepareMerge(resident(program()), resident(other()), "/src/other", counter());

    expect(group.processes.every(p => p.groupSource === undefined)).toBe(true);
    expect(group.modDir).toBeNull();
  });

  it("adds the directory of the group to DEBASHER_MOD_DIR once", () => {
    const group = prepareMerge(program(), other(), "/src/other", counter());

    const once = addGroup({ ...program(), envVars: { DEBASHER_MOD_DIR: "/lib" } }, group);
    expect(once.envVars.DEBASHER_MOD_DIR).toBe("/lib:/src/other");
    expect(once.processes.map(p => p.name)).toEqual(["a", "b", "x", "y"]);

    expect(addGroup(once, group).envVars.DEBASHER_MOD_DIR).toBe("/lib:/src/other");
  });

  it("writes the load of the module of the group into the preamble once", () => {
    // The debasher::add_debasher_program of the group runs a module already
    // loaded
    const group = prepareMerge(program(), other(), "/src/other", counter());

    const once = addGroup({ ...program(), preamble: "MY_VAR=1" }, group);
    expect(once.preamble).toBe('MY_VAR=1\ndebasher::load_debasher_module "other"');
    expect(addGroup(once, group).preamble).toBe(once.preamble);

    const loaded = { ...program(), preamble: "debasher::load_debasher_module other.sh" };
    expect(addGroup(loaded, group).preamble).toBe(loaded.preamble);
    // A load written by hand with the plain form of the function counts too
    const plain = { ...program(), preamble: 'load_debasher_module "other"' };
    expect(addGroup(plain, group).preamble).toBe(plain.preamble);
    expect(addGroup(program(), group).preamble).toBe('debasher::load_debasher_module "other"');
  });

  it("writes no load for the nodes that a resident program takes", () => {
    const resident = (p: Program): Program => ({ ...p, programType: "resident", seqProcesses: [] });

    const group = prepareMerge(resident(program()), resident(other()), "/src/other", counter());

    expect(addGroup(resident(program()), group).preamble).toBe("");
  });

});

describe("edits as data", () => {

  it("are applied one after another, then normalized", () => {
    const edited = applyEdits(program(), [
      { op: "connect", edge: ab },
      { op: "updateProcess", processId: "id-a", changes: { name: "producer" } },
      { op: "moveProcess", processId: "id-b", position: { x: 3, y: 4 } },
    ]);

    expect(edited.processes[0].name).toBe("producer");
    expect(edited.processes[1].position).toEqual({ x: 3, y: 4 });
    expect(edited.processes[1].options[0].value).toBe("[producer;-outf]");
  });

  it("touch the group of what they change, and nothing when they only move, redraw or connect out of it", () => {
    const groupSource = { programName: "other", groupId: "g1", groupSize: 1 };
    const grouped = { ...program(), edges: [ab] };
    grouped.processes = grouped.processes.map(p => p.name === "b" ? { ...p, groupSource } : p);
    const touched = (ops: Parameters<typeof findGroupsTouchedBy>[1]) => [...findGroupsTouchedBy(grouped, ops).keys()];

    expect(touched([{ op: "moveProcess", processId: "id-b", position: { x: 0, y: 0 } }])).toEqual([]);
    expect(touched([{ op: "updateProcess", processId: "id-a", changes: { code: "x" } }])).toEqual([]);
    expect(touched([{ op: "updateProcess", processId: "id-b", changes: { code: "x" } }])).toEqual(["g1"]);
    expect(touched([{ op: "disconnect", edgeId: "e1" }])).toEqual(["g1"]);
    expect(touched([{ op: "setEdgeDisplay", edgeIds: ["e1"], display: "label" }])).toEqual([]);
    expect(touched([{ op: "removeOption", processId: "id-b", optionId: "bi" }])).toEqual(["g1"]);
    // Removing the output that the grouped process reads, or its process,
    // takes away the reference in the generated code of the group
    expect(touched([{ op: "removeOption", processId: "id-a", optionId: "ao" }])).toEqual(["g1"]);
    expect(touched([{ op: "removeProcess", processId: "id-a" }])).toEqual(["g1"]);
    expect(touched([{ op: "setProgramFields", changes: { name: "renamed" } }])).toEqual([]);
  });

});

describe("the durability mode of a program", () => {
  it("is durable for a program saved before the mode existed, and kept otherwise", () => {
    const saved = program();
    delete saved.durability;
    expect(normalizeProgram(saved).durability).toBe("durable");
    expect(normalizeProgram({ ...program(), durability: "non-durable" }).durability).toBe("non-durable");
  });
});
