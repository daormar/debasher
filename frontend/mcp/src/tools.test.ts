// @vitest-environment node
import { describe, expect, it } from "vitest";
import { z } from "zod";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";

import { DigestConflict } from "../../src/api/digestConflict";
import { LaunchRecordConflict } from "../../src/api/executionApi";
import type { NodeInfo } from "../../src/models/node";
import { makeEmptyNodeCode } from "../../src/models/node";
import { createOption } from "../../src/models/option";
import type { ProgramProcess } from "../../src/models/process";
import type { Program } from "../../src/models/program";
import type { Backend } from "./backend";
import type { FakeBackend } from "./fakeBackend";
import { fakeBackend } from "./fakeBackend";
import { createServer } from "./server";
import { RUN_START_WAIT, TOOLS } from "./tools";

const HOME = "/progs/p";

function process(name: string, labels: string[], x = 100): ProgramProcess {
  return {
    id: `id-${name}`,
    name,
    description: "",
    position: { x, y: 100 },
    options: labels.map(label => createOption(`${name}${label}`, label)),
    optionsHandler: { mode: "standard" },
    language: "bash",
    code: `${name}() { :; }`,
    computationalSpecs: { cpus: 1, mem: 256 },
    additionalSpecs: { force: false },
    additionalMethods: {},
  };
}

function program(changes: Partial<Program> = {}): Program {
  return {
    id: "p",
    name: "p",
    programType: "general",
    description: "",
    preamble: "",
    envVars: {},
    homeDir: HOME,
    digest: "1",
    outputDir: "/out/p",
    importDir: "",
    executionOptions: { scheduler: "BUILTIN" },
    programOptions: {},
    sharedDirs: [],
    seqProcesses: [],
    processes: [process("a", ["-outf"]), process("b", ["-in", "-x"], 320)],
    edges: [],
    ...changes,
  };
}

// Calls an MCP tool with its parameters checked by its schema, as the MCP
// library checks them.
async function call(backend: Backend, name: string, args: Record<string, unknown>) {
  const tool = TOOLS.find(candidate => candidate.name === name);
  if (!tool) {
    throw new Error(`no tool ${name}`);
  }
  return tool.run(backend, z.object(tool.input).parse(args));
}

async function text(backend: Backend, name: string, args: Record<string, unknown>) {
  return (await call(backend, name, args)).text;
}

function savedProgram(backend: FakeBackend): Program {
  return backend.saved.get(HOME)!;
}

const A_TO_B = { from: { process: "a", option: "-outf" }, to: { process: "b", option: "-in" } };

describe("reading a program", () => {

  it("shows processes, options and connections by name, never by id", async () => {
    const backend = fakeBackend([program({ edges: [{ id: "e1", sourceProcessId: "id-a", sourceOptionId: "a-outf", targetProcessId: "id-b", targetOptionId: "b-in" }] })]);

    const shown = await text(backend, "get_program", { home_dir: HOME });

    expect(shown).toContain("a (bash)");
    expect(shown).toContain("-outf (output, string)");
    expect(shown).toContain("a -outf -> b -in");
    expect(shown).not.toMatch(/id-a|a-outf|e1/);
  });

  it("shows one process with its code", async () => {
    const backend = fakeBackend([program()]);

    expect(await text(backend, "get_process", { home_dir: HOME, process: "b" })).toContain("b() { :; }");
    await expect(call(backend, "get_process", { home_dir: HOME, process: "nope" })).rejects.toThrow('no process named "nope"');
  });

  it("shows the default of each computational specification that a process does not give, which it runs with", async () => {
    const backend = fakeBackend([program()]);

    expect(await text(backend, "get_process", { home_dir: HOME, process: "b" })).toContain(
      "Computational specs: cpus=1, mem=256, time=01:00:00 (default)"
    );
  });

  it("says which code is Python and shows the environments given as data, as the backend sends them", async () => {
    const worker: ProgramProcess = {
      ...process("w", ["-x"]),
      optionsHandler: { mode: "array", arrayCode: "def tasks(run):\n    return [1]", language: "python" },
      additionalMethods: {
        skipCode: "def skip(task):\n    return False",
        skipLanguage: "python",
        condaEnvs: [{ name: "py27", file: "py27.yml" }],
        dockerImgs: ["library/hello-world"],
      },
    };
    const backend = fakeBackend([program({ processes: [worker] })]);

    const shown = await text(backend, "get_process", { home_dir: HOME, process: "w" });
    expect(shown).toContain("Options handler code (Python):\ndef tasks(run):");
    expect(shown).toContain("Method skipCode (Python):\ndef skip(task):");
    expect(shown).toContain("Conda environments (data):\npy27 py27.yml");
    expect(shown).toContain("Docker images (data):\nlibrary/hello-world");
    expect(shown).not.toContain("skipLanguage");
  });

  it("composes the code prompt of a Python tasks file or skip file, and refuses one for environments given as data", async () => {
    const worker: ProgramProcess = {
      ...process("w", ["-x"]),
      optionsHandler: { mode: "array", arrayCode: "def tasks(run):\n    return [1]", language: "python" },
      additionalMethods: {
        skipCode: "def skip(task):\n    return False",
        skipLanguage: "python",
        condaEnvs: [{ name: "py27", file: "py27.yml" }],
      },
    };
    const backend = fakeBackend([program({ processes: [worker] })]);
    const prompt = (part: string) => text(backend, "get_code_prompt", { home_dir: HOME, process: "w", part });

    const tasks = await prompt("options_handler");
    expect(tasks).toContain("defines a function `tasks(run)`");
    expect(tasks).toContain("```python\ndef tasks(run):\n    return [1]\n```");
    expect(tasks).toContain("tagged `python`");
    const skip = await prompt("skip");
    expect(skip).toContain("defines a function `skip(task)`");
    expect(skip).toContain("```python\ndef skip(task):\n    return False\n```");
    await expect(prompt("conda_envs")).rejects.toThrow("Conda environments as data (a name and a YAML file each)");
    await expect(prompt("conda_envs")).rejects.toThrow("update_process (additionalMethods.condaEnvs)");
  });

  it("writes Python into a Python file, and sets environments as data, refusing what script generation would", async () => {
    const worker: ProgramProcess = {
      ...process("w", ["-x"]),
      optionsHandler: { mode: "array", arrayCode: "def tasks(run):\n    return [1]", language: "python" },
      additionalMethods: { skipCode: "def skip(task):\n    return False", skipLanguage: "python", dockerImgs: ["img"] },
    };
    const backend = fakeBackend([program({ processes: [worker] })]);
    const update = (changes: Record<string, unknown>) =>
      call(backend, "update_process", { home_dir: HOME, process: "w", changes });
    const saved = () => savedProgram(backend).processes[0];

    await update({ optionsHandler: { arrayCode: "def tasks(run):\n    return [1, 2]" } });
    expect(saved().optionsHandler).toMatchObject({ mode: "array", language: "python", arrayCode: "def tasks(run):\n    return [1, 2]" });
    await update({ additionalMethods: { condaEnvs: [{ name: "py27", file: "py27.yml" }] } });
    expect(saved().additionalMethods).toMatchObject({ condaEnvs: [{ name: "py27", file: "py27.yml" }], dockerImgs: ["img"], skipLanguage: "python" });
    await expect(update({ optionsHandler: { mode: "manual" } })).rejects.toThrow("in manual mode, whose code is a Bash function, and in Python");
    await expect(update({ additionalMethods: { dockerImgsCode: "debasher::pull_docker_img x" } })).rejects.toThrow("Docker images both as data (dockerImgs) and as a body (dockerImgsCode)");
    // The body replaces the data when the data goes in the same change
    await update({ additionalMethods: { dockerImgsCode: "debasher::pull_docker_img x", dockerImgs: [] } });
    expect(saved().additionalMethods).toMatchObject({ dockerImgsCode: "debasher::pull_docker_img x", dockerImgs: [] });
    await update({ optionsHandler: { mode: "manual", language: "bash" } });
  });

});

