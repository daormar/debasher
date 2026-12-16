import type { ProgramEdge } from "./edge";
import type { ProgramProcess } from "./process";
import type { SeqProcess } from "./seqProcess";

export interface ExecutionOptions {

  scheduler: string;

  // All fields below are optional debasher_exec flags: an empty/falsy
  // value means "not given", so debasher_exec falls back to its own
  // default (see ExecutionOptionsEditor and execution.py's
  // _prepare_debasher_exec_command).

  // --builtinsched-cpus <int> (BUILTIN scheduler only).
  builtinSchedCpus?: string;

  // --builtinsched-mem <int> (BUILTIN scheduler only). Despite the
  // "<int>" in debasher_exec's own --help, it accepts a plain number
  // (MB) or one with a K/M/G/T suffix (see
  // debasher::_convert_mem_value_to_mb): free-form text, not an
  // integer input.
  builtinSchedMem?: string;

  // --dflt-nodes <string> (SLURM scheduler only): a node list passed
  // straight through to sbatch's -w, e.g. "node01,node02" or
  // "node[01-04]": not an index/count despite living next to the
  // (actually numeric) cpus/mem options above.
  dfltNodes?: string;

  // --dflt-throttle <string>: max concurrent tasks for a job array,
  // applied by both schedulers (see
  // debasher::_get_scheduler_throttle). Empty means unthrottled.
  dfltThrottle?: string;

  // --rerun-outdated-procs
  rerunOutdatedProcs?: boolean;

  // --conda-support
  condaSupport?: boolean;

  // --docker-support
  dockerSupport?: boolean;

  // Only for a resident program: the period, in seconds, of the snapshots
  // that "Run program" starts once the program is launched
  // (debasher_snapshot_resident --every). Empty for no periodic snapshots.
  snapshotEverySecs?: string;

}

// The scheduler of a program that names none, as program_import.py's own
// default.
export const DEFAULT_SCHEDULER = "BUILTIN";

// Chosen when the program is created, and never changed afterwards: the
// two types accept different processes and connections.
export type ProgramType = "general" | "resident";

// The durability mode of a resident program (see "The non-durable mode" in
// doc/design_doc_resident.md): durable, where every node keeps an input log
// and checkpoints and comes back from a crash or a stop with its state, or
// non-durable, where it keeps neither and starts again. Only a resident
// program has one; the engine refuses to change it over the state of a run.
export type Durability = "durable" | "non-durable";

// The durability modes as the user chooses them: for a new program, and later
// in "Set execution options", over a clean output directory.
export const DURABILITY_MODES: { value: Durability; label: string; description: string }[] = [
  {
    value: "durable",
    label: "Durable",
    description:
      "Every node keeps an input log and checkpoints: it comes back from a " +
      "crash or a stop with the state it had. Its process_data has to be " +
      "deterministic, and the program takes snapshots regularly.",
  },
  {
    value: "non-durable",
    label: "Non-durable",
    description:
      "No input log, checkpoints or rounds: a node that crashes or stops " +
      "starts again with its initial state. For nodes whose state is not " +
      "worth keeping, or cannot be captured.",
  },
];

export interface Program {

  id: string;

  name: string;

  programType: ProgramType;
  // Only for a resident program; absent in a program saved before the mode
  // existed, which is durable.
  durability?: Durability;

  description: string;

  preamble: string;

  envVars: Record<string, string>;

  // Directory the program's artifact (program.yaml and the files of its
  // processes) and .sh script are saved to (via the toolbar's "Save"
  // button), distinct from outputDir, which is where a run's results are
  // written.
  homeDir: string;

  // The digest (a hash of the files of the artifact and of the output
  // directory) that the program was loaded with, or saved as; every request
  // that writes the program names it, and the backend refuses the write when
  // the program on disk has another (see api/digestConflict.ts). Absent from
  // a program not loaded from disk.
  digest?: string;

  outputDir: string;

  // Absolute directory of the .sh this program was imported from (empty
  // for a program that wasn't imported). A relative
  // AdditionalSpecs.externalAlias of a process is resolved against this
  // directory when the first save copies that file into the home directory.
  importDir: string;

  executionOptions: ExecutionOptions;

  programOptions: Record<string, string>;

  // Names of the module-level shared directories declared for this
  // program, each becoming one debasher::define_shared_dir call in the
  // generated <name>_shared_dirs function (see script_generation.py's
  // _add_shared_dirs_func).
  sharedDirs: string[];

  processes: ProgramProcess[];

  // The sequential processes of the program, never in a resident program
  // (see models/seqProcess.ts).
  seqProcesses: SeqProcess[];

  edges: ProgramEdge[];

}
