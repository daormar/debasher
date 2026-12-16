import os
from typing import Literal, Optional

from pydantic import BaseModel, PositiveInt, field_validator


class Position(BaseModel):
    x: float
    y: float


class ProgramOption(BaseModel):
    id: str
    label: str
    direction: Literal["input", "output"]
    dataType: Literal["int", "float", "string", "file", "dir", "None"]
    # How the value is delivered, independent of its type: "none" is a
    # literal/computed value (or a connection, via the value's own "[proc;opt]"
    # sentinel), "value_desc" is an engine-synthesized descriptor for this
    # process's own output (always output-direction, the consuming side never
    # marks itself, it just connects normally), "fifo" is a named pipe, which
    # (unlike value_desc) isn't direction-restricted: a process can legitimately
    # open an input via a fifo it rendezvous on rather than a plain connection.
    # "shared_dir" isn't direction-restricted either: its value always comes
    # from debasher::get_absolute_shdirname(value) regardless of any connection:
    # value holds the shared directory's name (one of Program.sharedDirs), not a
    # path. Connections between two shared_dir options (see frontend's
    # isValidEdge) are purely documentary/DAG- visualization aids: the engine
    # already derives the real dependency from every writer resolving to the
    # identical absolute path (DEBASHER_OUT_VALUE_TO_PROCESSES in
    # engine/debasher_lib_opts.sh), independent of whether such a connection is
    # drawn at all. "process_outdir" is the process output directory of the
    # option's own process (debasher::define_opt_from_process_outdir), output
    # only, with nothing in `value`: another process reads it through an
    # ordinary connection.
    channel: Literal["none", "value_desc", "fifo", "shared_dir", "process_outdir"] = "none"
    # Only for channel "shared_dir" or "process_outdir": the subpath of the
    # shared subdirectory or task subdirectory that the option names
    # instead of the directory itself, a Bash word written with --subdir,
    # such as "${task_idx}". Empty for the directory itself.
    subpath: str = ""
    # Only meaningful when channel == "fifo" and direction == "output"
    # (i.e. this process writes to the fifo): duplicates every line this
    # process writes into a separate, non-destructively readable mirror
    # log file (engine's debasher::define_fifo_opt --mirror), so the canvas's
    # right-click "Watch FIFO" action can show it without stealing data
    # from the fifo's real downstream reader.
    mirror: bool = False
    # Only in a resident program, on an input with channel "fifo": the fifo tag
    # "external" marks an external input, written by a source outside the
    # program, which takes no connection (the engine's debasher::define_fifo_opt
    # --external). The other fifo tag, "control", belongs only to the Supervisor
    # wiring, which script generation derives (see resident_generation.py) on a
    # copy of the program: the program model of the user never holds it.
    fifoTag: Optional[Literal["external", "control"]] = None
    description: str
    value: str
    commandLine: bool
    mandatory: bool = False
    # On a "standard"-mode process only, whether this option's value comes
    # from an attribute of the process's own process_spec (searched among
    # computational specs: cpus, mem, time, nodes, account, partition,
    # throttle; then among additional specs: processdeps, force, alias,
    # ext_alias; via debasher::define_procspec_opt) rather than being a
    # literal/connection/channel-delivered value. Deliberately not folded
    # into `channel`: unlike value_desc/fifo/shared_dir, which describe a
    # genuinely different runtime delivery mechanism, a process-spec-
    # sourced option is an ordinary literal once resolved: this is
    # define-time provenance only, the same kind of thing commandLine
    # already captures for cmdline-sourced options. Mutually exclusive
    # with commandLine (see option_handler_generation.py's _write_option_definition_lines).
    # When true, `value` holds the spec attribute's name (e.g. "cpus"),
    # not its runtime value: mirroring how a "shared_dir"-channel
    # option's `value` holds the shared directory's name rather than its
    # resolved path.
    fromProcessSpec: bool = False
    # On a "standard"-mode process only, the id of another option on the
    # same process (with commandLine=True) supplying the runtime count
    # for a fanout family (a label ending in "-ith"). None means the
    # family counts the tasks of the generator at the other end of its
    # connections; see option_handler_generation.py's is_fanout_label/
    # _write_fanout_definition_lines/_find_fanout_count_process.
    countSourceOptionId: Optional[str] = None
    # A task shaping option: a command line option that only the options handler
    # of the process reads (arrayCode, generatorSizeCode or the manual code), to
    # decide its tasks, and that no task receives. It cannot count a fanout
    # family, whose task needs the count to read it. Script generation declares
    # it with the engine's debasher::explain_task_shaping_opt and never defines
    # it. It is always a mandatory command line option, so it requires
    # commandLine and mandatory (see script_generation.py's
    # _refuse_bad_task_shaping_option).
    taskShaping: bool = False


