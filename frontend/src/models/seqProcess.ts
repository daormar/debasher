import type { AliasOptMapping, GroupSource, ProcessFiles, ProcessLanguage } from "./process";
import { findSpecsNumberProblem } from "./process";

// The computational specifications that a sequential process may have,
// each optional: they become options of srun when a task runs it as a step
// on Slurm, and the built-in scheduler uses none of them.
export interface SeqComputationalSpecs {

  cpus?: number;

  mem?: number;

  time?: string;

}

// The scheduler of the steps of a sequential process: its steps run in the
// shell of the task unless it names SLURM, which sends them through srun.
export type SeqProcessScheduler = "BUILTIN" | "SLURM";

// The additional specifications that the engine accepts on a sequential
// process: "processdeps" and "force" belong to a scheduled process only.
export interface SeqAdditionalSpecs {

  alias?: string;

  aliasOptMap?: AliasOptMapping[];

  externalAlias?: string;

  // "sched", the scheduler of its steps; none (or null, which a named edit
  // gives to unset it) means the built-in one, whatever the scheduler of
  // the run.
  sched?: SeqProcessScheduler | null;

}

/**
 * A sequential process of the program (debasher::add_debasher_seq_process):
 * code that a process runs as a step with debasher::seq_execute, kept beside
 * the processes since any of them may run it. It has no options, options
 * handler, additional methods or position, and it is not drawn on the canvas
 * (see "Sequential processes in the web UI" in doc/design_doc_webui.md). A
 * resident program has none.
 */
export interface SeqProcess {

  id: string;

  name: string;

  description: string;

  language: ProcessLanguage;

  code: string;

  computationalSpecs: SeqComputationalSpecs;

  additionalSpecs: SeqAdditionalSpecs;

  groupSource?: GroupSource;

  // Only `code` is used (see ProcessFiles).
  files?: ProcessFiles;

}

// Takes the name and the language of a sequential process; returns the code
// it starts with: a Bash function of its name that does nothing, or no code
// in another language.
export function makeDefaultSeqCode(name: string, language: ProcessLanguage): string {
  return language === "bash" ? `${name}()\n{\n    :\n}` : "";
}

// Takes a name and, optionally, an id; returns a new sequential process in
// Bash with the code it starts with and no specifications.
export function createSeqProcess(name: string, id: string = crypto.randomUUID()): SeqProcess {
  return {
    id,
    name,
    description: "",
    language: "bash",
    code: makeDefaultSeqCode(name, "bash"),
    computationalSpecs: {},
    additionalSpecs: {},
  };
}

// Takes a sequential process and some of its fields; returns it with them
// set, and with code still as it started following a new name or language.
export function applySeqProcessChanges(seqProcess: SeqProcess, changes: Partial<SeqProcess>): SeqProcess {
  const changed = { ...seqProcess, ...changes };
  // A Bash function named after the old name would not implement it
  const untouched = seqProcess.code === makeDefaultSeqCode(seqProcess.name, seqProcess.language);
  if (untouched && changes.code === undefined && (changes.name !== undefined || changes.language !== undefined)) {
    changed.code = makeDefaultSeqCode(changed.name, changed.language);
  }
  return changed;
}

// Takes a text; returns it with every character that a regular expression
// reads otherwise escaped.
function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// Takes Bash code and a name; returns true when the code defines a function
// of that name, as the engine needs for a sequential process without an
// alias.
export function definesBashFunction(code: string, name: string): boolean {
  const escaped = escapeRegExp(name);
  return new RegExp(
    `^\\s*(function\\s+${escaped}(\\s*\\(\\s*\\)|\\s|$)|${escaped}\\s*\\(\\s*\\))`,
    "m"
  ).test(code);
}

/**
 * Takes the sequential processes of a program and the names of its
 * processes; returns the first problem that the engine would refuse, or
 * null: a blank name, a name shared by two of them or by a process, whatever
 * the case, an alias together with an external alias, Bash code that defines
 * no function of the name, CPUs or memory that is not a positive whole
 * number, and a list of values for the time. Whether a name
 * follows the rules of a process name is left to the backend, as for a
 * process.
 */
export function findSeqProcessesProblem(
  seqProcesses: SeqProcess[],
  processNames: string[]
): string | null {

  // Names compared without regard to case, as those of processes (see
  // findProcessNameProblem)
  const taken = new Map(processNames.map(name => [name.toLowerCase(), name]));
  const seen = new Map<string, string>();

  for (const seqProcess of seqProcesses) {
    const name = seqProcess.name.trim();
    if (!name) {
      return "A sequential process has no name.";
    }
    const key = name.toLowerCase();
    const process = taken.get(key);
    if (process !== undefined) {
      return `"${name}" and the process "${process}" have one name, whatever the case: rename one.`;
    }
    const other = seen.get(key);
    if (other !== undefined) {
      return `Two sequential processes, "${other}" and "${name}", have one name, whatever the case: rename one.`;
    }
    seen.set(key, name);
    const hasAlias = seqProcess.additionalSpecs.alias || seqProcess.additionalSpecs.externalAlias;
    if (seqProcess.additionalSpecs.alias && seqProcess.additionalSpecs.externalAlias) {
      return `"${name}" has both an alias and an external alias: give only one.`;
    }
    if (!hasAlias && seqProcess.language === "bash" && !definesBashFunction(seqProcess.code, name)) {
      return `The Bash code of "${name}" does not define a function "${name}", which the step runs.`;
    }
    const numberProblem = findSpecsNumberProblem(`Sequential process "${name}"`, seqProcess.computationalSpecs);
    if (numberProblem) {
      return numberProblem;
    }
    // The memory is a number in the model, and so never a list
    const time = seqProcess.computationalSpecs.time;
    if (time?.includes(",")) {
      return `"${name}" gives a list of values for its time (${time}), but a step runs only once: give it a single value.`;
    }
  }

  return null;

}

