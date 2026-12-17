import { z } from "zod";

import { LaunchRecordConflict, TEST_OUTCOME_MESSAGES } from "../../src/api/executionApi";
import type { FileEntry } from "../../src/api/programFilesApi";
import type { NodeKind } from "../../src/models/node";
import { hasSupervisor } from "../../src/models/node";
import type { InspectNodeCommand, NodeSummary } from "../../src/models/nodeState";
import { buildSummaryRows } from "../../src/models/nodeState";
import type { MethodCodeKey, ProgramProcess } from "../../src/models/process";
import { createProcess } from "../../src/models/process";
import type { Program } from "../../src/models/program";
import { normalizeProgram } from "../../src/models/programEdits";
import { layoutProcesses } from "../../src/models/programLayout";
import type { NamedEdit } from "../../src/models/programRefs";
import {
  describeHardKillConsequences,
  isDurable,
  offersRelaunchNode,
  offersRestartNode,
  describeStopOutcome,
  describeRelaunchOutcome,
  getResidentRunPhase,
  buildRestartNodeWarning,
  restartsWithBothEnds,
  describeSnapshotOutcome,
  describeAbruptStop,
  hasStoppedInOrder,
  describeStopInOrder,
} from "../../src/models/residentRun";
import type { TalkCandidate } from "../../src/models/residentTalk";
import { formatTranscriptEntry, listTalkCandidates } from "../../src/models/residentTalk";
import {
  getDefaultTestFileName,
  offersAddTest,
  findTestFileNameProblem,
  getTestFilePath,
  buildTestSkeleton,
} from "../../src/models/testSkeleton";
import { createEmptyProgram, NoSavedProgram } from "../../src/storage/programStorage";
import type { Backend } from "./backend";
import { describeProcess, describeProgram, describeSeqProcess, keepLastLines, formatOptionLine } from "./describe";
import type { Answer, EditCall } from "./editing";
import { editProgram, loadProgram, Refusal, sendSavingFirst } from "./editing";
import * as schemas from "./schemas";
import { buildCodePrompt } from "../../src/models/codePrompt";
import { buildMethodPrompt } from "../../src/models/methodPrompt";
import type { NodeLibrary } from "../../src/models/nodeCodePrompt";
import { buildNodeCodePrompt, offersNodeCodePrompt } from "../../src/models/nodeCodePrompt";
import { buildOptionsHandlerPrompt } from "../../src/models/optionsHandlerPrompt";
import { GENERATOR_SIZE_TEMPLATE } from "../../src/models/codeTemplates";
import { makeEmptyNodeCode } from "../../src/models/node";
import { PROCESS_METHODS } from "../../src/models/processMethods";

// The MCP tools: each a name, a description for the agent, the schema of
// its parameters and what it does with the backend (see "The MCP tools" in
// doc/design_doc_webui.md).

export interface ToolAnnotations {
  readOnlyHint?: boolean;
  destructiveHint?: boolean;
}

export interface Tool {
  name: string;
  description: string;
  input: z.ZodRawShape;
  annotations: ToolAnnotations;
  run: (backend: Backend, args: Record<string, unknown>) => Promise<Answer>;
}

// Takes the name, the description, the schema of the parameters, the
// annotations and the function of an MCP tool; returns the tool, which answers
// plain text, when the function returns it, as an Answer.
function makeTool<Shape extends z.ZodRawShape>(
  name: string,
  description: string,
  input: Shape,
  annotations: ToolAnnotations,
  run: (backend: Backend, args: z.infer<z.ZodObject<Shape>>) => Promise<Answer | string>
): Tool {
  return {
    name,
    description,
    input,
    annotations,
    run: async (backend, args) => {
      const answer = await run(backend, args as z.infer<z.ZodObject<Shape>>);
      return typeof answer === "string" ? { text: answer } : answer;
    },
  };
}

// What a tool does, which debasher_claude also turns into the permissions of
// Claude Code (see claudeSettings.ts). A tool that READS changes nothing and
// runs no code of the program, so it runs without asking: a tool that saves
// the program or runs its code (validating, testing, or the preamble, which
// the tools of the library source) EDITS, even when that is not its purpose.
// A tool that DELETES loses something or stops something; one that replaces
// what was there (a file, the code of a process) EDITS.
const READS = { readOnlyHint: true };
const EDITS = { readOnlyHint: false, destructiveHint: false };
const DELETES = { readOnlyHint: false, destructiveHint: true };

// Takes the parameters of a call; returns its flags dry_run and detach_groups
// as an EditCall.
function toEditCall(args: { dry_run?: boolean; detach_groups?: boolean }): EditCall {
  return { dryRun: args.dry_run, detachGroups: args.detach_groups };
}

// Takes the name, the description and the schema of the parameters of an MCP
// tool, and a function from its parameters to named edits; returns the tool,
// which also takes home_dir, dry_run and detach_groups, and applies those edits
// with editProgram.
function makeEditTool<Shape extends z.ZodRawShape>(
  name: string,
  description: string,
  input: Shape,
  edits: (args: z.infer<z.ZodObject<Shape>> & { home_dir: string }, backend: Backend) => NamedEdit[] | Promise<NamedEdit[]>
): Tool {
  return makeTool(
    name,
    `${description} Applied whole or not at all; dry_run answers with a proposal instead.`,
    { home_dir: schemas.homeDir, ...input, ...schemas.editFlags },
    EDITS,
    async (backend, args) => {
      const call = args as z.infer<z.ZodObject<Shape>> & { home_dir: string; dry_run?: boolean; detach_groups?: boolean };
      return editProgram(backend, call.home_dir, await edits(call, backend), toEditCall(call));
    }
  );
}

// Takes a program and a name; returns the process of that name. Throws a
// Refusal when there is none.
function getProcessByName(program: Program, name: string): ProgramProcess {
  const process = program.processes.find(candidate => candidate.name === name);
  if (!process) {
    throw new Refusal(`There is no process named "${name}".`);
  }
  return process;
}

// Takes the backend and a directory; returns once the directory holds no
// program. Throws a Refusal when it holds one, which a save of a program not
// loaded from it would replace.
async function refuseProgramIn(backend: Backend, homeDir: string): Promise<void> {
  try {
    await backend.loadProgram(homeDir);
  } catch (err) {
    if (err instanceof NoSavedProgram) {
      return;
    }
    throw err;
  }
  throw new Refusal(`${homeDir} already holds a program: load it with get_program, or choose another directory.`);
}

// Takes the backend, a program not loaded from `homeDir` and that directory;
// returns the program as text, once saved into it.
async function saveNewProgram(backend: Backend, program: Program, homeDir: string): Promise<string> {
  const { digest } = await backend.saveProgram(program, homeDir);
  return describeProgram({ ...program, homeDir, digest });
}

// Takes the backend and a home directory; returns the program saved there.
// Throws a Refusal when it has no output directory, which every request of the
// run needs.
async function loadProgramWithOutputDir(backend: Backend, homeDir: string): Promise<Program> {
  const program = await loadProgram(backend, homeDir);
  if (!program.outputDir.trim()) {
    throw new Refusal("The program has no output directory: set one with set_program_settings (outputDir).");
  }
  return program;
}

// Takes a program and an action in words; returns when the program is resident.
// Throws a Refusal otherwise.
function requireResident(program: Program, what: string): void {
  if (program.programType !== "resident") {
    throw new Refusal(`${what} is only for a resident program.`);
  }
}

