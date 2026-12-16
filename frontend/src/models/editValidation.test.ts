// @vitest-environment node
import { describe, expect, it } from "vitest";

import type { ProgramOption } from "./option";
import { createOption } from "./option";
import type { ProgramProcess } from "./process";
import type { Program } from "./program";
import { createSeqProcess } from "./seqProcess";
import { validateEdits } from "./editValidation";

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
    seqProcesses: [createSeqProcess("step")],
    processes: [
      process("a", [createOption("ao", "-outf"), createOption("ai", "-in")]),
      process("b", [createOption("bi", "-in")]),
    ],
    edges: [],
  };
}

const edge = (id: string, source: [string, string], target: [string, string]) => ({
  id,
  sourceProcessId: `id-${source[0]}`,
  sourceOptionId: source[1],
  targetProcessId: `id-${target[0]}`,
  targetOptionId: target[1],
});

describe("validateEdits", () => {

  it("accepts edits that the editor allows", () => {
    expect(validateEdits(program(), [
      { op: "addProcess", process: process("c", [createOption("ci", "-in")]) },
      { op: "connect", edge: edge("e1", ["a", "ao"], ["c", "ci"]) },
      { op: "updateProcess", processId: "id-c", changes: { name: "sink" } },
    ])).toEqual([]);
  });

  it("leaves a refused edit out, and checks the next ones against the program without it", () => {
    expect(validateEdits(program(), [
      // Refused: "a" has the name already
      { op: "addProcess", process: process("A", [createOption("xo", "-outf")]) },
      // Accepted, and kept for the edits after it
      { op: "connect", edge: edge("e1", ["a", "ao"], ["b", "bi"]) },
      // Refused: the process of the first edit is not there
      { op: "connect", edge: edge("e2", ["A", "xo"], ["b", "bi"]) },
      // Accepted: the edge of the second edit is there
      { op: "disconnect", edgeId: "e1" },
    ])).toEqual([
      "A process or a sequential process already has this name, whatever the case.",
      'There is no process with id "id-A".',
    ]);
  });

  it("refuses to give the Supervisor options, a shape or code, which script generation writes", () => {
    const supervisor = { ...process("sup", []), language: "python" as const, nodeKind: "Supervisor" as const };
    const resident: Program = { ...program(), programType: "resident", seqProcesses: [], processes: [supervisor] };
    const nodeCode = { preamble: "", classBody: "X = 1", processData: "", captureNodeState: "", restoreNodeState: "", initializeRuntime: "", observe: "" };

    expect(validateEdits(resident, [
      { op: "addOption", processId: "id-sup", option: createOption("x", "-x") },
      { op: "updateProcess", processId: "id-sup", changes: { optionsHandler: { mode: "array" } } },
      { op: "updateProcess", processId: "id-sup", changes: { nodeCode } },
      { op: "addProcess", process: { ...supervisor, id: "id-sup2", name: "sup2", options: [createOption("y", "-y")] } },
    ])).toEqual([
      'The Supervisor "sup" takes no options of its own: script generation writes all of them.',
      'The Supervisor "sup" cannot be an array or a generator.',
      'The Supervisor "sup" has no code of its own: script generation writes its class.',
      "This program already has a Supervisor: a program has at most one.",
    ]);
    // Its name, its description and its specifications stay its own
    expect(validateEdits(resident, [
      { op: "updateProcess", processId: "id-sup", changes: { name: "watch", description: "d", computationalSpecs: { cpus: 2 } } },
    ])).toEqual([]);
  });

  it("refuses a new Supervisor with options of its own", () => {
    const resident: Program = { ...program(), programType: "resident", seqProcesses: [], processes: [] };
    const supervisor = { ...process("sup", [createOption("y", "-y")]), language: "python" as const, nodeKind: "Supervisor" as const };
    expect(validateEdits(resident, [{ op: "addProcess", process: supervisor }]))
      .toEqual(['The Supervisor "sup" takes no options of its own: script generation writes all of them.']);
  });

  it("tells an agent that a fifo has a single reader", () => {
    const before = program();
    Object.assign(before.processes[0].options[0], { channel: "fifo", value: "nums" });
    before.processes.push(process("c", [createOption("ci", "-in")]));

    expect(validateEdits(before, [
      { op: "connect", edge: edge("e1", ["a", "ao"], ["b", "bi"]) },
      { op: "connect", edge: edge("e2", ["a", "ao"], ["c", "ci"]) },
      { op: "connect", edge: edge("e3", ["a", "ao"], ["b", "bi"]) },
    ])).toEqual([
      expect.stringMatching(
        /^Option "-outf" of process "a" is a FIFO that b -in already reads.*one FIFO output for each reader/
      ),
      '"a" -outf and "b" -in are already connected.',
    ]);
  });

  it("tells an agent that an input that the class of its node reads by name takes no connection", () => {
    const resident: Program = {
      ...program(),
      programType: "resident",
      seqProcesses: [],
      processes: [
        { ...process("w", [createOption("wo", "-outf", { channel: "fifo", value: "w_f" })]), nodeKind: "FBPProcess" },
        { ...process("l", [createOption("lp", "-pfile", { value: "batch.sh" })]), nodeKind: "ProgramLauncher" },
      ],
    };
    expect(validateEdits(resident, [{ op: "connect", edge: edge("e1", ["w", "wo"], ["l", "lp"]) }])).toEqual([
      'Option "-pfile" of process "l" is one that the class of a ProgramLauncher reads by name, and takes no ' +
      "connection: a connection would give the class the path of a FIFO in place of its value. " +
      "Remove the connection, and give the option a value or make it a command line option.",
    ]);
  });

  it("tells an agent that a flag feeds no input, and how to change it", () => {
    // Only a program edited by hand holds a flag that is an output
    const withFlag = {
      ...program(),
      processes: [...program().processes, process("f", [createOption("fx", "-outx", { direction: "output", dataType: "None" })])],
    };
    expect(validateEdits(withFlag, [
      { op: "addProcess", process: process("c", [createOption("ci", "-in")]) },
      { op: "connect", edge: edge("e1", ["f", "fx"], ["c", "ci"]) },
    ])).toEqual([
      'Option "-outx" of process "f" is a flag, which carries no data and feeds no input: ' +
      "give it another data type, or a label that does not start with -out or --out, before connecting it.",
    ]);
  });

  it("refuses a durability mode on a general program, and takes it on a resident one", () => {
    expect(validateEdits(program(), [{ op: "setProgramFields", changes: { durability: "non-durable" } }]))
      .toEqual(["Only a resident program has a durability mode."]);
    expect(validateEdits(program(), [{ op: "setProgramFields", changes: { durability: "durable" } }])).toEqual([]);
    expect(validateEdits({ ...program(), programType: "resident", processes: [], seqProcesses: [] }, [
      { op: "setProgramFields", changes: { durability: "non-durable" } },
    ])).toEqual([]);
  });

  it("refuses sequential processes in a resident program, which has none", () => {
    const resident = { ...program(), programType: "resident" as const, processes: [], seqProcesses: [] };
    expect(validateEdits(resident, [{ op: "setSeqProcesses", seqProcesses: [createSeqProcess("step")] }]))
      .toEqual(["A resident program cannot have sequential processes."]);
    expect(validateEdits(resident, [{ op: "setSeqProcesses", seqProcesses: [] }])).toEqual([]);
  });

  it("refuses a name that a process or a sequential process has, whatever its case", () => {
    expect(validateEdits(program(), [{ op: "addProcess", process: process("A", []) }]))
      .toEqual(["A process or a sequential process already has this name, whatever the case."]);
    expect(validateEdits(program(), [{ op: "updateProcess", processId: "id-b", changes: { name: "Step" } }]))
      .toEqual(["A process or a sequential process already has this name, whatever the case."]);
  });

  it("refuses a connection that the rules of the connections forbid", () => {
    const [problem] = validateEdits(program(), [
      { op: "connect", edge: edge("e1", ["a", "ao"], ["b", "bi"]) },
      { op: "connect", edge: edge("e2", ["a", "ao"], ["b", "bi"]) },
    ]);
    expect(problem).toMatch(/"a" -outf to "b" -in is not allowed/);
  });

  it("refuses a cycle with no fifo in it", () => {
    const withAB = { ...program(), processes: [...program().processes] };
    withAB.processes[1] = process("b", [createOption("bi", "-in"), createOption("bo", "-outb")]);
    expect(validateEdits(withAB, [
      { op: "connect", edge: edge("e1", ["a", "ao"], ["b", "bi"]) },
      { op: "connect", edge: edge("e2", ["b", "bo"], ["a", "ai"]) },
    ])).toHaveLength(1);
  });

  it("refuses an option label that the engine refuses, and missing references", () => {
    expect(validateEdits(program(), [
      { op: "addOption", processId: "id-a", option: createOption("x", "bad") },
      { op: "addOption", processId: "id-a", option: createOption("y", "-1n") },
      { op: "removeOption", processId: "id-a", optionId: "nope" },
      { op: "disconnect", edgeId: "nope" },
      { op: "moveProcess", processId: "nope", position: { x: 0, y: 0 } },
      { op: "setEdgeDisplay", edgeIds: ["nope2"], display: "label" },
    ])).toEqual([
      '"bad" is not an option label: a label is "-" or "--" followed by an ASCII letter or an underscore.',
      '"-1n" is not an option label: a label is "-" or "--" followed by an ASCII letter or an underscore.',
      'Process "a" has no option with id "nope".',
      'There is no edge with id "nope".',
      'There is no process with id "nope".',
      'There is no edge with id "nope2".',
    ]);
  });

  it("refuses a label that another option of the process has", () => {
    expect(validateEdits(program(), [
      { op: "addOption", processId: "id-a", option: createOption("x", "-in") },
      { op: "updateOption", processId: "id-a", optionId: "ai", changes: { label: "-outf" } },
      { op: "updateOption", processId: "id-a", optionId: "ai", changes: { label: "-in" } },
    ])).toEqual([
      'Process "a" already has an option labeled -in.',
      'Process "a" already has an option labeled -outf.',
    ]);
  });

  it("refuses a new process whose options repeat a label, or give one with blanks around it", () => {
    expect(validateEdits(program(), [
      { op: "addProcess", process: process("c", [createOption("c1", "-in"), createOption("c2", "-in")]) },
      { op: "addProcess", process: process("d", [createOption("d1", "-in"), createOption("d2", "-x ")]) },
    ])).toEqual([
      'Process "c" already has an option labeled -in.',
      '"-x " has spaces around it, which an option label cannot have.',
    ]);
  });

  it("refuses an option map with an entry of one label", () => {
    const additionalSpecs = { force: false, alias: "b", aliasOptMap: [{ fromLabel: "-in", toLabel: "" }] };
    const problem = (name: string) =>
      `Entry 1 of the aliasOptMap of process "${name}" has only one of fromLabel and toLabel: give both.`;

    expect(validateEdits(program(), [{ op: "updateProcess", processId: "id-a", changes: { additionalSpecs } }]))
      .toEqual([problem("a")]);
    expect(validateEdits(program(), [{ op: "addProcess", process: { ...process("c", []), additionalSpecs } }]))
      .toEqual([problem("c")]);
  });

  it("refuses a limit of a node that the engine would refuse", () => {
    const problemsOf = (computationalSpecs: object) =>
      validateEdits({ ...program(), programType: "resident", seqProcesses: [] }, [
        { op: "updateProcess", processId: "id-a", changes: { computationalSpecs } },
      ]);

    expect(problemsOf({ startup_timeout_s: -3 }))
      .toEqual(['Process "a" is given startup_timeout_s=-3, which is not a positive number.']);
    expect(problemsOf({ max_concurrent_runs: 1.5 }))
      .toEqual(['Process "a" is given max_concurrent_runs=1.5, which is not a positive whole number.']);
    expect(problemsOf({ startup_timeout_s: 0.5, max_concurrent_runs: 2, batch_sched: "SLURM", batch_conda_support: true }))
      .toEqual([]);
  });

  it("refuses CPUs or memory that is not a positive whole number, of a process or a sequential process", () => {
    expect(validateEdits(program(), [{ op: "addProcess", process: { ...process("c", []), computationalSpecs: { cpus: 0.5 } } }]))
      .toEqual(['Process "c" is given cpus=0.5, which is not a positive whole number: give a whole number of CPUs and of MB of memory, 1 or more.']);
    expect(validateEdits(program(), [{ op: "updateProcess", processId: "id-a", changes: { computationalSpecs: { mem: 0 } } }]))
      .toEqual(['Process "a" is given mem=0, which is not a positive whole number: give a whole number of CPUs and of MB of memory, 1 or more.']);
    const step = { ...createSeqProcess("step"), computationalSpecs: { cpus: 2.5 } };
    expect(validateEdits(program(), [{ op: "setSeqProcesses", seqProcesses: [step] }]))
      .toEqual(['Sequential process "step" is given cpus=2.5, which is not a positive whole number: give a whole number of CPUs and of MB of memory, 1 or more.']);
    expect(validateEdits(program(), [{ op: "updateProcess", processId: "id-a", changes: { computationalSpecs: { cpus: 4, mem: 512 } } }]))
      .toEqual([]);
  });

  it("refuses the combinations of the fields of an option that make no sense", () => {
    expect(validateEdits(program(), [
      { op: "addOption", processId: "id-a", option: createOption("x", "-outn", { direction: "output", fromProcessSpec: true, value: "cpus" }) },
      { op: "addOption", processId: "id-a", option: createOption("y", "-ind", { channel: "process_outdir" }) },
      { op: "addOption", processId: "id-a", option: createOption("z", "-outs", { direction: "output", subpath: "${task_idx}" }) },
      { op: "addOption", processId: "id-a", option: createOption("w", "-outd", { direction: "output", channel: "process_outdir", subpath: "${task_idx}" }) },
      { op: "addOption", processId: "id-a", option: createOption("v", "-inv", { channel: "value_desc" }) },
      { op: "addOption", processId: "id-a", option: createOption("u", "-outv", { direction: "output", channel: "value_desc" }) },
      { op: "addOption", processId: "id-a", option: createOption("t", "-outx", { direction: "output", dataType: "None" }) },
    ])).toEqual([
      'Option "-outn" of process "a" is an output, which cannot take its value from the process specifications.',
      'Option "-ind" of process "a" uses the channel "process_outdir", which only an output can use.',
      'Option "-outs" of process "a" has a subpath, which only the channels "shared_dir" and "process_outdir" take.',
      'Option "-inv" of process "a" uses the channel "value_desc", which only an output, labeled -out* or --out*, can use.',
      'Option "-outx" of process "a" is a flag, which carries no data, and so is an input: its label cannot start with -out or --out.',
    ]);
  });

  it("refuses a manual handler in Python and environments given both as data and as a body", () => {
    expect(validateEdits(program(), [
      { op: "updateProcess", processId: "id-a", changes: { optionsHandler: { mode: "manual", language: "python" } } },
      { op: "updateProcess", processId: "id-a", changes: { additionalMethods: { condaEnvs: [{ name: "py27", file: "py27.yml" }], condaEnvsCode: "debasher::define_conda_env x x.yml" } } },
      { op: "updateProcess", processId: "id-a", changes: { additionalMethods: { dockerImgs: ["img"], dockerImgsCode: "debasher::pull_docker_img img" } } },
    ])).toEqual([
      'The options handler of "a" is in manual mode, whose code is a Bash function, and in Python: set optionsHandler.language to bash, or use the array or generator mode for a Python tasks file.',
      '"a" gives its Conda environments both as data (condaEnvs) and as a body (condaEnvsCode): give one of them, with the other empty.',
      '"a" gives its Docker images both as data (dockerImgs) and as a body (dockerImgsCode): give one of them, with the other empty.',
    ]);
    expect(validateEdits(program(), [
      { op: "updateProcess", processId: "id-a", changes: { optionsHandler: { mode: "array", language: "python", arrayCode: "def tasks(run):\n    return [1]" } } },
      { op: "updateProcess", processId: "id-a", changes: { additionalMethods: { condaEnvs: [{ name: "py27", file: "py27.yml" }], condaEnvsCode: "" } } },
    ])).toEqual([]);
  });

});
