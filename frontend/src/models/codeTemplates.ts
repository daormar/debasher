import type { ProcessLanguage, ProgramProcess } from "./process";
import type { OptionDataType, ProgramOption } from "./option";
import { getFanoutBaseLabel, isFanoutOption, stripLeadingDashes } from "./option";
import type { Program } from "./program";
import { receivesPath } from "./dataTypes";

// The comment of a template where the code of the process goes, which the
// code prompt asks to write there and remove.
export const TEMPLATE_MARKER = "ADD YOUR CODE HERE";

// The first code of the editor of the code that prints the number of tasks
// of an option generator, which the code prompt takes as no code at all.
export const GENERATOR_SIZE_TEMPLATE = `# TODO: return the number of tasks
`;

// The first code of a tasks file and of a skip file in Python, the Python
// function files that the engine runs (see "Python function files" in
// doc/design_doc_engine.md), which the code prompt takes as no code at all.
export const ARRAY_TASKS_PY_TEMPLATE = `def tasks(run):
    # TODO: return the elements of the array, one per task
    return []
`;

export const GENERATOR_TASKS_PY_TEMPLATE = `def tasks(run):
    # TODO: return the number of tasks
    return 1
`;

export const SKIP_PY_TEMPLATE = `def skip(task):
    # TODO: return True to skip the task, False to run it
    return False
`;

// Returns true when `code` is still one of the first codes above, or empty.
export function isFuncTemplate(code: string): boolean {
  return [GENERATOR_SIZE_TEMPLATE, ARRAY_TASKS_PY_TEMPLATE, GENERATOR_TASKS_PY_TEMPLATE, SKIP_PY_TEMPLATE]
    .some(template => code.trim() === template.trim()) || code.trim() === "";
}

// Takes the code of a process; returns true when it is empty: the process
// has no code yet, and the code editor offers it the template.
export function isCodeEmpty(code: string): boolean {
  return code.trim() === "";
}

// The type of the argument that the process receives for an option, which
// a template parses it as: its data type, unless what it receives is a path
// (a FIFO, a value descriptor or a directory), whose data type is that of
// what the path leads to (see receivesPath).
type ArgumentType = (option: ProgramOption) => OptionDataType;

// Takes a program and one of its processes; returns the function that gives
// the type of the argument of each option of the process.
function getArgumentTypeOf(program: Program, process: ProgramProcess): ArgumentType {
  return option => (receivesPath(program, process, option) ? "string" : option.dataType);
}

// What a template cannot name a variable after: the reserved words of Python, R
// and Groovy that a label may hold (none is a problem in Bash or Perl), and the
// names that the templates themselves use, but for those with two underscores
// in the middle, which no label gives (see toIdentifier).
const RESERVED_IDENTIFIERS = new Set([
  // Python
  "and", "as", "assert", "async", "await", "break", "class", "continue", "def", "del", "elif", "else", "except",
  "finally", "for", "from", "global", "if", "import", "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise",
  "return", "try", "while", "with", "yield", "None", "True", "False",
  // R
  "function", "next", "repeat", "NULL", "NA", "NaN", "Inf", "TRUE", "FALSE",
  // Groovy
  "boolean", "byte", "case", "catch", "char", "const", "default", "do", "double", "enum", "extends", "final",
  "float", "goto", "implements", "instanceof", "int", "interface", "long", "native", "new", "null", "package",
  "private", "protected", "public", "short", "static", "strictfp", "super", "switch", "synchronized", "this",
  "threadsafe", "throw", "throws", "trait", "transient", "true", "false", "var", "void", "volatile",
  // The templates
  "_", "args", "argparse", "getattr", "options", "parser", "range", "str", "sum", "unknown",
]);

// Takes the label of an option; returns the name of its variable in a
// template, the same in every language.
function toIdentifier(label: string): string {
  // A run of other characters becomes one underscore, so the name never has
  // two underscores in a row between letters or digits, and a variable of
  // the templates with them, such as fanout__idx, is never that of an option
  const stripped = stripLeadingDashes(label).replace(/[^a-zA-Z0-9]+/g, "_");
  return stripped === "" || /^[0-9]/.test(stripped) || RESERVED_IDENTIFIERS.has(stripped) ? `opt_${stripped}` : stripped;
}

