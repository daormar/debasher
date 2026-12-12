import { describe, expect, it } from "vitest";
import type { ProgramOption } from "./option";
import type { ProgramProcess } from "./process";
import {
  NODE_HOOKS,
  getConfigurationSource,
  describeHookNote,
  describeInheritedHook,
  describeNodeTarget,
  inheritsHooks,
  formatSuperCall,
  makeEmptyNodeCode,
  isBusinessInputCandidate,
  isBusinessOutput,
  isRequiredHook,
  isReservedNodeOptionLabel,
  getNodeClassName,
  findNodeNameProblem,
  makeNoHoldFifosOption,
  getPotentialNodeOptionRole,
  getNodeOptionRole,
  observesOutside,
  listProgramCommandLineOptions,
  DONE_PORT_LABEL,
  REQUESTS_PORT_LABEL,
  WATCH_DIR_OPTION_LABEL,
  PFILE_OPTION_LABEL,
  PROCESS_OPTION_LABEL,
  RUNS_ROOT_OPTION_LABEL,
} from "./node";
import { createProcess } from "./process";
import type { Program } from "./program";

// The runtime library of resident programs, read from the repository: the
// classes whose options a new node gets
const RUNTIME_SOURCES = import.meta.glob<string>(
  "../../../engine/debasher_runtime_{watcher,launcher}.py",
  { query: "?raw", import: "default", eager: true },
);

// The module of the runtime library that defines FBPProcess and its hooks
const FBP_SOURCE = Object.values(import.meta.glob<string>(
  "../../../engine/debasher_runtime_fbp.py",
  { query: "?raw", import: "default", eager: true },
))[0];

// The value of the class attribute `name` in the runtime library
function runtimeAttribute(name: string): string | undefined {
  for (const source of Object.values(RUNTIME_SOURCES)) {
    const match = new RegExp(`^\\s*${name} = "([^"]*)"`, "m").exec(source);
    if (match) {
      return match[1];
    }
  }
  return undefined;
}

function option(label: string, fields: Partial<ProgramOption> = {}): ProgramOption {
  return {
    id: label,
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
    ...fields,
  };
}

describe("getNodeClassName", () => {
  it("names the class after the process, in CamelCase, as the engine does", () => {
    expect(getNodeClassName("counter")).toBe("Counter");
    expect(getNodeClassName("org.ns.count_words")).toBe("OrgNsCountWords");
    expect(getNodeClassName("count__words_")).toBe("CountWords");
    expect(getNodeClassName("fanIn")).toBe("FanIn");
  });
});

describe("findNodeNameProblem", () => {
  it("refuses a name whose class hides a class of the runtime library", () => {
    expect(findNodeNameProblem("supervisor")).toMatch(/runtime library/);
    expect(findNodeNameProblem("program_launcher")).toMatch(/runtime library/);
  });

  it("refuses a name whose class hides a Python builtin", () => {
    expect(findNodeNameProblem("type_error")).toMatch(/Python builtin/);
    expect(findNodeNameProblem("exception")).toMatch(/Python builtin/);
  });

  it("accepts any other name", () => {
    expect(findNodeNameProblem("counter")).toBeNull();
    expect(findNodeNameProblem("sup")).toBeNull();
  });
});

