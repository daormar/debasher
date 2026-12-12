import { describeFanoutCount } from "./connections";
import { getDeliveryChannel, receivesPath } from "./dataTypes";
import type { ProgramOption } from "./option";
import { getFanoutBaseLabel, isFanoutOption } from "./option";
import type { ProcessLanguage, ProgramProcess } from "./process";
import type { Program } from "./program";
import type { SeqProcess } from "./seqProcess";
import {
  LANGUAGE_NAMES,
  TEMPLATE_MARKER,
  generateCodeTemplate,
  buildLanguageRules,
} from "./codeTemplates";

// Takes a program, one of its processes, the draft of the code editor and
// the code request; returns the code prompt of the process: a text that asks
// an AI tool for its code and gives what the program model knows of it. The
// same arguments always give the same text.
export function buildCodePrompt(
  program: Program,
  process: ProgramProcess,
  draft: string,
  request: string,
): string {
  const language = LANGUAGE_NAMES[process.language];
  const code = draft.trim() === "" ? generateCodeTemplate(program, process) : draft;

  const sections = [
    [
      `# Write the code of the DeBasher process \`${process.name}\``,
      "",
      "DeBasher runs programs made of processes, each of which receives its options from the engine; the options of two processes are connected when one reads what the other writes. Write the code of the process described below.",
    ],
    ["## How the engine runs the code", "", ...buildLanguageRules(process.language, process.name, process.files?.code)],
    ["## The program", "", `- Name: \`${program.name}\``, ...formatDescriptionItem(program.description)],
    buildProcessSection(process, language),
    buildOptionsSection(program, process),
    buildSeqProcessesSection(program, process),
    buildCodeSection(process, code),
    [
      "## What the code has to do",
      "",
      request.trim() === ""
        ? "Write the code that the description of the process asks for."
        : request.trim(),
    ],
    buildCommentSection(process.language),
    buildReturnSection(process, language),
  ];

  return joinPromptSections(sections);
}

// Takes a program and one of its processes; returns the section of the
// sequential processes that the process can run as steps with
// debasher::seq_execute, or nothing when there is none to list.
function buildSeqProcessesSection(program: Program, process: ProgramProcess): string[] {
  const seqProcesses = program.seqProcesses ?? [];
  // Code in another language cannot call debasher::seq_execute
  if (process.language !== "bash" || seqProcesses.length === 0) {
    return [];
  }
  const onSlurm = seqProcesses.some(seqProcess => seqProcess.additionalSpecs.sched === "SLURM");
  return [
    "## The sequential processes",
    "",
    "The program has sequential processes: code that the process can run as a step with `debasher::seq_execute <name> <args>`, which runs it, waits for it to end and returns a status other than 0 when it fails. It receives the arguments exactly as they are given, as positional arguments or as options, which its description lists.",
    "",
    ...seqProcesses.map(formatSeqProcessLine),
    "",
    "- Call `debasher::seq_execute` for these steps, not `debasher::seq_execute_slurm`: whether a step runs in the shell of the task or on Slurm is set by its sequential process.",
    "- Inside a loop that reads its standard input, give the step `< /dev/null`, or the step takes the rest of the loop's input.",
    "- The engine keeps no record of a step: a task that runs again runs all its steps again. To skip the steps that an earlier run finished, mark each one with `debasher::mark_step_done <dir> <id>` once it succeeds and test it with `debasher::is_step_done <dir> <id>`; put in the id what the step depends on (a checksum of its input), and before running a step remove with `debasher::unmark_steps <dir> <id prefix>` the markers that other inputs left for the same output. Keep the markers out of the reset of the directory that holds them with a `reset_outfiles` method.",
    ...(onSlurm
      ? ["- A step on Slurm runs in a new shell, possibly on another machine: give it everything it needs as arguments, and pass it files, never a FIFO."]
      : []),
  ];
}