describe("the code prompt", () => {
  it("composes the code prompt of the code of a process, as the editor does", async () => {
    const backend = fakeBackend([program()]);
    const prompt = await text(backend, "get_code_prompt", { home_dir: HOME, process: "b", request: "Echo -x." });
    expect(prompt).toContain("# Write the code of the DeBasher process `b`");
    expect(prompt).toContain("```bash\nb() { :; }\n```");
    expect(prompt).toContain("## What the code has to do\n\nEcho -x.");
  });

  it("composes the code prompt of an options handler, and refuses one with no code", async () => {
    const arrayProcess = { ...process("a", ["-in"]), optionsHandler: { mode: "array" as const, arrayCode: "array=(x y)" } };
    const backend = fakeBackend([program({ processes: [arrayProcess] })]);
    expect(await text(backend, "get_code_prompt", { home_dir: HOME, process: "a", part: "options_handler" }))
      .toContain("It has to build a Bash array named `array`");
    const standard = fakeBackend([program()]);
    await expect(call(standard, "get_code_prompt", { home_dir: HOME, process: "a", part: "options_handler" }))
      .rejects.toThrow("only the code of an array or generator options handler has a code prompt");
  });

  it("composes the code prompt of an additional method, and refuses an unknown part", async () => {
    const backend = fakeBackend([program()]);
    expect(await text(backend, "get_code_prompt", { home_dir: HOME, process: "a", part: "skip" }))
      .toContain("# Write the `skip` method of the DeBasher process `a`");
    await expect(call(backend, "get_code_prompt", { home_dir: HOME, process: "a", part: "nope" }))
      .rejects.toThrow('not "nope"');
  });

  it("refuses the code prompt of a Supervisor, whose code script generation writes", async () => {
    const supervisor = { ...process("Sup", []), language: "python" as const, nodeKind: "Supervisor" as const };
    const backend = fakeBackend([program({ programType: "resident", processes: [supervisor] })]);

    await expect(call(backend, "get_code_prompt", { home_dir: HOME, process: "Sup" }))
      .rejects.toThrow("Sup is a Supervisor, whose code script generation writes.");
  });

  it("says in the code prompt of a node what it could not read from the library", async () => {
    const node = { ...process("Launch", ["-inreq"]), language: "python" as const, nodeKind: "ProgramLauncher" as const };
    const backend = fakeBackend([program({ programType: "resident", processes: [node] })], {
      getNodeReference: async () => { throw new Error("no reference"); },
      getInheritedHooks: async () => { throw new Error("no hooks"); },
    });

    const prompt = await text(backend, "get_code_prompt", { home_dir: HOME, process: "Launch" });

    expect(prompt).toContain("The reference of the runtime library could not be read (Error: no reference).");
    expect(prompt).toContain("The code of the hooks that the node inherits from `ProgramLauncher` could not be read (Error: no hooks).");
  });

  it("composes the code prompt of a node with the reference and the inherited hooks of the library", async () => {
    const node = { ...process("Launch", ["-inreq"]), language: "python" as const, nodeKind: "ProgramLauncher" as const };
    const backend = fakeBackend([program({ programType: "resident", processes: [node] })], {
      getNodeReference: async () => ({ reference: "### FBPProcess\n\nThe base class.", error: null }),
      getInheritedHooks: async () => ({ hooks: { observe: "def observe(self):\n    pass" }, error: null }),
    });
    const prompt = await text(backend, "get_code_prompt", { home_dir: HOME, process: "Launch" });
    expect(prompt).toContain("# Write the code of the DeBasher node `Launch`");
    expect(prompt).toContain("### FBPProcess\n\nThe base class.");
    expect(prompt).toContain("def observe(self):\n    pass");
    await expect(call(backend, "get_code_prompt", { home_dir: HOME, process: "Launch", part: "post" }))
      .rejects.toThrow("A node of a resident program has no additional methods.");
  });
});

describe("stopping a run", () => {

  const IN_PROGRESS = { fetchProgramStatus: async () => ({ state: "in-progress" as const, output: "" }) };
  const LIVE = {
    getProcessStatuses: async () => ({ statuses: { n: "IN-PROGRESS" }, runInProgress: true, hasProgramState: true, notices: [], output: "" }),
  };

  it("says that a general program stopped, or that the stop of some process failed", async () => {
    const stopped = fakeBackend([program()], { ...IN_PROGRESS, stopProgram: async () => ({ output: "", exitCode: 0 }) });
    expect(await text(stopped, "stop_program", { home_dir: HOME })).toContain("Stopped.");

    const failed = fakeBackend([program()], { ...IN_PROGRESS, stopProgram: async () => ({ output: "Error while stopping", exitCode: 1 }) });
    const answer = await text(failed, "stop_program", { home_dir: HOME });
    expect(answer).toContain("The stop of some process failed (debasher_stop ended with exit code 1)");
    expect(answer).not.toContain("Stopped.");
  });

  it("refuses kill on a general program instead of stopping it as usual", async () => {
    let stops = 0;
    const backend = fakeBackend([program()], {
      ...IN_PROGRESS,
      stopProgram: async () => { stops += 1; return { output: "", exitCode: 0 }; },
    });

    await expect(call(backend, "stop_program", { home_dir: HOME, kill: true, confirm: true }))
      .rejects.toThrow("kill is only for a resident program");
    expect(stops).toBe(0);
  });

  it("kills nothing and resets nothing without confirm", async () => {
    let requests = 0;
    const count = async () => { requests += 1; return { output: "", exitCode: 0 }; };
    const backend = fakeBackend([program({ programType: "resident", processes: [] })], {
      ...LIVE,
      killProgram: count,
      resetProgramState: count,
    });

    await expect(call(backend, "stop_program", { home_dir: HOME, kill: true }))
      .rejects.toThrow("Killing the program needs confirm.");
    await expect(call(backend, "reset_program_state", { home_dir: HOME }))
      .rejects.toThrow("call again with confirm");
    expect(requests).toBe(0);
  });

  it("says that a resident program was killed, or that the kill of some node failed", async () => {
    const resident = program({ programType: "resident", processes: [] });
    const killed = fakeBackend([resident], { ...LIVE, killProgram: async () => ({ output: "", exitCode: 0 }) });
    expect(await text(killed, "stop_program", { home_dir: HOME, kill: true, confirm: true })).toContain("Killed.");

    const failed = fakeBackend([resident], { ...LIVE, killProgram: async () => ({ output: "", exitCode: 1 }) });
    expect(await text(failed, "stop_program", { home_dir: HOME, kill: true, confirm: true }))
      .toContain("The kill of some node failed (debasher_stop ended with exit code 1)");
  });

  it("stops nothing when there is no run to stop, as the web UI offers none", async () => {
    let stops = 0;
    const stop = async () => { stops += 1; return { output: "", exitCode: 0 }; };
    const general = fakeBackend([program()], {
      fetchProgramStatus: async () => ({ state: "finished" as const, output: "" }),
      stopProgram: stop,
    });
    await expect(call(general, "stop_program", { home_dir: HOME })).rejects.toThrow("No run is in progress in the output directory, so there is nothing to stop. Under Slurm, check with get_status again");

    const resident = program({ programType: "resident", processes: [] });
    const stoppedResident = fakeBackend([resident], {
      getProcessStatuses: async () => ({ statuses: { n: "FINISHED" }, runInProgress: false, hasProgramState: true, notices: [], output: "" }),
      stopProgram: stop,
      killProgram: stop,
    });
    await expect(call(stoppedResident, "stop_program", { home_dir: HOME }))
      .rejects.toThrow("The program is not live, so there is nothing to stop. While get_status says launching");
    await expect(call(stoppedResident, "stop_program", { home_dir: HOME, kill: true, confirm: true }))
      .rejects.toThrow("not live");

    expect(stops).toBe(0);
  });
});