// Takes the alias option map of the model; returns it as the engine writes
// alias_opt_map, "OLD:NEW,OLD:NEW".
export function formatAliasOptMap(mappings: AliasOptMapping[] | undefined): string {
  return (mappings ?? []).map(mapping => `${mapping.fromLabel}:${mapping.toLabel}`).join(",");
}

// Takes an alias option map as "OLD:NEW,OLD:NEW"; returns it as the list of
// the model, blank entries left out.
export function parseAliasOptMap(text: string): AliasOptMapping[] {
  return text
    .split(",")
    .map(pair => pair.trim())
    .filter(pair => pair !== "")
    .map(pair => {
      const [fromLabel, ...rest] = pair.split(":");
      return { fromLabel: fromLabel.trim(), toLabel: rest.join(":").trim() };
    });
}

// Takes an alias option map as "OLD:NEW,OLD:NEW"; returns its first entry
// that is not a pair of labels, or undefined when every entry is one.
function findBadAliasOptMapEntry(text: string): string | undefined {
  return text
    .split(",")
    .map(pair => pair.trim())
    .filter(pair => pair !== "")
    .find(pair => {
      const [fromLabel, ...rest] = pair.split(":");
      return rest.length === 0 || fromLabel.trim() === "" || rest.join(":").trim() === "";
    });
}

// The fields of the specifications of a sequential process that the dialog
// keeps as the user types them, converted only when the dialog is saved.
export interface SeqSpecTexts {
  cpus: string;
  mem: string;
  time: string;
  alias: string;
  externalAlias: string;
  aliasOptMap: string;
}

// A sequential process as the dialog edits it: its other fields, and its
// specifications as text.
export interface SeqProcessDraft {
  seqProcess: SeqProcess;
  texts: SeqSpecTexts;
}

// Takes a sequential process; returns its draft, its specifications written
// as text.
export function makeSeqProcessDraft(seqProcess: SeqProcess): SeqProcessDraft {
  const { computationalSpecs: comp, additionalSpecs: add } = seqProcess;
  return {
    seqProcess,
    texts: {
      cpus: comp.cpus?.toString() ?? "",
      mem: comp.mem?.toString() ?? "",
      time: comp.time ?? "",
      alias: add.alias ?? "",
      externalAlias: add.externalAlias ?? "",
      aliasOptMap: formatAliasOptMap(add.aliasOptMap),
    },
  };
}

/**
 * Takes a draft; returns its sequential process with the specifications
 * read from their text, the spaces around each one left out and a blank one
 * unset, or the first problem of the text, which names the field: CPUs or
 * memory that is not a positive whole number, or an entry of the option map
 * that is not OLD:NEW.
 */
export function parseSeqProcessDraft(draft: SeqProcessDraft): { seqProcess: SeqProcess } | { problem: string } {

  const { seqProcess, texts } = draft;
  const name = seqProcess.name.trim();

  // A field whose text is as the draft began keeps its value as it was,
  // unchecked, so that saving the dialog untouched changes nothing in the
  // program, and a value that came from a module does not block the dialog
  const original = makeSeqProcessDraft(seqProcess).texts;

  // The engine compares both with the integer arithmetic of Bash, and Slurm
  // takes whole numbers; a value changed in silence would run otherwise
  const numbers: Record<"cpus" | "mem", number | undefined> = { cpus: undefined, mem: undefined };
  for (const [field, what] of [["cpus", "CPUs"], ["mem", "Memory"]] as const) {
    const text = texts[field].trim();
    if (texts[field] !== original[field] && text !== "" && !/^[1-9][0-9]*$/.test(text)) {
      return { problem: `${what} of "${name}": "${text}" is not a positive whole number.` };
    }
    numbers[field] = text === "" ? undefined : Number(text);
  }

  const badEntry = texts.aliasOptMap === original.aliasOptMap ? undefined : findBadAliasOptMapEntry(texts.aliasOptMap);
  if (badEntry !== undefined) {
    return { problem: `Option map of the alias of "${name}": "${badEntry}" is not a pair OLD:NEW.` };
  }

  const { computationalSpecs: comp, additionalSpecs: add } = seqProcess;
  const read = <T,>(field: keyof SeqSpecTexts, kept: T, parsed: T): T =>
    texts[field] === original[field] ? kept : parsed;
  const optional = (text: string) => text.trim() || undefined;
  const mappings = parseAliasOptMap(texts.aliasOptMap);

  return {
    seqProcess: {
      ...seqProcess,
      computationalSpecs: {
        ...comp,
        cpus: read("cpus", comp.cpus, numbers.cpus),
        mem: read("mem", comp.mem, numbers.mem),
        time: read("time", comp.time, optional(texts.time)),
      },
      additionalSpecs: {
        ...add,
        alias: read("alias", add.alias, optional(texts.alias)),
        externalAlias: read("externalAlias", add.externalAlias, optional(texts.externalAlias)),
        aliasOptMap: read("aliasOptMap", add.aliasOptMap, mappings.length > 0 ? mappings : undefined),
      },
    },
  };

}