// Takes a sequential process; returns its line of the list: its name, its
// language or the code it takes from an alias, whether its steps go to
// Slurm, and its description, the only place that says what arguments it
// takes, since it has no options.
function formatSeqProcessLine(seqProcess: SeqProcess): string {
  const { alias, aliasOptMap, externalAlias, sched } = seqProcess.additionalSpecs;
  const renamed = (aliasOptMap ?? []).map(mapping => `\`${mapping.fromLabel}\` passed on as \`${mapping.toLabel}\``);
  const traits = [
    describeSeqProcessCode(seqProcess),
    ...((alias || externalAlias) ? renamed : []),
    sched === "SLURM" ? "steps on Slurm" : null,
    seqProcess.description.trim() === "" ? "arguments not described" : null,
  ].filter(Boolean);
  const description = seqProcess.description.trim() === "" ? "" : `: ${toOneLine(seqProcess.description)}`;
  return `- \`${seqProcess.name}\` (${traits.join(", ")})${description}`;
}

// Takes a sequential process; returns where its code comes from: the alias
// or the external alias it names, or else its language.
function describeSeqProcessCode(seqProcess: SeqProcess): string {
  const { alias, externalAlias } = seqProcess.additionalSpecs;
  if (alias) {
    return `alias of \`${alias}\``;
  }
  if (externalAlias) {
    return `external alias \`${externalAlias}\``;
  }
  return LANGUAGE_NAMES[seqProcess.language];
}

// Takes a description and the label of a list item; returns the lines of
// the item, or nothing when the description is blank.
export function formatDescriptionItem(description: string, label = "Description"): string[] {
  const text = description.trim();
  if (text === "") {
    return [];
  }
  const [first, ...rest] = text.split("\n");
  return [`- ${label}: ${first}`, ...rest.map(line => `  ${line}`)];
}

// Takes a process and the name of its language; returns the section that
// describes the process.
function buildProcessSection(process: ProgramProcess, language: string): string[] {
  const lines = [
    "## The process",
    "",
    `- Name: \`${process.name}\``,
    `- Language: ${language}`,
    ...formatDescriptionItem(process.description),
  ];
  switch (process.optionsHandler.mode) {
    case "array":
    case "generator":
    case "manual":
      lines.push(`- Tasks: the process runs the code once for each of its tasks (options handler mode \`${process.optionsHandler.mode}\`), each with the option list of that task.`);
      break;
    default:
      break;
  }
  return lines;
}

// Takes a program and one of its processes; returns the section that
// describes each option of the process.
export function buildOptionsSection(program: Program, process: ProgramProcess, lead?: string): string[] {
  if (process.options.length === 0) {
    return ["## The options", "", "The process has no options."];
  }
  return [
    "## The options",
    "",
    ...(lead === undefined ? [] : [lead, ""]),
    ...process.options.flatMap(option => formatOptionLines(program, process, option)),
  ];
}

// Takes the sections of a code prompt, each a list of lines; returns the
// code prompt: the sections that have lines, separated by a blank line.
export function joinPromptSections(sections: string[][]): string {
  return sections.filter(lines => lines.length > 0).map(lines => lines.join("\n")).join("\n\n") + "\n";
}

// Takes a program, one of its processes and one of its options; returns the
// direction of the option and what the code receives for it: the data
// itself, or a path whose data type says what it leads to (see
// receivesPath).
function describeOptionKind(program: Program, process: ProgramProcess, option: ProgramOption): string {
  if (option.dataType === "None") {
    return "flag";
  }
  if (!receivesPath(program, process, option)) {
    return `${option.direction}, ${option.dataType}`;
  }
  switch (getDeliveryChannel(program, process.id, option)) {
    case "fifo":
      return `${option.direction}, the path of a FIFO, each line a ${option.dataType}`;
    case "value_desc":
      return `${option.direction}, the path of a value descriptor that holds a ${option.dataType}`;
    default:
      return `${option.direction}, the path of a directory`;
  }
}