describe("editing a program", () => {

  it("connects two processes and saves the program with a new digest", async () => {
    const backend = fakeBackend([program()]);

    const answer = await text(backend, "connect", { home_dir: HOME, ...A_TO_B });

    expect(answer).toContain("Saved.");
    expect(answer).toContain("+ Connection a -outf -> b -in");
    const saved = savedProgram(backend);
    expect(saved.edges).toHaveLength(1);
    expect(saved.processes[1].options[0].value).toBe("[a;-outf]");
  });

  it("removes an output with its connection, leaving the input it fed with no value", async () => {
    const backend = fakeBackend([program()]);
    await call(backend, "connect", { home_dir: HOME, ...A_TO_B });

    const answer = await text(backend, "remove_option", { home_dir: HOME, process: "a", option: "-outf" });

    expect(answer).toContain("- Connection a -outf -> b -in");
    const saved = savedProgram(backend);
    expect(saved.edges).toEqual([]);
    expect(saved.processes[1].options[0].value).toBe("");
  });

  it("draws a connection as a label edge, when asked, and shows it so", async () => {
    const backend = fakeBackend([program()]);

    const answer = await text(backend, "connect", { home_dir: HOME, ...A_TO_B, display: "label" });

    expect(answer).toContain("+ Connection a -outf -> b -in (drawn as a label edge)");
    expect(savedProgram(backend).edges[0].display).toBe("label");
  });

  it("switches how an existing connection is drawn", async () => {
    const backend = fakeBackend([program()]);
    await call(backend, "connect", { home_dir: HOME, ...A_TO_B });

    const answer = await text(backend, "set_connection_display", { home_dir: HOME, ...A_TO_B, display: "label" });

    expect(answer).toContain("- Connection a -outf -> b -in\n+ Connection a -outf -> b -in (drawn as a label edge)");
    expect(savedProgram(backend).edges[0].display).toBe("label");
    await expect(
      call(backend, "set_connection_display", { home_dir: HOME, ...A_TO_B, to: { process: "a", option: "-outf" }, display: "line" })
    ).rejects.toThrow("There is no connection");
  });

  it("draws every connection into an input the same way", async () => {
    // An input takes several connections only from writers of one shared
    // directory
    const writer = (name: string, x: number) => ({
      ...process(name, []),
      position: { x, y: 100 },
      options: [createOption(`${name}-outd`, "-outd", { dataType: "dir", channel: "shared_dir", value: "sd" })],
    });
    const backend = fakeBackend([program({
      sharedDirs: ["sd"],
      processes: [writer("a", 100), process("b", ["-ind"], 320), writer("c", 540)],
    })]);
    const toB = { to: { process: "b", option: "-ind" } };
    await call(backend, "connect", { home_dir: HOME, from: { process: "a", option: "-outd" }, ...toB });
    await call(backend, "connect", { home_dir: HOME, from: { process: "c", option: "-outd" }, ...toB });

    await call(backend, "set_connection_display", { home_dir: HOME, from: { process: "a", option: "-outd" }, ...toB, display: "label" });

    expect(savedProgram(backend).edges.map(edge => edge.display)).toEqual(["label", "label"]);

    // A connection drawn as a line into an input of label edges joins them
    await call(backend, "disconnect", { home_dir: HOME, from: { process: "c", option: "-outd" }, ...toB });
    const answer = await text(backend, "connect", { home_dir: HOME, from: { process: "c", option: "-outd" }, ...toB, display: "line" });
    expect(answer).toContain("+ Connection c -outd -> b -ind (drawn as a label edge)");
    expect(savedProgram(backend).edges.map(edge => edge.display)).toEqual(["label", "label"]);
  });

  it("applies a list of edits whole, each naming what an earlier one added", async () => {
    const backend = fakeBackend([program()]);

    await call(backend, "apply_edits", {
      home_dir: HOME,
      edits: [
        { op: "addProcess", name: "c", options: [{ label: "-in" }] },
        { op: "connect", from: { process: "a", option: "-outf" }, to: { process: "c", option: "-in" } },
        { op: "updateProcess", process: "c", changes: { computationalSpecs: { cpus: 4 } } },
      ],
    });

    const c = savedProgram(backend).processes.find(p => p.name === "c")!;
    expect(c.computationalSpecs).toEqual({ cpus: 4, mem: 256, time: "01:00:00" });
    expect(c.options[0].value).toBe("[a;-outf]");
  });

  it("marks an option as a task shaping option, and shows it so", async () => {
    const backend = fakeBackend([program()]);

    await call(backend, "add_option", {
      home_dir: HOME,
      process: "b",
      label: "-w",
      fields: { dataType: "int", commandLine: true, mandatory: true, taskShaping: true },
    });

    const w = savedProgram(backend).processes[1].options.find(option => option.label === "-w")!;
    expect(w.taskShaping).toBe(true);
    expect(await text(backend, "get_program", { home_dir: HOME })).toContain("-w (input, int, command line, task shaping, mandatory)");
  });

  it("takes away the count source of a fanout family, which then counts the tasks of its connection", async () => {
    const backend = fakeBackend([program()]);

    await call(backend, "apply_edits", {
      home_dir: HOME,
      edits: [
        { op: "updateProcess", process: "a", changes: { optionsHandler: { mode: "generator", generatorSizeCode: "echo 2" } } },
        { op: "addOption", process: "b", label: "-w", fields: { dataType: "int", commandLine: true } },
        { op: "addOption", process: "b", label: "-ind-ith", fields: { countSource: "-w" } },
        { op: "connect", from: { process: "a", option: "-outf" }, to: { process: "b", option: "-ind-ith" } },
      ],
    });
    expect(await text(backend, "get_program", { home_dir: HOME })).toContain("-ind-ith (input, string, count from -w");

    await call(backend, "update_option", { home_dir: HOME, process: "b", option: "-ind-ith", changes: { countSource: "" } });

    const family = savedProgram(backend).processes[1].options.find(option => option.label === "-ind-ith")!;
    expect(family.countSourceOptionId).toBeUndefined();
    expect(await text(backend, "get_program", { home_dir: HOME })).toContain("-ind-ith (input, string, count from the tasks of a");
  });

  it("saves nothing when one edit breaks a rule, and says which", async () => {
    const backend = fakeBackend([program()]);

    await expect(call(backend, "apply_edits", {
      home_dir: HOME,
      edits: [
        { op: "addOption", process: "a", label: "-y" },
        { op: "addOption", process: "b", label: "-x" },
      ],
    })).rejects.toThrow('Process "b" already has an option labeled -x.');
    expect(backend.saves).toBe(0);
  });

  it("refuses a name that matches nothing, naming the edit", async () => {
    const backend = fakeBackend([program()]);

    await expect(call(backend, "update_option", {
      home_dir: HOME, process: "a", option: "-nope", changes: { mandatory: true },
    })).rejects.toThrow("Edit 1 (updateOption): Process \"a\" has no option labeled -nope.");
  });

  it("refuses a name that the engine does not accept", async () => {
    const backend = fakeBackend([program()]);

    await expect(call(backend, "update_process", {
      home_dir: HOME, process: "a", changes: { name: "bad name" },
    })).rejects.toThrow('"bad name" cannot name a process: <reason of the backend>');
  });

  it("refuses CPUs or memory that is not a positive whole number", async () => {
    const backend = fakeBackend([program()]);

    await expect(call(backend, "update_process", {
      home_dir: HOME, process: "a", changes: { computationalSpecs: { cpus: 0.5 } },
    })).rejects.toThrow();
    expect(savedProgram(backend).processes[0].computationalSpecs).toEqual({ cpus: 1, mem: 256 });
  });

  it("answers a dry run with a proposal and saves nothing", async () => {
    const backend = fakeBackend([program()]);

    const answer = await call(backend, "connect", { home_dir: HOME, ...A_TO_B, dry_run: true });

    expect(answer.text).toContain("Proposal, nothing saved");
    expect(answer.text).toContain("+ Connection a -outf -> b -in");
    expect(answer.text).toContain('+ Process b option -in (input, string, value "[a;-outf]")');
    expect((answer.structured!.edits as { op: string }[]).map(edit => edit.op)).toEqual(["connect"]);
    expect(backend.saves).toBe(0);
  });

  it("refuses to change a group added with another program unless told to dissolve it", async () => {
    const groupSource = { programName: "other", groupId: "g1", groupSize: 1 };
    const grouped = program();
    grouped.processes[1] = { ...grouped.processes[1], groupSource };
    const backend = fakeBackend([grouped]);

    await expect(call(backend, "connect", { home_dir: HOME, ...A_TO_B })).rejects.toThrow(
      'processes added with program "other"'
    );

    const answer = await text(backend, "connect", { home_dir: HOME, ...A_TO_B, detach_groups: true });
    expect(answer).toContain('Dissolves the groups of program "other"');
    expect(savedProgram(backend).processes[1].groupSource).toBeUndefined();
  });

  it("refuses to save over a program saved elsewhere since it was loaded", async () => {
    const backend = fakeBackend([program()]);
    const load = backend.loadProgram;
    // Someone saves the program between the load and the save of the call.
    backend.loadProgram = async homeDir => {
      const loaded = await load(homeDir);
      backend.saved.set(HOME, { ...loaded, description: "changed elsewhere", digest: "2" });
      return loaded;
    };

    await expect(call(backend, "connect", { home_dir: HOME, ...A_TO_B })).rejects.toThrow(
      /^The save was refused: .* Read the program again with get_program, then call the tool again\.$/
    );
    expect(savedProgram(backend).edges).toEqual([]);
  });

  it("adds a process of the library with its options, to the right of the others", async () => {
    const backend = fakeBackend([program()], {
      suggestProcessNames: async () => ["lib_proc"],
      getProcessInfo: async () => ({
        description: "from the library",
        language: "bash",
        code: "lib_proc() { :; }",
        options: [{ label: "-in", dataType: "file", description: "", commandLine: false, mandatory: true }],
      }),
    });

    await call(backend, "add_process", { home_dir: HOME, name: "lib_proc" });

    const added = savedProgram(backend).processes[2];
    expect(added.description).toBe("from the library");
    expect(added.options.map(o => [o.label, o.dataType, o.mandatory])).toEqual([["-in", "file", true]]);
    expect(added.position).toEqual({ x: 540, y: 100 });
  });

  it("shows an option of the library as get_process shows it once the process is added", async () => {
    const backend = fakeBackend([program()], {
      suggestProcessNames: async () => ["align"],
      getProcessInfo: async (_preamble, _envVars, name) => name === "align"
        ? {
          description: "Aligns the reads.",
          language: "bash",
          code: "align() { :; }",
          options: [
            { label: "-outf", dataType: "file", description: "the alignments", commandLine: false, mandatory: false },
            { label: "-n", dataType: "string", description: "", commandLine: true, mandatory: true },
          ],
        }
        : null,
    });

    const library = await text(backend, "get_library_process", { home_dir: HOME, name: "align" });
    expect(library).toContain("  -outf (output, file): the alignments");
    expect(library).toContain("  -n (input, string, command line, mandatory)");

    await call(backend, "add_process", { home_dir: HOME, name: "align" });
    const added = await text(backend, "get_process", { home_dir: HOME, process: "align" });
    for (const line of library.split("\n").filter(line => line.startsWith("  -"))) {
      expect(added).toContain(line.trim());
    }

    await expect(call(backend, "get_library_process", { home_dir: HOME, name: "nope" }))
      .rejects.toThrow('No module of the preamble defines a process named "nope".');
  });

  it("shows a node of the library with its node kind, options and code", async () => {
    const backend = fakeBackend([program({ programType: "resident", processes: [] })], {
      getNodeInfo: async () => ({
        description: "Counts the words.",
        nodeKind: "FBPProcess",
        nodeCode: { ...makeEmptyNodeCode(), initializeRuntime: "self.count = 0" },
        options: [createOption("t-in", "-in")],
        optionsHandler: { mode: "standard" },
      }),
    });

    const shown = await text(backend, "get_library_process", { home_dir: HOME, name: "Tally" });

    expect(shown).toContain("Tally (FBPProcess)");
    expect(shown).toContain("  -in (input");
    expect(shown).toContain("self.count = 0");
  });

  it("shows the connections of a process, and only those", async () => {
    const backend = fakeBackend([program({
      processes: [process("a", ["-outf"]), process("b", ["-in", "-x"], 320), process("c", ["-in"], 540)],
      edges: [
        { id: "e1", sourceProcessId: "id-a", sourceOptionId: "a-outf", targetProcessId: "id-b", targetOptionId: "b-in" },
        { id: "e2", sourceProcessId: "id-a", sourceOptionId: "a-outf", targetProcessId: "id-c", targetOptionId: "c-in" },
      ],
    })]);

    const shown = await text(backend, "get_process", { home_dir: HOME, process: "b" });

    expect(shown).toContain("a -outf -> b -in");
    expect(shown).not.toContain("-> c -in");
  });

  it("places several added processes apart from each other", async () => {
    const backend = fakeBackend([program()]);

    await call(backend, "apply_edits", {
      home_dir: HOME,
      edits: [{ op: "addProcess", name: "c" }, { op: "addProcess", name: "d" }],
    });

    expect(savedProgram(backend).processes.slice(2).map(p => p.position.x)).toEqual([540, 760]);
  });

  it("needs the node kind of a node that no module defines", async () => {
    const backend = fakeBackend([program({ programType: "resident", processes: [] })]);

    await expect(call(backend, "add_process", { home_dir: HOME, name: "counter" })).rejects.toThrow(
      "give the node kind"
    );

    await call(backend, "add_process", { home_dir: HOME, name: "counter", nodeKind: "FBPProcess" });
    expect(savedProgram(backend).processes[0].nodeKind).toBe("FBPProcess");
  });

  it("adds a node that a module defines with what the module brings, with or without its node kind", async () => {
    const tally: NodeInfo = {
      description: "Counts the words.",
      nodeKind: "FBPProcess",
      nodeCode: { ...makeEmptyNodeCode(), initializeRuntime: "self.count = 0" },
      options: [createOption("t-in", "-in")],
      optionsHandler: { mode: "standard" },
    };
    const library: Partial<Backend> = {
      suggestNodes: async () => [{ name: "Tally", nodeKind: "FBPProcess" }],
      getNodeInfo: async () => structuredClone(tally),
    };

    for (const nodeKind of [undefined, "FBPProcess"]) {
      const backend = fakeBackend([program({ programType: "resident", processes: [] })], library);
      await call(backend, "add_process", { home_dir: HOME, name: "Tally", ...(nodeKind ? { nodeKind } : {}) });
      const [node] = savedProgram(backend).processes;
      expect(node.description).toBe("Counts the words.");
      expect(node.options.map(option => option.label)).toEqual(["-in"]);
      expect(node.nodeCode?.initializeRuntime).toBe("self.count = 0");
    }

    const backend = fakeBackend([program({ programType: "resident", processes: [] })], library);
    await expect(call(backend, "add_process", { home_dir: HOME, name: "Tally", nodeKind: "DirectoryWatcher" }))
      .rejects.toThrow('Node "Tally" of the preamble is a FBPProcess, not a DirectoryWatcher: leave out nodeKind');
  });

  it("refuses to add a process when the library of the preamble cannot be read", async () => {
    const unreadable = async () => {
      throw new Error("The preamble cannot be read: File not found: /mods/tools");
    };
    const general = fakeBackend([program()], { suggestProcessNames: unreadable });
    const resident = fakeBackend([program({ programType: "resident", processes: [] })], { suggestNodes: unreadable });

    await expect(call(general, "add_process", { home_dir: HOME, name: "align" }))
      .rejects.toThrow("Cannot add the process: The preamble cannot be read: File not found");
    await expect(call(resident, "add_process", { home_dir: HOME, name: "Tally", nodeKind: "FBPProcess" }))
      .rejects.toThrow("Cannot add the process: The preamble cannot be read");
    expect(general.saves + resident.saves).toBe(0);
  });

  it("refuses a name of a sequential process that the engine does not accept", async () => {
    const backend = fakeBackend([program()]);

    await expect(call(backend, "set_seq_processes", { home_dir: HOME, seq_processes: [{ name: "bad name" }] }))
      .rejects.toThrow('"bad name" cannot name a process: <reason of the backend>');
    expect(backend.saves).toBe(0);
  });

  it("adds, changes and removes sequential processes by name", async () => {
    const backend = fakeBackend([program()]);

    await call(backend, "set_seq_processes", { home_dir: HOME, seq_processes: [{ name: "step" }] });
    expect(savedProgram(backend).seqProcesses.map(s => s.code)).toEqual(["step()\n{\n    :\n}"]);

    await call(backend, "set_seq_processes", { home_dir: HOME, seq_processes: [{ name: "step", newName: "step2" }] });
    expect(savedProgram(backend).seqProcesses.map(s => [s.name, s.code])).toEqual([["step2", "step2()\n{\n    :\n}"]]);

    await call(backend, "set_seq_processes", { home_dir: HOME, seq_processes: [{ name: "step2", remove: true }] });
    expect(savedProgram(backend).seqProcesses).toEqual([]);
  });

  it("sets the scheduler of the steps of a sequential process, keeps it through other changes and unsets it with null", async () => {
    const backend = fakeBackend([program()]);

    await call(backend, "set_seq_processes", { home_dir: HOME, seq_processes: [{ name: "heavy", additionalSpecs: { sched: "SLURM" } }] });
    expect(savedProgram(backend).seqProcesses[0].additionalSpecs.sched).toBe("SLURM");
    expect(await text(backend, "get_program", { home_dir: HOME })).toContain("heavy (bash, steps on Slurm)");

    await call(backend, "set_seq_processes", { home_dir: HOME, seq_processes: [{ name: "heavy", computationalSpecs: { cpus: 4 } }] });
    expect(savedProgram(backend).seqProcesses[0].additionalSpecs.sched).toBe("SLURM");

    await call(backend, "set_seq_processes", { home_dir: HOME, seq_processes: [{ name: "heavy", additionalSpecs: { sched: null } }] });
    expect(savedProgram(backend).seqProcesses[0].additionalSpecs.sched).toBeNull();
  });

  it("lays out every process again in layers", async () => {
    const backend = fakeBackend([program({ edges: [{ id: "e1", sourceProcessId: "id-a", sourceOptionId: "a-outf", targetProcessId: "id-b", targetOptionId: "b-in" }] })]);

    await call(backend, "move_process", { home_dir: HOME, layout: true });

    expect(savedProgram(backend).processes.map(p => p.position)).toEqual([{ x: 100, y: 100 }, { x: 100, y: 260 }]);
  });

  it("sets the settings, keeping the execution options it is not given", async () => {
    const backend = fakeBackend([program({ executionOptions: { scheduler: "BUILTIN", condaSupport: true } })]);

    await call(backend, "set_program_settings", {
      home_dir: HOME,
      changes: { executionOptions: { builtinSchedCpus: "4" } },
      env_vars: { DEBASHER_MOD_DIR: "/mods" },
    });

    const saved = savedProgram(backend);
    expect(saved.executionOptions).toEqual({ scheduler: "BUILTIN", condaSupport: true, builtinSchedCpus: "4" });
    expect(saved.envVars).toEqual({ DEBASHER_MOD_DIR: "/mods" });
  });

});

