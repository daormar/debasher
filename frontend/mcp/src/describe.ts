import { findFanoutCountProcesses } from "../../src/models/connections";
import type { ProgramEdge } from "../../src/models/edge";
import { isLabelEdge } from "../../src/models/edge";
import { isFanoutOption } from "../../src/models/option";
import type { ProgramOption } from "../../src/models/option";
import { DEFAULT_COMPUTATIONAL_SPECS } from "../../src/models/process";
import type { ComputationalSpecs, ProgramProcess } from "../../src/models/process";
import type { Program } from "../../src/models/program";
import type { SeqProcess } from "../../src/models/seqProcess";

// The program as the answers of the MCP tools show it: short text for a
// model to read, one line per process, option and connection, naming each
// by its name or label and never by an id.

// Takes a text; returns it as a JSON string, between double quotes and escaped.
function quoteText(text: string): string {
  return JSON.stringify(text);
}

// Takes an object; returns its fields that are set (neither empty, false nor an
// empty list) as "key=value", joined by commas.
function formatSetFields(fields: object): string {
  return Object.entries(fields)
    .filter(([, value]) => value !== undefined && value !== null && value !== "" && value !== false)
    .filter(([, value]) => !(Array.isArray(value) && value.length === 0))
    .map(([key, value]) => `${key}=${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join(", ");
}

// Takes the computational specifications of a process; returns them as
// "key=value" text, with "(default)" for each of cpus, mem and time that they
// do not give, which script generation writes in its place (a sequential
// process has no defaults).
function formatProcessSpecs(specs: ComputationalSpecs): string {
  const defaults = Object.entries(DEFAULT_COMPUTATIONAL_SPECS)
    .filter(([key]) => specs[key as keyof typeof DEFAULT_COMPUTATIONAL_SPECS] == null)
    .map(([key, value]) => `${key}=${value} (default)`);
  return [formatSetFields(specs), ...defaults].filter(Boolean).join(", ");
}

// Takes a process and the id of one of its options; returns the label of that
// option, or undefined when no option has the id.
function findOptionLabel(process: ProgramProcess, optionId: string | undefined): string | undefined {
  return process.options.find(option => option.id === optionId)?.label;
}

// Takes the program (or undefined), a process and one of its options; returns
// where the fanout family of the option takes its count from: its count source
// option, or else the number of tasks of the process at the other end of its
// connections, named when `program` is given; null for an option outside a
// fanout family of a standard process.
function describeCountSource(program: Program | undefined, process: ProgramProcess, option: ProgramOption): string | null {
  if (option.countSourceOptionId) {
    return `count from ${findOptionLabel(process, option.countSourceOptionId)}`;
  }
  if (process.optionsHandler.mode !== "standard" || !isFanoutOption(option.label)) {
    return null;
  }
  const ends = program ? findFanoutCountProcesses(program, process, option) : [];
  return ends.length === 1
    ? `count from the tasks of ${ends[0].name}`
    : "count from the tasks of the process at the other end of its connections";
}

// Takes a process, one of its options and, optionally, the program; returns the
// option as one line: its label, its traits between parentheses and its
// description.
export function formatOptionLine(process: ProgramProcess, option: ProgramOption, program?: Program): string {
  const traits = [
    option.direction,
    option.dataType,
    option.channel !== "none" ? `channel ${option.channel}` : null,
    option.mirror ? "mirrored" : null,
    option.fifoTag === "external" ? "external input" : null,
    option.commandLine ? "command line" : null,
    option.taskShaping ? "task shaping" : null,
    option.fromProcessSpec ? "from process spec" : null,
    option.mandatory ? "mandatory" : null,
    describeCountSource(program, process, option),
    option.value ? `value ${quoteText(option.value)}` : null,
    option.subpath ? `subpath ${quoteText(option.subpath)}` : null,
  ].filter(Boolean);
  const description = option.description ? `: ${option.description}` : "";
  return `${option.label} (${traits.join(", ")})${description}`;
}

// Takes a process; returns its name with its traits between parentheses (node
// kind, initiator, language, mode of the options handler, the program it was
// added with).
function formatProcessHeader(process: ProgramProcess): string {
  const traits = [
    process.nodeKind ?? null,
    process.initiator ? "initiator" : null,
    process.nodeKind ? null : process.language,
    process.optionsHandler.mode !== "standard" ? `options handler ${process.optionsHandler.mode}` : null,
    process.groupSource ? `added with program ${quoteText(process.groupSource.programName)}` : null,
  ].filter(Boolean);
  return `${process.name} (${traits.join(", ")})`;
}

// Takes the program and one of its processes; returns the lines of the process:
// its header, its description and one line per option.
function formatProcessLines(program: Program, process: ProgramProcess): string[] {
  return [
    formatProcessHeader(process),
    ...(process.description ? [`  ${process.description}`] : []),
    ...process.options.map(option => `  ${formatOptionLine(process, option, program)}`),
  ];
}

// Takes a sequential process; returns it as one line: its name, its traits and
// its description.
function formatSeqProcessLine(seqProcess: SeqProcess): string {
  const traits = [
    seqProcess.language,
    seqProcess.additionalSpecs.sched === "SLURM" ? "steps on Slurm" : null,
    seqProcess.groupSource ? `added with program ${quoteText(seqProcess.groupSource.programName)}` : null,
  ].filter(Boolean);
  const description = seqProcess.description ? `: ${seqProcess.description}` : "";
  return `${seqProcess.name} (${traits.join(", ")})${description}`;
}

// Takes a program and some of its edges, all of them by default; returns one
// line per edge, "process label -> process label", with a label edge marked
// as such.
export function formatConnectionLines(program: Program, edges: ProgramEdge[] = program.edges): string[] {
  const byId = new Map(program.processes.map(process => [process.id, process]));
  return edges.map(edge => {
    const source = byId.get(edge.sourceProcessId);
    const target = byId.get(edge.targetProcessId);
    return (
      `${source?.name} ${source && findOptionLabel(source, edge.sourceOptionId)} -> ` +
      `${target?.name} ${target && findOptionLabel(target, edge.targetOptionId)}` +
      (isLabelEdge(edge) ? " (drawn as a label edge)" : "")
    );
  });
}

// Takes a title and lines; returns the lines indented under "title:", or
// "title: none" when there are none.
function formatSection(title: string, lines: string[]): string[] {
  return lines.length === 0 ? [`${title}: none`] : [`${title}:`, ...lines.map(line => `  ${line}`)];
}

// Takes a program; returns the lines of its settings: everything but its
// processes and connections.
export function formatSettingsLines(program: Program): string[] {
  return [
    `Program ${quoteText(program.name)} (${program.programType}${program.programType === "resident" ? `, ${program.durability ?? "durable"}` : ""})`,
    `Home directory: ${program.homeDir || "(not saved)"}`,
    `Output directory: ${program.outputDir || "(not set)"}`,
    ...(program.description ? [`Description: ${program.description}`] : []),
    ...formatSection("Preamble", program.preamble ? program.preamble.split("\n") : []),
    ...formatSection("Environment variables", Object.entries(program.envVars).map(([name, value]) => `${name}=${value}`)),
    `Execution options: ${formatSetFields(program.executionOptions)}`,
    ...formatSection("Program options", Object.entries(program.programOptions).map(([label, value]) => `${label} ${value}`)),
    ...(program.sharedDirs.length > 0 ? [`Shared directories: ${program.sharedDirs.join(", ")}`] : []),
  ];
}

// Takes a program; returns it whole as text (settings, processes, sequential
// processes and connections), without the code of its processes.
export function describeProgram(program: Program): string {
  return [
    ...formatSettingsLines(program),
    ...formatSection("Processes", program.processes.flatMap(process => formatProcessLines(program, process))),
    ...(program.programType === "general"
      ? formatSection("Sequential processes", program.seqProcesses.map(formatSeqProcessLine))
      : []),
    ...formatSection("Connections", formatConnectionLines(program)),
  ].join("\n");
}

// Takes a process; returns a title and a code (undefined when empty) for each
// of its additional methods, and for the Conda environments and Docker images
// that it gives as data in their place, the title saying which code is Python.
function listMethodCodes(process: ProgramProcess): [string, string | undefined][] {
  const { skipLanguage, condaEnvs, dockerImgs, ...codes } = process.additionalMethods;
  return [
    ...Object.entries(codes).map(([name, code]): [string, string | undefined] =>
      [`Method ${name}${name === "skipCode" && skipLanguage === "python" ? " (Python)" : ""}`, code]),
    ["Conda environments (data)", condaEnvs?.length ? condaEnvs.map(env => `${env.name} ${env.file}`).join("\n") : undefined],
    ["Docker images (data)", dockerImgs?.length ? dockerImgs.join("\n") : undefined],
  ];
}

// Takes a process; returns the title and the code (undefined when there is
// none) of its options handler, the title saying when the code is Python.
function getHandlerCode(process: ProgramProcess): [string, string | undefined] {
  const { arrayCode, generatorSizeCode, manualCode, language } = process.optionsHandler;
  const code = arrayCode ?? generatorSizeCode ?? manualCode;
  return [`Options handler code${language === "python" && !manualCode ? " (Python)" : ""}`, code];
}

// Takes a title of listMethodCodes or getHandlerCode; returns it with a lowercase
// first letter, as listSelfContainedLines writes it after the name of the process.
function lowercaseFirstLetter(title: string): string {
  return title.charAt(0).toLowerCase() + title.slice(1);
}

// Takes a title and a code; returns "title:" and the code, or nothing when the
// code is empty.
function formatCodeBlock(title: string, code: string | undefined): string[] {
  return code ? [`${title}:`, code] : [];
}

// Takes a process; returns, as one line, the files of the artifact that hold
// its code, as program.yaml names them; nothing for a process not yet saved.
function formatFilesLine(process: ProgramProcess): string[] {
  const files = process.files;
  if (!files) {
    return [];
  }
  const named = [
    files.code ? `code ${files.code}` : null,
    files.tasks ? `tasks ${files.tasks}` : null,
    ...Object.entries(files.methods ?? {}).map(([method, path]) => `method ${method} ${path}`),
  ].filter(Boolean);
  return named.length === 0 ? [] : [`Files: ${named.join(", ")}`];
}

// Takes a program and one of its processes; returns the process in full as
// text: its options, files, specifications, connections and code.
export function describeProcess(program: Program, process: ProgramProcess): string {
  const { computationalSpecs, additionalSpecs, nodeCode } = process;
  const connections = formatConnectionLines(
    program,
    program.edges.filter(edge => edge.sourceProcessId === process.id || edge.targetProcessId === process.id)
  );
  return [
    ...formatProcessLines(program, process),
    ...formatFilesLine(process),
    `Computational specs: ${formatProcessSpecs(computationalSpecs)}`,
    `Additional specs: ${formatSetFields(additionalSpecs) || "none"}`,
    ...formatSection("Connections", connections),
    ...formatCodeBlock(...getHandlerCode(process)),
    ...listMethodCodes(process).flatMap(([title, code]) => formatCodeBlock(title, code)),
    ...(nodeCode
      ? Object.entries(nodeCode).flatMap(([part, code]) => formatCodeBlock(`Node code ${part}`, code))
      : formatCodeBlock("Code", process.code)),
  ].join("\n");
}

// Takes a sequential process; returns it in full as text, its code included.
export function describeSeqProcess(seqProcess: SeqProcess): string {
  return [
    formatSeqProcessLine(seqProcess),
    `Computational specs: ${formatSetFields(seqProcess.computationalSpecs) || "none"}`,
    `Additional specs: ${formatSetFields(seqProcess.additionalSpecs) || "none"}`,
    ...formatCodeBlock("Code", seqProcess.code),
  ].join("\n");
}

// Takes a prefix and lines; returns each line with the prefix before it.
function prefixLines(prefix: string, lines: string[]): string[] {
  return lines.map(line => `${prefix}${line}`);
}

// Takes a prefix and a code; returns each line of the code after the prefix, or
// nothing when the code is empty.
function formatCodeLines(prefix: string, code: string | undefined): string[] {
  return code ? prefixLines(prefix, code.split("\n")) : [];
}

// Takes a program; returns every line of it, code included, each saying on its
// own what it belongs to, so that a line that changes is understood without the
// lines around it.
function listSelfContainedLines(program: Program): string[] {
  return [
    // The lines of the settings that hold a list are given apart below.
    ...formatSettingsLines(program).filter(line => !line.startsWith("  ") && !line.endsWith(":")),
    ...formatCodeLines("Preamble | ", program.preamble),
    ...Object.entries(program.envVars).map(([name, value]) => `Environment variable ${name}=${value}`),
    ...Object.entries(program.programOptions).map(([label, value]) => `Program option ${label} ${value}`),
    ...program.processes.flatMap(process => {
      const { computationalSpecs, additionalSpecs, nodeCode } = process;
      const at = `Process ${process.name}`;
      return [
        `${at}: ${formatProcessHeader(process)}`,
        ...(process.description ? [`${at} description: ${process.description}`] : []),
        ...process.options.map(option => `${at} option ${formatOptionLine(process, option, program)}`),
        `${at} computational specs: ${formatProcessSpecs(computationalSpecs)}`,
        `${at} additional specs: ${formatSetFields(additionalSpecs) || "none"}`,
        ...formatCodeLines(`${at} ${lowercaseFirstLetter(getHandlerCode(process)[0])} | `, getHandlerCode(process)[1]),
        ...listMethodCodes(process).flatMap(([title, code]) => formatCodeLines(`${at} ${lowercaseFirstLetter(title)} | `, code)),
        ...(nodeCode
          ? Object.entries(nodeCode).flatMap(([part, code]) => formatCodeLines(`${at} node code ${part} | `, code))
          : formatCodeLines(`${at} code | `, process.code)),
        `${at} position: ${process.position.x}, ${process.position.y}`,
      ];
    }),
    ...program.seqProcesses.flatMap(seqProcess => [
      `Sequential process ${formatSeqProcessLine(seqProcess)}`,
      `Sequential process ${seqProcess.name} computational specs: ${formatSetFields(seqProcess.computationalSpecs) || "none"}`,
      `Sequential process ${seqProcess.name} additional specs: ${formatSetFields(seqProcess.additionalSpecs) || "none"}`,
      ...formatCodeLines(`Sequential process ${seqProcess.name} code | `, seqProcess.code),
    ]),
    ...formatConnectionLines(program).map(line => `Connection ${line}`),
  ];
}

/**
 * Takes a program before and after some edits; returns the lines that one has
 * and the other does not (see listSelfContainedLines), "-" before a line removed
 * and "+" before a line added, in the order of a longest common subsequence of
 * the two, or "(nothing changes)".
 */
export function describeChanges(before: Program, after: Program): string {
  const beforeLines = listSelfContainedLines(before);
  const afterLines = listSelfContainedLines(after);
  // commonLength[i][j]: the length of a longest common subsequence of
  // beforeLines[i..] and afterLines[j..]. The table is filled from the end,
  // since each cell depends on the one to its right, the one below and the
  // diagonal.
  const commonLength = Array.from(
    { length: beforeLines.length + 1 },
    () => Array.from({ length: afterLines.length + 1 }, () => 0)
  );
  for (let i = beforeLines.length - 1; i >= 0; i--) {
    for (let j = afterLines.length - 1; j >= 0; j--) {
      commonLength[i][j] = beforeLines[i] === afterLines[j]
        ? commonLength[i + 1][j + 1] + 1
        : Math.max(commonLength[i + 1][j], commonLength[i][j + 1]);
    }
  }
  // Both lists are walked together: a line found in both is skipped as
  // unchanged; otherwise the side whose next step keeps the longer common
  // subsequence moves on, which tells a line removed from a line added
  const lines: string[] = [];
  let i = 0;
  let j = 0;
  while (i < beforeLines.length || j < afterLines.length) {
    if (i < beforeLines.length && j < afterLines.length && beforeLines[i] === afterLines[j]) {
      i++;
      j++;
    } else if (
      i < beforeLines.length &&
      // On a tie the removed line goes first, so that a changed line shows
      // as "-" then "+"
      (j === afterLines.length || commonLength[i + 1][j] >= commonLength[i][j + 1])
    ) {
      lines.push(`- ${beforeLines[i++]}`);
    } else {
      lines.push(`+ ${afterLines[j++]}`);
    }
  }
  return lines.length > 0 ? lines.join("\n") : "(nothing changes)";
}

// Takes a text and a count; returns the last `count` lines of the text after a
// line that says how many there were, or the whole text when `count` is 0 or
// the text is not longer.
export function keepLastLines(text: string, count: number): string {
  const lines = text.replace(/\n$/, "").split("\n");
  if (count <= 0 || lines.length <= count) {
    return text;
  }
  return [`(the last ${count} of ${lines.length} lines)`, ...lines.slice(-count)].join("\n");
}