// Takes the backend, a resident program and an action in words ("A node is
// restarted"); returns once the program is live, as the canvas offers the
// action. Throws a Refusal otherwise.
async function requireLive(backend: Backend, program: Program, what: string): Promise<void> {
  const { statuses, hasProgramState, runInProgress } = await backend.getProcessStatuses(program);
  const phase = getResidentRunPhase(statuses, hasProgramState, runInProgress, null);
  if (phase !== "live") {
    const wayOut = phase === "launching" ? "wait until get_status says live" : "launch it with run_program first";
    throw new Refusal(`${what} only while the program is live, and it is ${phase}: ${wayOut}.`);
  }
}

// Takes an answer, what a tool printed and a count of lines; returns the answer
// followed by the last lines of the output, or the answer alone when the output
// is empty.
function appendOutput(text: string, output: string | null | undefined, lines: number): string {
  return output?.trim() ? `${text}\nWhat the tool printed:\n${keepLastLines(output, lines)}` : text;
}

const OUTPUT_LINES = 40;

const lines = z.number().int().min(0).optional()
  .describe(`How many of the last lines to show; 0 for all that the backend returns (its last 10,000 lines). By default ${OUTPUT_LINES}.`);

const task = z.number().int().min(0).optional()
  .describe("The task of a process that runs as several tasks (see get_process_tasks).");

const confirm = z.boolean().optional().describe("Confirms an action that cannot be undone.");

// The additional methods that a process may give as data, from which the
// method is written: the field of the data and what the data is, in words.
const DATA_METHODS: Partial<Record<MethodCodeKey, { field: "condaEnvs" | "dockerImgs"; what: string }>> = {
  condaEnvsCode: { field: "condaEnvs", what: "Conda environments as data (a name and a YAML file each)" },
  dockerImgsCode: { field: "dockerImgs", what: "Docker images as data (a list of images)" },
};

// Takes the backend and a node kind; returns what the code prompt of a node of
// that kind takes from the runtime library, each part that could not be read
// with the reason, which the code prompt says.
async function readNodeLibrary(backend: Backend, kind: NodeKind): Promise<NodeLibrary> {
  const [reference, inherited] = await Promise.all([
    backend.getNodeReference(kind).catch(err => ({ reference: "", error: String(err) })),
    backend.getInheritedHooks(kind).catch(err => ({ hooks: {}, error: String(err) })),
  ]);
  return {
    reference: reference.reference,
    referenceError: reference.error,
    inherited: inherited.hooks,
    inheritedError: inherited.error,
  };
}

// Takes the backend, a program, one of its processes and the code request;
// returns the code prompt of the code of the process, or of the parts of a
// node. Throws a Refusal for a Supervisor.
async function composeProcessCodePrompt(
  backend: Backend,
  program: Program,
  process: ProgramProcess,
  request: string
): Promise<string> {
  if (program.programType !== "resident") {
    return buildCodePrompt(program, process, process.code, request);
  }
  const kind = process.nodeKind ?? "FBPProcess";
  if (!offersNodeCodePrompt(kind)) {
    throw new Refusal(`${process.name} is a Supervisor, whose code script generation writes.`);
  }
  const library = await readNodeLibrary(backend, kind);
  return buildNodeCodePrompt(program, process, { ...makeEmptyNodeCode(), ...process.nodeCode }, request, library);
}

// Takes a program, one of its processes and the code request; returns the code
// prompt of the code of its options handler, the template of a generator as
// the first draft. Throws a Refusal for a mode other than array or generator.
function composeOptionsHandlerPrompt(program: Program, process: ProgramProcess, request: string): string {
  const handler = process.optionsHandler;
  const language = handler.language ?? "bash";
  if (handler.mode === "array") {
    return buildOptionsHandlerPrompt(program, process, "array", handler.arrayCode ?? "", request, language);
  }
  if (handler.mode === "generator") {
    return buildOptionsHandlerPrompt(
      program, process, "generator", handler.generatorSizeCode ?? GENERATOR_SIZE_TEMPLATE, request, language
    );
  }
  throw new Refusal(
    `${process.name} is in ${handler.mode} mode: only the code of an array or generator options handler has a code prompt.`
  );
}

// Takes a program, one of its processes, the name of an additional method and
// the code request; returns the code prompt of that method. Throws a Refusal
// for a name that is no method, for a node, and for a method that the process
// gives as data.
function composeMethodPrompt(program: Program, process: ProgramProcess, part: string, request: string): string {
  const method = PROCESS_METHODS.find(m => m.name === part);
  if (!method) {
    throw new Refusal(`part is "code", "options_handler" or one of ${PROCESS_METHODS.map(m => m.name).join(", ")}, not "${part}".`);
  }
  if (program.programType === "resident") {
    throw new Refusal("A node of a resident program has no additional methods.");
  }
  const methods = process.additionalMethods;
  const data = DATA_METHODS[method.key];
  if (data && methods[data.field]?.length) {
    throw new Refusal(
      `${process.name} gives its ${data.what}, from which the method is written, and data has no code prompt: change them with update_process (additionalMethods.${data.field}), or, in a program described in Python (a <name>.py beside <name>.sh), in ${method.name}= of its Python description, then run debasher_build <name>.py.`
    );
  }
  const language = method.key === "skipCode" ? methods.skipLanguage ?? "bash" : "bash";
  return buildMethodPrompt(program, process, method.key, methods[method.key] ?? "", request, language);
}

// ---------------------------------------------------------------
// Reading
// ---------------------------------------------------------------

const readingTools = [

  makeTool(
    "get_program",
    "The program saved in a home directory: its settings, its processes with their options, its sequential processes and its connections, without the code of the processes.",
    { home_dir: schemas.homeDir },
    READS,
    async (backend, { home_dir }) => describeProgram(await loadProgram(backend, home_dir))
  ),

  makeTool(
    "get_process",
    "One process, or sequential process, of the program in full, its code included.",
    { home_dir: schemas.homeDir, process: schemas.processName },
    READS,
    async (backend, { home_dir, process }) => {
      const program = await loadProgram(backend, home_dir);
      const seqProcess = program.seqProcesses.find(candidate => candidate.name === process);
      return seqProcess ? describeSeqProcess(seqProcess) : describeProcess(program, getProcessByName(program, process));
    }
  ),

  makeTool(
    "get_code_prompt",
    "The code prompt that the \"AI prompt\" button of the editor composes for a piece of code of a process, from the program as it is saved: the rules of the engine for that code, the options and connections, the code so far, and the form of the answer. part is \"code\" for the code of the process (or the parts of a node), \"options_handler\" for the code of an array or generator options handler, or the name of an additional method (reset_outfiles, post, skip, conda_envs, docker_imgs). options_handler and skip follow the language of the process (optionsHandler.language, skipLanguage): in Python the prompt is for the whole file. conda_envs and docker_imgs given as data have none: change them with update_process. Follow it to write that code, or hand it to another model.",
    {
      home_dir: schemas.homeDir,
      process: schemas.processName,
      part: z.string().min(1).default("code")
        .describe("\"code\", \"options_handler\" or the name of an additional method."),
      request: z.string().default("")
        .describe("What the code should do, if the descriptions do not say it."),
    },
    READS,
    async (backend, { home_dir, process: name, part, request }) => {
      const program = await loadProgram(backend, home_dir);
      const process = getProcessByName(program, name);
      if (part === "code") {
        return composeProcessCodePrompt(backend, program, process, request);
      }
      if (part === "options_handler") {
        return composeOptionsHandlerPrompt(program, process, request);
      }
      return composeMethodPrompt(program, process, part, request);
    }
  ),

  makeTool(
    "import_module",
    "Imports a DeBasher module (a .sh file) as a program, places its processes in layers by their connections, and saves it into a new home directory. A process that the module runs from a file of another language comes as an external alias of that file: when its path is relative and has no `..`, the file is copied into the home directory, where read_program_file reads it and write_program_file changes it, and later saves leave it as it is. Other files that the module uses (a script that a process function runs, a data file given by a relative path) are not copied: copy them into the home directory at the same relative path. Import refuses a module that gives a process cpus or mem other than one positive whole number (mem in MB, so a unit such as 4G or a list of attempts included): give one whole number in the module first.",
    {
      script_path: z.string().min(1).describe("The path of the module."),
      home_dir: schemas.homeDir.describe("A directory that holds no program yet."),
      debasher_mod_dir: z.string().optional().describe("Directories where the engine looks for the modules that the module loads."),
    },
    EDITS,
    async (backend, { script_path, home_dir, debasher_mod_dir }) => {
      await refuseProgramIn(backend, home_dir);
      const program = normalizeProgram(await backend.importProgram(script_path, debasher_mod_dir ?? ""));
      return `Imported and saved.\n${await saveNewProgram(backend, program, home_dir)}`;
    }
  ),

];

