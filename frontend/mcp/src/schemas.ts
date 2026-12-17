import { z } from "zod";

// The parameters of the MCP tools. The fields of processes, options and
// settings follow the program model (src/models/), whose names they keep, so
// that an edit given to an MCP tool is a named edit as it is (see
// models/programRefs.ts).

export const homeDir = z.string().min(1)
  .describe("The home directory of the program: the directory where it is saved (its topology file program.yaml and the files of its processes).");

export const processName = z.string().min(1).describe("The name of a process of the program.");

export const optionLabel = z.string().min(1).describe('The label of an option of the process, such as "-outf": - or -- followed by an ASCII letter or _; an output when it starts with -out or --out.');

export const optionRef = z.object({ process: processName, option: optionLabel }).strict();

export const connectionDisplay = z.enum(["line", "label"])
  .describe(
    "How the canvas draws the connection: a line, or a label edge, a short stub at each end naming the " +
    "other, for a connection whose line would cross others. The connections into one input are drawn alike: " +
    "a label edge into an input makes every connection into it a label edge. It changes nothing in the program " +
    "that runs."
  );

export const position = z.object({ x: z.number(), y: z.number() }).strict()
  .describe("A position on the canvas, in pixels; y grows downwards.");

const language = z.enum(["bash", "python", "perl", "r", "groovy"]);

// The language of a tasks file or of a skip file: a Bash body, or a Python
// function file that the engine runs.
const funcLanguage = z.enum(["bash", "python"]);

export const nodeKind = z.enum(["FBPProcess", "ProgramLauncher", "DirectoryWatcher", "Supervisor"]);

export const optionFields = z.object({
  dataType: z.enum(["int", "float", "string", "file", "dir", "None"]).optional()
    .describe('The type of the data that the option carries, the channel being how it gets there: with channel "none", the value itself ("file" or "dir" for an input path that has to exist, a regular file or a directory; a data file that comes with the program is the value of such an input, relative to the home directory); through a FIFO, each line of it; through a value descriptor, the value it holds. A directory channel fixes it to "dir", and a connected input has that of the output it reads, which it follows. "None" for a flag, which takes no value and no channel, and is always an input: its label cannot start with -out or --out, and it feeds no connection.'),
  channel: z.enum(["none", "value_desc", "fifo", "shared_dir", "process_outdir"]).optional()
    .describe("How the value is delivered: a plain value, an output whose value is a description, a FIFO, a shared directory, or, for an output, the output directory of the process. A connected input takes the channel that its connection gives it (\"none\", or \"shared_dir\" when it reads a shared directory): leave it out. An output on \"fifo\" feeds a single input: the save refuses the program if it has more."),
  subpath: z.string().optional()
    .describe('With channel "shared_dir" or "process_outdir": a directory of the task\'s own below that directory, a Bash word such as "${task_idx}", which the engine creates (and, for the output directory of the process, empties before each task). Empty for the directory itself.'),
  mirror: z.boolean().optional().describe("On a FIFO output of a general program: keep a copy of the lines that go through it, for debugging, readable without taking data from the reader. The copy stays empty while no reader opens the FIFO."),
  fifoTag: z.literal("external").optional()
    .describe("In a resident program, on a FIFO input: an external input, written from outside the program."),
  description: z.string().optional(),
  value: z.string().optional()
    .describe("A Bash word, which once expanded cannot start with - or -- followed by an ASCII letter or _ (a negative number can) nor hold a newline: the engine refuses it. With channel \"shared_dir\", the name of a shared directory that the program (sharedDirs) or a module of its preamble declares. A connected input takes its value from its connection: leave it out (another shared directory is refused); a connected \"shared_dir\" input keeps a subpath of its own. A connected input shows its connection as the value \"[process;option]\"; writing that form on an unconnected input connects nothing (use connect): a value between brackets is a Bash word like any other."),
  commandLine: z.boolean().optional().describe("The value comes from the command line of the program, as given (absolute for a file or a dir); value is ignored, and a value derived from it goes into another option."),
  mandatory: z.boolean().optional(),
  taskShaping: z.boolean().optional()
    .describe("A task shaping option: only the options handler reads it, to decide the tasks of the process, and no task receives it. It must be a mandatory command line option with a value, and cannot be the count source of a fanout family."),
  fromProcessSpec: z.boolean().optional()
    .describe("The value comes from an attribute of the process specifications, which `value` names."),
  countSource: z.string().optional()
    .describe('On a fanout family such as "-outf-ith": the label of the command line option of the same process whose value gives its count, or "" for none. Without one, the family counts the tasks of the process at the other end of its connections (the one that an input family reads, the only one that reads an output family), which must be in array or generator mode; a generator is cheaper to count, since the engine counts an array not defined yet by running its whole option definition again.'),
}).strict();