class ComputationalSpecs(BaseModel):
    # Positive whole numbers: Slurm takes whole numbers, and the built-in
    # scheduler compares them with the integer arithmetic of Bash
    cpus: Optional[PositiveInt] = None
    mem: Optional[PositiveInt] = None
    time: Optional[str] = None
    # Only for the node kinds of a resident program that read them, each
    # named as the engine's computational specification it becomes (see
    # "Computational specifications of a resident process" in
    # doc/design_doc_resident.md); None leaves the default of the class. The engine checks their values when it loads
    # the program.
    input_log_max_mb: Optional[float] = None
    out_backlog_max_mb: Optional[float] = None
    out_backlog_fail_mb: Optional[float] = None
    gil_switch_interval_ms: Optional[float] = None
    inbound_queue_max_mb: Optional[float] = None
    startup_timeout_s: Optional[float] = None
    # A ProgramLauncher only.
    max_concurrent_runs: Optional[int] = None
    batch_sched: Optional[str] = None
    batch_conda_support: Optional[bool] = None
    batch_docker_support: Optional[bool] = None
    # The Supervisor only.
    heartbeat_timeout_s: Optional[float] = None


class AliasOptMapping(BaseModel):
    fromLabel: str
    toLabel: str


class AdditionalSpecs(BaseModel):
    force: bool
    processdeps: Optional[str] = None
    alias: Optional[str] = None
    # Only meaningful alongside "alias" or "externalAlias" (mutually
    # exclusive with each other, see script_generation.py's
    # _format_additional_specs): renames this process's own option labels
    # (fromLabel) into the ones the aliased implementation expects
    # (toLabel) before delegating, via the engine's "alias_opt_map"
    # process spec attribute (see debasher::_add_debasher_alias_process
    # / _add_debasher_ext_alias_process in
    # engine/debasher_lib_programs.sh). Lets an alias process keep its
    # own _explain_opts/_identify_cmdline_opts/_define_opts option
    # names even when they differ from the aliased implementation's.
    aliasOptMap: list[AliasOptMapping] = []
    externalAlias: Optional[str] = None


# The language of the code that shapes the tasks of a process, and of its skip
# method: Bash, a body that the module embeds, or Python, the text of a Python
# function file that the module calls through the engine
# (debasher::tasks_from_file, debasher::num_tasks_from_file,
# debasher::skip_from_file).
FuncLanguage = Literal["bash", "python"]


class OptionsHandler(BaseModel):
    mode: Literal["standard", "array", "generator", "manual"]
    generatorSizeCode: Optional[str] = None
    arrayCode: Optional[str] = None
    manualCode: Optional[str] = None
    # The language of arrayCode and generatorSizeCode; manualCode is Bash
    language: FuncLanguage = "bash"


class CondaEnv(BaseModel):
    # A Conda environment that a process needs: its name, and the YAML file
    # it is created from, looked for as debasher::define_conda_env looks for it.
    name: str
    file: str