// ---------------------------------------------------------------
// The library
// ---------------------------------------------------------------

const libraryTools = [

  makeTool(
    "search_library",
    "The processes (in a general program) or nodes (in a resident program) that the modules loaded by the preamble of the program define, which add_process brings with their options and code. Fails with the reason when the preamble cannot be read.",
    {
      home_dir: schemas.homeDir,
      query: z.string().optional().describe("Only the names that hold this text, in any case."),
    },
    EDITS,
    async (backend, { home_dir, query }) => {
      const { programType, preamble, envVars } = await loadProgram(backend, home_dir);
      const names = programType === "resident"
        ? (await backend.suggestNodes(preamble, envVars)).map(node => `${node.name} (${node.nodeKind})`)
        : await backend.suggestProcessNames(preamble, envVars);
      const found = names.filter(name => !query || name.toLowerCase().includes(query.toLowerCase()));
      return found.length > 0 ? found.join("\n") : "Nothing found.";
    }
  ),

  makeTool(
    "get_library_process",
    "What a process or node of the library brings: its description, its options as add_process makes them and get_process then shows them (direction, data type, channel, command line, mandatory, value...), and its code. Fails with the reason when the preamble cannot be read.",
    { home_dir: schemas.homeDir, name: z.string().min(1) },
    EDITS,
    async (backend, { home_dir, name }) => {
      const { programType, preamble, envVars } = await loadProgram(backend, home_dir);
      // Each option is shown as add_process will make it, and get_process will
      // show it: of the process that add_process would add
      if (programType === "resident") {
        const info = await backend.getNodeInfo(preamble, envVars, name);
        const process = createProcess(name, name, { nodeInfo: info }, () => crypto.randomUUID());
        return [
          `${name} (${info.nodeKind})`,
          ...(info.description ? [info.description] : []),
          ...process.options.map(option => `  ${formatOptionLine(process, option)}`),
          ...Object.entries(info.nodeCode).flatMap(([part, code]) => code ? [`Node code ${part}:`, code] : []),
        ].join("\n");
      }
      const info = await backend.getProcessInfo(preamble, envVars, name);
      if (!info) {
        throw new Refusal(`No module of the preamble defines a process named "${name}".`);
      }
      const process = createProcess(name, name, { info }, () => crypto.randomUUID());
      return [
        `${name} (${info.language})`,
        ...(info.description ? [info.description] : []),
        ...process.options.map(option => `  ${formatOptionLine(process, option)}`),
        ...(info.code ? ["Code:", info.code] : []),
      ].join("\n");
    }
  ),

];

// ---------------------------------------------------------------
// Editing
// ---------------------------------------------------------------

const seqProcessEntry = schemas.seqProcessChanges.extend({
  name: z.string().min(1).describe("The name of the sequential process: the rules of a process name; unique, ignoring case, among processes and sequential processes."),
  newName: z.string().optional().describe("A new name for an existing one, under the same rules."),
  remove: z.boolean().optional().describe("Removes it."),
}).strict();