export const newOption = optionFields.extend({ label: optionLabel }).strict();

export const optionChanges = optionFields.extend({
  label: optionLabel.optional().describe("A new label; its direction follows from it (output when it starts with -out or --out), and an option whose direction changes loses its connections."),
}).strict();

const computationalSpecs = z.object({
  cpus: z.number().int().positive().optional(),
  mem: z.number().int().positive().optional(),
  time: z.string().optional(),
  input_log_max_mb: z.number().optional(),
  out_backlog_max_mb: z.number().optional(),
  out_backlog_fail_mb: z.number().optional(),
  gil_switch_interval_ms: z.number().optional(),
  inbound_queue_max_mb: z.number().optional().describe("Non-durable programs only: the bound, in MiB, of what a node has read and not yet processed, over which its readers wait (100 by default)."),
  startup_timeout_s: z.number().optional(),
  max_concurrent_runs: z.number().int().positive().optional(),
  batch_sched: z.enum(["BUILTIN", "SLURM"]).optional(),
  batch_conda_support: z.boolean().optional().describe("ProgramLauncher only: whether its batch runs are prepared with conda support (debasher_exec --conda-support), so that the conda environments that the processes of the general program declare are created; false by default (written yes or no in the generated script)."),
  batch_docker_support: z.boolean().optional().describe("ProgramLauncher only: the same for docker support (--docker-support): the images that the processes declare are pulled; false by default (written yes or no in the generated script)."),
  heartbeat_timeout_s: z.number().optional(),
}).strict();

const processNameRule =
  "The name of the process: letters, digits and _, not starting with a digit, in dot-separated parts (org.ns.name); not ending with the suffix of a method (_define_opts, _post, _skip, _reset_outfiles, _slurm_sigterm_handler, ...), with _outdir_basename (a retired method whose suffix stays reserved), or with that of a language (_py, _r, _perl, _groovy), and without __NSSEP__. Unique, ignoring case, among processes and sequential processes. Not the name of the program, nor that name followed by _document, _program, _shared_dirs or _program_type: the save refuses it, since its function would be a method of the module. Nor a name whose file another file of the program already holds: command_line for a Bash process, the old name of a renamed process (which keeps its file), or <process>_tasks beside a process with a tasks file; the save refuses two files at one path.";

const aliasOptMap = z.array(z.object({ fromLabel: z.string(), toLabel: z.string() }).strict()).describe(
  "The options passed on under another label: fromLabel, the label of this process, and toLabel, the one that the code expects. Only with alias or externalAlias; without one of them it is dropped.",
);

