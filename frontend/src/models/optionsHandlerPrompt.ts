import type { FuncLanguage, ProgramProcess } from "./process";
import type { Program } from "./program";
import { LANGUAGE_NAMES, isCodeEmpty, isFuncTemplate } from "./codeTemplates";
import { NODE_CODE_PARTS, getNodeClassName } from "./node";
import {
  ASK_BEFORE_GUESSING,
  buildCommentSection,
  formatDescriptionItem,
  makeFence,
  buildOptionsSection,
  joinPromptSections,
} from "./codePrompt";

// The options handler modes whose code has a code prompt: the code that
// builds the array of an array process, and the code that prints the
// number of tasks of an option generator. The option definition function
// of a manual process has none.
export type PromptedHandlerMode = "array" | "generator";

// The lines that script generation writes before the code of the options
// handler, which the code finds already set (_write_define_opts_func_header
// in api/option_handler_generation.py; a test of the API keeps both in step).
export const OPTIONS_HANDLER_HEADER = [
  "local cmdline=$1",
  "local process_spec=$2",
  "local process_name=$3",
  "local process_outdir=$4",
];

// Takes a program, one of its processes, its options handler mode, the
// draft, the code request and the language of the code (a tasks file in
// Python); returns the code prompt of the code of the options handler, as
// that of the code of a process (see buildCodePrompt) with the rules of the
// mode and the code of the process as context.
export function buildOptionsHandlerPrompt(
  program: Program,
  process: ProgramProcess,
  mode: PromptedHandlerMode,
  draft: string,
  request: string,
  language: FuncLanguage = "bash",
): string {
  const texts = HANDLER_TEXTS[mode][language];
  const languageTexts = LANGUAGE_TEXTS[language];
  const noun = program.programType === "resident" ? "node" : "process";

  return joinPromptSections([
    [
      `# Write ${texts.what} of the DeBasher ${noun} \`${process.name}\``,
      "",
      `DeBasher runs programs made of processes, each of which receives its options from the engine; a process can run as several tasks, each with options of its own. Write ${texts.what} of the ${noun} described below.`,
    ],
    languageTexts.buildRules(program, process, mode),
    ["## The program", "", `- Name: \`${program.name}\``, ...formatDescriptionItem(program.description)],
    [
      "## The process",
      "",
      `- Name: \`${process.name}\``,
      ...formatDescriptionItem(process.description),
      `- Options handler mode: \`${mode}\``,
    ],
    buildOptionsSection(program, process),
    // How the process uses the options of a task says what a task is
    program.programType === "resident" ? buildNodeCodeSection(process) : buildProcessCodeSection(process),
    buildCodeSection(isFuncTemplate(draft) ? "" : draft, language),
    ["## What the code has to do", "", request.trim() !== "" ? request.trim() : texts.defaultRequest],
    buildCommentSection(language, [languageTexts.describeCommentRule(noun)]),
    ["## What to return", "", ASK_BEFORE_GUESSING, "", languageTexts.answer],
  ]);
}

// What the code prompt of an options handler says that depends on both its
// mode and its language: what the code is, and the request when the user
// gives none.
interface HandlerTexts {
  what: string;
  defaultRequest: string;
}

// The texts of HandlerTexts for each mode and language.
const HANDLER_TEXTS: Record<PromptedHandlerMode, Record<FuncLanguage, HandlerTexts>> = {
  array: {
    bash: {
      what: "the code that builds the array of tasks",
      defaultRequest: "Build the array that the description of the process and the values of its options call for.",
    },
    python: {
      what: "the Python tasks file of an array",
      defaultRequest: "Return the elements of the array that the description of the process and the values of its options call for.",
    },
  },
  generator: {
    bash: {
      what: "the code that prints the number of tasks",
      defaultRequest: "Print the number of tasks that the description of the process and the values of its options call for.",
    },
    python: {
      what: "the Python tasks file of an option generator",
      defaultRequest: "Return the number of tasks that the description of the process and the values of its options call for.",
    },
  },
};

// What the rule of a tasks file in Python says, for each mode, that a later
// run does again and that every call returns the same.
const REDONE_BY_MODE: Record<PromptedHandlerMode, { redoes: string; returns: string }> = {
  array: { redoes: "builds the array", returns: "elements" },
  generator: { redoes: "counts the tasks", returns: "number" },
};

