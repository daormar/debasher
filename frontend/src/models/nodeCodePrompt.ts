import { describeFanoutCount } from "./connections";
import type { ProgramOption } from "./option";
import { getFanoutBaseLabel, isFanoutOption, stripLeadingDashes } from "./option";
import type { ProgramProcess } from "./process";
import type { Program } from "./program";
import type { NodeCode, NodeHookPart, NodeKind } from "./node";
import {
  DONE_PORT_LABEL,
  NODE_CODE_PARTS,
  NODE_HOOKS,
  PFILE_OPTION_LABEL,
  PROCESS_OPTION_LABEL,
  REQUESTS_PORT_LABEL,
  RUNS_ROOT_OPTION_LABEL,
  WATCH_DIR_OPTION_LABEL,
  inheritsHooks,
  isRequiredHook,
  getNodeClassName,
  getNodeOptionRole,
  formatSuperCall,
} from "./node";
import {
  ASK_BEFORE_GUESSING,
  COMMENT_SECTION_TITLE,
  NO_REDUNDANT_COMMENTS,
  formatDescriptionItem,
  findEdgeEnd,
  joinPromptSections,
  makeFence,
} from "./codePrompt";

// What the code prompt of a node takes from the runtime library, which the
// backend reads from the library itself: the reference of what the code of
// the node uses (empty, with the reason, when it could not be read), and
// the code of each hook that the node inherits from its class (with the
// reason, when it could not be read).
export interface NodeLibrary {
  reference: string;
  referenceError: string | null;
  inherited: Partial<Record<NodeHookPart, string>>;
  inheritedError?: string | null;
}

// Returns true when a node of `kind` has a code prompt: every node kind but
// the Supervisor.
export function offersNodeCodePrompt(kind: NodeKind): boolean {
  // Script generation writes all the code of a Supervisor
  return kind !== "Supervisor";
}

// Takes a resident program, one of its nodes, the draft of every part of its
// code, the code request and what was read from the runtime library; returns
// the code prompt of the node, as that of a process (see buildCodePrompt) for
// code in parts.
export function buildNodeCodePrompt(
  program: Program,
  process: ProgramProcess,
  draft: NodeCode,
  request: string,
  library: NodeLibrary,
): string {
  const kind: NodeKind = process.nodeKind ?? "FBPProcess";
  // The durability mode of the program decides what a crash does to the node
  // and which rules its hooks keep (see "The non-durable mode" in
  // doc/design_doc_resident.md)
  const durable = program.durability !== "non-durable";

  const sections = [
    [
      `# Write the code of the DeBasher node \`${process.name}\``,
      "",
      durable
        ? "DeBasher runs resident programs: long-lived Python nodes that exchange JSON messages through FIFOs, keep a node state, and recover from a crash with a checkpoint of that state and a replay of the messages received since. Write the code of the node described below."
        : "DeBasher runs resident programs: long-lived Python nodes that exchange JSON messages through FIFOs and keep a node state. This program is non-durable: its nodes keep no checkpoint and no input log, so a node that crashes or stops starts again with its initial state, and nothing is replayed. Write the code of the node described below.",
    ],
    buildRulesSection(process, kind, durable),
    buildLibrarySection(library),
    ["## The program", "", `- Name: \`${program.name}\``, ...formatDescriptionItem(program.description)],
    buildNodeSection(process, kind),
    buildPortsSection(program, process),
    buildCodeSection(kind, draft, library, durable),
    [
      "## What the code has to do",
      "",
      request.trim() === ""
        ? "Write the code that the description of the node asks for."
        : request.trim(),
    ],
    buildCommentSection(durable),
    buildReturnSection(),
  ];

  return joinPromptSections(sections);
}