describe("creating and importing a program", () => {

  it("refuses a directory that already holds a program", async () => {
    const backend = fakeBackend([program()]);

    await expect(call(backend, "create_program", { home_dir: HOME, name: "q" })).rejects.toThrow("already holds a program");
    await expect(call(backend, "import_module", { home_dir: HOME, script_path: "/m.sh" })).rejects.toThrow("already holds a program");
  });

  it("imports a module into a new home directory", async () => {
    const backend = fakeBackend([], { importProgram: async () => program({ homeDir: "", digest: "0" }) });

    const answer = await text(backend, "import_module", { home_dir: "/progs/new", script_path: "/m.sh" });

    expect(answer).toContain("Home directory: /progs/new");
    expect(backend.saved.get("/progs/new")?.digest).toBe("1");
  });

  it("creates an empty program", async () => {
    const backend = fakeBackend();

    await call(backend, "create_program", { home_dir: "/progs/new", name: "q", program_type: "resident" });

    expect(backend.saved.get("/progs/new")).toMatchObject({ name: "q", programType: "resident", processes: [], durability: "durable" });
  });

  it("creates a non-durable resident program, and refuses the mode on a general one", async () => {
    const backend = fakeBackend();

    await call(backend, "create_program", { home_dir: "/progs/nd", name: "q", program_type: "resident", durability: "non-durable" });
    expect(backend.saved.get("/progs/nd")).toMatchObject({ programType: "resident", durability: "non-durable" });

    await expect(call(backend, "create_program", { home_dir: "/progs/g", name: "g", durability: "non-durable" }))
      .rejects.toThrow("Only a resident program has a durability mode.");
  });

});