// What the code prompt of an options handler says that depends on the
// language alone: its rules, what the comment at the start of the code
// says, and the form of the answer.
interface LanguageTexts {
  buildRules: (program: Program, process: ProgramProcess, mode: PromptedHandlerMode) => string[];
  describeCommentRule: (noun: string) => string;
  answer: string;
}

// The texts of LanguageTexts for each language.
const LANGUAGE_TEXTS: Record<FuncLanguage, LanguageTexts> = {
  bash: {
    buildRules: (program, process, mode) => buildRulesSection(program, process, mode),
    describeCommentRule: noun => `- A comment at the start of the code: what a task of the ${noun} is, and where the number of tasks comes from.`,
    answer: "Return the whole code in a single fenced code block tagged `bash`, with nothing else inside the block, and without the lines `local cmdline=$1` to `local process_outdir=$4` that come before it.",
  },
  python: {
    buildRules: (program, process, mode) => buildPythonRulesSection(program, process, mode),
    describeCommentRule: noun => `- A docstring for \`tasks\`: what a task of the ${noun} is, and where the number of tasks comes from.`,
    answer: "Return the whole file in a single fenced code block tagged `python`, with nothing else inside the block: the function `tasks(run)` and what it needs.",
  },
};

// Takes what runs the code of an options handler, "code" in Bash or
// "function" in Python; returns the rule of when it runs: while the run is
// prepared, so never on a FIFO nor on what the program produces.
function describePreparationRule(subject: string): string {
  return `- The ${subject} runs while \`debasher_exec\` prepares the run, before any process of the program does. It must never open a FIFO: nothing writes it yet, so the read would block \`debasher_exec\`, and what it read would be taken from the reader of the FIFO. It cannot read what a process of the program produces either: a file left by an earlier run would hold old data. It may read what exists before the run, such as a file or a directory given on the command line; the number of tasks usually comes from a command line option.`;
}

// Takes what goes into an option, as each language says it; returns the
// rule of the values that the engine refuses.
function describeValuesRule(subject: string): string {
  return `- ${subject} cannot start with \`-\` or \`--\` followed by an ASCII letter or \`_\` (a negative number can), nor hold a newline: the engine refuses it, naming the option, and the preparation of the run stops.`;
}

// Takes a program, one of its processes and its options handler mode;
// returns the section on how the engine runs the Bash code of the options
// handler.
function buildRulesSection(program: Program, process: ProgramProcess, mode: PromptedHandlerMode): string[] {
  const own = mode === "array"
    ? [
        `- The code is Bash, written into the function \`${process.name}_define_opts\`, which defines the options of every task of the process. It has to build a Bash array named \`array\`, with one element for each task. After it, a loop \`for task_idx in "\${!array[@]}"\` defines the options of each task, whose values can use \`\${array[$task_idx]}\`, the element of the task, \`\${task_idx}\`, its index, and any variable that the code sets.`,
        "- `debasher_exec` runs the code each time it prepares a run, so a later run builds the array again, from what it reads then. Within a run it may run it more than once: when another process asks for the number of tasks of this one with `debasher::get_process_num_tasks` before this code has run in its turn, the engine runs it again, in a subshell, and keeps nothing of that run. The code has to build an array of the same size every time: a file or a directory that it reads, such as one given on the command line, has to stay unchanged while the run lasts.",
      ]
    : [
        `- The code is Bash, written into the function \`${process.name}_generate_opts_size\`. It has to print the number of tasks of the process, 0 or more, on its standard output, and nothing else; 0 gives a process with no task. Another function defines the options of the task of index \`task_idx\`, from 0, whose values can use \`\${task_idx}\`; it does not see the variables of this code.`,
        "- `debasher_exec` runs the code each time it prepares a run, in a subshell, so a later run counts the tasks again, from what it reads then; within a run it may run it more than once (when another process asks for the number of tasks with `debasher::get_process_num_tasks`), and it calls the function that defines the options of a task again inside that task. The code has to print the same number every time: a file or a directory that it reads, such as one given on the command line, has to stay unchanged while the run lasts.",
      ];
  return [
    "## How the engine runs the code",
    "",
    ...own,
    "- The code comes after these lines, which are already written:",
    "",
    "  ```bash",
    ...OPTIONS_HANDLER_HEADER.map(line => `  ${line}`),
    "  ```",
    "",
    "- Read the value of a command line option of the program with `debasher::get_cmdline_opt \"$cmdline\" \"<label>\"`, which prints its value, empty when it is given with an empty value, or `_OPT_NOT_FOUND_` when it is not given. `$process_outdir` is the output directory of the process.",
    describeValuesRule("A value that goes into an option, such as an element of the array,"),
    describePreparationRule("code"),
    ...buildNumTasksRules(program, process, mode),
  ];
}

