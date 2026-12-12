import type { ComputationalSpecs, OptionsHandler, ProgramProcess } from "./process";
import type { OptionValueSource, ProgramOption } from "./option";
import { createOption, getCommandLineOptions, getOptionValueSource } from "./option";
import type { Program } from "./program";

// The node kinds of a resident program: the classes of the engine's runtime
// library with the same names (see doc/design_doc_resident.md). A program
// has at most one Supervisor.
export type NodeKind =
  | "FBPProcess"
  | "ProgramLauncher"
  | "DirectoryWatcher"
  | "Supervisor";

export const NODE_KINDS: { value: NodeKind; label: string; description: string }[] = [
  {
    value: "FBPProcess",
    label: "FBPProcess",
    description: "A business node: its code processes what arrives on its ports.",
  },
  {
    value: "ProgramLauncher",
    label: "ProgramLauncher",
    description: "Launches a general program for every request it receives.",
  },
  {
    value: "DirectoryWatcher",
    label: "DirectoryWatcher",
    description: "Brings in the files that arrive in a directory.",
  },
  {
    value: "Supervisor",
    label: "Supervisor",
    description:
      "Watches the other nodes and relaunches those that go down. Script " +
      "generation writes all of its code and options.",
  },
];

// The labels of the options that the classes of the runtime library look
// for by name: _WATCH_DIR_OPTION and REQUESTS_PORT of DirectoryWatcher, and
// DONE_PORT, _PFILE_OPTION, _PROCESS_OPTION and _RUNS_ROOT_OPTION of
// ProgramLauncher (a test keeps them in step with
// engine/debasher_runtime_watcher.py and debasher_runtime_launcher.py).
export const WATCH_DIR_OPTION_LABEL = "-watchdir";
export const REQUESTS_PORT_LABEL = "-outrequests";
export const DONE_PORT_LABEL = "-outdone";
export const PFILE_OPTION_LABEL = "-pfile";
export const PROCESS_OPTION_LABEL = "-process";
export const RUNS_ROOT_OPTION_LABEL = "-runsdir";

// Takes a node kind; returns the labels of the inputs that its class reads
// by name and takes its value from: a connection into one would give the
// class the path of a FIFO in place of that value.
export function listOptionsReadByName(kind: NodeKind | null | undefined): string[] {
  switch (kind) {
    case "DirectoryWatcher":
      return [WATCH_DIR_OPTION_LABEL];
    case "ProgramLauncher":
      return [PFILE_OPTION_LABEL, PROCESS_OPTION_LABEL, RUNS_ROOT_OPTION_LABEL];
    default:
      return [];
  }
}

// What the head of a canvas node says of the option that the class of its
// node kind takes its target from: the general program of a ProgramLauncher,
// the directory of a DirectoryWatcher.
const NODE_TARGETS: Partial<Record<NodeKind, { label: string; what: string; none: string }>> = {
  ProgramLauncher: { label: PFILE_OPTION_LABEL, what: "General program", none: "no general program" },
  DirectoryWatcher: { label: WATCH_DIR_OPTION_LABEL, what: "Watched directory", none: "no directory to watch" },
};

/**
 * Takes a process of a resident program and the program options; returns,
 * for a ProgramLauncher or a DirectoryWatcher, what the head of its canvas
 * node says of its target: the base name of the value of -pfile or
 * -watchdir, with the whole value as its title, or that it has none, which
 * `missing` marks; null for another node kind.
 */
export function describeNodeTarget(
  process: ProgramProcess,
  programOptions: Record<string, string>
): { text: string; title: string; missing: boolean } | null {
  const target = process.nodeKind ? NODE_TARGETS[process.nodeKind] : undefined;
  if (!target) {
    return null;
  }
  const option = process.options.find(candidate => candidate.label === target.label);
  // An option of the command line takes the value that the next launch
  // gives it, the program option, never that of the .opts of a run, which
  // "Show options" shows
  const fromCommandLine = option?.commandLine ?? false;
  const value = ((fromCommandLine ? programOptions[target.label] : option?.value) ?? "").trim();
  // Without it, the node stops at its start, or watches nothing
  if (!value) {
    const where = fromCommandLine ? "the program options give it no value" : `${target.label} has no value`;
    return { text: target.none, title: `${where}: give it the ${target.what.toLowerCase()}`, missing: true };
  }
  const source = fromCommandLine ? " (a program option)" : "";
  return {
    text: value.replace(/\/+$/, "").split("/").pop() || value,
    title: `${target.what}${source}: ${value}`,
    missing: false,
  };
}