// Takes a process; returns its options of fanout families (see
// isFanoutOption), none when it is not in "standard" mode.
function listFanoutOptions(process: ProgramProcess): ProgramOption[] {
  // A family is a fanout family only on a process in "standard" mode
  return process.optionsHandler.mode === "standard"
    ? process.options.filter(o => isFanoutOption(o.label))
    : [];
}

// Takes a process; returns the options that a task receives one by one, each
// with its identifier in a template: all but its task shaping options, which
// only its options handler reads, and its fanout families (see listFanoutReads).
function listPlainOptions(process: ProgramProcess): [ProgramOption, string][] {
  const fanoutOptions = listFanoutOptions(process);
  return process.options
    .filter(option => !option.taskShaping && !fanoutOptions.includes(option))
    .map(option => [option, toIdentifier(option.label)]);
}

// A fanout family as a template reads it: the engine passes "<base>0",
// "<base>1", ... (never the "-outf-ith" label itself). With a count source
// option, as many as its value, which the template has already read into
// the identifier countId; without one, as many as the tasks of the process
// at the other end of its connections (see _find_fanout_count_process in
// api/script_generation.py), a number that the task does not receive, so
// countId is null and the template counts the options of the family among
// its arguments.
interface FanoutRead {
  option: ProgramOption;
  baseLabel: string;
  id: string;
  countId: string | null;
}

// Takes a process; returns how a template reads each of its fanout families.
function listFanoutReads(process: ProgramProcess): FanoutRead[] {
  return listFanoutOptions(process).map(option => {
    const countSource = process.options.find(o => o.id === option.countSourceOptionId);
    const baseLabel = getFanoutBaseLabel(option.label);
    return {
      option,
      baseLabel,
      id: toIdentifier(baseLabel),
      countId: countSource ? toIdentifier(countSource.label) : null,
    };
  });
}

// Takes the read of a fanout family; returns the identifier, which no option
// has (see toIdentifier), of the number of its options among the arguments.
function getArgsCountId(read: FanoutRead): string {
  return `${read.id}__count`;
}

// Takes the read of a fanout family; returns the lines of a Bash template
// that read "<base-label><idx>" for each index into an array.
function formatFanoutReadLines(read: FanoutRead): string[] {
  const lines: string[] = [];
  // The loop runs up to the value of the count source option, which
  // generateBashTemplate has read before any family, or else up to the
  // number of options of the family found among the arguments
  let countId = read.countId;
  if (countId === null) {
    countId = getArgsCountId(read);
    lines.push(
      `    local ${countId}=0`,
      `    while [ "$(debasher::read_opt_value_from_func_args "${read.baseLabel}\${${countId}}" "$@")" != "\${DEBASHER_OPT_NOT_FOUND}" ]; do`,
      `        ${countId}=$((${countId} + 1))`,
      `    done`,
    );
  }
  lines.push(
    `    local ${read.id}=()`,
    `    local fanout__idx`,
    `    for ((fanout__idx=0; fanout__idx<${countId}; fanout__idx++)); do`,
    `        ${read.id}+=($(debasher::read_opt_value_from_func_args "${read.baseLabel}\${fanout__idx}" "$@"))`,
    `    done`,
  );
  return lines;
}