// Takes a program, one of its processes and one of its options; returns the
// list item of the option, with its facts and its notes.
function formatOptionLines(program: Program, process: ProgramProcess, option: ProgramOption): string[] {
  const facts = [describeOptionKind(program, process, option)];
  if (option.mandatory) {
    facts.push("mandatory");
  }
  if (option.commandLine) {
    facts.push("command line option");
  }
  if (option.taskShaping) {
    facts.push("task shaping option");
  }

  const lines = [`- \`${option.label}\` (${facts.join(", ")})`];
  const notes: string[] = [];

  const description = option.description.trim();
  if (description !== "") {
    notes.push(...description.split("\n"));
  }
  if (option.taskShaping) {
    notes.push("Only the options handler reads it, to decide the tasks of the process: no task receives it, so the code of the process cannot read it.");
  }

  const fanoutFamily = process.optionsHandler.mode === "standard" && isFanoutOption(option.label);
  if (fanoutFamily) {
    const base = getFanoutBaseLabel(option.label);
    notes.push(`A fanout family: the options \`${base}0\`, \`${base}1\`, ..., as many as ${describeFanoutCount(program, process, option)}.`);
    if (!option.countSourceOptionId) {
      notes.push("The task does not receive that number: count the options of the family among the arguments.");
    }
  }

  const connected = program.edges.some(e => e.targetProcessId === process.id && e.targetOptionId === option.id);
  notes.push(...describeChannel(process, option, fanoutFamily, connected));
  notes.push(...describeConnections(program, process, option, fanoutFamily));

  return [...lines, ...notes.map(note => `  ${note}`)];
}

// Takes a process, one of its options, whether the option is of a fanout
// family and whether a connection reaches it; returns what its option
// channel, or its literal value, says about how the code reads or writes it.
function describeChannel(process: ProgramProcess, option: ProgramOption, fanoutFamily: boolean, connected: boolean): string[] {
  const bash = process.language === "bash";
  switch (option.channel) {
    case "fifo":
      return [option.direction === "output"
        ? "A FIFO that this process writes: close it once everything is written."
        : "A FIFO that this process reads until its end."];
    case "value_desc":
      return [bash
        ? "A value descriptor: write the value with `debasher::write_value_to_desc <value> <path>`, not into a file of your own."
        : "A value descriptor: write the value, alone, into the file that the option names."];
    case "shared_dir":
      return option.subpath?.trim()
        ? [`The absolute path of the directory \`${option.subpath.trim()}\` below the shared directory \`${option.value}\`, a directory of the task's own that exists when the code starts: write only into it, never elsewhere in the shared directory.`]
        : [`The absolute path of the shared directory \`${option.value}\`, which every process that names it shares.`];
    case "process_outdir":
      return describeProcessOutdir(process, option);
    default:
      break;
  }
  // The value names a field of the specifications of the process (such as
  // cpus), not a literal
  if (option.fromProcessSpec) {
    return [`Its value is the \`${option.value}\` of the specifications of the process.`];
  }
  // The literal is given only when it is what the task receives: a command
  // line option is given at launch, a fanout family is expanded into
  // <base><i>, and a connected input takes its value from the connection
  if (!option.commandLine && !fanoutFamily && !connected && option.value.trim() !== "") {
    return [`Its value: \`${option.value}\`.`];
  }
  return [];
}

// Takes a process and one of its options on option channel
// "process_outdir"; returns what the option gives the code, in four cases:
// with a subpath, a directory of the task's own; without one, the output
// directory of the process, shared by the tasks of an array or a generator,
// of one or several tasks in manual mode, and of the single task in
// standard mode.
function describeProcessOutdir(process: ProgramProcess, option: ProgramOption): string[] {
  // What holds of a directory that a single task uses: the engine empties it
  // before the task runs, unless the process has a _reset_outfiles method
  const resetByProcess = (process.additionalMethods?.resetOutfilesCode ?? "").trim() !== "";
  const emptied = resetByProcess
    ? "it exists when the code starts, and its `reset_outfiles` method, not the engine, decides what is left in it from an earlier run"
    : "it exists and is empty when the code starts, so the code may write files of fixed names into it";
  // What holds of a directory that several tasks share: the engine leaves it
  // as it is, and a _reset_outfiles method runs before each task
  const shared = resetByProcess
    ? "every task of the process shares it, and its `reset_outfiles` method, which runs before each of them, decides what is left in it: give each task files of names of its own"
    : "every task of the process shares it and it is not emptied before each of them, so give each task files of names of its own";
  const subpath = option.subpath?.trim();
  if (subpath) {
    return [`The absolute path of the directory \`${subpath}\` below the output directory of the process, a directory of the task's own: ${emptied}.`];
  }
  const mode = process.optionsHandler.mode;
  if (mode === "array" || mode === "generator") {
    return [`The absolute path of the output directory of the process: ${shared}.`];
  }
  // The engine empties it only for a process with a single task, and how
  // many tasks a manual options handler defines is known only at run time
  if (mode === "manual") {
    return [`The absolute path of the output directory of the process. Its options handler decides how many tasks the process has: with a single task, ${emptied}; with several, ${shared}.`];
  }
  return [`The absolute path of the output directory of the process: ${emptied}.`];
}