// The input of a new ProgramLauncher. The class takes a request from any
// input, so this label is only the one that a new node starts with.
export const LAUNCHER_REQUESTS_LABEL = "-requests";

/**
 * Takes a node kind and a maker of ids; returns the options that a new node of
 * that kind starts with: those that the class of a DirectoryWatcher or a
 * ProgramLauncher relies on, without which the node runs but does nothing
 * useful, and none for the other kinds. A node that a module of the preamble
 * defines comes with its own instead.
 */
export function makeStandardNodeOptions(kind: NodeKind, newId: () => string): ProgramOption[] {
  switch (kind) {
    case "DirectoryWatcher":
      return [
        createOption(newId(), WATCH_DIR_OPTION_LABEL, {
          commandLine: true,
          mandatory: true,
          description: "directory to watch, given on the command line",
        }),
        createOption(newId(), REQUESTS_PORT_LABEL, {
          channel: "fifo",
          value: "requests",
          description: "one request for each complete file",
        }),
      ];
    case "ProgramLauncher":
      return [
        createOption(newId(), PFILE_OPTION_LABEL, {
          description: "general program to launch: a path relative to the directory of this program or to DEBASHER_MOD_DIR",
        }),
        createOption(newId(), LAUNCHER_REQUESTS_LABEL, {
          description: "requests, one batch run each",
        }),
        createOption(newId(), DONE_PORT_LABEL, {
          channel: "fifo",
          value: "done",
          description: "a message for each batch run that ends",
        }),
      ];
    case "FBPProcess":
    case "Supervisor":
      return [];
  }
}

/**
 * The code of a node, in parts that script generation assembles into the
 * Python heredoc of its process, each kept without the indentation that all
 * its lines share. A hook with an empty body is not written.
 */
export interface NodeCode {

  preamble: string;

  classBody: string;

  processData: string;

  captureNodeState: string;

  restoreNodeState: string;

  initializeRuntime: string;

  observe: string;

}

export type NodeHookPart = Exclude<keyof NodeCode, "preamble" | "classBody">;

// The hooks of a node, in the order script generation writes them, each
// with its fixed signature.
export const NODE_HOOKS: { part: NodeHookPart; name: string; signature: string }[] = [
  { part: "processData", name: "process_data", signature: "def process_data(self, port_name, packet):" },
  { part: "captureNodeState", name: "capture_node_state", signature: "def capture_node_state(self):" },
  { part: "restoreNodeState", name: "restore_node_state", signature: "def restore_node_state(self, node_state):" },
  { part: "initializeRuntime", name: "initialize_runtime", signature: "def initialize_runtime(self):" },
  { part: "observe", name: "observe", signature: "def observe(self):" },
];

// The parts of the code of a node, in the order script generation writes
// them, with the names that the node code editor and the code prompt of a
// node give them.
export const NODE_CODE_PARTS: { part: keyof NodeCode; label: string }[] = [
  { part: "preamble", label: "Node preamble" },
  { part: "classBody", label: "Class body" },
  ...NODE_HOOKS.map(({ part, name }) => ({ part, label: name })),
];

// Takes nothing; returns the code of a node with every part empty.
export function makeEmptyNodeCode(): NodeCode {
  return {
    preamble: "",
    classBody: "",
    processData: "",
    captureNodeState: "",
    restoreNodeState: "",
    initializeRuntime: "",
    observe: "",
  };
}

/**
 * Takes a node kind, a hook and whether the program is durable; returns true
 * when a node of that kind has to give a body for the hook: an FBPProcess the
 * first four hooks (two in a non-durable program), and observe only if it
 * watches something outside the program. A ProgramLauncher and a
 * DirectoryWatcher implement every hook, so a body given for them overrides
 * that of their class.
 */
export function isRequiredHook(kind: NodeKind, part: NodeHookPart, durable = true): boolean {
  if (kind !== "FBPProcess" || part === "observe") {
    return false;
  }
  // A non-durable program never calls the hooks of the state (see "The
  // non-durable mode" in doc/design_doc_resident.md)
  return durable || (part !== "captureNodeState" && part !== "restoreNodeState");
}

/**
 * Takes a node kind, a hook and whether the program is durable; returns the
 * note that the node code editor shows under the hook: "required", why an
 * FBPProcess may leave it empty, or, for a class that implements every
 * hook, that a body replaces that of the class.
 */