// Takes a program, one of its processes and its options handler mode;
// returns the section on how the engine runs a tasks file in Python (see
// "Python function files" in doc/design_doc_engine.md): at the same moment
// and with the same inputs as the Bash it replaces, read through `run`.
function buildPythonRulesSection(program: Program, process: ProgramProcess, mode: PromptedHandlerMode): string[] {
  const { redoes, returns } = REDONE_BY_MODE[mode];
  const own = mode === "array"
    ? `- The code is a Python file that defines a function \`tasks(run)\`, which the engine calls to build the array of the tasks of the process. It returns the elements of the array, one per task: a list, or any other iterable, of strings, numbers or paths. The function \`${process.name}_define_opts\` of the module then defines the options of each task in Bash, whose values can use \`\${array[$task_idx]}\`, the text of the element of the task, and \`\${task_idx}\`, its index; nothing else of the Python code reaches them.`
    : `- The code is a Python file that defines a function \`tasks(run)\`, which the engine calls to count the tasks of the process. It returns the number of tasks, an integer, 0 or more. The options of the task of index \`task_idx\`, from 0, are defined in Bash, and their values can use \`\${task_idx}\`; nothing of the Python code reaches them.`;
  return [
    "## How the engine runs the code",
    "",
    own,
    "- `run` holds what the code may read: `run.value(\"<label>\")` is the value of a command line option of the program (`None` when it is not given or has no value; a second argument gives another default), `run.given(\"<label>\")` says whether an option or a flag is given, and `run.args` is the whole command line; `run.process` is the name of the process and `run.outdir` its output directory.",
    `- \`debasher_exec\` calls the function each time it prepares a run, so a later run ${redoes} again, from what it reads then; within a run it may call it more than once, when another process asks for the number of tasks of this one with \`debasher::get_process_num_tasks\` before this one is defined. It has to return the same ${returns} every time: a file or a directory that it reads, such as one given on the command line, has to stay unchanged while the run lasts.`,
    describePreparationRule("function"),
    "- The file runs with the Python that DeBasher was configured with, not in the Conda environment or the Docker image of the process, so it imports only what that Python has; its own directory is first on `sys.path`, so it can import files beside it; give those files names of their own, since a file named after a module of the standard library is either not the one imported, when `debasher_run_py_func`, which calls the function, has loaded that module already (`os`, `re`, `sys`, `collections`, ...), or hides the real module from the code that imports it. A relative path is taken from the directory where `debasher_exec` runs. What it prints goes to the standard error. An exception, or a value of the wrong kind (a string or a dictionary for the elements, a negative number or a boolean for the number of tasks), stops the preparation of the run with the traceback.",
    "- Python cannot ask another process for its number of tasks (`debasher::get_process_num_tasks` is a Bash function of the engine): when the tasks of this process follow those of another one, the code of the options handler is better written in Bash.",
    // A count goes into no option: only the elements of an array do
    ...(mode === "array" ? [describeValuesRule("The text of an element that goes into an option")] : []),
    ...formatTaskByTaskSources(program, process),
  ];
}

// How the code takes its number of tasks from another process of the program,
// with debasher::get_process_num_tasks, instead of computing it again with the
// rule of that process, which two copies could apply differently. The processes
// that this one reads task by task are the usual candidates. Any process can be
// asked, once per code; a process in generator mode is cheap to ask, and one in
// array mode costs its whole option definition when it is not defined yet.
const COST_OF_ASKING =
  "Any process of the program can be asked, but ask once, keeping the number in a variable: a process in `generator` mode answers at the cost of its size code, while a process in `array` or `manual` mode that is not defined yet answers by running its whole option definition again, which is costly, so prefer asking a process in `generator` mode. A chain of such questions that comes back to this process stops the preparation of the run.";