const editingTools = [

  makeTool(
    "create_program",
    "Creates an empty program and saves it into a new home directory.",
    {
      home_dir: schemas.homeDir.describe("A directory that holds no program yet."),
      name: z.string().min(1),
      program_type: z.enum(["general", "resident"]).optional()
        .describe("general (by default) or resident; it cannot be changed afterwards."),
      durability: z.enum(["durable", "non-durable"]).optional()
        .describe("Resident programs only: durable (by default) or non-durable (see set_program_settings); set it before the first launch, since the engine refuses to change it over the program state of a run."),
      description: z.string().optional(),
      preamble: z.string().optional(),
      output_dir: schemas.outputDir,
    },
    EDITS,
    async (backend, { home_dir, name, program_type, durability, description, preamble, output_dir }) => {
      await refuseProgramIn(backend, home_dir);
      if (durability && durability !== "durable" && program_type !== "resident") {
        throw new Refusal("Only a resident program has a durability mode.");
      }
      const program = {
        ...createEmptyProgram(name, program_type ?? "general", durability ?? "durable"),
        description: description ?? "",
        preamble: preamble ?? "",
        outputDir: output_dir ?? "",
      };
      return `Created.\n${await saveNewProgram(backend, program, home_dir)}`;
    }
  ),

  makeEditTool(
    "add_process",
    "Adds a process. A process (or node) that a module of the preamble defines comes with its description, options and code (see search_library); in a resident program such a node keeps the node kind of the module (a different nodeKind is refused: give the new node another name to write your own), and any other node needs nodeKind, and a DirectoryWatcher or ProgramLauncher comes with the options its class needs (-watchdir and -outrequests; -pfile, whose value names the general program (give it a value, or commandLine: true), -requests and -outdone), which options with the same labels complete, one option per label: give all the fields of an option in one entry of options. A Supervisor (at most one) is added without options, code or an options handler mode other than standard: script generation writes all of it. A preamble that the engine cannot read (a module not found in DEBASHER_MOD_DIR, say) refuses the call with the reason: fix the preamble or DEBASHER_MOD_DIR with set_program_settings.",
    schemas.addProcessFields,
    ({ name, nodeKind, changes, options, position }) => [{ op: "addProcess", name, nodeKind, changes, options, position }]
  ),

  makeEditTool(
    "update_process",
    "Changes a process: its name, description, code (written into the file that program.yaml names), options handler, specifications, methods or, for a node, its code parts.",
    { process: schemas.processName, changes: schemas.processChanges },
    ({ process, changes }) => [{ op: "updateProcess", process, changes }]
  ),

  makeEditTool(
    "remove_process",
    "Removes a process with its connections; an input that the process fed, and that no other connection feeds, is left unconnected and loses its value (an input on \"shared_dir\" keeps the directory it names).",
    { process: schemas.processName },
    ({ process }) => [{ op: "removeProcess", process }]
  ),

  makeEditTool(
    "move_process",
    "Moves a process on the canvas, or, with layout, lays out every process again in layers by their connections.",
    {
      process: schemas.processName.optional(),
      position: schemas.position.optional(),
      layout: z.boolean().optional(),
    },
    async ({ home_dir, process, position, layout }, backend) => {
      if (layout) {
        const laidOut = layoutProcesses(await loadProgram(backend, home_dir));
        return laidOut.processes.map(({ name, position: place }) => ({ op: "moveProcess", process: name, position: place }));
      }
      if (!process || !position) {
        throw new Refusal("Give a process and its position, or layout.");
      }
      return [{ op: "moveProcess", process, position }];
    }
  ),

  makeEditTool(
    "add_option",
    "Adds an option to a process. Its label is - or -- followed by an ASCII letter or _, unique in the process; its direction follows from it: output when it starts with -out or --out.",
    { process: schemas.processName, label: schemas.optionLabel, fields: schemas.optionFields.optional() },
    ({ process, label, fields }) => [{ op: "addOption", process, label, fields }]
  ),

  makeEditTool(
    "update_option",
    "Changes an option of a process.",
    { process: schemas.processName, option: schemas.optionLabel, changes: schemas.optionChanges },
    ({ process, option, changes }) => [{ op: "updateOption", process, option, changes }]
  ),

  makeEditTool(
    "remove_option",
    "Removes an option of a process with its connections; an input that a removed output fed, and that no other connection feeds, is left unconnected and loses its value (an input on \"shared_dir\" keeps the directory it names).",
    { process: schemas.processName, option: schemas.optionLabel },
    ({ process, option }) => [{ op: "removeOption", process, option }]
  ),

  makeEditTool(
    "connect",
    "Connects an output of a process to an input of another, or of the same one; the input then takes its channel and its value from the output: \"shared_dir\" naming the same directory when the output is on a shared directory (not for the input of a fanout family), \"none\" otherwise, replacing a channel of its own. An output on \"fifo\" feeds a single input (a process in manual mode aside, which the engine checks), so every output of a node of a resident program does: give the process one FIFO output for each reader or, in a general program, use a file. In a resident program the input has to be on channel \"none\", and not one that the class of its node reads by name (-watchdir of a DirectoryWatcher; -pfile, -process, -runsdir of a ProgramLauncher).",
    { from: schemas.optionRef, to: schemas.optionRef, display: schemas.connectionDisplay.optional() },
    ({ from, to, display }) => [{ op: "connect", from, to, display }]
  ),

  makeEditTool(
    "set_connection_display",
    "Sets how the canvas draws a connection: as a line, or as a label edge, a stub at each end naming the other. The connections into one input are drawn alike, so this also draws every other connection into the same input this way.",
    { from: schemas.optionRef, to: schemas.optionRef, display: schemas.connectionDisplay },
    ({ from, to, display }) => [{ op: "setConnectionDisplay", from, to, display }]
  ),

  makeEditTool(
    "disconnect",
    "Removes the connection between an output and an input; unless another connection feeds it, the input loses the value that the connection gave it (an input on \"shared_dir\" keeps the directory it names), so give it a value or a new connection if it needs one.",
    { from: schemas.optionRef, to: schemas.optionRef },
    ({ from, to }) => [{ op: "disconnect", from, to }]
  ),

  makeEditTool(
    "set_program_settings",
    "Changes the settings of the program: name, description, preamble, environment variables, output directory, execution options, program options, shared directories and the durability mode of a resident program (durability).",
    {
      changes: schemas.programFields.optional(),
      env_vars: z.record(z.string(), z.string()).optional().describe("Environment variables to set, by name."),
    },
    ({ changes, env_vars }) => [
      ...(changes ? [{ op: "setProgramFields" as const, changes }] : []),
      ...Object.entries(env_vars ?? {}).map(([name, value]) => ({ op: "setEnvVar" as const, name, value })),
    ]
  ),

  makeEditTool(
    "set_seq_processes",
    "Adds, changes or removes sequential processes (general programs only): code that a process runs as a step. Each entry adds the one it names, or changes or removes it if it exists.",
    { seq_processes: z.array(seqProcessEntry).min(1) },
    async ({ home_dir, seq_processes }, backend) => {
      const existing = new Set((await loadProgram(backend, home_dir)).seqProcesses.map(seqProcess => seqProcess.name));
      return seq_processes.map(({ name, newName, remove, ...changes }): NamedEdit => {
        if (remove) {
          return { op: "removeSeqProcess", name };
        }
        if (!existing.has(name)) {
          return { op: "addSeqProcess", name, changes };
        }
        return { op: "updateSeqProcess", name, changes: newName ? { ...changes, name: newName } : changes };
      });
    }
  ),

  makeEditTool(
    "apply_edits",
    "Applies a list of named edits in order, each one able to name what an earlier one added: processes and sequential processes by name, options by process and label, connections by their two ends.",
    { edits: z.array(schemas.namedEdit).min(1) },
    ({ edits }) => edits as NamedEdit[]
  ),

];

// ---------------------------------------------------------------
// Running
// ---------------------------------------------------------------

const outputKinds = {
  stdout: "getProcessStdout",
  scheduler: "getProcessSchedOut",
  options: "getProcessOpts",
} as const;


// Takes the process statuses of a stopped resident program, whether it has a
// Supervisor and whether it is durable; returns how it stopped, as the
// indicator of the web UI says it, and, after an abrupt stop, the processes not
// finished and where to read why.
function describeHowStopped(statuses: Record<string, string>, supervised: boolean, durable: boolean): string {
  if (hasStoppedInOrder(statuses)) {
    return describeStopInOrder(durable);
  }
  // A hard kill leaves no cause in the output of the processes it killed; the
  // Supervisor names the node it gave up on and keeps the tail of the output
  // of each node it relaunched
  const unfinished = Object.entries(statuses).filter(([, status]) => status !== "FINISHED").map(([name]) => name);
  const where = supervised
    ? "Read first the scheduler output of the Supervisor (get_process_output, kind: scheduler): it names a node " +
      "it gave up on, whether the stop was forced, and the last lines of the scheduler output of each node it " +
      "relaunched after a crash. A node that failed by itself left the cause in its own scheduler output."
    : "A node that failed left the cause in its own scheduler output (get_process_output, kind: scheduler); " +
      "after a hard kill, the processes killed left no cause there, since they were killed from outside.";
  return `${describeAbruptStop(durable)} Not finished: ${unfinished.join(", ")}. ${where} ` +
    "Read them before launching the program again, which rewrites them.";
}

// Takes the process statuses; returns one indented line "name: status" per
// process.
function formatStatusLines(statuses: Record<string, string>): string[] {
  return Object.entries(statuses).map(([name, status]) => `  ${name}: ${status}`);
}

// How long run_program waits for the statuses of a general program to show
// the run it launched, and how often it reads them meanwhile.
export const RUN_START_WAIT = { totalMs: 10000, everyMs: 500 };

/**
 * Takes the backend, a general program just launched in the background and the
 * statuses read before the launch; returns the first reading that shows the new
 * run, or the last reading once the wait of RUN_START_WAIT is over. Throws
 * the error of the backend when a reading fails.
 */
async function waitForLaunchedRun(
  backend: Backend,
  program: Program,
  before: Record<string, string>
): Promise<{ statuses: Record<string, string>; runInProgress: boolean }> {
  const deadline = Date.now() + RUN_START_WAIT.totalMs;
  for (;;) {
    const reading = await backend.getProcessStatuses(program);
    // The first readings after a launch may still show the run before. The
    // run is in progress from the moment debasher_exec takes the lock of the
    // output directory; other statuses are mostly of a run that already ended
    const shown = reading.runInProgress || JSON.stringify(reading.statuses) !== JSON.stringify(before);
    if (shown || Date.now() >= deadline) {
      return reading;
    }
    await new Promise(resolve => setTimeout(resolve, RUN_START_WAIT.everyMs));
  }
}