class AdditionalMethods(BaseModel):
    # Bodies (not full function definitions, unlike ProgramProcess.code)
    # for the DEBASHER_PROCESS_METHODS (engine/debasher_lib.sh) that
    # aren't covered elsewhere in the frontend: "document" has its own
    # Description field, "exec" is ProgramProcess.code, and the option
    # explanation/definition methods are driven by ProgramProcess.options
    # / optionsHandler. See script_generation.py's _add_method_body_func.
    resetOutfilesCode: Optional[str] = None
    postCode: Optional[str] = None
    skipCode: Optional[str] = None
    condaEnvsCode: Optional[str] = None
    dockerImgsCode: Optional[str] = None
    # The language of skipCode
    skipLanguage: FuncLanguage = "bash"
    # The Conda environments and the Docker images of the process as data,
    # from which script generation writes the bodies of the conda_envs and
    # docker_imgs methods; a process gives either these or the bodies
    condaEnvs: list[CondaEnv] = []
    dockerImgs: list[str] = []


class GroupSource(BaseModel):
    # See the matching TS type in frontend/src/models/process.ts for the
    # full rationale: marks a process as part of an intact "Add
    # program" batch that script_generation.py can still emit as a
    # single debasher::add_debasher_program call.
    programName: str
    groupId: str
    groupSize: int


NodeKind = Literal["FBPProcess", "ProgramLauncher", "DirectoryWatcher", "Supervisor"]


class NodeCode(BaseModel):
    # The code of a node of a resident program, in parts that script
    # generation assembles into the Python heredoc of its process: the
    # node preamble, before the class; the class body, with the class
    # attributes, the constructor and helper methods; and one body for each
    # hook, empty when the node gives none. Every part is kept without the
    # indentation that all its lines share. The class declaration is not a
    # part: script generation writes it from the node kind and the name of
    # the process.
    preamble: str = ""
    classBody: str = ""
    processData: str = ""
    captureNodeState: str = ""
    restoreNodeState: str = ""
    initializeRuntime: str = ""
    observe: str = ""


class ProcessFiles(BaseModel):
    # Where the code of a process is kept in the artifact of the program
    # (see topology.py): the paths, relative to the topology file, of its
    # process file, of its tasks file and of each of its method files, by
    # the name of the method ("skip", "post", ...). Empty for a process not
    # loaded from a topology file, for which saving chooses the default
    # names. The code itself stays in `code`, the options handler and the
    # additional methods: these are only where it goes on disk.
    code: str = ""
    tasks: str = ""
    methods: dict[str, str] = {}


class ProgramProcess(BaseModel):
    id: str
    name: str
    description: str
    position: Position
    options: list[ProgramOption]
    optionsHandler: OptionsHandler
    language: Literal["bash", "python", "perl", "r", "groovy"]
    code: str
    computationalSpecs: ComputationalSpecs
    additionalSpecs: AdditionalSpecs
    additionalMethods: AdditionalMethods = AdditionalMethods()
    groupSource: Optional[GroupSource] = None
    # Only in a resident program: the node kind of the process, chosen when
    # it is added; whether it is an initiator, where a round starts; and
    # the parts of its code, which a Supervisor does not have (script
    # generation writes its whole class).
    nodeKind: Optional[NodeKind] = None
    initiator: bool = False
    nodeCode: Optional[NodeCode] = None
    files: ProcessFiles = ProcessFiles()


class SeqComputationalSpecs(BaseModel):
    # The computational specifications that a sequential process may have,
    # each optional: they become options of srun when a task runs it as a
    # step on Slurm, and the built-in scheduler uses none of them (see
    # "Sequential processes" in doc/design_doc_engine.md), positive whole
    # numbers as those of a process.
    cpus: Optional[PositiveInt] = None
    mem: Optional[PositiveInt] = None
    time: Optional[str] = None


class SeqAdditionalSpecs(BaseModel):
    # The additional specifications that the engine accepts on a
    # sequential process: "processdeps" and "force" belong to a scheduled
    # process only, so the model has no place for them.
    alias: Optional[str] = None
    aliasOptMap: list[AliasOptMapping] = []
    externalAlias: Optional[str] = None
    # "sched", the scheduler of its steps: none runs them in the shell of
    # the task, whatever the scheduler of the run, and "SLURM" sends them
    # through srun.
    sched: Optional[Literal["BUILTIN", "SLURM"]] = None