// Takes a node, its node kind and whether the program is durable; returns
// the section on how the code of the node is put together, with the rules of
// a crash and of the node state.
function buildRulesSection(process: ProgramProcess, kind: NodeKind, durable: boolean): string[] {
  const className = getNodeClassName(process.name);
  const signatures = NODE_HOOKS.map(h => `\`${h.signature}\``).join(", ");
  const crashRule = durable
    ? "- An exception that a hook raises ends the node with an error, with its traceback in the scheduler output. A Supervisor relaunches it, and without one it stays down until it is relaunched by hand. The relaunch replays the messages since the latest checkpoint, so a message on which `process_data` raises makes it raise again at every relaunch, until the Supervisor gives up on the node and stops the program: drop a message that the node cannot use, with `self.log.warning()`, rather than raise. Raise in `observe` only for a failure that a relaunch mends, such as a stalled connection."
    : "- An exception that a hook raises ends the node with an error, with its traceback in the scheduler output. A Supervisor relaunches it with its initial state, and without one it stays down until it is relaunched by hand. What the node had received is not replayed, so a message that made `process_data` raise is gone with the state: still drop a message that the node cannot use, with `self.log.warning()`, rather than raise, since a raise loses the whole state of the node. Raise in `observe` only for a failure that a relaunch mends, such as a stalled connection.";
  const stateRule = durable
    ? "- A replay (at a relaunch after a crash, or at a launch over an output directory with state) runs `process_data` again on the messages since the latest checkpoint, so it is deterministic (no clock, random numbers, iteration over a `set` in its own order, or reads from outside that are not in the node state or the messages), and the node state holds everything that later messages depend on. A node test checks both with `check_replay` of the node harness, for the messages it feeds; both of its runs are in one process, so it does not see an order that changes only between processes, such as that of a `set` of strings."
    : "- Nothing is replayed in a non-durable program, so `process_data` may use the clock, random numbers or reads from outside, and the node state is whatever the node keeps in memory: it is lost at a crash or a stop, and `capture_node_state` and `restore_node_state` are never called. What has to outlive the node goes into a file of its output directory (`DEBASHER_PROCESS_OUTDIR`), which the engine keeps across launches and a reset of the program state (`reset_program_state`, or Reset program state in the editor) takes away. After a crash, `observe` brings in again what is still there to observe, so `process_data` may see an observation twice. A node test cannot use `check_replay` or `restart` for this node.";
  const lines = [
    "## How the code is put together",
    "",
    `- The node is a Python class, \`${className}\`, that derives from \`${kind}\` of the runtime library. The module that runs it is assembled from parts, in this order: \`from debasher_runtime_lib import ${kind}\`, the node preamble, \`class ${className}(${kind}):\`, the class body, each hook that has a body under its fixed signature, and \`${className}().run()\`.`,
    "- You write only the parts, each without the indentation of the class: the node preamble, the code before the class (imports, helper functions, constants); the class body (class attributes, the constructor, which calls `super().__init__()` and gives the node state its first value, and helper methods); and the body of each hook, without its `def` line.",
    `- The signatures of the hooks are fixed: ${signatures}. A hook with an empty body is left out of the class.`,
    "- The class never declares the ports of the node: the engine gives them from the options of its process (see the ports and options below).",
    "- Use the methods of the runtime library rather than writing your own: `self.sleep()`, not `time.sleep()`, to set the pace; `observe` with `self.inject()` to bring in what the node sees outside the program, never `process_data`; and `self.set_notice()` for what whoever watches the program should know (a missing configuration file)" +
      (durable
        ? ", set again in `restore_node_state` when it follows from the node state."
        : ", set where the state it follows from is set, since every start of the node begins without a notice."),
    "- A script or another file that comes with the program is found with `os.path.join(os.environ[\"DEBASHER_PROCESS_MODULE_DIR\"], \"<file>\")`, read in the constructor or in a hook, never in the node preamble nor in a class attribute, since the tests load the class before they set the variable. The code has no file of its own (`__file__`).",
    "- What `self.send_data()` and `self.inject()` send is strict JSON: a payload holding NaN or an infinity raises ValueError, so turn a float result that can be one into `None` or a string before sending it.",
    crashRule,
    stateRule,
  ];
  if (kind === "FBPProcess") {
    // The hooks that the node code editor marks as required
    const required = NODE_HOOKS
      .filter(hook => isRequiredHook(kind, hook.part, durable))
      .map(hook => `\`${hook.name}\`${hook.part === "initializeRuntime" ? " (`pass` when it has nothing to open)" : ""}`);
    let rule = `- This node has to give a body to ${formatList(required)}, and to \`observe\` only if it looks at something outside the program, with \`OBSERVE_PORT\` set in the class body.`;
    if (!durable) {
      rule += " Leave `capture_node_state` and `restore_node_state` empty: a non-durable program never calls them.";
    }
    lines.push(rule);
  } else {
    lines.push(`- \`${kind}\` already implements every hook, so this node mostly sets class attributes. A hook with an empty body runs the one of \`${kind}\` (shown with the code below); a body replaces it, and can call the inherited one, such as \`${formatSuperCall(NODE_HOOKS[0].signature)}\`, to keep what it does.`);
  }
  return lines;
}

