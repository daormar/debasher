export type OptionDirection = "input" | "output";

export type OptionDataType = "int" | "float" | "string" | "file" | "dir" | "None";

// How the value is delivered, independent of its type: see
// api/models.py's ProgramOption.channel for the full rationale
// (value_desc and process_outdir are output-only; fifo and shared_dir
// aren't direction-restricted). A "shared_dir" option's value names one
// of Program.sharedDirs rather than holding a literal value, and a
// "process_outdir" option's value holds nothing.
export type OptionChannel = "none" | "value_desc" | "fifo" | "shared_dir" | "process_outdir";

// The option channels that name a directory, and so take a subpath.
export const DIRECTORY_CHANNELS: ReadonlySet<OptionChannel> = new Set(["shared_dir", "process_outdir"]);

export interface ProgramOption {
  id: string;
  label: string;
  direction: OptionDirection;
  dataType: OptionDataType;
  channel: OptionChannel;
  // Only meaningful when channel === "fifo" && direction === "output"
  // (this process writes to the fifo): duplicates every line written
  // into a separate mirror log file the canvas's "Watch FIFO" action
  // can poll, without stealing data from the fifo's real reader: see
  // api/models.py's ProgramOption.mirror.
  mirror: boolean;
  // Only in a resident program, on an input with channel "fifo": "external"
  // marks an external input, written by a source outside the program,
  // which takes no connection. The other fifo tag of the engine,
  // "control", belongs only to the Supervisor wiring, which script
  // generation derives and the model never holds.
  fifoTag?: "external";
  description: string;
  value: string;
  // Only for channel "shared_dir" or "process_outdir": the subpath of the
  // shared subdirectory or task subdirectory that the option names instead
  // of the directory itself, a Bash word such as "${task_idx}"; empty, or
  // absent, for the directory itself. See api/models.py's
  // ProgramOption.subpath.
  subpath?: string;
  commandLine: boolean;
  mandatory: boolean;
  // On a "standard"-mode process only, whether this option's value comes
  // from an attribute of the process's own process spec (via
  // debasher::define_procspec_opt) rather than a literal/connection/
  // channel-delivered value: see api/models.py's
  // ProgramOption.fromProcessSpec for why this is deliberately its own
  // flag rather than folded into `channel`. Mutually exclusive with
  // commandLine. When true, `value` holds the spec attribute's name
  // (e.g. "cpus", one of PROCESS_SPEC_ATTRIBUTE_NAMES) rather than a
  // literal value: the same convention a "shared_dir"-channel option
  // already uses for its own `value` (a directory name, not a path).
  fromProcessSpec: boolean;
  // On a "standard"-mode process only (see isFanoutOption), the id of
  // another option on the SAME process (with commandLine=true) whose
  // value supplies the runtime count for this fanout family: e.g.
  // "-outf-ith"'s countSourceOptionId points at that process's own "-w".
  // Unset, the family counts the tasks of the generator at the other end
  // of its connections (see findFanoutCountProcesses).
  countSourceOptionId?: string;
  // A task shaping option: a mandatory command line option that only the
  // options handler of the process reads (the code that builds the array,
  // counts the tasks or defines the options by hand), to decide its tasks,
  // and that no task receives. It cannot count a fanout family, whose task
  // needs the count to read it. See api/models.py's
  // ProgramOption.taskShaping.
  taskShaping?: boolean;
}

// Process-spec attribute names a "from process spec" option can name in
// `value`: restricted to the ones ComputationalSpecs/AdditionalSpecs
// (see models/process.ts) actually model and let a user set elsewhere in
// this editor, out of the full set debasher::define_procspec_opt itself
// accepts (which also includes the engine's nodes/account/partition/
// throttle computational-spec attributes, process.ts has no fields for
// those, so offering them here would let a user reference a value they
// can't set anywhere in the app).
export const PROCESS_SPEC_ATTRIBUTE_NAMES = [
  "cpus",
  "mem",
  "time",
  "processdeps",
  "force",
  "alias",
  "ext_alias",
] as const;