// Takes the first reading after the launch of a general program; returns the
// answer of run_program: the process statuses, or, in a run in progress with no
// process IN-PROGRESS, that no process is running yet.
function describeLaunchedRun({ statuses, runInProgress }: { statuses: Record<string, string>; runInProgress: boolean }): string {
  // debasher_exec is still preparing the run, and the statuses may still be
  // those of the run before: say so rather than list them as the new run's
  if (runInProgress && !Object.values(statuses).includes("IN-PROGRESS")) {
    return "Launched: the run is in progress, but no process is running yet (debasher_exec may still be preparing it). Follow the run with get_status.";
  }
  return ["Launched. Follow the run with get_status.", "Processes:", ...formatStatusLines(statuses)].join("\n");
}

const runningTools = [

  makeTool(
    "validate_program",
    "Validates the program as the Run menu does: everything but launching the processes (debasher_exec --validate), then checks the options of the program. Both save the program first.",
    { home_dir: schemas.homeDir, lines },
    EDITS,
    async (backend, { home_dir, lines: count }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      const validation = await sendSavingFirst(() => backend.validateProgram(program));
      const check = await sendSavingFirst(() => backend.checkProgramOptions({ ...program, digest: validation.digest }));
      return [
        "Validation:", keepLastLines(validation.output, count ?? OUTPUT_LINES),
        "Program options:", keepLastLines(check.output, count ?? OUTPUT_LINES),
      ].join("\n");
    }
  ),

  makeTool(
    "run_program",
    "Saves and launches the program in its output directory. A general program runs in the background: the answer comes once a reading shows the run launched, or after a few seconds; follow it with get_status. The launch of a resident program is waited for.",
    {
      home_dir: schemas.homeDir,
      resume_changed_program: z.boolean().optional()
        .describe("For a resident program whose output directory holds program state that may come from another program (no launch record, the program or its program options changed since its last launch from the web UI, or a launch since then did not end well or came from outside the web UI): resume it with this program, which has to be able to read that state."),
    },
    EDITS,
    async (backend, { home_dir, resume_changed_program }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      if ((await backend.fetchProgramStatus(program)).state === "in-progress") {
        throw new Refusal("A run is already in progress for this output directory.");
      }
      // Only the wait after the launch of a general program compares with the
      // statuses of before. A reading that fails ends the call before the
      // launch: an output directory with no run answers no statuses, not an
      // error
      const before = program.programType === "general" ? (await backend.getProcessStatuses(program)).statuses : {};
      let result;
      try {
        result = await sendSavingFirst(() => backend.runProgram(program, resume_changed_program ?? false));
      } catch (err) {
        if (err instanceof LaunchRecordConflict) {
          // A change of the durability mode is one the engine refuses to
          // resume over: only the reset is a way out
          const check = await backend.checkLaunch(program).catch(() => null);
          if (check?.durabilityChanged) {
            throw new Refusal(
              "The output directory holds the program state of a run in the other durability mode: the " +
              "engine refuses to resume it. Reset it with reset_program_state (confirm) to start afresh, or " +
              "launch on another output directory."
            );
          }
          throw new Refusal(
            "The output directory holds program state that " +
            (err.hasLaunchRecord
              ? "may come from another program: the program or its program options changed since its last " +
                "launch from the web UI, or a launch since then did not end well or came from outside the web UI"
              : "no launch record describes") +
            ". If this program can read that state, call again with resume_changed_program; otherwise reset it " +
            "with reset_program_state (confirm) to start afresh."
          );
        }
        throw err;
      }
      if (result.exitCode !== null && result.exitCode !== 0) {
        throw new Refusal(appendOutput(`The launch failed: debasher_exec ended with exit code ${result.exitCode}.`, result.output, OUTPUT_LINES));
      }
      if (!result.started) {
        return "The program was not launched.";
      }
      if (program.programType === "resident") {
        return "Launched. Follow the program with get_status.";
      }
      let reading;
      try {
        reading = await waitForLaunchedRun(backend, program, before);
      } catch (err) {
        // The run is launched: a failed reading must not read as no run
        return `Launched, but the statuses could not be read (${err instanceof Error ? err.message : String(err)}). Check the run with get_status.`;
      }
      return describeLaunchedRun(reading);
    }
  ),

  makeTool(
    "stop_program",
    "Stops the run of the program: of a general program whose get_status says in-progress, or of a resident program that is live; refused otherwise, as the Run menu offers no stop then. A durable resident program stops in order, every node halting in the same round; a non-durable one stops without a halt, and its next launch starts every node afresh; kill (a resident program only) ends it at once instead, which needs confirm.",
    {
      home_dir: schemas.homeDir,
      kill: z.boolean().optional()
        .describe("A resident program only: end it at once with debasher_stop instead of a stop in order; needs confirm. Refused on a general program."),
      confirm,
    },
    DELETES,
    async (backend, { home_dir, kill, confirm: confirmed }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      // As in the web UI, which offers to stop only a run in progress, or a
      // resident program that is live
      if (program.programType !== "resident") {
        // debasher_stop is the only stop of a general program: a kill asked for
        // would be ignored
        if (kill) {
          throw new Refusal("kill is only for a resident program: a general program is always stopped with debasher_stop, which ends its processes at once. Call again without kill.");
        }
        if ((await backend.fetchProgramStatus(program)).state !== "in-progress") {
          throw new Refusal("No run is in progress in the output directory, so there is nothing to stop. Under Slurm, check with get_status again before taking that for the end of the run; a validation cannot be stopped: wait for it to end.");
        }
        const { output, exitCode } = await backend.stopProgram(program);
        const answer = exitCode === 0
          ? "Stopped."
          : `The stop of some process failed (debasher_stop ended with exit code ${exitCode}). Check the run with get_status, and call stop_program again or stop what still runs.`;
        return appendOutput(answer, output, OUTPUT_LINES);
      }
      const { statuses, hasProgramState, runInProgress } = await backend.getProcessStatuses(program);
      if (getResidentRunPhase(statuses, hasProgramState, runInProgress, null) !== "live") {
        throw new Refusal("The program is not live, so there is nothing to stop. While get_status says launching, wait until it says live, then stop it. A batch run of a launcher node is not stopped by stop_program: follow it with inspect_node (what: runs), or have the user run `debasher_stop -d <run directory>`.");
      }
      if (kill) {
        if (!confirmed) {
          throw new Refusal(`Killing the program needs confirm. ${describeHardKillConsequences(isDurable(program))}`);
        }
        const { output, exitCode } = await backend.killProgram(program);
        const answer = exitCode === 0
          ? "Killed."
          : `The kill of some node failed (debasher_stop ended with exit code ${exitCode}). Check the run with get_status, and call stop_program with kill again.`;
        return appendOutput(answer, output, OUTPUT_LINES);
      }
      const { output, exitCode } = await backend.stopProgram(program);
      return appendOutput(describeStopOutcome(exitCode, isDurable(program)), output, OUTPUT_LINES);
    }
  ),

  makeTool(
    "get_status",
    "The run of the program in its output directory. For a resident program: its run phase, the status of each process, the notices of its nodes and, once stopped, whether it stopped in order or abruptly, with where to read the cause. For a general program: its run state from a single reading of debasher_status (in-progress, finished or unfinished) and the status of each process. While the state is in-progress and no process is IN-PROGRESS, debasher_exec is still preparing the run, and the statuses may be those of the run before. Under Slurm, a controller that does not answer for a moment can make one reading unfinished: read again before taking unfinished for the end of the run; finished needs one reading. A program that has not run yet is unfinished too, with no process listed, and debasher_status says that the command line file is missing.",
    { home_dir: schemas.homeDir, lines },
    READS,
    async (backend, { home_dir, lines: count }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      const { statuses, hasProgramState, runInProgress, notices, output } = await backend.getProcessStatuses(program);
      const lines = formatStatusLines(statuses);
      if (program.programType === "resident") {
        const phase = getResidentRunPhase(statuses, hasProgramState, runInProgress, null);
        return [
          `Run phase: ${phase}`,
          ...(phase === "stopped" ? [describeHowStopped(statuses, hasSupervisor(program.processes), isDurable(program))] : []),
          ...(lines.length > 0 ? ["Processes:", ...lines] : []),
          ...notices.map(notice =>
            `Notice of ${notice.process}${notice.task === null ? "" : `:${notice.task}`}: ${notice.level}: ${notice.text}`
          ),
        ].join("\n");
      }
      const { state } = await backend.fetchProgramStatus(program);
      return [
        `Run state: ${state}`,
        ...(lines.length > 0 ? ["Processes:", ...lines] : []),
        ...(state === "unfinished" && output.trim() ? ["What debasher_status printed:", keepLastLines(output, count ?? OUTPUT_LINES)] : []),
      ].join("\n");
    }
  ),

  makeTool(
    "get_process_output",
    "What a process of the run left: its standard output, its scheduler output, its options as given, or its resolved options.",
    {
      home_dir: schemas.homeDir,
      process: schemas.processName,
      kind: z.enum(["stdout", "scheduler", "options", "resolved_options"]).optional().describe("stdout by default."),
      task,
      lines,
    },
    READS,
    async (backend, { home_dir, process, kind, task: taskIndex, lines: count }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      getProcessByName(program, process);
      if (kind === "resolved_options") {
        const values = await backend.getProcessResolvedOptions(program, process, taskIndex);
        const entries = Object.entries(values);
        return entries.length > 0 ? entries.map(([label, value]) => `${label} ${value}`).join("\n") : "Nothing yet: the process has not run.";
      }
      const output = await backend[outputKinds[kind ?? "stdout"]](program, process, taskIndex);
      return output ? keepLastLines(output, count ?? OUTPUT_LINES) : "(empty)";
    }
  ),

  makeTool(
    "get_process_tasks",
    "The tasks of a process that ran as several (an array or a generator), whose output get_process_output reads one by one; none for a process that runs as one.",
    { home_dir: schemas.homeDir, process: schemas.processName },
    READS,
    async (backend, { home_dir, process }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      getProcessByName(program, process);
      const tasks = await backend.getProcessTasks(program, process);
      return tasks.length > 0 ? `Tasks: ${tasks.join(", ")}` : "The process runs as one task.";
    }
  ),

  makeTool(
    "reset_output_dir",
    "Deletes everything in the output directory of the program. Needs confirm. Refused on a resident program: use reset_program_state, which sets its state aside and refuses while a batch run of a launcher node, which goes on after the program stops, is still running.",
    { home_dir: schemas.homeDir, confirm },
    DELETES,
    async (backend, { home_dir, confirm: confirmed }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      // Before asking for confirm, which would only lead to the refusal of
      // the backend
      if (program.programType === "resident") {
        throw new Refusal("Emptying the output directory is refused on a resident program: reset its state with reset_program_state.");
      }
      if (!confirmed) {
        throw new Refusal(`This deletes everything in ${program.outputDir}: call again with confirm.`);
      }
      return (await backend.resetOutputDir(program))
        ? "The output directory was emptied."
        : "Nothing was deleted: the output directory does not exist, or it is protected (a directory that is or holds the home of the user or the home directory of the program). Change it with set_program_settings (outputDir).";
    }
  ),

  makeTool(
    "reset_program_state",
    "Sets the program state of a resident program aside, or deletes it: the checkpoints, input logs, halted markers and notices of its nodes, and what each process left in its output directory, so that the next launch starts afresh. Needs confirm. Refused while a run or a validation is in progress, and while a batch run of a launcher node runs: a batch run goes on after the program stops, and stop_program does not stop it. Then follow the batch runs with inspect_node (what: runs) until they end, or have the user stop each one with `debasher_stop -d <run directory>` (a command, not a tool).",
    { home_dir: schemas.homeDir, delete: z.boolean().optional().describe("Delete it rather than set it aside."), confirm },
    DELETES,
    async (backend, { home_dir, delete: deleteState, confirm: confirmed }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      requireResident(program, "Resetting the program state");
      if (!confirmed) {
        throw new Refusal("The next launch would start afresh, without the program state: call again with confirm.");
      }
      const { output, exitCode } = await backend.resetProgramState(program, deleteState ?? false);
      return appendOutput(
        exitCode === 0
          ? "The program state was reset."
          : `The reset ended with exit code ${exitCode}: if it names batch runs still running, wait for them (inspect_node, what: runs) or have the user stop each one with \`debasher_stop -d <run directory>\`.`,
        output,
        OUTPUT_LINES
      );
    }
  ),

];