describe("running a program", () => {

  it("refuses to launch a second run on the output directory", async () => {
    const backend = fakeBackend([program()], {
      fetchProgramStatus: async () => ({ state: "in-progress", output: "" }),
    });

    await expect(call(backend, "run_program", { home_dir: HOME })).rejects.toThrow("already in progress");
  });

  it("refuses a run whose save is refused for its digest with the message of an edit", async () => {
    const backend = fakeBackend([program()], {
      fetchProgramStatus: async () => ({ state: "finished", output: "" }),
      getProcessStatuses: async () => ({ statuses: {}, runInProgress: false, hasProgramState: false, output: "", notices: [] }),
      runProgram: async () => {
        throw new DigestConflict("The program in /progs/p was saved elsewhere since it was loaded (digest 2).", "2");
      },
    });

    await expect(call(backend, "run_program", { home_dir: HOME })).rejects.toThrow(
      "The save was refused: The program in /progs/p was saved elsewhere since it was loaded (digest 2). " +
      "Read the program again with get_program, then call the tool again."
    );
  });

  it("launches nothing when the statuses before the launch cannot be read", async () => {
    let launched = false;
    const backend = fakeBackend([program()], {
      fetchProgramStatus: async () => ({ state: "finished", output: "" }),
      getProcessStatuses: async () => {
        throw new Error("The backend failed.");
      },
      runProgram: async () => {
        launched = true;
        return { started: true, exitCode: null, output: null, digest: "1" };
      },
    });

    await expect(call(backend, "run_program", { home_dir: HOME })).rejects.toThrow("The backend failed.");
    expect(launched).toBe(false);
  });

  it.each([
    [{ started: false, exitCode: 1, output: "Error: no process count", digest: "1" }, /exit code 1\.[^]*Error: no process count/],
    [{ started: true, exitCode: 1, output: "Error: refused", digest: "1" }, /The launch failed[^]*Error: refused/],
  ])("says what the engine printed when it refuses the program", async (result, reason) => {
    const backend = fakeBackend([program()], {
      fetchProgramStatus: async () => ({ state: "unfinished", output: "" }),
      getProcessStatuses: async () => ({ statuses: {}, runInProgress: false, hasProgramState: false, output: "", notices: [] }),
      runProgram: async () => result,
    });

    await expect(call(backend, "run_program", { home_dir: HOME })).rejects.toThrow(reason);
  });

  it("says that a program was not launched", async () => {
    const backend = fakeBackend([program()], {
      fetchProgramStatus: async () => ({ state: "unfinished", output: "" }),
      getProcessStatuses: async () => ({ statuses: {}, runInProgress: false, hasProgramState: false, output: "", notices: [] }),
      runProgram: async () => ({ started: false, exitCode: null, output: null, digest: null }),
    });

    expect(await text(backend, "run_program", { home_dir: HOME })).toBe("The program was not launched.");
  });

  it("says that the run was launched when the statuses after the launch cannot be read", async () => {
    RUN_START_WAIT.everyMs = 1;
    let readings = 0;
    const backend = fakeBackend([program()], {
      fetchProgramStatus: async () => ({ state: "finished", output: "" }),
      getProcessStatuses: async () => {
        readings += 1;
        if (readings > 1) {
          throw new Error("The backend failed.");
        }
        return { statuses: {}, runInProgress: false, hasProgramState: false, output: "", notices: [] };
      },
      runProgram: async () => ({ started: true, exitCode: null, output: null, digest: "1" }),
    });

    expect(await text(backend, "run_program", { home_dir: HOME })).toBe(
      "Launched, but the statuses could not be read (The backend failed.). Check the run with get_status."
    );
  });

  it("answers a launch once the run is in progress, without the statuses of the run before", async () => {
    RUN_START_WAIT.everyMs = 1;
    // debasher_exec takes the lock at the third reading, and prepares the
    // run for long after
    const readings = [false, false, true].map(runInProgress => ({
      statuses: { a: "FINISHED" }, runInProgress, hasProgramState: false, output: "", notices: [],
    }));
    const backend = fakeBackend([program()], {
      fetchProgramStatus: async () => ({ state: "finished", output: "" }),
      getProcessStatuses: async () => readings.shift()!,
      runProgram: async () => ({ started: true, exitCode: null, output: null, digest: "1" }),
    });

    const answer = await text(backend, "run_program", { home_dir: HOME });

    expect(readings).toEqual([]);
    expect(answer).toContain("no process is running yet");
    expect(answer).not.toContain("a: FINISHED");
  });

  it("answers a launch once the statuses show the new run, not the run before", async () => {
    RUN_START_WAIT.everyMs = 1;
    const readings = [{ a: "FINISHED" }, { a: "FINISHED" }, { a: "FINISHED" }, { a: "IN-PROGRESS" }];
    const backend = fakeBackend([program()], {
      fetchProgramStatus: async () => ({ state: "finished", output: "" }),
      getProcessStatuses: async () => {
        const statuses = readings.shift()!;
        return { statuses, runInProgress: statuses.a === "IN-PROGRESS", hasProgramState: false, output: "", notices: [] };
      },
      runProgram: async () => ({ started: true, exitCode: null, output: null, digest: "1" }),
    });

    expect(await text(backend, "run_program", { home_dir: HOME })).toContain("a: IN-PROGRESS");
  });

  it.each([
    [true, "did not end well"],
    [false, "no launch record"],
  ])("says why and how to go on when the program state may come from another program (record: %s)", async (hasLaunchRecord, reason) => {
    const backend = fakeBackend([program({ programType: "resident" })], {
      fetchProgramStatus: async () => ({ state: "finished", output: "" }),
      runProgram: async () => {
        throw new LaunchRecordConflict(hasLaunchRecord);
      },
    });

    const refused = expect(call(backend, "run_program", { home_dir: HOME })).rejects;
    await refused.toThrow("resume_changed_program");
    await expect(call(backend, "run_program", { home_dir: HOME })).rejects.toThrow(reason);
  });

  it("offers only the reset when the durability mode changed since the run that left the state", async () => {
    const backend = fakeBackend([program({ programType: "resident", durability: "non-durable" })], {
      fetchProgramStatus: async () => ({ state: "finished", output: "" }),
      runProgram: async () => {
        throw new LaunchRecordConflict(true);
      },
      checkLaunch: async () => ({ durabilityChanged: true, hasProgramState: true, hasLaunchRecord: true, needsConfirmation: true }),
    });

    const refusal = call(backend, "run_program", { home_dir: HOME });
    await expect(refusal).rejects.toThrow("other durability mode");
    await expect(refusal).rejects.not.toThrow("resume_changed_program");
  });

  it("needs an output directory", async () => {
    const backend = fakeBackend([program({ outputDir: "" })]);

    await expect(call(backend, "get_status", { home_dir: HOME })).rejects.toThrow("no output directory");
  });

  it("cuts the output of a process to its last lines", async () => {
    const backend = fakeBackend([program()], {
      getProcessStdout: async () => Array.from({ length: 100 }, (_, i) => `line ${i}`).join("\n"),
    });

    const shown = await text(backend, "get_process_output", { home_dir: HOME, process: "a", lines: 2 });

    expect(shown).toBe("(the last 2 of 100 lines)\nline 98\nline 99");
  });

  it("deletes what a run left only when confirmed", async () => {
    let resets = 0;
    const backend = fakeBackend([program()], {
      resetOutputDir: async () => {
        resets += 1;
        return true;
      },
    });

    await expect(call(backend, "reset_output_dir", { home_dir: HOME })).rejects.toThrow("call again with confirm");
    expect(resets).toBe(0);
    await call(backend, "reset_output_dir", { home_dir: HOME, confirm: true });
    expect(resets).toBe(1);
  });

  it("says why nothing was deleted when the backend protects the output directory", async () => {
    const backend = fakeBackend([program()], { resetOutputDir: async () => false });

    const answer = await text(backend, "reset_output_dir", { home_dir: HOME, confirm: true });

    expect(answer).toMatch(/Nothing was deleted: .*protected/);
  });

});