class SeqProcess(BaseModel):
    # A sequential process of the program (debasher::add_debasher_seq_process):
    # code that a process runs as a step with debasher::seq_execute, kept beside
    # the processes since any of them may run it. It has no options, options
    # handler, additional methods or position, since the engine calls nothing of
    # it but its process function and it is not part of the dependency graph
    # (see "Sequential processes in the web UI" in doc/design_doc_webui.md).
    id: str
    name: str
    description: str = ""
    language: Literal["bash", "python", "perl", "r", "groovy"] = "bash"
    code: str = ""
    computationalSpecs: SeqComputationalSpecs = SeqComputationalSpecs()
    additionalSpecs: SeqAdditionalSpecs = SeqAdditionalSpecs()
    groupSource: Optional[GroupSource] = None
    # Only `code` is used: a sequential process has no tasks file and no
    # method files.
    files: ProcessFiles = ProcessFiles()


class ProgramEdge(BaseModel):
    id: str
    sourceProcessId: str
    sourceOptionId: str
    targetProcessId: str
    targetOptionId: str
    # How the canvas draws the edge: a line, or a label edge, a stub at
    # each handle naming the other end. Script generation ignores it.
    display: Literal["line", "label"] = "line"


class ExecutionOptions(BaseModel):
    scheduler: str
    # All fields below are optional debasher_exec flags: an empty/None
    # value means "not given", so debasher_exec falls back to its own
    # default (see execution.py's _prepare_debasher_exec_command and
    # the frontend's ExecutionOptionsEditor).
    builtinSchedCpus: str = ""
    builtinSchedMem: str = ""
    dfltNodes: str = ""
    dfltThrottle: str = ""
    rerunOutdatedProcs: bool = False
    condaSupport: bool = False
    dockerSupport: bool = False
    # Only for a resident program: the period, in seconds, of the snapshots
    # that /run starts once the program is launched (debasher_snapshot_resident
    # --every); empty for no periodic snapshots.
    snapshotEverySecs: str = ""


class Program(BaseModel):
    id: str
    name: str
    # Chosen when the program is created, and never changed afterwards: the
    # two types accept different processes and connections. A topology file
    # without `type: resident`, or program metadata saved without it, is a
    # general program.
    programType: Literal["general", "resident"] = "general"
    # Only for a resident program: its durability mode (see "The non-durable
    # mode" in doc/design_doc_resident.md), which script generation writes as
    # the second argument of debasher::program_type. Durable unless the topology
    # file says non-durable (or for program metadata saved without it), and
    # ignored for a general program.
    durability: Literal["durable", "non-durable"] = "durable"
    description: str = ""
    # The digest of the artifact that the program was loaded from, or last
    # saved as, with its output directory (see persistence.compute_digest):
    # every request that writes the program names it, and a write into the
    # program's own home directory is refused when the one there is another
    # (see persistence.save). Empty for a program not loaded from disk.
    digest: str = ""
    preamble: str
    envVars: dict[str, str]
    homeDir: str = ""
    # As the backend and the tools of the engine use it: a leading "~" is
    # expanded (see expand_output_dir_tilde)
    outputDir: str
    # Absolute directory of the .sh this program was imported from (see
    # program_import.py), empty for a program that wasn't imported. Used
    # only to resolve a process's AdditionalSpecs.externalAlias (a path
    # relative to that directory) when the first save copies the aliased
    # file into the home directory (see persistence.copy_ext_alias_files).
    importDir: str = ""
    executionOptions: ExecutionOptions
    programOptions: dict[str, str]
    # Names of the module-level shared directories declared for this
    # program (see script_generation.py's _add_shared_dirs_func), each
    # becoming one debasher::define_shared_dir call in the generated
    # <name>_shared_dirs function.
    sharedDirs: list[str] = []
    processes: list[ProgramProcess]
    # Never in a resident program, whose engine refuses them.
    seqProcesses: list[SeqProcess] = []
    edges: list[ProgramEdge]

    @field_validator("outputDir")
    @classmethod
    def expand_output_dir_tilde(cls, value: str) -> str:
        """Takes the output directory of a request; returns it with a leading
        "~" expanded."""
        # The tools of the engine get the path with no shell to expand it, so
        # every part of the backend has to see the same, expanded path
        return os.path.expanduser(value)