// Takes a process; returns its Bash template, a function that reads its
// options into local variables.
function generateBashTemplate(process: ProgramProcess): string {
  const lines: string[] = [`${process.name}()`, "{"];

  const optionsWithIds = listPlainOptions(process);
  const reads = listFanoutReads(process);

  if (optionsWithIds.length > 0 || reads.length > 0) {
    lines.push("    # Initialize variables");
    for (const [option, id] of optionsWithIds) {
      if (option.dataType === "None") {
        lines.push(`    local ${id}=0`);
        lines.push(`    if debasher::read_flag_from_func_args "${option.label}" "$@"; then`);
        lines.push(`        ${id}=1`);
        lines.push("    fi");
      } else {
        lines.push(`    local ${id}=$(debasher::read_opt_value_from_func_args "${option.label}" "$@")`);
        if (!option.mandatory) {
          lines.push(`    if [ "\${${id}}" = "\${DEBASHER_OPT_NOT_FOUND}" ]; then`);
          lines.push(`        ${id}=""`);
          lines.push("    fi");
        }
      }
    }
    for (const read of reads) {
      lines.push(...formatFanoutReadLines(read));
    }
    lines.push("");
  }

  lines.push(`    # ${TEMPLATE_MARKER}`);
  lines.push("}");

  return lines.join("\n");
}

// Takes the type of an argument; returns the type that argparse converts it
// to.
function getPythonArgparseType(dataType: OptionDataType): string {
  switch (dataType) {
    case "int":
      return "int";
    case "float":
      return "float";
    default:
      return "str";
  }
}

// Takes the type of an argument; returns the Python literal of its default
// when the option is not given.
function getPythonDefaultLiteral(dataType: OptionDataType): string {
  switch (dataType) {
    case "int":
    case "float":
      return "None";
    default:
      return "''";
  }
}

// Takes an option label; returns the attribute under which argparse keeps
// its value: the label without leading dashes, other dashes as underscores.
function getPythonDest(label: string): string {
  return stripLeadingDashes(label).replace(/-/g, "_");
}

// Takes a process and the type of the argument of each option; returns its
// Python template, which reads its options with argparse.
function generatePythonTemplate(process: ProgramProcess, argumentType: ArgumentType): string {
  const optionsWithIds = listPlainOptions(process);

  const lines: string[] = [
    "import argparse",
    "",
    "parser = argparse.ArgumentParser()",
  ];

  for (const [option, id] of optionsWithIds) {
    const help = JSON.stringify(option.description ?? "");
    // argparse is told the name only where its own would be another
    const dest = getPythonDest(option.label) === id ? "" : `dest='${id}', `;
    if (option.dataType === "None") {
      lines.push(
        `parser.add_argument('${option.label}', ${dest}action='store_true', help=${help})`
      );
    } else if (option.mandatory) {
      lines.push(
        `parser.add_argument('${option.label}', ${dest}type=${getPythonArgparseType(argumentType(option))}, required=True, help=${help})`
      );
    } else {
      lines.push(
        `parser.add_argument('${option.label}', ${dest}type=${getPythonArgparseType(argumentType(option))}, default=${getPythonDefaultLiteral(argumentType(option))}, help=${help})`
      );
    }
  }

  const reads = listFanoutReads(process);

  if (reads.length > 0) {
    // The options of a fanout family are known only once its count is,
    // so they are registered after a first parse of the others, which
    // leaves them among the unknown arguments, where a family without a
    // count source option is counted.
    const countsArgs = reads.some(read => read.countId === null);
    lines.push("", `args, ${countsArgs ? "unknown" : "_"} = parser.parse_known_args()`);
    for (const read of reads) {
      const help = JSON.stringify(read.option.description ?? "");
      let count = `int(args.${read.countId})`;
      if (read.countId === null) {
        count = getArgsCountId(read);
        lines.push(
          `${count} = sum(1 for arg in unknown if arg.startswith('${read.baseLabel}') and arg[${read.baseLabel.length}:].isdigit())`
        );
      }
      lines.push(`for i in range(${count}):`);
      lines.push(
        `    parser.add_argument(f'${read.baseLabel}{i}', type=${getPythonArgparseType(argumentType(read.option))}, required=True, help=${help})`
      );
    }
  }

  lines.push("", "args = parser.parse_args()");

  if (optionsWithIds.length > 0 || reads.length > 0) {
    lines.push("");
    for (const [, id] of optionsWithIds) {
      lines.push(`${id} = args.${id}`);
    }
    for (const read of reads) {
      const count = read.countId === null ? getArgsCountId(read) : `int(${read.countId})`;
      lines.push(`${read.id} = [getattr(args, f'${getPythonDest(read.baseLabel)}{i}') for i in range(${count})]`);
    }
  }

  lines.push("", `# ${TEMPLATE_MARKER}`);

  return lines.join("\n");
}