// Takes words; returns them as an English list: "a", "a and b", "a, b and c".
function formatList(words: string[]): string {
  return words.length <= 1 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}

// Takes what was read from the runtime library; returns the section with
// the node reference, or that it could not be read.
function buildLibrarySection(library: NodeLibrary): string[] {
  const header = ["## The runtime library", ""];
  if (library.reference.trim() === "") {
    return [...header, `The reference of the runtime library could not be read${library.referenceError ? ` (${library.referenceError})` : ""}. Follow the rules above.`];
  }
  return [
    ...header,
    "What the code of the node uses of its classes, from their own documentation:",
    "",
    library.reference.trim(),
  ];
}

// Takes a node and its node kind; returns the section that describes the
// node.
function buildNodeSection(process: ProgramProcess, kind: NodeKind): string[] {
  const lines = [
    "## The node",
    "",
    `- Name: \`${process.name}\` (class \`${getNodeClassName(process.name)}\`)`,
    `- Node kind: \`${kind}\``,
    ...formatDescriptionItem(process.description),
  ];
  const mode = process.optionsHandler.mode;
  if (mode !== "standard") {
    lines.push(`- Tasks: the node runs as several tasks (options handler mode \`${mode}\`), each a node of its own with the options of that task.`);
  }
  return lines;
}

// Takes a program and one of its nodes; returns the section that describes
// each option of the node by its sort.
function buildPortsSection(program: Program, process: ProgramProcess): string[] {
  if (process.options.length === 0) {
    return ["## The ports and options", "", "The node has no options."];
  }
  return [
    "## The ports and options",
    "",
    ...process.options.flatMap(option => formatOptionLines(program, process, option)),
  ];
}