describe("talking to a resident program", () => {

  function resident(changes: Partial<Program> = {}): Program {
    const node = process("n", []);
    node.nodeKind = "FBPProcess";
    node.options = [
      createOption("n-in", "-in", { channel: "fifo", fifoTag: "external", value: "in_fifo" }),
      createOption("n-out", "-outd", { channel: "fifo", value: "out_fifo" }),
    ];
    return program({ programType: "resident", processes: [node], ...changes });
  }

  it("refuses a snapshot, a checkpoint and the input log of a non-durable program", async () => {
    const backend = fakeBackend([resident({ durability: "non-durable" })], {
      takeSnapshot: async () => {
        throw new Error("the tool ran");
      },
      inspectNode: async () => {
        throw new Error("the tool ran");
      },
    });

    await expect(call(backend, "snapshot", { home_dir: HOME })).rejects.toThrow("non-durable: it takes no snapshots");
    await expect(call(backend, "inspect_node", { home_dir: HOME, process: "n", what: "checkpoint", epoch: 1 }))
      .rejects.toThrow("no checkpoints and no input log");
    await expect(call(backend, "inspect_node", { home_dir: HOME, process: "n", what: "log" }))
      .rejects.toThrow("no checkpoints and no input log");
  });

  it("sets the durability mode of a resident program and describes it", async () => {
    const backend = fakeBackend([resident()]);

    expect(await text(backend, "get_program", { home_dir: HOME })).toContain("(resident, durable)");
    await call(backend, "set_program_settings", { home_dir: HOME, changes: { durability: "non-durable" } });
    expect(savedProgram(backend).durability).toBe("non-durable");
    expect(await text(backend, "get_program", { home_dir: HOME })).toContain("(resident, non-durable)");
  });

  it("says that a stopped non-durable program starts afresh, in its status and after a stop", async () => {
    let node = "FINISHED";
    const backend = fakeBackend([resident({ durability: "non-durable" })], {
      getProcessStatuses: async () => ({ statuses: { n: node }, runInProgress: node === "IN-PROGRESS", hasProgramState: true, notices: [], output: "" }),
      stopProgram: async () => ({ output: "", exitCode: 0 }),
    });

    expect(await text(backend, "get_status", { home_dir: HOME })).toContain("starts every node with its initial state");
    node = "IN-PROGRESS";
    expect(await text(backend, "stop_program", { home_dir: HOME })).toContain("with no halt");
  });

  it("sets the program state aside unless the call asks to delete it", async () => {
    const asked: boolean[] = [];
    const backend = fakeBackend([resident()], {
      resetProgramState: async (_program: Program, deleteState: boolean) => {
        asked.push(deleteState);
        return { output: "", exitCode: 0 };
      },
    });

    await call(backend, "reset_program_state", { home_dir: HOME, confirm: true });
    await call(backend, "reset_program_state", { home_dir: HOME, confirm: true, delete: true });

    expect(asked).toEqual([false, true]);
  });

  it("launches a resident program, and says how to follow it", async () => {
    const backend = fakeBackend([resident()], {
      fetchProgramStatus: async () => ({ state: "unfinished", output: "" }),
      runProgram: async () => ({ started: true, exitCode: 0, output: "", digest: "1" }),
    });

    expect(await text(backend, "run_program", { home_dir: HOME })).toBe("Launched. Follow the program with get_status.");
  });

  const live = async () => ({
    statuses: { n: "IN-PROGRESS" }, runInProgress: true, hasProgramState: true, notices: [], output: "",
  });

  it("says what a confirmed restart of a node did, with and without a Supervisor", async () => {
    const restarted: string[] = [];
    const answers = [
      { output: "", exitCode: 0, relaunched: ["n"] },
      { output: "", exitCode: 0, relaunched: [] },
      { output: "PROCESS: n (Stopping...)", exitCode: 1, relaunched: [] },
    ];
    const restartNode = async (_program: Program, name: string) => {
      restarted.push(name);
      return answers.shift()!;
    };
    const supervised = resident();
    supervised.processes.push({ ...process("sup", []), nodeKind: "Supervisor" });
    const restart = (backend: ReturnType<typeof fakeBackend>) =>
      text(backend, "restart_node", { home_dir: HOME, process: "n", confirm: true });

    expect(await restart(fakeBackend([resident()], { getProcessStatuses: live, restartNode }))).toContain("Relaunched n");
    const withSupervisor = fakeBackend([supervised], { getProcessStatuses: live, restartNode });
    expect(await restart(withSupervisor)).toBe(
      "Restarted: the Supervisor relaunches it from its last checkpoint and its input log."
    );
    const failed = await restart(withSupervisor);
    expect(failed).toContain("It ended with exit code 1.");
    expect(failed).toContain("PROCESS: n (Stopping...)");
    expect(restarted).toEqual(["n", "n", "n"]);
  });

  it("asks for what the call names of a node, and shows what it keeps or why it cannot", async () => {
    const asked: unknown[] = [];
    let answer: { result: unknown; error: string | null } = { result: [{ run: "a" }], error: null };
    const backend = fakeBackend([resident()], {
      inspectNode: (async (_program: Program, name: string, task: number | undefined, command: unknown) => {
        asked.push([name, task, command]);
        return answer;
      }) as Backend["inspectNode"],
    });
    const inspect = (fields: object) => call(backend, "inspect_node", { home_dir: HOME, process: "n", ...fields });

    await inspect({ what: "log", port: "-in", task: 1 });
    await inspect({ what: "checkpoint", epoch: 7 });
    expect(await text(backend, "inspect_node", { home_dir: HOME, process: "n", what: "runs" })).toContain('"run": "a"');
    expect(asked).toEqual([
      ["n", 1, { command: "log", port: "-in" }],
      ["n", undefined, { command: "checkpoint", epoch: 7 }],
      ["n", undefined, { command: "runs" }],
    ]);

    await expect(inspect({ what: "checkpoint" })).rejects.toThrow("Give the epoch of the checkpoint.");
    answer = { result: null, error: "Error: n has never run" };
    await expect(inspect({})).rejects.toThrow("Error: n has never run");
    expect(asked.at(-1)).toEqual(["n", undefined, { command: "summary" }]);
  });

  it("says what to do when the reset is refused for a batch run still running", async () => {
    const backend = fakeBackend([resident()], {
      resetProgramState: async () => ({ output: "Error: batch runs of a launcher node still running: /o/launch/s17", exitCode: 1 }),
    });

    const shown = await text(backend, "reset_program_state", { home_dir: HOME, confirm: true });

    expect(shown).toContain("The reset ended with exit code 1: if it names batch runs still running, wait for them (inspect_node, what: runs)");
    expect(shown).toContain("still running: /o/launch/s17");
  });

  it("says that a program that another launch prepares is launching, not stopped", async () => {
    const backend = fakeBackend([resident()], {
      getProcessStatuses: async () => ({
        statuses: { n: "FINISHED" }, runInProgress: true, hasProgramState: true, output: "", notices: [],
      }),
    });

    expect(await text(backend, "get_status", { home_dir: HOME })).toContain("Run phase: launching");
    await expect(call(backend, "stop_program", { home_dir: HOME })).rejects.toThrow("While get_status says launching, wait");
  });

  it("says that a stopped program stopped in order when every process finished", async () => {
    const backend = fakeBackend([resident()], {
      getProcessStatuses: async () => ({
        statuses: { n: "FINISHED" }, runInProgress: false, hasProgramState: true, output: "", notices: [],
      }),
    });

    const shown = await text(backend, "get_status", { home_dir: HOME });

    expect(shown).toContain("Run phase: stopped\nProgram stopped in order.");
  });

  it("says that a stopped program stopped abruptly, and where the cause of each failure is", async () => {
    const backend = fakeBackend([resident()], {
      getProcessStatuses: async () => ({
        statuses: { n: "FAILED", sup: "FINISHED" }, runInProgress: false, hasProgramState: true, output: "", notices: [],
      }),
    });

    const shown = await text(backend, "get_status", { home_dir: HOME });

    expect(shown).toContain("Program stopped abruptly");
    expect(shown).toContain("Not finished: n.");
    expect(shown).toContain("left the cause in its own scheduler output (get_process_output, kind: scheduler)");
    expect(shown).toContain("Read them before launching the program again");
  });

  it("sends an AI to the output of the Supervisor first after an abrupt stop of a program that has one", async () => {
    const supervised = resident();
    const sup = process("sup", []);
    sup.nodeKind = "Supervisor";
    supervised.processes.push(sup);
    const backend = fakeBackend([supervised], {
      getProcessStatuses: async () => ({
        statuses: { n: "FAILED", sup: "FAILED" }, runInProgress: false, hasProgramState: true, output: "", notices: [],
      }),
    });

    const shown = await text(backend, "get_status", { home_dir: HOME });

    expect(shown).toContain("Read first the scheduler output of the Supervisor");
    expect(shown).toContain("the last lines of the scheduler output of each node it relaunched");
  });

  it.each([
    ["stopped", { statuses: { n: "FINISHED" }, runInProgress: false }],
    ["launching", { statuses: { n: "FINISHED" }, runInProgress: true }],
  ])("neither restarts nor relaunches a node of a program that is %s", async (phase, reading) => {
    const backend = fakeBackend([resident()], {
      getProcessStatuses: async () => ({ ...reading, hasProgramState: true, notices: [], output: "" }),
      restartNode: async () => {
        throw new Error("the node was restarted");
      },
      relaunchNode: async () => {
        throw new Error("the node was relaunched");
      },
    });

    const wayOut = phase === "launching" ? "wait until get_status says live" : "launch it with run_program first";
    await expect(call(backend, "restart_node", { home_dir: HOME, process: "n", confirm: true }))
      .rejects.toThrow(`only while the program is live, and it is ${phase}: ${wayOut}`);
    await expect(call(backend, "relaunch_node", { home_dir: HOME, process: "n" }))
      .rejects.toThrow(`only while the program is live, and it is ${phase}: ${wayOut}`);
  });

  it("says that a node of a non-durable program restarts with its initial state", async () => {
    const backend = fakeBackend([resident({ durability: "non-durable" })], {
      getProcessStatuses: async () => ({
        statuses: { n: "IN-PROGRESS" }, runInProgress: true, hasProgramState: true, notices: [], output: "",
      }),
      relaunchNode: async () => ({ output: "", exitCode: 0, relaunched: ["n"] }),
    });

    await expect(call(backend, "restart_node", { home_dir: HOME, process: "n" }))
      .rejects.toThrow("it restarts with its initial state");
    expect(await text(backend, "relaunch_node", { home_dir: HOME, process: "n" }))
      .toContain("Relaunched n, with its initial state.");
  });

  it("tells an AI to read the scheduler output of a node before relaunching it", () => {
    const relaunch = TOOLS.find(candidate => candidate.name === "relaunch_node")!;

    expect(relaunch.description).toContain("read it first with get_process_output (kind: scheduler)");
  });

  it("refuses to empty the output directory of a resident program, before asking for confirm", async () => {
    let resets = 0;
    const backend = fakeBackend([resident()], {
      resetOutputDir: async () => {
        resets += 1;
        return true;
      },
    });

    await expect(call(backend, "reset_output_dir", { home_dir: HOME }))
      .rejects.toThrow("reset its state with reset_program_state");
    await expect(call(backend, "reset_output_dir", { home_dir: HOME, confirm: true }))
      .rejects.toThrow("reset its state with reset_program_state");
    expect(resets).toBe(0);
  });

  it("writes only into an external input, named by its process and option", async () => {
    const writes: string[] = [];
    const backend = fakeBackend([resident()], {
      writeResidentFifo: async (_program, fifo, message) => {
        writes.push(`${fifo.processName} ${fifo.optionLabel} ${message}`);
        return { ok: true };
      },
    });

    await call(backend, "write_fifo", { home_dir: HOME, process: "n", option: "-in", message: "{\"a\": 1}" });
    await expect(call(backend, "write_fifo", { home_dir: HOME, process: "n", option: "-outd", message: "1" }))
      .rejects.toThrow("not an external input");

    expect(writes).toEqual(['n -in {"a": 1}']);
  });

  it("shows what it reads from an output", async () => {
    const backend = fakeBackend([resident()], {
      readResidentFifo: async () => ({ envelope: { type: "DATA", seq: 3, payload: { a: 1 } } }),
    });

    expect(await text(backend, "read_fifo", { home_dir: HOME, process: "n", option: "-outd" })).toBe('< n -outd #3: {"a":1}');
  });

});