// The dependency types that make a process wait for another one to end.
const END_DEPTYPES = ["afterok", "afterany", "afternotok", "aftercorr"];

// The modes in which the generated code connects the task of an index to
// the task of the same index of the other process (see _TASK_INDEXED_MODES
// in api/script_generation.py), so that the engine infers aftercorr.
const TASK_INDEXED_MODES = ["array", "generator"];

// Takes a process and the process whose file one of its inputs reads;
// returns the sentence that says when the first starts with respect to the
// second, and so how complete the file is.
function describeFileWait(process: ProgramProcess, producerProcess: ProgramProcess): string {
  const processdeps = process.additionalSpecs?.processdeps?.trim();
  // processdeps replaces every dependency that the engine would infer
  if (!processdeps) {
    return describeInferredWait(process.optionsHandler.mode, producerProcess.optionsHandler.mode, producerProcess.name);
  }
  return describeProcessdepsWait(processdeps, producerProcess.name);
}

// Takes the producer; returns the sentence of a reader whose tasks wait each
// for the task of the producer with the same index (aftercorr).
function describeTaskByTaskWait(producer: string): string {
  return `Each task of this process runs once the task of \`${producer}\` with the same index has finished, while other tasks of \`${producer}\` may still be running`;
}

// Takes the options handler modes of the reader and of the producer and the
// name of the producer; returns the sentence on the dependency that the
// engine infers from the connection, with no processdeps.
function describeInferredWait(readerMode: string, producerMode: string, producer: string): string {
  // Between two processes of task-indexed modes, the task of the same index
  // (aftercorr)
  if (TASK_INDEXED_MODES.includes(readerMode) && TASK_INDEXED_MODES.includes(producerMode)) {
    return `${describeTaskByTaskWait(producer)}.`;
  }
  // A manual options handler may ask for aftercorr itself
  if (readerMode === "manual" && producerMode !== "standard") {
    return `This process runs once \`${producer}\` has finished, unless its options handler connects each task to the task of \`${producer}\` with the same index (\`debasher::define_opt_from_proc_task_out\`), in which case each task waits only for that task of \`${producer}\`.`;
  }
  // Otherwise the whole producer (afterok)
  return `This process runs once \`${producer}\` has finished.`;
}

/**
 * Takes the processdeps of a process and the name of a producer; returns
 * whether the list is of alternatives (joined by "?") and the dependency
 * types of its elements on the producer that wait for the producer to end.
 */
export function listEndDeptypesOn(processdeps: string, producer: string): { alternatives: boolean; types: string[] } {
  const alternatives = processdeps.includes("?");
  const types = processdeps.split(alternatives ? "?" : ",")
    .map(dep => dep.split(":"))
    .filter(([type, proc]) => proc === producer && END_DEPTYPES.includes(type))
    .map(([type]) => type);
  return { alternatives, types };
}

/**
 * Takes the dependency types that a process has on one producer, all of
 * them of END_DEPTYPES; returns the one type that asks for everything they
 * ask for, as debasher::_merge_deptypes of the engine merges them, or null
 * when no run of the producer satisfies them all (afternotok with afterok
 * or aftercorr), which the engine refuses.
 */
export function mergeEndDeptypes(types: string[]): string | null {
  let merged: string | null = types[0] ?? null;
  for (const type of types.slice(1)) {
    if (merged === null || merged === type) {
      continue;
    }
    if (merged === "afternotok" || type === "afternotok") {
      // Only afterany is compatible with afternotok, and it adds nothing
      if (merged !== "afterany" && type !== "afterany") {
        return null;
      }
      merged = "afternotok";
    } else {
      // Any two of afterok, afterany and aftercorr
      merged = "afterok";
    }
  }
  return merged;
}