// Takes a program, one of its nodes and one of its options; returns the
// list item of the option, with its sort, its facts and its notes.
function formatOptionLines(program: Program, process: ProgramProcess, option: ProgramOption): string[] {
  const name = stripLeadingDashes(option.label);
  const incoming = program.edges.filter(e => e.targetProcessId === process.id && e.targetOptionId === option.id);
  const outgoing = program.edges.filter(e => e.sourceProcessId === process.id && e.sourceOptionId === option.id);
  const role = getNodeOptionRole(program, process, option);

  const notes: string[] = [];
  const description = option.description.trim();
  if (description !== "") {
    notes.push(...description.split("\n"));
  }

  const fanoutFamily = process.optionsHandler.mode === "standard" && isFanoutOption(option.label);
  let heading: string;

  switch (role) {
    case "businessOutput":
      heading = `business output, port \`${name}\``;
      if (classSends(process, option)) {
        notes.push(...describeClassOption(process, option, false));
      } else if (fanoutFamily) {
        const base = stripLeadingDashes(getFanoutBaseLabel(option.label));
        notes.push(`A fanout family: the ports \`${base}0\`, \`${base}1\`, ..., as many as ${describeFanoutCount(program, process, option)}; send on one with \`self.send_data(f"${base}{i}", payload)\`.`);
        if (!option.countSourceOptionId) {
          notes.push(`The node does not receive that number: count the ports of \`self.OUTPUT_PORTS\` named \`${base}<i>\`.`);
        }
      } else {
        notes.push(`Send on it with \`self.send_data("${name}", payload)\`, from \`process_data\` only.`);
      }
      for (const edge of outgoing) {
        const end = findEdgeEnd(program, edge.targetProcessId, edge.targetOptionId, "node");
        if (end) {
          notes.push(`Read by ${end.text}`, ...end.processNote);
        }
        // A launcher drops a request that breaks its format, so the node
        // that writes them is told the format too
        if (program.processes.find(p => p.id === edge.targetProcessId)?.nodeKind === "ProgramLauncher") {
          notes.push(`Each message is a request for a batch run: ${LAUNCHER_REQUEST}.`);
        }
      }
      if (outgoing.length === 0 && !fanoutFamily) {
        notes.push("Nothing in the program reads it: someone outside the program reads it.");
      }
      break;
    case "businessInput":
      heading = `business input, port \`${name}\``;
      notes.push(`What arrives on it reaches \`process_data\` with \`port_name\` \`"${name}"\`.`);
      notes.push(...describeClassOption(process, option, true));
      for (const edge of incoming) {
        const end = findEdgeEnd(program, edge.sourceProcessId, edge.sourceOptionId, "node");
        if (end) {
          notes.push(`Sent by ${end.text}`, ...end.processNote);
          const sender = program.processes.find(p => p.id === edge.sourceProcessId);
          if (sender) {
            notes.push(...describeSentMessages(sender, end.option));
          }
        }
      }
      break;
    case "externalInput":
      heading = `external input, port \`${name}\``;
      notes.push(`Written by someone outside the program; what arrives on it reaches \`process_data\` with \`port_name\` \`"${name}"\`.`);
      notes.push("The reader drops, with a warning in the log, a line that is JSON but not a well-formed `DATA` or `BARRIER` envelope, so `process_data` only receives the payload of a `DATA`: any JSON value that the writer chose, whose shape the code checks itself.");
      break;
    default:
      heading = option.dataType === "None" ? "flag" : `configuration option, ${option.dataType}`;
      notes.push(...describeConfiguration(option, name));
      notes.push(...describeClassOption(process, option, false));
      break;
  }

  const facts = [heading];
  if (option.mandatory) {
    facts.push("mandatory");
  }
  if (option.commandLine) {
    facts.push("command line option");
  }
  if (option.taskShaping) {
    facts.push("task shaping option");
    notes.push("Only the options handler reads it, to decide the tasks of the node: no task receives it, so the code of the node cannot read it.");
  }
  return [`- \`${option.label}\` (${facts.join(", ")})`, ...notes.map(note => `  ${note}`)];
}

// The request that a ProgramLauncher takes, and the message that it sends on
// DONE_PORT for each batch run that ends (see ProgramLauncher in
// engine/debasher_runtime_launcher.py).
const LAUNCHER_REQUEST =
  '`{"opts": {"-<option>": "<value>", ...}, "run": "<run directory>"}`, both fields optional: `opts`, the options of the general program, names with their dash and values as strings (or `true`, `True` in Python, never the string `"true"`, for a flag, which goes alone, with no value; leave a flag that is not given out of `opts`, since `false` or any other value is refused), never an option of `debasher_exec` itself (those of `debasher_exec --help`, such as `--outdir`, `--sched`, `--wait`, `--debug`), as a name or a value; and `run`, the name of the run directory of the batch run, a relative path none of whose parts is empty or starts with a dot. The launcher node drops, with an error in its log, a request that breaks this';
const LAUNCHER_DONE_MESSAGE =
  '`{"run": ..., "run_dir": ..., "status": ..., "exit_code": ...}`, with `run_dir` the absolute path of the run directory, where the results of the batch run are, and `status` `"finished"` for an exit code of 0 and `"failed"` for any other';