// Takes a program, one of its processes and its options handler mode;
// returns the rules on taking the number of tasks from another process with
// debasher::get_process_num_tasks.
function buildNumTasksRules(program: Program, process: ProgramProcess, mode: PromptedHandlerMode): string[] {
  const rule = mode === "array"
    ? `- If the array has as many elements as another process of the program has tasks, read that number with \`n=$(debasher::get_process_num_tasks "<process>") || return 1\` instead of computing it again, which would repeat the rule by which the other process counts its tasks, and could apply it differently. ${COST_OF_ASKING}`
    : `- If the process has as many tasks as another process of the program, as when each task reads the task with the same index of that process, print that number with \`debasher::get_process_num_tasks "<process>"\` instead of computing it again, which would repeat the rule by which the other process counts its tasks, and could apply it differently. ${COST_OF_ASKING} Make it the last command of the code, or read it with \`n=$(debasher::get_process_num_tasks "<process>") || return 1\`, so that a failure stops the preparation of the run.`;
  return [rule, ...formatTaskByTaskSources(program, process)];
}

// Takes a program and one of its processes; returns the rule that names the
// processes whose tasks it reads task by task, or nothing when there is
// none.
function formatTaskByTaskSources(program: Program, process: ProgramProcess): string[] {
  const sources = findTaskByTaskSources(program, process);
  if (sources.length === 0) {
    return [];
  }
  const listed = sources.map(source => `\`${source.name}\` (\`${source.optionsHandler.mode}\` mode)`).join(", ");
  return [`- This process reads, task by task, the tasks of: ${listed}.`];
}

// Takes a program and one of its processes; returns the processes in array
// or generator mode that an input of the process is connected to, whose task
// of each index a task of the process reads when it is in one of those modes
// too.
function findTaskByTaskSources(program: Program, process: ProgramProcess): ProgramProcess[] {
  // A connection between shared_dir options only documents that the
  // processes share a directory, and pairs no tasks
  const sharedDirInputs = new Set(
    process.options.filter(option => option.channel === "shared_dir").map(option => option.id),
  );
  const sourceIds = new Set(
    program.edges
      .filter(edge => edge.targetProcessId === process.id && edge.sourceProcessId !== process.id)
      .filter(edge => !sharedDirInputs.has(edge.targetOptionId))
      .map(edge => edge.sourceProcessId),
  );
  return program.processes.filter(
    other => sourceIds.has(other.id) && (other.optionsHandler.mode === "array" || other.optionsHandler.mode === "generator"),
  );
}

// Takes a process and the words that introduce its code; returns the section
// with the code of the process, for context, or why there is none to show.
export function buildProcessCodeSection(process: ProgramProcess, intro = "how each task uses its options"): string[] {
  const header = ["## The code of the process", ""];
  if (process.additionalSpecs.alias || process.additionalSpecs.externalAlias) {
    return [...header, `The process takes its code from the ${process.additionalSpecs.alias ? "alias" : "external alias"} \`${process.additionalSpecs.alias || process.additionalSpecs.externalAlias}\`, which is not shown here.`];
  }
  if (isCodeEmpty(process.code)) {
    return [...header, "The code of the process is not written yet: the descriptions above are all there is about what a task does."];
  }
  const fence = makeFence(process.code);
  return [
    ...header,
    `For context only, ${intro} (${LANGUAGE_NAMES[process.language]}):`,
    "",
    `${fence}${process.language}`,
    process.code.replace(/\n+$/, ""),
    fence,
  ];
}

// Takes a node of a resident program; returns the section with the parts of
// its code that have code, under their names, for context, or that it has
// none yet.
function buildNodeCodeSection(process: ProgramProcess): string[] {
  const header = ["## The code of the node", ""];
  const code = process.nodeCode;
  const parts = NODE_CODE_PARTS.filter(({ part }) => code && code[part].trim() !== "");
  if (!code || parts.length === 0) {
    return [...header, "The code of the node is not written yet: the descriptions above are all there is about what a task does."];
  }
  const lines = [...header, `For context only, the parts of the class \`${getNodeClassName(process.name)}\` (Python), each task of which is a node of its own:`];
  for (const { part, label } of parts) {
    const fence = makeFence(code[part]);
    lines.push("", `### ${label}`, "", `${fence}python`, code[part].replace(/\n+$/, ""), fence);
  }
  return lines;
}

// Takes the draft of a piece of Bash or Python code (empty when it is still
// a first code) and its language; returns the section with the code to
// complete.
export function buildCodeSection(draft: string, language: FuncLanguage = "bash"): string[] {
  const header = ["## The code to complete", ""];
  if (draft.trim() === "") {
    return [...header, "Empty: write it from scratch."];
  }
  const fence = makeFence(draft);
  return [
    ...header,
    `${fence}${language}`,
    draft.replace(/\n+$/, ""),
    fence,
    "",
    "Change this code as the next section says, and keep the rest of it.",
  ];
}