export function getOptionDirection(label: string): OptionDirection {
  return label.startsWith("-out") || label.startsWith("--out")
    ? "output"
    : "input";
}

// Takes an id, a label and the fields to give; returns a new option with them,
// its direction taken from the label and every other field at its default.
export function createOption(
  id: string,
  label: string,
  fields: Partial<Omit<ProgramOption, "id" | "label">> = {}
): ProgramOption {
  return {
    id,
    label,
    direction: getOptionDirection(label),
    dataType: "string",
    channel: "none",
    mirror: false,
    description: "",
    value: "",
    commandLine: false,
    mandatory: false,
    fromProcessSpec: false,
    ...fields,
  };
}

// Takes a label; returns whether the engine takes it as the label of an
// option: "-" or "--" followed by an ASCII letter or an underscore
// (debasher::_str_is_option, and find_option_label_problem in
// api/process_names.py).
export function isValidOptionLabel(label: string): boolean {
  return /^--?[A-Za-z_]/.test(label);
}

// debasher's own convention (see data/programs/debasher_dynamic_fanout.sh)
// for a dynamic-count family of options: a label ending in "-ith" (e.g.
// "-outf-ith" standing for "-outf0", "-outf1", ...). Only meaningful on a
// "standard"-mode process: callers must check optionsHandler.mode
// themselves, since the same label on array/generator/manual is just an
// ordinary option.
const FANOUT_SUFFIX = "-ith";

// Takes an option label; returns it without its leading dashes: the name of
// its port, of its variable or of its file.
export function stripLeadingDashes(label: string): string {
  return label.replace(/^-+/, "");
}

export function getFanoutBaseLabel(label: string): string {
  return label.slice(0, -FANOUT_SUFFIX.length);
}

export function isFanoutOption(label: string): boolean {
  if (!label.endsWith(FANOUT_SUFFIX)) {
    return false;
  }
  // Excludes the degenerate bare "-ith"/"--ith".
  return stripLeadingDashes(getFanoutBaseLabel(label)).length > 0;
}

// A fanout/fanin option family too large to list inline, so
// ProcessIOModal shows it as a single row with one index at a time
// instead, see expandFanoutOptions and MAX_FANOUT_INLINE in models/fanoutExpansion.ts.
export interface FanoutFamily {
  option: ProgramOption;
  baseLabel: string;
  count: number;
}

// Takes the processes of a program; returns their command line options, the
// first one of each label, since several processes may have the same option.
export function getCommandLineOptions(
  processes: { options: ProgramOption[] }[]
): ProgramOption[] {

  const byLabel = new Map<string, ProgramOption>();

  for (const process of processes) {
    for (const option of process.options) {
      if (option.commandLine && !byLabel.has(option.label)) {
        byLabel.set(option.label, option);
      }
    }
  }

  return [...byLabel.values()];

}

// Where the value of an option comes from when no connection can give it:
// the command line (a flag of the command line included), an attribute of
// the process specifications, or the module itself for a flag that is not
// of the command line, which is always given. A task shaping option is one
// of the command line that no task receives. The canvas tags the hollow
// handle of such an option with it.
export type OptionValueSource = "shaping" | "cmdline" | "spec" | "flag";

// Takes an option; returns where its value comes from (see
// OptionValueSource), or null when the value is its own or that of a
// connection. A task shaping option is checked before the command line, since
// it is one too.
export function getOptionValueSource(option: ProgramOption): OptionValueSource | null {
  if (option.taskShaping) {
    return "shaping";
  }
  if (option.commandLine) {
    return "cmdline";
  }
  if (option.fromProcessSpec) {
    return "spec";
  }
  if (option.dataType === "None") {
    return "flag";
  }
  return null;
}