// Takes the processdeps of a process and the name of a producer; returns
// the sentence on what they say of when the process starts with respect to
// the producer, and so how complete its file is.
function describeProcessdepsWait(processdeps: string, producer: string): string {
  const { alternatives, types } = listEndDeptypesOn(processdeps, producer);
  // No element waits for the end of the producer
  if (types.length === 0) {
    return `The \`processdeps\` of this process do not wait for \`${producer}\` to finish, so the file may not be complete when it starts.`;
  }
  // In a list joined by "?" another element may be enough, so none of them
  // is sure to hold
  if (alternatives) {
    return `The \`processdeps\` of this process may let it start before \`${producer}\` finishes (one dependency joined by "?" is enough), so the file may not be complete when it starts.`;
  }
  // In a list joined by "," every element holds, so they are merged
  switch (mergeEndDeptypes(types)) {
    case null:
      // The engine refuses the program before it runs
      return `The \`processdeps\` of this process ask \`${producer}\` both to succeed and to fail, which the engine refuses: keep one of those dependencies, or join the list by "?" if one is enough.`;
    case "afternotok":
      // The producer failed: what it wrote may be partial or absent
      return `This process runs once \`${producer}\` has failed, so the file may be incomplete or missing.`;
    case "afterok":
      // Every task of the producer succeeded: the file is complete
      return `This process runs once \`${producer}\` has finished.`;
    case "aftercorr":
      // The task of the same index succeeded, the others may still run
      return `${describeTaskByTaskWait(producer)} (a task with no such counterpart waits for every task of \`${producer}\`).`;
    default:
      // afterany: the producer ended, well or not
      return `This process runs once \`${producer}\` has ended, whether it finished or failed, so the file may be incomplete or missing.`;
  }
}

// Takes a program, one of its processes, one of its options and whether the
// option is of a fanout family; returns what the option is connected to: the
// outputs that an input reads, the inputs that read an output, or someone
// outside the program at the other end of an unconnected FIFO.
function describeConnections(program: Program, process: ProgramProcess, option: ProgramOption, fanoutFamily: boolean): string[] {
  const bash = process.language === "bash";
  const notes: string[] = [];
  const incoming = program.edges.filter(e => e.targetProcessId === process.id && e.targetOptionId === option.id);
  const outgoing = program.edges.filter(e => e.sourceProcessId === process.id && e.sourceOptionId === option.id);

  // The outputs that the option reads, each with what the channel of the
  // producer means for the reader
  for (const edge of incoming) {
    const end = findEdgeEnd(program, edge.sourceProcessId, edge.sourceOptionId);
    if (!end) {
      continue;
    }
    notes.push(`Reads ${end.text}`, ...end.processNote);
    if (end.option.channel === "fifo") {
      // The two ends of a FIFO run at the same time
      notes.push("That output is a FIFO: both processes run at the same time, so read it as it arrives, until its end.");
    } else if (end.option.channel === "value_desc") {
      // In Bash the reading function gives the value; another language gets
      // the path of the file
      notes.push(bash
        ? "That output is a value descriptor: `debasher::read_opt_value_from_func_args` gives the value, not the path."
        : "That output is a value descriptor: the option gives the path of a file that holds the value.");
    } else if (end.option.channel !== "shared_dir") {
      // A file: how complete it is depends on when the reader starts. A
      // connection between shared_dir options only records that two
      // processes share a directory, so it gets no sentence
      notes.push(describeFileWait(process, end.process));
    }
  }

  // The inputs that read the option
  for (const edge of outgoing) {
    const end = findEdgeEnd(program, edge.targetProcessId, edge.targetOptionId);
    if (end) {
      notes.push(`Read by ${end.text}`, ...end.processNote);
    }
  }

  // An unconnected FIFO has someone outside the program at its other end. A
  // fanout family with no connection is not expanded, so it has no FIFO
  if (option.channel === "fifo" && incoming.length === 0 && outgoing.length === 0 && !fanoutFamily) {
    notes.push(option.direction === "output"
      ? "Nothing in the program reads it: someone outside the program reads it."
      : "Nothing in the program writes it: someone outside the program writes it.");
  }

  return notes;
}

// Takes a program, the ids of a process and of one of its options, and the
// noun of a process in the prompt; returns that end of a connection, the
// option and its process with the text that names them and their
// descriptions, or null when either is not in the program.
export function findEdgeEnd(program: Program, processId: string, optionId: string, noun = "process") {
  const process = program.processes.find(p => p.id === processId);
  const option = process?.options.find(o => o.id === optionId);
  if (!process || !option) {
    return null;
  }
  const optionDescription = toOneLine(option.description);
  const processDescription = toOneLine(process.description);
  return {
    process,
    processName: process.name,
    option,
    text: `the option \`${option.label}\` of the ${noun} \`${process.name}\``
      + (optionDescription === "" ? "." : `: ${optionDescription}`),
    processNote: processDescription === "" ? [] : [`(\`${process.name}\`: ${processDescription})`],
  };
}