// Takes the type of an argument; returns the suffix of its option in
// Getopt::Long.
function getGetoptLongSuffix(dataType: OptionDataType): string {
  switch (dataType) {
    case "int":
      return "=i";
    case "float":
      return "=f";
    default:
      return "=s";
  }
}

// Takes the type of an argument; returns the Perl literal of its default
// when the option is not given.
function getPerlDefaultLiteral(dataType: OptionDataType): string {
  switch (dataType) {
    case "None":
      return "0";
    case "int":
    case "float":
      return "0";
    default:
      return '""';
  }
}

// Takes a process and the type of the argument of each option; returns its
// Perl template, which reads its options with Getopt::Long.
function generatePerlTemplate(process: ProgramProcess, argumentType: ArgumentType): string {
  const optionsWithIds = listPlainOptions(process);

  const lines: string[] = [
    "use strict;",
    "use warnings;",
    "use Getopt::Long;",
  ];

  const reads = listFanoutReads(process);

  if (optionsWithIds.length > 0 || reads.length > 0) {
    lines.push("");
    for (const [option, id] of optionsWithIds) {
      lines.push(`my $${id} = ${getPerlDefaultLiteral(argumentType(option))};`);
    }
    for (const read of reads) {
      lines.push(`my @${read.id};`);
    }

    lines.push("");
    if (optionsWithIds.length > 0) {
      if (reads.length > 0) {
        // The options of a fanout family are known only once its count
        // is: the first parse leaves them in @ARGV for the second.
        lines.push('Getopt::Long::Configure("pass_through");');
      }
      const specs = optionsWithIds.map(([option, id]) => {
        const flagName = stripLeadingDashes(option.label);
        const suffix = option.dataType === "None" ? "" : getGetoptLongSuffix(argumentType(option));
        return `"${flagName}${suffix}" => \\$${id}`;
      });
      lines.push(`GetOptions(${specs.join(", ")})`);
      lines.push('    or die "Error in command line arguments\\n";');
    }

    if (reads.length > 0) {
      if (optionsWithIds.length > 0) {
        lines.push('Getopt::Long::Configure("no_pass_through");');
      }
      // A family without a count source option is counted among the
      // arguments that are left
      for (const read of reads.filter(read => read.countId === null)) {
        const flagName = stripLeadingDashes(read.baseLabel);
        lines.push(`my $${getArgsCountId(read)} = grep { /^--?\\Q${flagName}\\E[0-9]+$/ } @ARGV;`);
      }
      const fanoutSpecs = reads.map(read => {
        const flagName = stripLeadingDashes(read.baseLabel);
        const suffix = getGetoptLongSuffix(argumentType(read.option));
        return `(map { my $i = $_; ("${flagName}$i${suffix}" => \\$${read.id}[$i]) } 0 .. $${read.countId ?? getArgsCountId(read)} - 1)`;
      });
      lines.push(`GetOptions(${fanoutSpecs.join(", ")})`);
      lines.push('    or die "Error in command line arguments\\n";');
    }
  }

  lines.push("", `# ${TEMPLATE_MARKER}`);

  return lines.join("\n");
}