// ---------------------------------------------------------------
// Resident programs
// ---------------------------------------------------------------

// Takes the FIFOs of "Talk to FIFOs" of one direction, a process name, a label
// and what those FIFOs are, in words; returns the FIFO of that process and
// label. Throws a Refusal when there is none.
function findTalkCandidate(candidates: TalkCandidate[], process: string, option: string, what: string): TalkCandidate {
  const found = candidates.find(candidate => candidate.processName === process && candidate.option.label === option);
  if (!found) {
    throw new Refusal(`${process} ${option} is not ${what}: see list_fifos.`);
  }
  return found;
}

const residentTools = [

  makeTool(
    "inspect_node",
    "What a node of a running or stopped resident program keeps: a summary, a checkpoint, its input log, or the batch runs of a launcher node. A node of a non-durable program keeps no checkpoint and no input log: only summary and runs apply.",
    {
      home_dir: schemas.homeDir,
      process: schemas.processName,
      task,
      what: z.enum(["summary", "checkpoint", "log", "runs"]).optional().describe("summary by default."),
      epoch: z.number().int().optional().describe("The epoch of the checkpoint."),
      port: z.string().optional().describe("Only the records of the input log of this port."),
    },
    READS,
    async (backend, { home_dir, process, task: taskIndex, what, epoch, port }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      requireResident(program, "Inspecting a node");
      getProcessByName(program, process);
      if (!isDurable(program) && (what === "checkpoint" || what === "log")) {
        throw new Refusal(`The program is non-durable: its nodes keep no checkpoints and no input log, so there is no ${what} to show.`);
      }
      let command: InspectNodeCommand;
      switch (what ?? "summary") {
        case "checkpoint":
          if (epoch === undefined) {
            throw new Refusal("Give the epoch of the checkpoint.");
          }
          command = { command: "checkpoint", epoch };
          break;
        case "log":
          command = { command: "log", port };
          break;
        case "runs":
          command = { command: "runs" };
          break;
        default:
          command = { command: "summary" };
      }
      const { result, error } = await backend.inspectNode<unknown>(program, process, taskIndex, command);
      if (error) {
        throw new Refusal(error);
      }
      if (command.command === "summary") {
        return buildSummaryRows(result as NodeSummary, isDurable(program))
          .map(row => `${row.label}: ${row.value}${row.warning ? " (warning)" : ""}`)
          .join("\n");
      }
      return JSON.stringify(result, null, 2);
    }
  ),

  makeTool(
    "snapshot",
    "Takes a snapshot of a live durable resident program: starts a round, which every node checkpoints, and waits for it to close. A non-durable program takes none.",
    { home_dir: schemas.homeDir },
    EDITS,
    async (backend, { home_dir }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      requireResident(program, "A snapshot");
      if (!isDurable(program)) {
        throw new Refusal("The program is non-durable: it takes no snapshots, since its nodes keep no checkpoints.");
      }
      const { exitCode, epoch, pendingNodes, output } = await backend.takeSnapshot(program);
      return appendOutput(describeSnapshotOutcome(exitCode, epoch, pendingNodes), exitCode === 0 ? "" : output, OUTPUT_LINES);
    }
  ),

  makeTool(
    "restart_node",
    "Kills a node of a live resident program, as in a crash, and has it relaunched: from its last checkpoint and its input log in a durable program, with its initial state in a non-durable one. Needs confirm. Refused unless get_status says live: while launching, wait; once stopped, launch it with run_program. Without a Supervisor, the relaunch rewrites the scheduler output of the node: read it first if it matters (get_process_output, kind: scheduler).",
    { home_dir: schemas.homeDir, process: schemas.processName, confirm },
    DELETES,
    async (backend, { home_dir, process, confirm: confirmed }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      const node = getProcessByName(program, process);
      if (!offersRestartNode(program, node)) {
        throw new Refusal("Only a node of a resident program, other than the Supervisor, can be restarted.");
      }
      await requireLive(backend, program, "A node is restarted");
      if (!confirmed) {
        const supervised = hasSupervisor(program.processes);
        const bothEnds = restartsWithBothEnds(program.edges, node.id);
        const losesHeldChannel = bothEnds && (!supervised || await backend.wasLaunchedWithNoHoldFifos(program));
        throw new Refusal(`${buildRestartNodeWarning(node, supervised, losesHeldChannel, isDurable(program)).join(" ")} Call again with confirm.`);
      }
      const { output, exitCode, relaunched } = await backend.restartNode(program, process);
      let outcome: string;
      if (!hasSupervisor(program.processes)) {
        outcome = describeRelaunchOutcome(relaunched, exitCode, isDurable(program));
      } else if (exitCode === 0) {
        outcome = `Restarted: the Supervisor relaunches it ${isDurable(program) ? "from its last checkpoint and its input log" : "with its initial state"}.`;
      } else {
        outcome = `It ended with exit code ${exitCode}.`;
      }
      return appendOutput(outcome, output, OUTPUT_LINES);
    }
  ),

  makeTool(
    "relaunch_node",
    "Relaunches the tasks of a node that are down, in a live resident program without a Supervisor. Each task comes back from its last checkpoint and its input log in a durable program, with its initial state in a non-durable one. Refused unless get_status says live: while launching, wait; once stopped, launch it with run_program. The relaunch rewrites the scheduler output of each task, where the cause of its crash is: read it first with get_process_output (kind: scheduler).",
    { home_dir: schemas.homeDir, process: schemas.processName },
    EDITS,
    async (backend, { home_dir, process }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      getProcessByName(program, process);
      if (!offersRelaunchNode(program)) {
        throw new Refusal("Only a node of a resident program without a Supervisor is relaunched this way.");
      }
      await requireLive(backend, program, "A node is relaunched");
      const { output, exitCode, relaunched } = await backend.relaunchNode(program, process);
      return appendOutput(describeRelaunchOutcome(relaunched, exitCode, isDurable(program)), exitCode === 0 ? "" : output, OUTPUT_LINES);
    }
  ),

  makeTool(
    "list_fifos",
    "The FIFOs of a resident program that write_fifo and read_fifo talk to: its external inputs, and its business outputs with no connection. The FIFOs of a node of an array or a generator, which differ by task, are not listed, and write_fifo and read_fifo cannot reach them.",
    { home_dir: schemas.homeDir },
    READS,
    async (backend, { home_dir }) => {
      const program = await loadProgram(backend, home_dir);
      requireResident(program, "Talking to FIFOs");
      const { inputs, outputs } = listTalkCandidates(program);
      const line = (candidate: TalkCandidate) => `  ${candidate.processName} ${candidate.option.label}`;
      return [
        inputs.length > 0 ? "Inputs (write_fifo):" : "Inputs: none",
        ...inputs.map(line),
        outputs.length > 0 ? "Outputs (read_fifo):" : "Outputs: none",
        ...outputs.map(line),
      ].join("\n");
    }
  ),

  makeTool(
    "write_fifo",
    "Writes one message into an external input of a live resident program, which the backend wraps in a DATA envelope.",
    {
      home_dir: schemas.homeDir,
      process: schemas.processName,
      option: schemas.optionLabel,
      message: z.string().describe("In json mode, any JSON value, strict: NaN, Infinity and a number too large for a float (1e999) are refused; in text mode, the text sent as a string."),
      mode: z.enum(["json", "text"]).optional().describe("json by default."),
    },
    EDITS,
    async (backend, { home_dir, process, option, message, mode }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      requireResident(program, "Talking to FIFOs");
      const input = findTalkCandidate(listTalkCandidates(program).inputs, process, option, "an external input");
      const result = await backend.writeResidentFifo(program, { processName: process, optionLabel: input.option.label }, message, mode ?? "json");
      if (!result.ok) {
        throw new Refusal(result.error ?? "The message was not written.");
      }
      return `Written to ${process} ${option}.`;
    }
  ),

  makeTool(
    "read_fifo",
    "Reads the next message from a business output with no connection of a live resident program, which takes it from the channel.",
    { home_dir: schemas.homeDir, process: schemas.processName, option: schemas.optionLabel },
    EDITS,
    async (backend, { home_dir, process, option }) => {
      const program = await loadProgramWithOutputDir(backend, home_dir);
      requireResident(program, "Talking to FIFOs");
      const output = findTalkCandidate(listTalkCandidates(program).outputs, process, option, "a business output with no connection");
      const read = await backend.readResidentFifo(program, { processName: process, optionLabel: output.option.label });
      if (read.error) {
        throw new Refusal(read.error);
      }
      if (read.timedOut) {
        return "Nothing arrived yet: read again.";
      }
      return formatTranscriptEntry({ kind: "read", port: `${process} ${option}`, read });
    }
  ),

];