export function describeHookNote(kind: NodeKind, part: NodeHookPart, durable: boolean): string {
  if (isRequiredHook(kind, part, durable)) {
    return "required";
  }
  if (kind === "FBPProcess") {
    // A hook of an FBPProcess that is not required: observe, or one of the
    // hooks of the state in a non-durable program
    return part === "observe" ? "only to observe the outside world" : "never called in a non-durable program";
  }
  return `overrides that of ${kind}`;
}

// Takes a node kind; returns true when its class implements every hook, so
// that a node inherits them, and a body given for one replaces that of the
// class.
export function inheritsHooks(kind: NodeKind): boolean {
  return kind === "ProgramLauncher" || kind === "DirectoryWatcher";
}

// Takes the signature of a hook; returns the call that runs the inherited
// hook from a body that replaces it: super().process_data(port_name, packet).
export function formatSuperCall(signature: string): string {
  const match = /^def (\w+)\(self(?:, )?([^)]*)\):$/.exec(signature);
  return match ? `super().${match[1]}(${match[2]})` : "";
}

/**
 * Takes a node kind, the name and signature of a hook it inherits and whether
 * the node gives a body for it; returns what the node code editor says of the
 * hook: empty, the node runs the one of its class; with a body, the body
 * replaces it.
 */
export function describeInheritedHook(kind: NodeKind, name: string, signature: string, hasBody: boolean): string {
  const call = formatSuperCall(signature);
  return hasBody
    ? `This body replaces ${name} of ${kind}, shown below: call ${call} in it to keep what that one does.`
    : `Empty: the node runs ${name} of ${kind}, shown below. A body here replaces it: call ${call} in it to keep what that one does.`;
}

// The classes of the runtime library, which the class of a node may not
// hide, and the Python builtins whose names a class named in CamelCase can
// take (those that start with a capital letter): the engine refuses a node
// whose class hides either (see check_class_name in
// engine/debasher_node_source.py). The list is kept by hand, with the
// builtins of every Python that the engine may run on; a test of the API
// names the builtin that the Python running it has and the list lacks.
const RUNTIME_CLASSES = ["FBPProcess", "Supervisor", "ProgramLauncher", "DirectoryWatcher"];

const CAPITALIZED_PYTHON_BUILTINS = [
  "ArithmeticError", "AssertionError", "AttributeError", "BaseException",
  "BaseExceptionGroup", "BlockingIOError", "BrokenPipeError", "BufferError",
  "BytesWarning", "ChildProcessError", "ConnectionAbortedError",
  "ConnectionError", "ConnectionRefusedError", "ConnectionResetError",
  "DeprecationWarning", "EOFError", "Ellipsis", "EncodingWarning",
  "EnvironmentError", "Exception", "ExceptionGroup", "False",
  "FileExistsError", "FileNotFoundError", "FloatingPointError",
  "FutureWarning", "GeneratorExit", "IOError", "ImportCycleError", "ImportError",
  "ImportWarning", "IndentationError", "IndexError", "InterruptedError",
  "IsADirectoryError", "KeyError", "KeyboardInterrupt", "LookupError",
  "MemoryError", "ModuleNotFoundError", "NameError", "None",
  "NotADirectoryError", "NotImplemented", "NotImplementedError", "OSError",
  "OverflowError", "PendingDeprecationWarning", "PermissionError",
  "ProcessLookupError", "PythonFinalizationError", "RecursionError",
  "ReferenceError", "ResourceWarning", "RuntimeError", "RuntimeWarning",
  "StopAsyncIteration", "StopIteration", "SyntaxError", "SyntaxWarning",
  "SystemError", "SystemExit", "TabError", "TimeoutError", "True",
  "TypeError", "UnboundLocalError", "UnicodeDecodeError",
  "UnicodeEncodeError", "UnicodeError", "UnicodeTranslateError",
  "UnicodeWarning", "UserWarning", "ValueError", "Warning",
  "ZeroDivisionError",
];

/**
 * Takes the name of a process; returns the name of the class of its node, in
 * CamelCase, as the engine requires ("org.ns.count_words" gives
 * "OrgNsCountWords").
 */
export function getNodeClassName(processName: string): string {
  // Every part between dots and underscores, its first letter in upper case
  return processName
    .replace(/\./g, "_")
    .split("_")
    .filter(part => part.length > 0)
    .map(part => part.charAt(0).toUpperCase() + part.slice(1))
    .join("");
}