describe("business tests and user files", () => {

  // The user files of the home directory, kept as the program files of the
  // backend keep them, with its refusal of the generated script.
  function withFiles(files: Record<string, string>, changes: Partial<Program> = {}) {
    const writes: { path: string; create: boolean }[] = [];
    const removed: string[] = [];
    const moved: [string, string][] = [];
    const backend = fakeBackend([program(changes)], {
      deleteEntry: async (_homeDir: string, _programName: string, path: string) => {
        removed.push(path);
        return [];
      },
      moveEntry: async (_homeDir: string, _programName: string, from: string, to: string) => {
        moved.push([from, to]);
        return [];
      },
      getFileContent: async (_homeDir: string, path: string) =>
        path in files ? { kind: "file" as const, content: files[path], truncated: false, replaced: false, version: "v" } : { kind: "missing" as const },
      writeFileContent: async (_homeDir: string, programName: string, path: string, content: string, create = false) => {
        if (path === `${programName}.sh`) {
          throw new Error("Cannot edit the program's generated script");
        }
        files[path] = content;
        writes.push({ path, create });
        return [];
      },
      getFileTree: async () => [
        { name: "p.sh", path: "p.sh", type: "file" as const, readonly: true, children: null },
        { name: "program.yaml", path: "program.yaml", type: "file" as const, readonly: true, children: null },
        {
          name: "test", path: "test", type: "dir" as const, readonly: false,
          children: [{ name: "a.bats", path: "test/a.bats", type: "file" as const, readonly: false, children: null }],
        },
      ],
    });
    return { backend, files, writes, removed, moved };
  }

  it("runs the tests after saving the program, and says their outcome", async () => {
    let tested: Program | null = null;
    const backend = fakeBackend([program()], {
      runTests: async (sent: Program) => {
        tested = sent;
        return { outcome: "failed" as const, output: "not ok 1 a works\n", digest: "2" };
      },
    });

    const answer = await text(backend, "run_tests", { home_dir: HOME });

    expect(answer).toContain("Some tests failed.");
    expect(answer).toContain("not ok 1 a works");
    expect(tested!.homeDir).toBe(HOME);
  });

  it("writes the test skeleton of a process", async () => {
    const { backend, files, writes } = withFiles({});

    const answer = await text(backend, "add_test", { home_dir: HOME, process: "a" });

    expect(writes).toEqual([{ path: "test/a.bats", create: true }]);
    expect(files["test/a.bats"]).toContain("run debasher_process a");
    expect(answer).toContain("Wrote test/a.bats");
  });

  it("writes a test skeleton under another name", async () => {
    const { backend, files } = withFiles({ "test/a.bats": "mine" });

    expect(await text(backend, "add_test", { home_dir: HOME, process: "a", file_name: "a-edge-cases.bats" }))
      .toContain("Wrote test/a-edge-cases.bats");
    expect(files["test/a.bats"]).toBe("mine");
  });

  it("refuses a name that debasher_test would not run", async () => {
    const { backend, writes } = withFiles({});

    await expect(call(backend, "add_test", { home_dir: HOME, process: "a", file_name: "a.sh" }))
      .rejects.toThrow("<name>.bats");
    expect(writes).toEqual([]);
  });

  it("never overwrites a test that exists", async () => {
    const { backend, writes } = withFiles({ "test/a.bats": "mine" });

    await expect(call(backend, "add_test", { home_dir: HOME, process: "a" })).rejects.toThrow("test/a.bats exists");
    expect(writes).toEqual([]);
  });

  it("refuses a node that the node harness does not build", async () => {
    const sup = { ...process("Sup", []), nodeKind: "Supervisor" as const };
    const { backend } = withFiles({}, { programType: "resident", processes: [sup] });

    await expect(call(backend, "add_test", { home_dir: HOME, process: "Sup" })).rejects.toThrow("node harness");
  });

  it("lists, reads and writes the user files", async () => {
    const { backend, files } = withFiles({ "test/a.bats": "@test x {}" });

    expect(await text(backend, "list_program_files", { home_dir: HOME }))
      .toBe("p.sh (generated script, read-only)\nprogram.yaml (topology file, read-only)\ntest/\n  a.bats");
    expect(await text(backend, "read_program_file", { home_dir: HOME, path: "test/a.bats" })).toBe("@test x {}");
    await expect(call(backend, "read_program_file", { home_dir: HOME, path: "nope" })).rejects.toThrow("does not exist");

    await text(backend, "write_program_file", { home_dir: HOME, path: "test/data/in.txt", content: "1 2" });
    expect(files["test/data/in.txt"]).toBe("1 2");
  });

  it("says that a file is too long to read whole, and not to write back what it read", async () => {
    const { backend } = withFiles({});
    backend.getFileContent = async () => ({ kind: "file", content: "1\n2\n", truncated: true, replaced: false, version: "v" });

    const answer = await text(backend, "read_program_file", { home_dir: HOME, path: "test/a.bats" });

    expect(answer).toMatch(/^Only the first 10,000 lines of test\/a\.bats.*Do not write this text back/);
    expect(answer).toContain("\n\n1\n2\n");
  });

  it("says that a file is not UTF-8, and not to write back what it read", async () => {
    const { backend } = withFiles({});
    backend.getFileContent = async () => ({ kind: "file", content: "caf\uFFFD", truncated: false, replaced: true, version: "v" });

    const answer = await text(backend, "read_program_file", { home_dir: HOME, path: "test/a.bats" });

    expect(answer).toMatch(/^test\/a\.bats has bytes that are not UTF-8.*Do not write this text back/);
  });

  it("deletes a user file only when the call confirms it", async () => {
    const { backend, removed } = withFiles({});

    await expect(call(backend, "delete_program_file", { home_dir: HOME, path: "test/a.bats" }))
      .rejects.toThrow("This deletes test/a.bats, which cannot be undone: call again with confirm.");
    expect(removed).toEqual([]);

    expect(await text(backend, "delete_program_file", { home_dir: HOME, path: "test/a.bats", confirm: true }))
      .toBe("Deleted test/a.bats.");
    expect(removed).toEqual(["test/a.bats"]);
  });

  it("says how many files a directory holds before deleting it", async () => {
    const { backend } = withFiles({});

    await expect(call(backend, "delete_program_file", { home_dir: HOME, path: "test" }))
      .rejects.toThrow("the directory test and the 1 files in it, and any hidden files");
    await expect(call(backend, "delete_program_file", { home_dir: HOME, path: "nope" }))
      .rejects.toThrow("nope does not exist");
  });

  it("moves a user file", async () => {
    const { backend, moved } = withFiles({});

    expect(await text(backend, "move_program_file", { home_dir: HOME, path: "test/a.bats", new_path: "test/b.bats" }))
      .toBe("Moved test/a.bats to test/b.bats.");
    expect(moved).toEqual([["test/a.bats", "test/b.bats"]]);
  });

  it("refuses to write the generated script, as the backend does", async () => {
    const { backend } = withFiles({});

    await expect(call(backend, "write_program_file", { home_dir: HOME, path: "p.sh", content: "" }))
      .rejects.toThrow("generated script");
  });

});

