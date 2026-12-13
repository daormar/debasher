// @vitest-environment node
import { describe, expect, it } from "vitest";

import { validateEdits } from "./editValidation";
import { makeEmptyNodeCode } from "./node";
import { createOption } from "./option";
import type { ProgramProcess } from "./process";
import type { Program } from "./program";
import { applyEdits } from "./programEdits";
import type { NamedEdit } from "./programRefs";
import { resolveNamedEdits } from "./programRefs";
import { createSeqProcess } from "./seqProcess";

function process(name: string, labels: string[]): ProgramProcess {
  return {
    id: `id-${name}`,
    name,
    description: "",
    position: { x: 0, y: 0 },
    options: labels.map(label => createOption(`${name}${label}`, label)),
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
    seqProcesses: [createSeqProcess("step", "s-step")],
    processes: [process("a", ["-outf"]), process("b", ["-in", "-x"])],
    edges: [],
  };
}

function counter() {
  let next = 0;
  return () => `new-${next++}`;
}

function resolved(named: NamedEdit[], from: Program = program()) {
  const resolution = resolveNamedEdits(from, named, counter());
  if ("error" in resolution) {
    throw new Error(resolution.error);
  }
  return resolution.edits;
}

describe("resolveNamedEdits", () => {

  it("names processes by name and options by label, with no id in sight", () => {
    const edits = resolved([
      { op: "connect", from: { process: "a", option: "-outf" }, to: { process: "b", option: "-in" } },
    ]);

    expect(edits).toEqual([{
      op: "connect",
      edge: { id: "new-0", sourceProcessId: "id-a", sourceOptionId: "a-outf", targetProcessId: "id-b", targetOptionId: "b-in" },
    }]);
  });

  it("lets an edit name what an earlier one added", () => {
    const named: NamedEdit[] = [
      { op: "addProcess", name: "c", options: [{ label: "-in" }, { label: "-n", commandLine: true }] },
      { op: "connect", from: { process: "a", option: "-outf" }, to: { process: "c", option: "-in" } },
      { op: "updateProcess", process: "c", changes: { name: "sink", code: "echo" } },
    ];

    const edits = resolved(named);
    const edited = applyEdits(program(), edits);

    expect(validateEdits(program(), edits)).toEqual([]);
    const sink = edited.processes.find(p => p.name === "sink")!;
    expect(sink.code).toBe("echo");
    expect(sink.options.map(o => [o.label, o.direction, o.commandLine])).toEqual([
      ["-in", "input", false],
      ["-n", "input", true],
    ]);
    expect(sink.options[0].value).toBe("[a;-outf]");
  });

  it("resolves the count source of a fanout family by its label", () => {
    const [edit] = resolved([
      { op: "addProcess", name: "c", options: [{ label: "-w", commandLine: true }, { label: "-outf-ith", countSource: "-w" }] },
    ]);

    if (edit.op !== "addProcess") {
      throw new Error(edit.op);
    }
    const [count, family] = edit.process.options;
    expect(family.countSourceOptionId).toBe(count.id);
  });

  it("adds a node with what the module that defines it brings", () => {
    const nodeInfo = {
      description: "counts",
      nodeKind: "FBPProcess" as const,
      nodeCode: { ...makeEmptyNodeCode(), processData: "pass" },
      options: [createOption("lib-in", "-in")],
      optionsHandler: { mode: "standard" as const },
    };

    const [edit] = resolved([{ op: "addProcess", name: "counter", nodeInfo }]);

    if (edit.op !== "addProcess") {
      throw new Error(edit.op);
    }
    expect(edit.process.nodeKind).toBe("FBPProcess");
    expect(edit.process.nodeCode?.processData).toBe("pass");
    expect(edit.process.options.map(o => o.label)).toEqual(["-in"]);
  });

  it("completes the options that a new node starts with instead of adding them twice", () => {
    const [edit] = resolved([{
      op: "addProcess",
      name: "watch",
      nodeKind: "DirectoryWatcher",
      options: [{ label: "-outrequests", description: "one request for each sample" }, { label: "-n" }],
    }]);

    if (edit.op !== "addProcess") {
      throw new Error(edit.op);
    }
    expect(edit.process.options.map(o => o.label)).toEqual(["-watchdir", "-outrequests", "-n"]);
    const requests = edit.process.options[1];
    expect(requests.description).toBe("one request for each sample");
    expect(requests.channel).toBe("fifo");
  });

  it("refuses a label that the options of a new process give twice, instead of losing the fields of one", () => {
    const resolution = resolveNamedEdits(program(), [{
      op: "addProcess",
      name: "watch",
      nodeKind: "DirectoryWatcher",
      options: [{ label: "-outrequests", description: "first" }, { label: "-outrequests ", description: "second" }],
    }], counter());

    expect(resolution).toEqual({
      error: "Edit 1 (addProcess): The options of the new process give the label -outrequests twice: give each label once, with all its fields in one option.",
    });
  });

  it("gives a map, such as the program options, whole", () => {
    const from = { ...program(), programOptions: { "-a": "1", "-b": "2" } };

    const [edit] = resolved([{ op: "setProgramFields", changes: { programOptions: { "-a": "3" } } }], from);

    expect(applyEdits(from, [edit]).programOptions).toEqual({ "-a": "3" });
  });

  it("changes only the given fields of a field that holds an object", () => {
    const from = program();
    from.processes[0].computationalSpecs = { cpus: 1, mem: 256 };
    from.seqProcesses[0].additionalSpecs = { alias: "other" };

    const edited = applyEdits(from, resolved([
      { op: "updateProcess", process: "a", changes: { computationalSpecs: { cpus: 4 } } },
      { op: "updateSeqProcess", name: "step", changes: { computationalSpecs: { time: "1:00" } } },
    ], from));

    expect(edited.processes[0].computationalSpecs).toEqual({ cpus: 4, mem: 256 });
    expect(edited.seqProcesses[0].computationalSpecs).toEqual({ time: "1:00" });
    expect(edited.seqProcesses[0].additionalSpecs).toEqual({ alias: "other" });
  });

  it("gives a relabeled option the direction of its new label", () => {
    const [edit] = resolved([{ op: "updateOption", process: "b", option: "-x", changes: { label: "-outx" } }]);

    expect(edit).toEqual({ op: "updateOption", processId: "id-b", optionId: "b-x", changes: { label: "-outx", direction: "output" } });
  });

  it("finds an edge by its two ends to remove it", () => {
    const connected = applyEdits(program(), resolved([
      { op: "connect", from: { process: "a", option: "-outf" }, to: { process: "b", option: "-in" } },
    ]));

    const edits = resolved(
      [{ op: "disconnect", from: { process: "a", option: "-outf" }, to: { process: "b", option: "-in" } }],
      connected
    );

    expect(edits).toEqual([{ op: "disconnect", edgeId: "new-0" }]);
  });

  it("edits the sequential processes one by one", () => {
    const edits = resolved([
      { op: "addSeqProcess", name: "extra" },
      { op: "updateSeqProcess", name: "step", changes: { description: "first" } },
      { op: "removeSeqProcess", name: "extra" },
    ]);

    const edited = applyEdits(program(), edits);
    expect(edited.seqProcesses.map(s => [s.name, s.description])).toEqual([["step", "first"]]);
  });

  it("reports the first name that matches nothing, with the position of its edit", () => {
    const resolution = resolveNamedEdits(program(), [
      { op: "moveProcess", process: "a", position: { x: 1, y: 1 } },
      { op: "removeOption", process: "b", option: "-nope" },
      { op: "removeProcess", process: "ghost" },
    ], counter());

    expect(resolution).toEqual({ error: "Edit 2 (removeOption): Process \"b\" has no option labeled -nope." });
  });

  it("refuses to pick one of two options with the same label", () => {
    const repeated = program();
    repeated.processes[1].options.push(createOption("dup", "-in"));

    const resolution = resolveNamedEdits(repeated, [{ op: "removeOption", process: "b", option: "-in" }], counter());

    expect(resolution).toEqual({ error: expect.stringMatching(/more than one option labeled -in/) });
  });

  it("refuses a connection that does not exist", () => {
    const resolution = resolveNamedEdits(program(), [
      { op: "disconnect", from: { process: "a", option: "-outf" }, to: { process: "b", option: "-in" } },
    ], counter());

    expect(resolution).toEqual({ error: expect.stringMatching(/no connection from "a" -outf to "b" -in/) });
  });

});