describe("the options of a node", () => {
  it("reserves the labels of the Supervisor wiring", () => {
    expect(isReservedNodeOptionLabel("-outhb")).toBe(true);
    expect(isReservedNodeOptionLabel(" -control ")).toBe(true);
    expect(isReservedNodeOptionLabel("-outf")).toBe(false);
  });

  it("tells a business output: an output through a FIFO with no tag", () => {
    expect(isBusinessOutput(option("-outf", { channel: "fifo" }))).toBe(true);
    expect(isBusinessOutput(option("-outf"))).toBe(false);
    expect(isBusinessOutput(option("-inf", { channel: "fifo", fifoTag: "external" }))).toBe(false);
  });

  it("tells an input that a connection can make a business input", () => {
    expect(isBusinessInputCandidate(option("-inf"), "FBPProcess")).toBe(true);
    expect(isBusinessInputCandidate(option("-inf", { channel: "fifo", fifoTag: "external" }), "FBPProcess")).toBe(false);
    expect(isBusinessInputCandidate(option("-n", { commandLine: true }), "FBPProcess")).toBe(false);
    expect(isBusinessInputCandidate(option("-c", { fromProcessSpec: true, value: "cpus" }), "FBPProcess")).toBe(false);
    expect(isBusinessInputCandidate(option("-verbose", { dataType: "None" }), "FBPProcess")).toBe(false);
    expect(isBusinessInputCandidate(option("-outf", { channel: "fifo" }), "FBPProcess")).toBe(false);
  });

  it("tells no input that the class of its node reads by name a business input", () => {
    for (const label of ["-pfile", "-process", "-runsdir"]) {
      expect(isBusinessInputCandidate(option(label), "ProgramLauncher")).toBe(false);
      expect(getPotentialNodeOptionRole(option(label), "ProgramLauncher")).toBe("configuration");
      expect(getConfigurationSource(option(label))).toBe("fixed");
      expect(isBusinessInputCandidate(option(label), "FBPProcess")).toBe(true);
    }
    expect(isBusinessInputCandidate(option("-watchdir"), "DirectoryWatcher")).toBe(false);
    expect(isBusinessInputCandidate(option("-watchdir"), "ProgramLauncher")).toBe(true);
    expect(isBusinessInputCandidate(option("-requests"), "ProgramLauncher")).toBe(true);
  });
});

describe("getPotentialNodeOptionRole", () => {
  it("tells the sort of each option of a node", () => {
    expect(getPotentialNodeOptionRole(option("-outf", { channel: "fifo" }), "FBPProcess")).toBe("businessOutput");
    expect(getPotentialNodeOptionRole(option("-inf"), "FBPProcess")).toBe("businessInput");
    expect(getPotentialNodeOptionRole(option("-id", { value: "${task_idx}" }), "FBPProcess")).toBe("businessInput");
    expect(getPotentialNodeOptionRole(option("-ext", { channel: "fifo", fifoTag: "external" }), "FBPProcess")).toBe("externalInput");
  });

  it("makes a configuration option of whatever no connection can feed", () => {
    expect(getPotentialNodeOptionRole(option("-n", { commandLine: true }), "FBPProcess")).toBe("configuration");
    expect(getPotentialNodeOptionRole(option("-c", { fromProcessSpec: true, value: "cpus" }), "FBPProcess")).toBe("configuration");
    expect(getPotentialNodeOptionRole(option("-verbose", { dataType: "None" }), "FBPProcess")).toBe("configuration");
    expect(getPotentialNodeOptionRole(option("-outv", { value: "/tmp/v" }), "FBPProcess")).toBe("configuration");
  });
});

describe("getNodeOptionRole", () => {
  const node = { id: "acc", name: "acc", nodeKind: "FBPProcess" } as ProgramProcess;
  const connected = option("-in");
  const unconnected = option("-unconnected");
  const program = {
    edges: [{ id: "e", sourceProcessId: "src", sourceOptionId: "out", targetProcessId: "acc", targetOptionId: "-in" }],
  } as unknown as Program;

  it("gives a business input only to an input that a connection reaches", () => {
    expect(getNodeOptionRole(program, node, connected)).toBe("businessInput");
    expect(getNodeOptionRole(program, node, unconnected)).toBe("configuration");
  });

  it("gives the other sorts as getPotentialNodeOptionRole does", () => {
    expect(getNodeOptionRole(program, node, option("-outf", { channel: "fifo" }))).toBe("businessOutput");
    expect(getNodeOptionRole(program, node, option("-ext", { channel: "fifo", fifoTag: "external" }))).toBe("externalInput");
  });
});