/**
 * Takes a name for a process of a resident program; returns why the process
 * cannot take it (its class would hide a class of the runtime library or a
 * Python builtin), or null if it can.
 */
export function findNodeNameProblem(processName: string): string | null {
  const className = getNodeClassName(processName);
  if (RUNTIME_CLASSES.includes(className)) {
    return (
      `The class of this node would be named ${className}, which is a class ` +
      "of the runtime library that it would hide."
    );
  }
  if (CAPITALIZED_PYTHON_BUILTINS.includes(className)) {
    return (
      `The class of this node would be named ${className}, which is a ` +
      "Python builtin that it would hide."
    );
  }
  return null;
}

// The labels of the options of the Supervisor wiring on a node, which
// script generation writes and no option of the user may take.
export const RESERVED_NODE_OPTION_LABELS = ["-outhb", "-control"];

// Returns true when `label` is a label of the Supervisor wiring on a node.
export function isReservedNodeOptionLabel(label: string): boolean {
  return RESERVED_NODE_OPTION_LABELS.includes(label.trim());
}

// Returns true when `option` is a business output: an output with option
// channel "fifo" and no fifo tag, the one source of a connection in a
// resident program.
export function isBusinessOutput(option: ProgramOption): boolean {
  return option.direction === "output" && option.channel === "fifo" && !option.fifoTag;
}

/**
 * Takes an option of a node and the node kind; returns true when the option
 * is an input that a connection can reach in a resident program, to become a
 * business input: one with option channel "none", not a flag, whose value
 * comes from no command line option and no process specification, and that
 * the class of the node does not read by name (see listOptionsReadByName).
 * An external input takes no connection.
 */
export function isBusinessInputCandidate(option: ProgramOption, kind: NodeKind | null | undefined): boolean {
  return (
    option.direction === "input" &&
    option.channel === "none" &&
    option.dataType !== "None" &&
    !option.commandLine &&
    !option.fromProcessSpec &&
    !listOptionsReadByName(kind).includes(option.label)
  );
}

/**
 * The sorts of the options of a node, as the canvas draws them: a business
 * output, an input that a connection can reach (a business input once
 * connected), an external input, or a configuration option, which no
 * connection feeds.
 */
export type NodeOptionRole =
  | "businessOutput"
  | "businessInput"
  | "externalInput"
  | "configuration";

// Takes an option of a node and the node kind; returns the sort that the
// option can have, whatever its connections, as the canvas draws it: an
// input that a connection can reach is "businessInput", connected or not.
export function getPotentialNodeOptionRole(option: ProgramOption, kind: NodeKind | null | undefined): NodeOptionRole {
  if (isBusinessOutput(option)) {
    return "businessOutput";
  }
  if (isBusinessInputCandidate(option, kind)) {
    return "businessInput";
  }
  if (option.direction === "input" && option.channel === "fifo" && option.fifoTag === "external") {
    return "externalInput";
  }
  return "configuration";
}

// Takes a resident program, one of its nodes and one of its options;
// returns the sort of the option in the program: as
// getPotentialNodeOptionRole, but an input that a connection could reach
// and none does is "configuration".
export function getNodeOptionRole(program: Program, process: ProgramProcess, option: ProgramOption): NodeOptionRole {
  const role = getPotentialNodeOptionRole(option, process.nodeKind);
  // Without a connection its value is that of a configuration option. The
  // Supervisor wiring is not in the program model, so no edge stands for it
  if (
    role === "businessInput" &&
    !program.edges.some(edge => edge.targetProcessId === process.id && edge.targetOptionId === option.id)
  ) {
    return "configuration";
  }
  return role;
}

/**
 * Takes a process of a resident program; returns true when its node observes
 * the world outside the program: an FBPProcess with a body for observe, and
 * every ProgramLauncher and DirectoryWatcher, whose classes implement it.
 */
export function observesOutside(process: ProgramProcess): boolean {
  switch (process.nodeKind) {
    case "FBPProcess":
      return (process.nodeCode?.observe.trim() ?? "") !== "";
    case "ProgramLauncher":
    case "DirectoryWatcher":
      return true;
    default:
      return false;
  }
}