// Takes a description; returns it on one line: each line break, with the
// blanks around it, becomes one space, and the blanks within a line stay.
export function toOneLine(text: string): string {
  // A lone carriage return counts too: Python ends a comment line at it
  return text.trim().replace(/\s*[\r\n]\s*/g, " ");
}

// Takes code; returns a fence longer than any run of backquotes in it, so
// that the code cannot close the fence.
export function makeFence(code: string): string {
  const longest = Math.max(2, ...[...code.matchAll(/`+/g)].map(m => m[0].length));
  return "`".repeat(longest + 1);
}

// Takes a process and its code to complete (the draft, or the template);
// returns the section with that code, and where to write.
function buildCodeSection(process: ProgramProcess, code: string): string[] {
  const fence = makeFence(code);
  const instruction = code.includes(TEMPLATE_MARKER)
    ? `Keep the lines that read the options, write the code of the process where the comment \`${TEMPLATE_MARKER}\` is, and remove that comment.`
    : "Change this code as the next section says, and keep the rest of it.";
  return [
    "## The code to complete",
    "",
    `${fence}${process.language}`,
    code.replace(/\n+$/, ""),
    fence,
    "",
    instruction,
  ];
}

// How the code of a process is commented, in the style of the code of
// DeBasher itself (the Bash modules of the engine and of data/programs, the
// runtime library of the nodes): what a reader cannot get from the code,
// never what the code already says.
export const COMMENT_SECTION_TITLE = "## How to comment the code";
export const COMMENT_STEPS =
  "- A comment for each step whose reason does not follow from the code: the format of an input, why something is skipped or dropped, a choice made so that the code can run again on what an earlier run left.";
export const NO_REDUNDANT_COMMENTS = "- No comment that only repeats what the code says.";

// How a helper function is commented, in the style of the code of DeBasher
// in that language, and in any other language
const HELPER_COMMENT_RULES: Partial<Record<ProcessLanguage, string>> = {
  bash: "- Before each helper function, a block of `#` comments, as the modules of DeBasher have: what the function does, and why when it is not obvious, then its arguments (`# $1 - ...`) and what it prints or returns.",
  python: "- A docstring for each helper function and class: what it does, and why when it is not obvious.",
};
const OTHER_HELPER_COMMENT_RULE = "- Before each helper function, a comment: what it does, and why when it is not obvious.";

// Takes the language of the code and `extra` rules for what that code is
// (the body of a method, the code of an options handler); returns the
// section of the code prompt on how to comment the code.
export function buildCommentSection(language: ProcessLanguage, extra: string[] = []): string[] {
  const functions = HELPER_COMMENT_RULES[language] ?? OTHER_HELPER_COMMENT_RULE;
  return [
    COMMENT_SECTION_TITLE,
    "",
    "Comment the code for someone who did not write it:",
    "",
    functions,
    ...extra,
    COMMENT_STEPS,
    NO_REDUNDANT_COMMENTS,
  ];
}

// What every code prompt says before the form of the answer: the program
// model never knows what the data hold, so the AI tool asks rather than
// guesses, and the answer is either its questions or the code.
export const ASK_BEFORE_GUESSING =
  "If something that the code depends on is missing or ambiguous, such as the format of an input or what each message holds, ask about it before writing any code, all your questions at once, instead of guessing. Otherwise, return the code as follows.";

// Takes a process and the name of its language; returns the section on what
// the AI tool returns.
function buildReturnSection(process: ProgramProcess, language: string): string[] {
  const whole = process.language === "bash"
    ? `Return the whole code of the process, the line \`${process.name}()\` that names the function included, in a single fenced code block tagged \`bash\`, with nothing else inside the block.`
    : `Return the whole code of the process in a single fenced code block tagged \`${process.language}\`, with nothing else inside the block.`;
  return [
    "## What to return",
    "",
    ASK_BEFORE_GUESSING,
    "",
    whole,
    `Return all of it, not only what changed: the code of the block replaces the ${language} code of the process as it is.`,
  ];
}