describe("getConfigurationSource", () => {
  it("says where the value of an option that takes no connection comes from", () => {
    expect(getConfigurationSource(option("-n", { commandLine: true }))).toBe("cmdline");
    expect(getConfigurationSource(option("-w", { commandLine: true, mandatory: true, taskShaping: true }))).toBe("shaping");
    expect(getConfigurationSource(option("-v", { commandLine: true, dataType: "None" }))).toBe("cmdline");
    expect(getConfigurationSource(option("-c", { fromProcessSpec: true, value: "cpus" }))).toBe("spec");
    expect(getConfigurationSource(option("-verbose", { dataType: "None" }))).toBe("flag");
    expect(getConfigurationSource(option("-outv", { value: "/tmp/v" }))).toBe("fixed");
  });

  it("gives the flag of the Supervisor a place of its own among its options", () => {
    const flag = makeNoHoldFifosOption();
    expect(flag.label).toBe("-no-hold-fifos");
    expect(getPotentialNodeOptionRole(flag, "Supervisor")).toBe("configuration");
    expect(getConfigurationSource(flag)).toBe("cmdline");
  });
});

describe("observesOutside", () => {
  function node(fields: Partial<ProgramProcess>): ProgramProcess {
    return {
      id: "n",
      name: "n",
      description: "",
      position: { x: 0, y: 0 },
      options: [],
      optionsHandler: { mode: "standard" },
      language: "python",
      code: "",
      computationalSpecs: {},
      additionalSpecs: { force: false },
      additionalMethods: {},
      ...fields,
    };
  }

  it("holds for an FBPProcess only with a body for observe", () => {
    expect(observesOutside(node({ nodeKind: "FBPProcess", nodeCode: makeEmptyNodeCode() }))).toBe(false);
    expect(observesOutside(node({ nodeKind: "FBPProcess", nodeCode: { ...makeEmptyNodeCode(), observe: "  \n" } }))).toBe(false);
    expect(observesOutside(node({ nodeKind: "FBPProcess", nodeCode: { ...makeEmptyNodeCode(), observe: "self.poll()" } }))).toBe(true);
  });

  it("holds for every ProgramLauncher and DirectoryWatcher, and never for the Supervisor", () => {
    expect(observesOutside(node({ nodeKind: "ProgramLauncher", nodeCode: makeEmptyNodeCode() }))).toBe(true);
    expect(observesOutside(node({ nodeKind: "DirectoryWatcher", nodeCode: makeEmptyNodeCode() }))).toBe(true);
    expect(observesOutside(node({ nodeKind: "Supervisor" }))).toBe(false);
  });
});

describe("isRequiredHook", () => {
  it("requires the first four hooks of an FBPProcess, and none of a node whose class implements them", () => {
    expect(isRequiredHook("FBPProcess", "processData")).toBe(true);
    expect(isRequiredHook("FBPProcess", "initializeRuntime")).toBe(true);
    expect(isRequiredHook("FBPProcess", "observe")).toBe(false);
    expect(isRequiredHook("ProgramLauncher", "processData")).toBe(false);
    expect(isRequiredHook("DirectoryWatcher", "captureNodeState")).toBe(false);
  });

  it("requires only process_data and initialize_runtime of an FBPProcess in a non-durable program", () => {
    expect(isRequiredHook("FBPProcess", "processData", false)).toBe(true);
    expect(isRequiredHook("FBPProcess", "initializeRuntime", false)).toBe(true);
    expect(isRequiredHook("FBPProcess", "captureNodeState", false)).toBe(false);
    expect(isRequiredHook("FBPProcess", "restoreNodeState", false)).toBe(false);
  });
});

describe("the copies of the rules of a node", () => {
  it("writes the signature of each hook as FBPProcess defines it in the runtime library", () => {
    const fbpClass = FBP_SOURCE.slice(FBP_SOURCE.indexOf("\nclass FBPProcess("));
    for (const hook of NODE_HOOKS) {
      expect(fbpClass, hook.name).toContain(`\n    ${hook.signature}\n`);
    }
  });

  it("names the class of a node as the engine and the API do", () => {
    // The names of test_the_engine_and_the_api_name_the_class_of_a_node_alike
    // in test/api/test_resident_generation.py, with their classes
    const classes = {
      "counter": "Counter",
      "Counter": "Counter",
      "org.ns.count_words": "OrgNsCountWords",
      "a__b": "AB",
      "_x": "X",
      "x_": "X",
      "a.b_c.d": "ABCD",
    };
    for (const [name, className] of Object.entries(classes)) {
      expect(getNodeClassName(name), name).toBe(className);
    }
  });
});