const filePath = z.string().min(1)
  .describe('A path relative to the home directory of the program, such as "test/greet.bats".');

// Takes entries of the tree of user files and a path; returns the entry at that
// path, at any depth, or undefined.
function findFileEntry(entries: FileEntry[], path: string): FileEntry | undefined {
  for (const entry of entries) {
    if (entry.path === path) {
      return entry;
    }
    const found = findFileEntry(entry.children ?? [], path);
    if (found) {
      return found;
    }
  }
  return undefined;
}

// Takes entries of the tree of user files; returns the number of files under
// them, at any depth.
function countFiles(entries: FileEntry[]): number {
  return entries.reduce((count, entry) => count + (entry.type === "dir" ? countFiles(entry.children ?? []) : 1), 0);
}

// Takes an entry of the tree of user files; returns the note of a read-only
// entry (the topology file or the generated script), or "" for any other.
function describeReadonlyEntry(entry: FileEntry): string {
  if (!entry.readonly) {
    return "";
  }
  return entry.name === "program.yaml" ? " (topology file, read-only)" : " (generated script, read-only)";
}

// Takes entries of the tree of user files and their depth; returns one line per
// file and directory, indented by depth, a directory with a final slash.
function formatFileTreeLines(entries: FileEntry[], depth = 0): string[] {
  return entries.flatMap(entry => [
    `${"  ".repeat(depth)}${entry.name}${entry.type === "dir" ? "/" : ""}${describeReadonlyEntry(entry)}`,
    ...formatFileTreeLines(entry.children ?? [], depth + 1),
  ]);
}