// The request that the default request_for() of a DirectoryWatcher makes of
// the path of a complete file, with FILE_OPTION as the option of the path.
const WATCHER_REQUEST =
  '`{"opts": {"-infile": "<path of the file>"}, "run": "<name of the file without its extension>"}`';

// Returns true when the class of the node `process`, not its code, sends on
// the business output `option`: the requests of a DirectoryWatcher and the
// ends of the batch runs of a ProgramLauncher.
function classSends(process: ProgramProcess, option: ProgramOption): boolean {
  return (process.nodeKind === "DirectoryWatcher" && option.label === REQUESTS_PORT_LABEL)
    || (process.nodeKind === "ProgramLauncher" && option.label === DONE_PORT_LABEL);
}

// Takes a node, one of its options and whether the option is a business
// input; returns the notes on what the class of a DirectoryWatcher or a
// ProgramLauncher does with the option (an option it looks for by name, or a
// business input of a launcher, which takes requests), none for an
// FBPProcess.
function describeClassOption(process: ProgramProcess, option: ProgramOption, businessInput: boolean): string[] {
  if (process.nodeKind === "DirectoryWatcher") {
    switch (option.label) {
      case WATCH_DIR_OPTION_LABEL:
        return ["The class `DirectoryWatcher` reads it: the directory it watches (required). Set it as the value of this option, or make it a command line option; the class body cannot set it, and empty, the node stops at its start."];
      case REQUESTS_PORT_LABEL:
        return [`The class \`DirectoryWatcher\` sends on it (\`REQUESTS_PORT\`), once for each complete file, what \`request_for()\` makes of its path, by default ${WATCHER_REQUEST}. Redefine \`request_for\` in the class body to send something else; the code does not send on it.`];
      default:
        return [];
    }
  }
  if (process.nodeKind === "ProgramLauncher") {
    switch (option.label) {
      case PFILE_OPTION_LABEL:
        return ["The class `ProgramLauncher` reads it: the general program to launch (required), looked for in the directory of the module that defines the node and then in `DEBASHER_MOD_DIR`. Set it as the value of this option, or make it a command line option; the class body cannot set it, and empty, the node stops at its start."];
      case PROCESS_OPTION_LABEL:
        return ["The class `ProgramLauncher` reads it: the process of the general program to launch alone, instead of the whole program. The class body cannot set it."];
      case RUNS_ROOT_OPTION_LABEL:
        return ["The class `ProgramLauncher` reads it: the absolute path under which the run directories go, instead of the output directory of the node. The class body cannot set it."];
      case DONE_PORT_LABEL:
        return [`The class \`ProgramLauncher\` sends on it (\`DONE_PORT\`), for each batch run that ends, ${LAUNCHER_DONE_MESSAGE}; the code does not send on it.`];
      default:
        return businessInput
          ? [`The class \`ProgramLauncher\` takes every message on it as a request for a batch run: ${LAUNCHER_REQUEST}.`]
          : [];
    }
  }
  return [];
}

// Takes the node at the other end of a business input and its output;
// returns what each message on the input holds when the class of that node
// sends it (the requests of a DirectoryWatcher, the ends of the batch runs
// of a ProgramLauncher), or nothing when the code of the node sends it.
function describeSentMessages(sender: ProgramProcess, output: ProgramOption): string[] {
  if (!classSends(sender, output)) {
    return [];
  }
  if (sender.nodeKind === "ProgramLauncher") {
    return [`Each message is ${LAUNCHER_DONE_MESSAGE}.`];
  }
  const redefined = /\bdef request_for\b/.test(sender.nodeCode?.classBody ?? "");
  return [redefined
    ? `Each message is what \`request_for()\` of \`${sender.name}\`, redefined in its class body, makes of the path of a complete file.`
    : `Each message is ${WATCHER_REQUEST}, for one complete file.`];
}