export const processChanges = z.object({
  name: z.string().optional().describe(processNameRule),
  description: z.string().optional(),
  language: language.optional().describe("The language of the code. The engine runs a file by its extension: a save writes the process file under the extension of the language."),
  code: z.string().optional().describe("The whole function of the process, for a process that is not a node."),
  optionsHandler: z.object({
    mode: z.enum(["standard", "array", "generator", "manual"]).optional(),
    generatorSizeCode: z.string().optional(),
    arrayCode: z.string().optional(),
    manualCode: z.string().optional()
      .describe("The whole Bash functions that define the options of every task: <process>_define_opts, or the option generator pair <process>_generate_opts_size and <process>_generate_opts; without one of them the preparation of the run stops. Define each commandLine option with debasher::define_cmdline_opt (debasher::define_cmdline_infile_opt or debasher::define_cmdline_indir_opt for a file or a directory, the _if_given variant when not mandatory), never with a value of its own, or the preparation of the run stops; a value derived from it goes into another option. A data file that comes with the program is defined with debasher::define_infile_opt \"<label>\" \"<path>\" optlist \"<process>\" (debasher::define_indir_opt for a directory), its path relative to the home directory."),
    language: funcLanguage.optional().describe("The language of arrayCode and generatorSizeCode: python makes them a tasks file that defines tasks(run). A manual handler is bash. Give the code in the new language (the whole Python file, or a Bash body) in the same change."),
  }).strict().optional(),
  computationalSpecs: computationalSpecs.optional().describe("cpus, mem in MB (both positive whole numbers) and time (HH:MM:SS); each one a process leaves unset is 1, 256 and 01:00:00 respectively. The other fields are limits of a node; unset, a limit keeps the default of the class. Each numeric limit, when given, is a positive number; max_concurrent_runs (a ProgramLauncher only), the batch runs at a time, a positive whole number; batch_sched (a ProgramLauncher only) BUILTIN or SLURM; batch_conda_support and batch_docker_support (a ProgramLauncher only) booleans, whether its batch runs are prepared with conda or docker support (debasher_exec --conda-support, --docker-support), false by default. The engine refuses another value when it loads the program."),
  additionalSpecs: z.object({
    force: z.boolean().optional(),
    processdeps: z.string().optional()
      .describe("The dependencies of the process, replacing those inferred from its connections, so list every one it needs: <type>:<process>, joined by \",\" when all have to hold or by \"?\" when one is enough, with no empty element; the types are after, afterok, afternotok, afterany and aftercorr, or none for no dependency. Joined by \",\", two dependencies on the same process that no run of it satisfies together (afternotok with afterok or with aftercorr) stop the preparation of the run. Under the Slurm scheduler, a list joined by \"?\" in a process with more than one attempt (several comma-separated values in time) stops the preparation of the run; give time a single value. Between processes linked by FIFOs (the two ends of a FIFO, or two processes of a chain of FIFOs) only after is allowed, or the preparation of the run stops."),
    alias: z.string().optional().describe("The process whose code this one runs: a Bash process, or one in another language or another alias that comes before this one (every process comes before the sequential processes)."),
    aliasOptMap: aliasOptMap.optional(),
    externalAlias: z.string().optional().describe("The path of a script that the process runs as its code, relative to the home directory (an absolute path is accepted, but ties the program to one machine). Its extension (.sh, .py, .pl, .R, .groovy) says its language, which the engine runs it with: a script without one is refused."),
  }).strict().optional(),
  additionalMethods: z.object({
    resetOutfilesCode: z.string().optional(),
    postCode: z.string().optional(),
    skipCode: z.string().optional(),
    condaEnvsCode: z.string().optional(),
    dockerImgsCode: z.string().optional(),
    skipLanguage: funcLanguage.optional().describe("The language of skipCode: python makes it a skip file that defines skip(task). Give the code in the new language (the whole Python file, or a Bash body) in the same change."),
    condaEnvs: z.array(z.object({ name: z.string().min(1), file: z.string().min(1) }).strict()).optional()
      .describe("The Conda environments as data, a name (or the absolute path of the environment, its prefix) and a YAML file each (looked for in the directories of DEBASHER_YML_DIR, then among those that DeBasher installs), instead of condaEnvsCode, which has to be empty: give it as an empty string in the same change when the process has one. [] removes them, for a body to be given."),
    dockerImgs: z.array(z.string().min(1)).optional()
      .describe("The Docker images as data instead of dockerImgsCode, which has to be empty: give it as an empty string in the same change when the process has one. [] removes them, for a body to be given."),
  }).strict().optional(),
  initiator: z.boolean().optional().describe("In a resident program: the node where a round starts."),
  nodeCode: z.object({
    preamble: z.string().optional(),
    classBody: z.string().optional(),
    processData: z.string().optional(),
    captureNodeState: z.string().optional(),
    restoreNodeState: z.string().optional(),
    initializeRuntime: z.string().optional(),
    observe: z.string().optional(),
  }).strict().optional().describe("In a resident program: the parts of the code of the node, each a body without its def line."),
}).strict().describe(
  "Of a field that holds an object, give only the fields that change. The code of a tasks file or a skip file in Python is the whole file, which defines tasks(run) or skip(task). In a program described in Python, the Conda environments and Docker images given as data and the language of a tasks file or skip file belong to its Python description (then debasher_build <name>.py)."
);