// Takes a process; returns its R template, which reads its options from
// commandArgs.
function generateRTemplate(process: ProgramProcess): string {
  const optionsWithIds = listPlainOptions(process);

  const lines: string[] = ["args <- commandArgs(trailingOnly = TRUE)"];

  // The values of a fanout family are kept by label, and taken in order
  // once the count is known: that of its count source option, or, without
  // one, the number of values kept.
  const reads = listFanoutReads(process);

  if (optionsWithIds.length > 0 || reads.length > 0) {
    lines.push("", "parse_args <- function(args) {");

    const defaults = [
      ...optionsWithIds.map(([option, id]) => `${id} = ${option.dataType === "None" ? "FALSE" : '""'}`),
      ...reads.map(read => `${read.id} = list()`),
    ].join(", ");
    lines.push(`  options <- list(${defaults})`);

    lines.push("  i <- 1", "  while (i <= length(args)) {");
    optionsWithIds.forEach(([option, id], index) => {
      const branch = index === 0 ? "if" : "} else if";
      if (option.dataType === "None") {
        lines.push(`    ${branch} (args[i] == "${option.label}") {`);
        lines.push(`      options$${id} <- TRUE`);
      } else {
        lines.push(`    ${branch} (args[i] == "${option.label}") {`);
        lines.push(`      options$${id} <- args[i + 1]`);
        lines.push("      i <- i + 1");
      }
    });
    reads.forEach((read, index) => {
      const branch = optionsWithIds.length + index === 0 ? "if" : "} else if";
      lines.push(`    ${branch} (startsWith(args[i], "${read.baseLabel}") && grepl("^[0-9]+$", substring(args[i], ${read.baseLabel.length + 1}))) {`);
      lines.push(`      options$${read.id}[[args[i]]] <- args[i + 1]`);
      lines.push("      i <- i + 1");
    });
    lines.push("    }", "    i <- i + 1", "  }", "  return(options)", "}");

    lines.push("", "options <- parse_args(args)", "");
    for (const [, id] of optionsWithIds) {
      lines.push(`${id} <- options$${id}`);
    }
    for (const read of reads) {
      const count = read.countId === null ? `length(options$${read.id})` : `as.integer(${read.countId})`;
      lines.push(`${read.id} <- unlist(lapply(seq_len(${count}) - 1, function(k) options$${read.id}[[paste0("${read.baseLabel}", k)]]))`);
    }
  }

  lines.push("", `# ${TEMPLATE_MARKER}`);

  return lines.join("\n");
}

// Takes a process; returns its Groovy template, which reads its options from
// this.args.
function generateGroovyTemplate(process: ProgramProcess): string {
  const optionsWithIds = listPlainOptions(process);

  const lines: string[] = [];

  // As in R: the values of a fanout family are kept by label and taken in
  // order once the count is known.
  const reads = listFanoutReads(process);

  if (optionsWithIds.length > 0 || reads.length > 0) {
    lines.push("def parseArgs(args) {");

    const defaults = [
      ...optionsWithIds.map(([option, id]) => `${id}: ${option.dataType === "None" ? "false" : "''"}`),
      ...reads.map(read => `${read.id}: [:]`),
    ].join(", ");
    lines.push(`    def options = [${defaults}]`, "", "    def i = 0");
    lines.push("    while (i < args.size()) {");
    optionsWithIds.forEach(([option, id], index) => {
      const branch = index === 0 ? "if" : "} else if";
      if (option.dataType === "None") {
        lines.push(`        ${branch} (args[i] == '${option.label}') {`);
        lines.push(`            options.${id} = true`);
      } else {
        lines.push(`        ${branch} (args[i] == '${option.label}' && i + 1 < args.size()) {`);
        lines.push(`            options.${id} = args[i + 1]`);
        lines.push("            i++");
      }
    });
    reads.forEach((read, index) => {
      const branch = optionsWithIds.length + index === 0 ? "if" : "} else if";
      lines.push(`        ${branch} (args[i].startsWith('${read.baseLabel}') && args[i].substring(${read.baseLabel.length}).isInteger() && i + 1 < args.size()) {`);
      lines.push(`            options.${read.id}[args[i]] = args[i + 1]`);
      lines.push("            i++");
    });
    lines.push("        }", "        i++", "    }", "", "    return options", "}");

    lines.push("", "def options = parseArgs(this.args)", "");
    for (const [, id] of optionsWithIds) {
      lines.push(`def ${id} = options.${id}`);
    }
    for (const read of reads) {
      const count = read.countId === null ? `options.${read.id}.size()` : `(${read.countId} as String).toInteger()`;
      lines.push(`def ${read.id} = (0..<${count}).collect { options.${read.id}['${read.baseLabel}' + it] }`);
    }
  }

  lines.push("", `// ${TEMPLATE_MARKER}`);

  return lines.join("\n");
}