const testTools = [

  makeTool(
    "run_tests",
    "Runs the business tests of the program, the files test/*.bats and test/test_*.py of its home directory, as \"Run tests\" in the Run menu does (debasher_test), after saving the program; a program with conda or docker support gets its environments and images prepared first, as a run would. Refused while a run is in progress.",
    { home_dir: schemas.homeDir, lines },
    EDITS,
    async (backend, { home_dir, lines: count }) => {
      const program = await loadProgram(backend, home_dir);
      const { outcome, output } = await sendSavingFirst(() => backend.runTests(program));
      // The message of the editor names its own menu, where an agent has add_test
      const message = outcome === "noTests" ? "The program has no tests: add_test writes a first one." : TEST_OUTCOME_MESSAGES[outcome];
      return appendOutput(message, output, count ?? OUTPUT_LINES);
    }
  ),

  makeTool(
    "add_test",
    "Writes the test skeleton of a process, as \"Add test\" does, into the test directory: by default test/<process>.bats for a process of a general program and test/test_<process>.py for a node, or file_name. In a durable program the skeleton also restarts the node and, for a node with an input, checks a replay with check_replay, which checks, for the messages it feeds, that process_data is deterministic and the node state complete (both runs in one process); a node of a non-durable program gets neither test, since the harness refuses restart and check_replay for it. Fill in its TODOs, then remove the line that makes each test fail. Refused when the file exists.",
    {
      home_dir: schemas.homeDir,
      process: schemas.processName,
      file_name: z.string().min(1).optional()
        .describe("The name of the file in the test directory: <name>.bats in a general program, test_<name>.py in a resident one."),
    },
    EDITS,
    async (backend, { home_dir, process: name, file_name }) => {
      const program = await loadProgram(backend, home_dir);
      const process = getProcessByName(program, name);
      if (!offersAddTest(program, process)) {
        throw new Refusal(`${name} is a ${process.nodeKind}: the node harness builds only an FBPProcess or a DirectoryWatcher.`);
      }
      const fileName = file_name ?? getDefaultTestFileName(program, process);
      const problem = findTestFileNameProblem(program, fileName);
      if (problem) {
        throw new Refusal(problem);
      }
      const path = getTestFilePath(fileName);
      if ((await backend.getFileContent(home_dir, path)).kind !== "missing") {
        throw new Refusal(`${path} exists: read it with read_program_file, or give another file_name.`);
      }
      const content = buildTestSkeleton(program, process);
      await backend.writeFileContent(home_dir, program.name, path, content, true);
      return `Wrote ${path}:\n${content}`;
    }
  ),

];

// The user files of the home directory, as the program files panel manages
// them (see "Reserved names and user files" in doc/design_doc_webui.md).
const userFileTools = [

  makeTool(
    "list_program_files",
    "Lists the files of the home directory of the program: the topology file program.yaml and the files of its processes (the first read-only, the others holding the code of each process), the generated script, and the user files, such as its tests and the data they read, a script that a process runs, or the Python description that debasher_build built the program from; the files that DeBasher manages (.debasher/ and the engine's) are not shown.",
    { home_dir: schemas.homeDir },
    READS,
    async (backend, { home_dir }) => {
      const program = await loadProgram(backend, home_dir);
      const entries = await backend.getFileTree(home_dir, program.name);
      return entries.length > 0 ? formatFileTreeLines(entries).join("\n") : "The home directory has no user files.";
    }
  ),

  makeTool(
    "read_program_file",
    "Reads a file of the home directory of the program: a user file, the file of a process, program.yaml or the generated script. Of a file of more than 10,000 lines only the first 10,000 are read, and the answer says so first: never write that text back with write_program_file, which would lose the rest of the file. The same goes for a file with bytes that are not UTF-8. The text keeps the line ends of the file, so give the same ones when you write it.",
    { home_dir: schemas.homeDir, path: filePath },
    READS,
    async (backend, { home_dir, path }) => {
      const file = await backend.getFileContent(home_dir, path);
      if (file.kind === "missing") {
        throw new Refusal(`${path} does not exist.`);
      }
      if (file.kind === "binary") {
        return `${path} is a binary file.`;
      }
      if (file.truncated) {
        return `Only the first 10,000 lines of ${path}, which has more. Do not write this text back with write_program_file: the rest of the file would be lost. To read the rest or to change the file, work on the file itself in the home directory, with a file editor or a shell.\n\n${file.content}`;
      }
      if (file.replaced) {
        return (
          `${path} has bytes that are not UTF-8, shown here as \uFFFD. Do not write this text back with write_program_file, which ` +
          `would lose them: change the file itself in the home directory, with a tool that keeps its encoding.\n\n${file.content}`
        );
      }
      return file.content;
    }
  ),

  makeTool(
    "write_program_file",
    "Creates or replaces a file of the home directory of the program, with the directories above it: a user file, such as a test, the data it reads or a script that a process runs, or the file of a process, which changes its code as update_process does and, like it, is refused while a run or a validation is in progress. The generated script, the topology file program.yaml and the files that DeBasher manages are refused.",
    { home_dir: schemas.homeDir, path: filePath, content: z.string().describe("The whole content of the file. Never the text of a file that read_program_file read only in part, or said to be not UTF-8: part of the file would be lost.") },
    EDITS,
    async (backend, { home_dir, path, content }) => {
      const program = await loadProgram(backend, home_dir);
      await backend.writeFileContent(home_dir, program.name, path, content, true);
      return `Wrote ${path}.`;
    }
  ),

  makeTool(
    "delete_program_file",
    "Deletes a user file of the home directory of the program, or a directory with everything in it, hidden files such as .git included, which list_program_files does not show. It cannot be undone, so it needs confirm. The generated script, the topology file and the files that DeBasher manages are refused; a file that program.yaml names (the code of a process, its tasks or method files) is not to be deleted here, since the program could not be loaded without it: remove the process with remove_process instead. While a run or a validation is in progress, a file that program.yaml names, or a directory that holds one, is refused; other files are not.",
    { home_dir: schemas.homeDir, path: filePath, confirm },
    DELETES,
    async (backend, { home_dir, path, confirm: confirmed }) => {
      const program = await loadProgram(backend, home_dir);
      if (!confirmed) {
        const entry = findFileEntry(await backend.getFileTree(home_dir, program.name), path);
        if (!entry) {
          throw new Refusal(`${path} does not exist.`);
        }
        // A link to a directory, listed with no children, goes alone
        const what = entry.type === "dir" && entry.children !== null
          ? `the directory ${path} and the ${countFiles(entry.children ?? [])} files in it, and any hidden files, such as .git, which are not listed`
          : path;
        throw new Refusal(`This deletes ${what}, which cannot be undone: call again with confirm.`);
      }
      await backend.deleteEntry(home_dir, program.name, path);
      return `Deleted ${path}.`;
    }
  ),

  makeTool(
    "move_program_file",
    "Renames or moves a user file or directory of the home directory of the program, creating the directories above the new path. Refused when the new path exists, so nothing is overwritten; the generated script and the topology file are refused too, and a file that program.yaml names (the code of a process, its tasks or method files) is not to be moved here, since the program could not be loaded without it: rename it in program.yaml as well, or leave it. While a run or a validation is in progress, a file that program.yaml names, or a directory that holds one, is refused; other files are not.",
    { home_dir: schemas.homeDir, path: filePath, new_path: filePath.describe("The new path, relative to the home directory.") },
    EDITS,
    async (backend, { home_dir, path, new_path }) => {
      const program = await loadProgram(backend, home_dir);
      await backend.moveEntry(home_dir, program.name, path, new_path);
      return `Moved ${path} to ${new_path}.`;
    }
  ),

];

export const TOOLS: Tool[] = [
  ...readingTools,
  ...libraryTools,
  ...editingTools,
  ...runningTools,
  ...residentTools,
  ...testTools,
  ...userFileTools,
];