export const seqProcessChanges = z.object({
  description: z.string().optional(),
  language: language.optional().describe("The language of the code. The engine runs a file by its extension: a save writes the process file under the extension of the language."),
  code: z.string().optional(),
  computationalSpecs: z.object({
    cpus: z.number().int().positive().optional(),
    mem: z.number().int().positive().optional(),
    time: z.string().optional(),
  }).strict().optional()
    .describe('Options of srun for its steps, used only when a step goes to Slurm (sched "SLURM", or a call of debasher::seq_execute_slurm); ignored in the shell of the task. cpus and mem (in MB) are positive whole numbers; time takes a single value (HH:MM:SS), never a comma-separated list: a step runs only once.'),
  additionalSpecs: z.object({
    alias: z.string().optional().describe("The process whose code this one runs: a Bash process, or one in another language or another alias that comes before this one (every process comes before the sequential processes)."),
    aliasOptMap: aliasOptMap.optional(),
    externalAlias: z.string().optional().describe("The path of a script that the process runs as its code, relative to the home directory (an absolute path is accepted, but ties the program to one machine). Its extension (.sh, .py, .pl, .R, .groovy) says its language, which the engine runs it with: a script without one is refused."),
    sched: z.enum(["BUILTIN", "SLURM"]).nullable().optional()
      .describe('Where debasher::seq_execute runs its steps: in the shell of the task when not set, whatever the scheduler of the run; "SLURM" sends them through srun with its computationalSpecs, and the run then needs srun. debasher::seq_execute_slurm sends a step to Slurm whatever its sched, and refuses one whose sched is "BUILTIN". Leave it unset unless a step has to go to Slurm or must never go there; null unsets it.'),
  }).strict().optional(),
}).strict();

export const executionOptions = z.object({
  scheduler: z.string().optional().describe('"BUILTIN" or "SLURM"; SLURM only where sbatch is found on the machine of the backend, or the engine refuses the run.'),
  builtinSchedCpus: z.string().optional(),
  builtinSchedMem: z.string().optional(),
  dfltNodes: z.string().optional(),
  dfltThrottle: z.string().optional().describe("The most tasks of a process of several tasks that run at once, empty for no bound. Under BUILTIN, a process with a FIFO between two of its own tasks needs it empty or no smaller than its number of tasks, or the preparation of the run stops."),
  rerunOutdatedProcs: z.boolean().optional(),
  condaSupport: z.boolean().optional(),
  dockerSupport: z.boolean().optional(),
  snapshotEverySecs: z.string().optional().describe("Durable resident programs only: the period, in seconds, of the snapshots that a launch starts; empty for none. Ignored by a non-durable program."),
}).strict();

export const outputDir = z.string().optional().describe(
  "The directory where a run writes its results. It cannot be the home directory of the program nor a directory above it (a save is refused); it can be inside the home directory.",
);