// Takes a program and one of its processes; returns the template of the
// process in its language, the first code, which reads its options. The
// program tells what reaches the process through its connections.
export function generateCodeTemplate(program: Program, process: ProgramProcess): string {
  switch (process.language) {
    case "python":
      return generatePythonTemplate(process, getArgumentTypeOf(program, process));
    case "perl":
      return generatePerlTemplate(process, getArgumentTypeOf(program, process));
    case "r":
      return generateRTemplate(process);
    case "groovy":
      return generateGroovyTemplate(process);
    case "bash":
    default:
      return generateBashTemplate(process);
  }
}

// The name of each language as a code prompt writes it, and the tag of a
// fenced code block of that language.
export const LANGUAGE_NAMES: Record<ProcessLanguage, string> = {
  bash: "Bash",
  python: "Python",
  perl: "Perl",
  r: "R",
  groovy: "Groovy",
};

// The interpreter that the engine runs the process file of a language
// with (DEBASHER_HEREDOC_INTERPRETERS in engine/debasher_lib.sh), given the
// file and the options of the task.
const INTERPRETERS: Record<Exclude<ProcessLanguage, "bash">, string> = {
  python: "python3",
  perl: "perl",
  r: "Rscript",
  groovy: "groovy",
};

// The extension of the process file that saving chooses for a language
// (EXTENSION_BY_LANGUAGE in api/topology.py).
const EXTENSIONS: Record<ProcessLanguage, string> = {
  bash: "sh",
  python: "py",
  perl: "pl",
  r: "R",
  groovy: "groovy",
};

// Takes a language, the name of a process and the process file that the
// program was loaded with, if any; returns the language rules of a code
// prompt: how the engine runs the code of the process, and how the templates
// above read its options. The rules live here, beside the templates, so that
// a change to either is made in one place.
export function buildLanguageRules(language: ProcessLanguage, processName: string, codeFile?: string): string[] {
  // Without a process file, the one that saving chooses
  const file = codeFile || `${processName}.${EXTENSIONS[language]}`;
  const own =
    language === "bash"
      ? [
          `- The process is a Bash function named \`${processName}\`, which the engine calls with the option list of a task as its arguments: each option as its label followed by its value, and a flag as its label alone.`,
          '- Read the value of an option with `debasher::read_opt_value_from_func_args "<label>" "$@"`, which prints `${DEBASHER_OPT_NOT_FOUND}` when the option is not given, and test a flag with `debasher::read_flag_from_func_args "<label>" "$@"`.',
          "- Declare the variables of the function with `local`, and end it with `return 0` on success and another status on failure.",
          "- Call the functions of the engine by their `debasher::` names. They also answer to their names without the prefix, so existing code that uses those works and is left as it is.",
          '- A script that comes with the program is a user file of its home directory: run it with its interpreter, as in `python "${DEBASHER_PROCESS_MODULE_DIR}/<script>.py" <arguments> || return 1`, never by an absolute path nor one relative to the current directory. Data that the process reads comes through its options instead.',
        ]
      : [
          `- The process is a whole ${LANGUAGE_NAMES[language]} program, written in its process file (\`${file}\`, the one program.yaml names), which the engine runs as \`${INTERPRETERS[language]} ${file}\` with the option list of a task as its command line arguments: each option as its label followed by its value, and a flag as its label alone.`,
          "- The code runs from its file, so it may import a module beside it in the home directory. It finds a script that comes with the program, to run it, in the home directory too, which the environment variable `DEBASHER_PROCESS_MODULE_DIR` names; data that it reads comes through its options instead.",
          "- The program ends with exit status 0 on success and another status on failure.",
        ];
  return [
    ...own,
    "- The value of an output option names where the process writes what it produces: a file, a directory or a FIFO. The process writes there: what it prints to its standard output goes to a file of the task that no other process reads.",
    "- A FIFO is read until its end. An output FIFO is closed once everything is written, since only then does its reader see the end; a process at the other end of a FIFO runs at the same time.",
  ];
}