describe("describeNodeTarget", () => {
  function node(nodeKind: ProgramProcess["nodeKind"], options: ProgramOption[]): ProgramProcess {
    return { ...createProcess("n", "node", {}, () => "o"), nodeKind, options };
  }

  it("names the general program of a launcher by the base name of -pfile, its whole value as the title", () => {
    expect(describeNodeTarget(node("ProgramLauncher", [option("-pfile", { value: "../batch/align.sh" })]), {}))
      .toEqual({ text: "align.sh", title: "General program: ../batch/align.sh", missing: false });
  });

  it("names the directory of a watcher by the base name of -watchdir", () => {
    expect(describeNodeTarget(node("DirectoryWatcher", [option("-watchdir", { value: "/data/incoming/" })]), {}))
      .toEqual({ text: "incoming", title: "Watched directory: /data/incoming/", missing: false });
  });

  it("takes the program option when the option is on the command line", () => {
    const watcher = node("DirectoryWatcher", [option("-watchdir", { commandLine: true, value: "/stale" })]);
    expect(describeNodeTarget(watcher, { "-watchdir": "/data/in" }))
      .toEqual({ text: "in", title: "Watched directory (a program option): /data/in", missing: false });
    const missing = describeNodeTarget(watcher, {})!;
    expect(missing.missing).toBe(true);
    expect(missing.text).toBe("no directory to watch");
    expect(missing.title).toMatch(/^the program options give it no value/);
  });

  it("warns when nothing gives the target", () => {
    expect(describeNodeTarget(node("ProgramLauncher", [option("-pfile", { value: "  " })]), {}))
      .toEqual({ text: "no general program", title: "-pfile has no value: give it the general program", missing: true });
    expect(describeNodeTarget(node("ProgramLauncher", []), {})!.missing).toBe(true);
  });

  it("says nothing of another node kind", () => {
    expect(describeNodeTarget(node("FBPProcess", [option("-pfile", { value: "a.sh" })]), {})).toBeNull();
  });
});

describe("describeHookNote", () => {
  it("says which hooks an FBPProcess has to give, in either durability mode", () => {
    expect(describeHookNote("FBPProcess", "captureNodeState", true)).toBe("required");
    expect(describeHookNote("FBPProcess", "captureNodeState", false)).toBe("never called in a non-durable program");
    expect(describeHookNote("FBPProcess", "processData", false)).toBe("required");
    expect(describeHookNote("FBPProcess", "observe", true)).toBe("only to observe the outside world");
  });

  it("says that a body given to a node whose class implements the hook replaces it", () => {
    expect(describeHookNote("ProgramLauncher", "processData", true)).toBe("overrides that of ProgramLauncher");
    expect(describeHookNote("DirectoryWatcher", "observe", false)).toBe("overrides that of DirectoryWatcher");
  });
});

describe("listProgramCommandLineOptions", () => {
  function processWith(nodeKind: ProgramProcess["nodeKind"], options: ProgramOption[]): ProgramProcess {
    return {
      id: nodeKind ?? "p",
      name: nodeKind ?? "p",
      description: "",
      position: { x: 0, y: 0 },
      options,
      optionsHandler: { mode: "standard" },
      language: "python",
      code: "",
      computationalSpecs: {},
      additionalSpecs: { force: false },
      additionalMethods: {},
      nodeKind,
    } as ProgramProcess;
  }

  const count = option("-w", { commandLine: true, dataType: "int" });

  it("adds the flag of the Supervisor in a resident program that has one", () => {
    const processes = [processWith("FBPProcess", [count]), processWith("Supervisor", [])];
    expect(listProgramCommandLineOptions({ programType: "resident", processes }).map(o => o.label))
      .toEqual(["-w", "-no-hold-fifos"]);
  });

  it("offers only the options of the processes without a Supervisor", () => {
    const processes = [processWith("FBPProcess", [count])];
    expect(listProgramCommandLineOptions({ programType: "resident", processes }).map(o => o.label))
      .toEqual(["-w"]);
    expect(listProgramCommandLineOptions({ programType: "general", processes: [processWith(undefined, [count])] })
      .map(o => o.label)).toEqual(["-w"]);
  });
});