// Takes a configuration option and the name of its port; returns the notes
// on where the code finds its value.
function describeConfiguration(option: ProgramOption, name: string): string[] {
  const notes = option.dataType === "None"
    ? [`\`self.opts["${name}"]\` is True when the flag is given; list \`"${name}"\` in the class attribute \`FLAGS\`.`]
    : [`Its value, a string, is \`self.opts["${name}"]\`.`];
  if (option.channel === "shared_dir") {
    notes.push(`The absolute path of the shared directory \`${option.value}\`.`);
  } else if (option.fromProcessSpec) {
    notes.push(`Its value is the \`${option.value}\` of the specifications of the node.`);
  } else if (!option.commandLine && option.dataType !== "None" && option.value.trim() !== "") {
    notes.push(`Its value: \`${option.value}\`.`);
  }
  return notes;
}

// Takes a node kind, the draft of every part, what was read from the
// runtime library and whether the program is durable; returns the section
// with each part, its code or why it is empty, and the inherited code of a
// hook.
function buildCodeSection(kind: NodeKind, draft: NodeCode, library: NodeLibrary, durable: boolean): string[] {
  const lines = [
    "## The code to complete",
    "",
    "The parts of the node as they are now, each under its name:",
  ];
  if (inheritsHooks(kind) && library.inheritedError) {
    lines.push("", `The code of the hooks that the node inherits from \`${kind}\` could not be read (${library.inheritedError}).`);
  }
  for (const { part, label } of NODE_CODE_PARTS) {
    lines.push("", `### ${label}`, "");
    const code = draft[part].replace(/\n+$/, "");
    const hook = NODE_HOOKS.find(h => h.part === part);
    const inherited = hook ? library.inherited[hook.part] : undefined;
    if (code.trim() !== "") {
      const fence = makeFence(code);
      lines.push(`${fence}python`, code, fence);
    } else if (hook && inheritsHooks(kind)) {
      lines.push(`Empty: the node runs \`${hook.name}\` of \`${kind}\`${inherited ? ", which is:" : "."}`);
    } else if (hook && isRequiredHook(kind, hook.part, durable)) {
      lines.push("Empty, and required.");
    } else if (hook && !durable && isRequiredHook(kind, hook.part)) {
      lines.push("Empty: a non-durable program never calls it.");
    } else {
      lines.push("Empty.");
    }
    if (inherited && inheritsHooks(kind)) {
      const fence = makeFence(inherited);
      if (code.trim() !== "") {
        lines.push("", `It replaces \`${hook!.name}\` of \`${kind}\`, which is:`);
      }
      lines.push("", `${fence}python`, inherited.replace(/\n+$/, ""), fence);
    }
  }
  return lines;
}

// Takes whether the program is durable; returns the section on how the code
// of a node is commented: as the runtime library documents its own classes,
// with a word on the node state, which the hooks have to agree on.
function buildCommentSection(durable: boolean): string[] {
  return [
    COMMENT_SECTION_TITLE,
    "",
    "Comment the code for someone who did not write it, as the runtime library documents its own classes:",
    "",
    "- A docstring for each helper function and method, and for each hook or method that the node redefines (for a hook, the first line of its body): what it does, and why when it is not obvious.",
    "- A comment for each step whose reason does not follow from the code: the format of a message, a choice made for the recovery of the node or the idempotence of an effect outside the program, why something is dropped.",
    durable
      ? "- A comment in the constructor on what the node state holds, which the constructor, `process_data`, `capture_node_state` and `restore_node_state` have to agree on."
      : "- A comment in the constructor on what the node state holds, which the constructor and `process_data` have to agree on.",
    NO_REDUNDANT_COMMENTS,
  ];
}

// Returns the section on what the AI tool returns: each part that changes,
// under its name.
function buildReturnSection(): string[] {
  const names = NODE_CODE_PARTS.map(({ label }) => `\`${label}\``).join(", ");
  return [
    "## What to return",
    "",
    ASK_BEFORE_GUESSING,
    "",
    `Return each part that you change, whole, in a fenced code block tagged \`python\`, under a heading \`### <part>\` with the name of the part: one of ${names}. Write each part as above: without the indentation of the class and, for a hook, without its \`def\` line. A part that you do not return stays as it is, so return every part that the change needs, and none that it does not.`,
  ];
}