// Takes a configuration option of a node; returns where its value comes
// from, as the canvas tags its hollow handle: see getOptionValueSource, and
// "fixed" for any other value that the module gives (an output with option
// channel "none", or an input that the class of the node reads by name).
export function getConfigurationSource(option: ProgramOption): OptionValueSource | "fixed" {
  return getOptionValueSource(option) ?? "fixed";
}

// The flag of the Supervisor, a command line option, with which a run tells
// it not to hold the business channels. Script generation writes it, and
// the program model does not hold it, but the canvas draws it as an option
// of the Supervisor, as it draws the others.
export const NO_HOLD_FIFOS_LABEL = "-no-hold-fifos";

// Takes nothing; returns the flag -no-hold-fifos of the Supervisor as an
// option, to draw it or offer it.
export function makeNoHoldFifosOption(): ProgramOption {
  return createOption("supervisor:no-hold-fifos", NO_HOLD_FIFOS_LABEL, {
    dataType: "None",
    description: "do not hold the FIFOs of the business channels",
    commandLine: true,
  });
}

// The computational specifications that each node kind reads, besides
// cpus, mem and time.
type ResidentSpecField = Exclude<keyof ComputationalSpecs, "cpus" | "mem" | "time">;

// The specifications of a ProgramLauncher that are yes or no: whether its
// batch runs are prepared with conda or docker support (debasher_exec
// --conda-support, --docker-support), read by the engine as yes or no.
export const YES_OR_NO_SPEC_FIELDS: ResidentSpecField[] = ["batch_conda_support", "batch_docker_support"];

const NODE_SPEC_FIELDS: ResidentSpecField[] = [
  "input_log_max_mb",
  "out_backlog_max_mb",
  "out_backlog_fail_mb",
  "gil_switch_interval_ms",
  "inbound_queue_max_mb",
  "startup_timeout_s",
];

export const RESIDENT_SPEC_FIELDS: Record<NodeKind, ResidentSpecField[]> = {
  FBPProcess: NODE_SPEC_FIELDS,
  DirectoryWatcher: NODE_SPEC_FIELDS,
  ProgramLauncher: [...NODE_SPEC_FIELDS, "max_concurrent_runs", "batch_sched", "batch_conda_support", "batch_docker_support"],
  Supervisor: ["heartbeat_timeout_s", "startup_timeout_s"],
};

export const RESIDENT_SPEC_LABELS: Record<ResidentSpecField, string> = {
  input_log_max_mb: "Input log cap (MiB)",
  out_backlog_max_mb: "Outbound backlog in a checkpoint, at most (MiB)",
  out_backlog_fail_mb: "Outbound backlog that stops the node (MiB)",
  gil_switch_interval_ms: "GIL switch interval (ms)",
  inbound_queue_max_mb: "Inbound queue bound of a non-durable node (MiB)",
  startup_timeout_s: "Startup deadline (s)",
  max_concurrent_runs: "Batch runs at a time",
  batch_sched: "Scheduler of the batch runs",
  batch_conda_support: "Conda support of the batch runs",
  batch_docker_support: "Docker support of the batch runs",
  heartbeat_timeout_s: "Heartbeat timeout (s)",
};

// Returns true when one of `processes` is a Supervisor.
export function hasSupervisor(processes: ProgramProcess[]): boolean {
  return processes.some(process => process.nodeKind === "Supervisor");
}

/**
 * Takes a program; returns the command line options that "Set program
 * options" offers: those of the processes and, in a resident program with a
 * Supervisor, its flag -no-hold-fifos, which the program model does not hold,
 * so that each run can choose whether the Supervisor holds the business
 * channels.
 */
export function listProgramCommandLineOptions(
  program: Pick<Program, "programType" | "processes">
): ProgramOption[] {

  const options = getCommandLineOptions(program.processes);

  return program.programType === "resident" && hasSupervisor(program.processes)
    ? [...options, makeNoHoldFifosOption()]
    : options;

}

/**
 * A node that a module of the preamble defines, suggested by the dialog that
 * names a new process of a resident program: its node kind, shown before it
 * is chosen.
 */
export interface SuggestedNode {

  name: string;

  nodeKind: NodeKind;

}

/**
 * What a node of a module brings to the resident program it is added to,
 * read by the rules of import: its description, node kind, code and
 * options, without the Supervisor wiring, which script generation derives
 * again, nor its connections, which belong to the program it came from.
 */
export interface NodeInfo {

  description: string;

  nodeKind: NodeKind;

  nodeCode: NodeCode;

  options: ProgramOption[];

  optionsHandler: OptionsHandler;

}
