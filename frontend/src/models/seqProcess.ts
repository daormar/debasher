import type { AliasOptMapping, GroupSource, ProcessFiles, ProcessLanguage } from "./process";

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
 * no function of the name, and a list of values for the time. Whether a name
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