export const programFields = z.object({
  name: z.string().optional().describe(
    "The name of the program, which names its generated script <name>.sh. It cannot be the name of one of its processes or sequential processes, nor that name without a final _document, _program, _shared_dirs or _program_type.",
  ),
  description: z.string().optional(),
  preamble: z.string().optional().describe("Bash code run before the program, which loads the modules it uses, among them the module of each program added with \"Add program\" (debasher::load_debasher_module \"<program>\"): keep that line while the group is intact."),
  sharedDirs: z.array(z.string()).optional()
    .describe("The shared directories that the program declares, by name; an option with channel \"shared_dir\" names one of them or one that a module of the preamble declares."),
  outputDir,
  durability: z.enum(["durable", "non-durable"]).optional().describe(
    "Resident programs only (refused on a general program): durable (the default), where every node keeps an input log and checkpoints and comes back from a crash or a stop with its state, so process_data is deterministic and the program takes snapshots; or non-durable, where no node keeps either and a node that crashes or stops starts again with its initial state, with no snapshots and no determinism required. The engine refuses to change the mode over the program state of a run: reset the program state first (reset_program_state).",
  ),
  executionOptions: executionOptions.optional(),
  programOptions: z.record(z.string(), z.string()).optional()
    .describe("The values of the command line options of the program, by label; replaces all of them. An empty value leaves the option out, as not given. A value cannot start with - or -- followed by an ASCII letter or _ (a negative number can)."),
}).strict();

export const addProcessFields = {
  name: z.string().min(1).describe(processNameRule),
  nodeKind: nodeKind.optional()
    .describe("In a resident program: the node kind of the new node, needed when no module of the preamble defines its name. A node that a module defines takes the node kind of the module and what the module brings; a different node kind is refused (leave it out, or give the new node another name)."),
  changes: processChanges.optional()
    .describe("The fields of the process (description, language, code, ...), as update_process takes them."),
  options: z.array(newOption).optional()
    .describe("The options of the process, each label once (the labels are unique in a process); one with the label of an option that the process starts with (of a library process, or that the class of a node needs) gives the fields of that option."),
  position: position.optional().describe("Where on the canvas; by default, to the right of every process."),
};

// A named edit, as apply_edits takes it.
export const namedEdit = z.discriminatedUnion("op", [
  z.object({ op: z.literal("setProgramFields"), changes: programFields }).strict(),
  z.object({ op: z.literal("setEnvVar"), name: z.string().min(1), value: z.string() }).strict(),
  z.object({ op: z.literal("addProcess"), ...addProcessFields }).strict(),
  z.object({ op: z.literal("removeProcess"), process: processName }).strict(),
  z.object({ op: z.literal("moveProcess"), process: processName, position }).strict(),
  z.object({ op: z.literal("updateProcess"), process: processName, changes: processChanges }).strict(),
  z.object({ op: z.literal("addOption"), process: processName, label: optionLabel, fields: optionFields.optional() }).strict(),
  z.object({ op: z.literal("updateOption"), process: processName, option: optionLabel, changes: optionChanges }).strict(),
  z.object({ op: z.literal("removeOption"), process: processName, option: optionLabel }).strict(),
  z.object({ op: z.literal("connect"), from: optionRef, to: optionRef, display: connectionDisplay.optional() }).strict(),
  z.object({ op: z.literal("disconnect"), from: optionRef, to: optionRef }).strict(),
  z.object({ op: z.literal("setConnectionDisplay"), from: optionRef, to: optionRef, display: connectionDisplay }).strict(),
  z.object({ op: z.literal("addSeqProcess"), name: z.string().min(1).describe(processNameRule), changes: seqProcessChanges.optional() }).strict(),
  z.object({
    op: z.literal("updateSeqProcess"),
    name: z.string().min(1),
    changes: seqProcessChanges.extend({ name: z.string().optional().describe(processNameRule) }).strict(),
  }).strict(),
  z.object({ op: z.literal("removeSeqProcess"), name: z.string().min(1) }).strict(),
]);

export const editFlags = {
  dry_run: z.boolean().optional()
    .describe("Answer with a proposal of what the edits would change, and save nothing."),
  detach_groups: z.boolean().optional()
    .describe('Dissolve the groups of processes added with "Add program" that the edits change, rather than refuse them. The debasher::load_debasher_module line of a dissolved group stays in the preamble, harmless; remove it with set_program_settings if no other group of that program remains.'),
};