describe("the MCP server", () => {

  async function connected(backend: Backend) {
    const [clientSide, serverSide] = InMemoryTransport.createLinkedPair();
    await createServer(backend, "test").connect(serverSide);
    const client = new Client({ name: "test", version: "test" });
    await client.connect(clientSide);
    return client;
  }

  it("offers every MCP tool and answers a call with text", async () => {
    const backend = fakeBackend([program()]);
    const client = await connected(backend);

    const { tools } = await client.listTools();
    expect(tools.map(tool => tool.name).sort()).toEqual(TOOLS.map(tool => tool.name).sort());

    const result = await client.callTool({ name: "connect", arguments: { home_dir: HOME, ...A_TO_B } });
    expect(result.isError).toBeFalsy();
    expect((result.content as { text: string }[])[0].text).toContain("Saved.");
  });

  it("answers a refusal as an error with its reason", async () => {
    const client = await connected(fakeBackend([program()]));

    const result = await client.callTool({ name: "remove_process", arguments: { home_dir: HOME, process: "zzz" } });

    expect(result.isError).toBe(true);
    expect((result.content as { text: string }[])[0].text).toContain('no process named "zzz"');
  });

  it("refuses a field that the model does not have", async () => {
    const client = await connected(fakeBackend([program()]));

    const result = await client.callTool({
      name: "update_process",
      arguments: { home_dir: HOME, process: "a", changes: { position: { x: 0, y: 0 } } },
    });

    expect(result.isError).toBe(true);
  });

});

describe("the tools that read the library, the FIFOs and the tasks", () => {

  it("lists the nodes of the library with their node kinds, filtered without case", async () => {
    const backend = fakeBackend([program({ programType: "resident", processes: [] })], {
      suggestNodes: async () => [{ name: "Tally", nodeKind: "FBPProcess" }, { name: "Watch", nodeKind: "DirectoryWatcher" }],
    });

    expect(await text(backend, "search_library", { home_dir: HOME })).toBe("Tally (FBPProcess)\nWatch (DirectoryWatcher)");
    expect(await text(backend, "search_library", { home_dir: HOME, query: "TAL" })).toBe("Tally (FBPProcess)");
    expect(await text(backend, "search_library", { home_dir: HOME, query: "none" })).toBe("Nothing found.");
  });

  it("lists the FIFOs of a resident program to talk to, and refuses a general program", async () => {
    const node = {
      ...process("n", []),
      language: "python" as const,
      nodeKind: "FBPProcess" as const,
      options: [
        createOption("n-in", "-in", { channel: "fifo", fifoTag: "external" }),
        createOption("n-out", "-outv", { channel: "fifo" }),
      ],
    };
    const resident = fakeBackend([program({ programType: "resident", processes: [node] })]);

    expect(await text(resident, "list_fifos", { home_dir: HOME }))
      .toBe("Inputs (write_fifo):\n  n -in\nOutputs (read_fifo):\n  n -outv");
    await expect(call(fakeBackend([program()]), "list_fifos", { home_dir: HOME }))
      .rejects.toThrow("Talking to FIFOs is only for a resident program.");
  });

  it("checks the options of the program under the digest that the validation saved", async () => {
    let checkedDigest: string | undefined;
    const backend = fakeBackend([program()], {
      validateProgram: async () => ({ output: "valid", exitCode: 0, digest: "7" }),
      checkProgramOptions: async checked => {
        checkedDigest = checked.digest;
        return { output: "options checked", exitCode: 0, digest: "7" };
      },
    });

    const answer = await text(backend, "validate_program", { home_dir: HOME });

    expect(checkedDigest).toBe("7");
    expect(answer).toContain("valid");
    expect(answer).toContain("options checked");
  });

  it("lists the tasks of a process, or says that it runs as one", async () => {
    const tasks = fakeBackend([program()], { getProcessTasks: async () => [0, 1, 2] });
    const one = fakeBackend([program()], { getProcessTasks: async () => [] });

    expect(await text(tasks, "get_process_tasks", { home_dir: HOME, process: "a" })).toBe("Tasks: 0, 1, 2");
    expect(await text(one, "get_process_tasks", { home_dir: HOME, process: "a" })).toBe("The process runs as one task.");
  });

});