describe("inherited hooks", () => {
  it("are those of a ProgramLauncher and a DirectoryWatcher, whose classes implement every hook", () => {
    expect(inheritsHooks("ProgramLauncher")).toBe(true);
    expect(inheritsHooks("DirectoryWatcher")).toBe(true);
    expect(inheritsHooks("FBPProcess")).toBe(false);
    expect(inheritsHooks("Supervisor")).toBe(false);
  });

  it("are run from a body that replaces them with the parameters of their signature", () => {
    expect(NODE_HOOKS.map(h => formatSuperCall(h.signature))).toEqual([
      "super().process_data(port_name, packet)",
      "super().capture_node_state()",
      "super().restore_node_state(node_state)",
      "super().initialize_runtime()",
      "super().observe()",
    ]);
  });

  it("say what an empty body and a body mean", () => {
    const signature = "def process_data(self, port_name, packet):";
    expect(describeInheritedHook("ProgramLauncher", "process_data", signature, false))
      .toMatch(/^Empty: the node runs process_data of ProgramLauncher, shown below/);
    expect(describeInheritedHook("ProgramLauncher", "process_data", signature, true))
      .toBe("This body replaces process_data of ProgramLauncher, shown below: call " +
        "super().process_data(port_name, packet) in it to keep what that one does.");
  });
});

describe("the options of a new node", () => {

  const counter = () => {
    let next = 0;
    return () => `o${next++}`;
  };
  const optionsOf = (nodeKind: ProgramProcess["nodeKind"]) =>
    createProcess("p", "n", { nodeKind }, counter()).options;

  it("gives a DirectoryWatcher the directory it watches and the port of its requests", () => {
    expect(optionsOf("DirectoryWatcher").map(o => [o.label, o.direction, o.channel, o.commandLine, o.mandatory])).toEqual([
      ["-watchdir", "input", "none", true, true],
      ["-outrequests", "output", "fifo", false, false],
    ]);
  });

  it("gives a ProgramLauncher its program, an input of requests that a connection can reach, and the port of the ends", () => {
    const options = optionsOf("ProgramLauncher");
    expect(options.map(o => [o.label, o.direction, o.channel])).toEqual([
      ["-pfile", "input", "none"],
      ["-requests", "input", "none"],
      ["-outdone", "output", "fifo"],
    ]);
    expect(isBusinessInputCandidate(options[1], "ProgramLauncher")).toBe(true);
    expect(isBusinessInputCandidate(options[0], "ProgramLauncher")).toBe(false);
  });

  it("gives the other kinds none", () => {
    expect(optionsOf("FBPProcess")).toEqual([]);
    expect(optionsOf("Supervisor")).toEqual([]);
  });

  it("names them as the classes of the runtime library look for them", () => {
    expect(Object.keys(RUNTIME_SOURCES)).toHaveLength(2);
    expect(`-${runtimeAttribute("_WATCH_DIR_OPTION")}`).toBe(WATCH_DIR_OPTION_LABEL);
    expect(`-${runtimeAttribute("REQUESTS_PORT")}`).toBe(REQUESTS_PORT_LABEL);
    expect(`-${runtimeAttribute("DONE_PORT")}`).toBe(DONE_PORT_LABEL);
    expect(`-${runtimeAttribute("_PFILE_OPTION")}`).toBe(PFILE_OPTION_LABEL);
    expect(`-${runtimeAttribute("_PROCESS_OPTION")}`).toBe(PROCESS_OPTION_LABEL);
    expect(`-${runtimeAttribute("_RUNS_ROOT_OPTION")}`).toBe(RUNS_ROOT_OPTION_LABEL);
  });

});
