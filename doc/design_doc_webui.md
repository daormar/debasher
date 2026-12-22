---
title: Design of the web UI
fontsize: 11pt
geometry: margin=2cm
numbersections: true
toc: true
toc-depth: 2
---

This document describes the design of the DeBasher web UI and the guarantees
it gives. Where a mechanism is not yet fully designed or built, its own section
says so.

# Introduction

The web UI lets a person build, run and observe a DeBasher program from a
browser, without writing its module by hand: each process is a box on a
canvas, each connection an edge between two of them, and the web UI translates
the drawing into a module and runs it with the engine's own tools. This
document describes the parts of its design that carry an invariant: the
program model, the translation between the model and a module, the program's
directories, and how a program is run and observed. It does not describe the
layout of each dialog or the look of the canvas.

**Scope: general and resident programs.** The engine runs two types of program,
general and resident (see the Glossary), and the web UI knows both. Every
section before "Resident programs in the web UI" describes the design for
general programs, and what it says holds for them. A resident program, whose
design is in `doc/design_doc_resident.md`, follows rules of its own in several
places: it is always run by the built-in scheduler, its processes are meant to
live until they are stopped, and it is stopped, snapshotted and reset with tools
of its own. The section on resident programs says, for each part of the design
described before it, whether it applies to resident programs unchanged, changes,
or is replaced, and nothing in the earlier sections should be read as holding
for resident programs unless that section says so.

The document is organized as follows. The Glossary defines the terms it uses.
"Architecture" presents the parts of the web UI, how they talk to each other,
and where the state of the web UI lives, and "Access to the backend: the token"
describes how the backend obeys only those who hold its token. "The program
model" describes the data that the frontend edits and the backend receives. The
two sections that follow describe the translation between the model and a module
in each direction, and what survives a round trip. "The artifact: the topology
file and the process files" describes the saved form of a program, "Persistence
and the program's directories" the program's directories, how the web UI saves
and loads a program, and the doors that write it, and "Execution and
observation" how it runs a program and follows it. "Frontend state and the
canvas" describes the frontend's own state and the Help menu of the editor, and
"Sequential processes in the web UI" describes how a program keeps the
sequential processes of its module. "Resident programs in the web UI" describes
the extension to resident programs. "Business tests in the web UI" describes how
the web UI runs the tests of a program and writes a first test for a process. "A
prompt for the code of a process" describes how the code editors help to have an
AI tool write the code of a process, of its options handler, of its additional
methods or of a node. "Editing a program from an agent: the MCP server"
describes a second client of the backend, for AI agents, "Claude Code on a
program" how DeBasher starts Claude Code with that server, "Claude Code in the
page" describes a terminal in the editor where the backend runs Claude Code,
"Guarantees and non-goals" gathers the guarantees stated along the way, those of
resident programs included, and "Future work" lists what is known to be missing.

# Glossary

The precise meaning of the words this document uses, grouped by topic.
Identifiers in backticks are names that exist in the code. Two words of the
design of resident programs are avoided here on their own, because the web UI
already uses them for something else: a box on the canvas is a **canvas node**,
never a bare "node", and how an option's value is delivered is its **option
channel**, never a bare "channel". Bare, both words keep the meaning they have
in the design of resident programs. Terms of the engine that this glossary does
not list, such as option list, FIFO owner, exec directory or completion marker,
have the meaning that the design of the engine (`doc/design_doc_engine.md`)
gives them, and so do the entries below that refer to it. Those of resident
programs, such as checkpoint, round, batch run or launcher node, have the
meaning that their design (`doc/design_doc_resident.md`) gives them.

## Access to the backend

See "Access to the backend: the token".

- **token**: the secret, drawn at random by `api/serve.py` when `debasher_webui`
  starts or given by the user, without which the backend obeys no request to the
  API.
- **token URL**: the address of the web UI with the token in its fragment
  (`/#token=<token>`), which `debasher_webui` prints and the user opens once.
- **fragment**: the part of an address after `#`, which the browser keeps for
  the page and never sends to the server.
- **local storage**: a small store that a browser keeps on disk for each origin,
  which all the tabs of that origin share and which closing them does not empty.
- **origin**: what a browser keeps the data of a page apart by: the scheme, the
  host and the port of its address (`http://localhost:8000`). Two ports of one
  host are two origins.
- **same-origin policy**: the rule by which a browser lets the scripts of a page
  read only the answers that come from the origin of the page.
- **DNS rebinding**: an attack in which the name of a page is made to point to
  the user's machine, so that the browser takes the answers of a local server
  for answers of the origin of the page.
- **clickjacking**: an attack in which a page shows another page, invisible, in
  a frame (an area of a page that shows another page) over a button of its own,
  so that the user presses a button of the other page without knowing.
- **ASGI**: the standard interface of Python between a web server, such as
  uvicorn, and an application, such as one of FastAPI: the server describes each
  request and hands it to the application, with a function to read the request
  and one to write the answer.
- **middleware**: code that a server runs on every request before the request
  reaches an endpoint, and that can answer the request itself (see "What the
  backend checks").
- **token source**: where `apiFetch` takes the token from: the local storage of
  the browser in the editor, the token file in the MCP server.
- **token file**: the private file, named after the port of the backend, into
  which the backend writes its token for the MCP server to read.

## Program model

- **general program**: as defined in the design of the engine. Every section
  before "Resident programs in the web UI" is about general programs.
- **resident program**: as defined in the design of the engine: long-lived,
  stateful processes joined by FIFOs, always run by the built-in scheduler,
  whose design is in `doc/design_doc_resident.md`.
- **node kind**: the class of the engine's runtime library that a process of a
  resident program derives from (`ProgramProcess.nodeKind`): `FBPProcess`,
  `ProgramLauncher`, `DirectoryWatcher` or `Supervisor` (see "The program model
  of a resident program").
- **node preamble**: the Python code of a node before its class, such as imports
  and helper functions. Not to be confused with the preamble of the program,
  which is Bash.
- **class body**: the part of the class of a node that is not a hook: class
  attributes, the constructor and helper methods.
- **Supervisor wiring**: the channels between the `Supervisor` and the nodes
  (heartbeat channels, trigger ports and the manual trigger port), which script
  generation derives and the program model does not hold.
- **business output**: an output of a node with option channel `fifo` and no
  fifo tag, which the node writes; with no connection, its reader is outside
  the program (see "The program model of a resident program").
- **business input**: an input of a node connected to a business output (see
  "The program model of a resident program").
- **external input**: an input of a node with option channel `fifo` and the
  fifo tag `external`, written by a source outside the program; it takes no
  connection (see "The program model of a resident program").
- **configuration option**: an option of a node with option channel `none`
  that no connection feeds, which the node reads from its options (see "The
  program model of a resident program").
- **program model**: the program as the web UI sees it, a tree of plain data
  defined twice with the same shape, as Pydantic models in `api/models.py` and
  as TypeScript types in `frontend/src/models/`, and sent as JSON between the
  two (see "The program model").
- **program**: the root of the program model (`Program`). It becomes one
  DeBasher module, the program file of the runs that the web UI launches, whose
  name is the program's name.
- **process**: one process of the program (`ProgramProcess`), with its options,
  its code and its specifications, which becomes a process in the sense of the
  engine.
- **option**: one option of a process (`ProgramOption`), which becomes an option
  in the sense of the engine, named by its **label**, the option's name for the
  engine, such as `-infile`.
- **direction**: whether an option is an `input` or an `output` of its process.
- **data type**: the type of the data that an option carries, whatever option
  channel carries it: `int`, `float`, `string`, `file` for the path of a
  regular file, `dir` for the path of a directory, or `None` for a flag, an
  option that takes no value (see "Data type and option channel"), which the
  topology file spells `flag`.
- **option channel**: how an option's data gets to its process, independent of
  its data type (`ProgramOption.channel`; a connected input gets its data
  through the option channel of the output it reads, and its own channel follows
  from its connection, see "Data type and option channel"): `none` for a literal
  value or a connection, `value_desc` for a value descriptor the engine
  synthesizes, `fifo` for a named pipe, `shared_dir` for a shared directory,
  `process_outdir` for the process output directory of the option's own process.
- **directory channel**: either of the option channels `shared_dir` and
  `process_outdir`, which give an option a directory that the engine manages,
  or a subdirectory of it named by a subpath (see "Directory channels and
  subpaths").
- **literal value**: the value of an option with option channel `none` that is
  not connected, not a command line option and not taken from the process
  specifications: the Bash word that the user writes in `ProgramOption.value`,
  such as `10` or `${task_idx}`, and that script generation writes as it is
  (see "Option definitions").
- **shared directory**: as defined in the design of the engine.
- **shared subdirectory**: as defined in the design of the engine.
- **process output directory**: as defined in the design of the engine.
- **task subdirectory**: as defined in the design of the engine.
- **subdivided shared directory**: as defined in the design of the engine.
- **subdivided process output directory**: as defined in the design of the
  engine.
- **subpath**: as defined in the design of the engine, the path of a shared
  subdirectory or task subdirectory below its directory, such as `3` or
  `sample1/bam`. In the web UI it is `ProgramOption.subpath` of an option on a
  directory channel, empty when the option names the directory itself (see
  "Directory channels and subpaths").
- **value descriptor**: as defined in the design of the engine: the file,
  named by an output option with option channel `value_desc`, into which a
  task writes a value for the processes connected to it.
- **command line option**: as defined in the design of the engine, marked as one
  by `ProgramOption.commandLine`. It takes its value from the command line and
  nowhere else: script generation refuses an option that is both a command line
  option and delivered through an option channel.
- **task shaping option**: as defined in the design of the engine, marked as one
  by `ProgramOption.taskShaping` on a mandatory command line option. Only the
  options handler of its process reads it, and no task receives it (see
  "Option definitions").
- **program options**: the values given to the command line options for the next
  run (`Program.programOptions`), keyed by label.
- **edge, connection**: a link from an output option of one process to an input
  option of another (`ProgramEdge`), which script generation turns into a
  connection in the sense of the engine, so that the second reads the value of
  the first (see "Connections").
- **connection sentinel**: the value `[<process>;<option>]` that a connected
  input option carries, naming the process and the option it reads from.
- **fan-in**: more than one connection into the same input option.
- **back edge**: an edge whose target sits at or above its source, which the
  canvas draws along a lane to the right of every process (see "From the store
  to the canvas").
- **self-loop**: a connection from an output option of a process to an input
  option of the same process.
- **label edge**: an edge that the canvas draws, instead of as a line between
  its two handles, as a stub at each of them (see "Label edges").
- **stub**: one end of a label edge: a short line out of a handle, a ring and a
  text that names the other end. The source stub of an output with several
  label edges stands for all of them.
- **options handler mode**: how a process defines its options and so how many
  tasks it runs: `standard`, `array`, `generator` or `manual` (see "Options
  handler modes").
- **task**: as defined in the design of the engine. A process in `standard` mode
  runs one task; one in `array` or `generator` mode runs one per element or
  index, and one in `manual` mode as many as its option definition function
  defines.
- **fanout family**: as defined in the design of the engine. In the web UI, an
  option of a `standard` process whose label ends in `-ith`, such as
  `-outf-ith`, which stands for as many numbered options (`-outf0`, `-outf1`,
  ...) as its count source says at run time.
- **count source**: what gives the number of options of a fanout family: the
  command line option of the same process that `countSourceOptionId` names, or,
  when it names none, the number of tasks of the process at the other end of
  the connections of the family, in `array` or `generator` mode (see "Option
  definitions"). A count source option is a count source of the first kind.
- **preamble**: Bash code that the generated module carries verbatim before its
  own functions, typically the `load_debasher_module` lines of the modules it
  builds on, and the plain functions of an imported module that its aliases
  run, which import moves there (see "Code that a loaded module already
  provides").
- **step**: as defined in the design of the engine.
- **sequential process**: as defined in the design of the engine. In the web UI,
  an element of `Program.seqProcesses` (`SeqProcess`), not a process of the
  program (see "Sequential processes in the web UI").
- **group**: the processes, and the sequential processes, that "Add program"
  brings in, in one operation, from another program saved with the web UI,
  which the generated module declares with a single
  `debasher::add_debasher_program` while none of them has been edited or
  removed (see "Groups").

## Files and directories

- **home directory**: the directory where the program lives (`Program.homeDir`):
  its artifact, its generated script and the user files.
- **output directory**: as defined in the design of the engine
  (`Program.outputDir`).
- **import directory**: the directory of the module that a program was imported
  from (`Program.importDir`), from which the first save copies the scripts of
  the program into the home directory (see "Saving a program"). Empty for a
  program that was not imported, and for one loaded from its home directory.
- **program metadata**: the program model saved as JSON in
  `.debasher/program.json` under the home directory: the saved form of before
  the artifact, version 0 of it, which loading still reads and the next save
  replaces (see "The schema and its versions").
- **artifact**: the saved form of the program that replaces the program
  metadata: the topology file and the process files, what every door writes
  and what the generated script is built from.
- **door**: a client that writes the artifact: the editor, the MCP server,
  the import of a hand-written module and the SDK.
- **topology file**: `program.yaml` in the home directory, the part of the
  artifact that holds the program, its processes, their options with their
  connections, and their specifications, with the paths of the process files;
  of the editor it keeps only the positions and the display of the canvas, and
  of the machine only the paths that the program names (see "The topology
  file").
- **process file**: a file beside the topology file that holds the code of one
  process in its own language, named by `code` in the topology file: a Bash
  function, the whole script of another language, or the whole class file of
  a node.
- **Python description**: as defined in the design of the SDK (see
  `doc/design_doc_sdk.md`). A home directory that holds `<name>.py` beside
  `<name>.sh`, unless the topology file names that file as a file of a process,
  holds the Python description of its program, from which `debasher_build`
  writes the artifact and the generated script: a **program described in
  Python** (see "A program described in Python, from Claude Code").
- **script file**: a file the user owns, named by `script` in the topology
  file, that the module runs as it is (the external alias of the engine); the
  editor shows it and never writes it.
- **tasks file**: a file that holds the code of the options handler of an
  `array`, `generator` or `manual` process, named by `tasks`: a Bash body (the
  whole option definition function, for a `manual` process), or, for an
  `array` or `generator` process, a Python function file that defines
  `tasks(run)`, which is then a tasks file in the sense of the engine too (see
  "Python function files" in `doc/design_doc_engine.md`).
- **method file**: a file that holds the body of one additional method of a
  process, named under `methods`: a Bash body, or, for the skip method, a
  Python function file that defines `skip(task)` (a skip file of the engine).
- **schema version**: the integer `schema_version` of a topology file, the
  version of the schema it is written in, which a reader reads up to its own.
- **digest**: a hash of the content of the topology file and of every file it
  names, by path, and of the output directory in the local state, which loading
  returns with the program and a write names, so that a write over a program
  that changed since it was loaded is refused (see "The digest of the
  artifact").
- **local state**: what the editor keeps on this machine for a program and the
  artifact does not hold: the lock (`.debasher/program.lock`) and the output
  directory (`.debasher/local.json`).
- **file version**: the modification time and the size of a user file, which a
  write that changes the file changes; the editor of the program files panel
  saves a file only over the version it read (see "Reserved names and user
  files").
- **generated script**: the module that script generation writes as `<name>.sh`
  in the home directory.
- **default specifications**: 1 CPU, 256 megabytes and `01:00:00`, the
  computational specifications `cpus`, `mem` and `time` that the editor gives a
  new process and shows for one that a process does not give, and that script
  generation writes for a process (not a sequential one) that does not give
  them (`DEFAULT_PROCESS_CPUS` and the others in `api/debasher_constants.py`).
- **reserved name**: a file or directory name set aside for the engine or the
  web UI, by a rule rather than a list (`is_reserved_name()`): a name that
  starts with a dot, a name wrapped in double underscores (`__exec__`,
  `__fifos__`, ...), and `command_line.sh`.
- **user file**: a file or directory of the home directory whose path has no
  reserved name, which the user manages through the program files panel.
- **run log**: `.debasher_webui_run.log` in the output directory, where the web
  UI sends everything that `debasher_exec` prints when the web UI launches a run
  with it, the validation before the run included.
- **snapshot log**: `.debasher_webui_snapshots.log` in the output directory of a
  resident program, where the web UI sends everything that the
  `debasher_snapshot_resident --every` it starts prints.
- **program state**: what the nodes of a resident program keep across runs in
  its output directory, their checkpoints, input logs, halted markers and
  notices, and what their processes left in their own output directories: what
  `debasher_reset_resident` takes away (see "The directories of a resident
  program"). An empty output directory of a process is no program state: the
  engine creates it empty before a first run, and a reset leaves it so.
- **launch record**: `.debasher_webui_launch_record.json` in the output
  directory of a resident program: the generated script of the last launch from
  the web UI whose `debasher_exec` ended with 0, with every description left
  out, and the text of the tasks files in Python that the script names. The next
  launch compares the program with it, and the program options with those of the
  command line that the engine saved (see "The directories of a resident
  program").

## Translation

- **script generation**: turning the program model into a runnable module
  (`api/script_generation.py` and the Python modules it relies on, such as
  `api/option_handler_generation.py`).
- **import**: rebuilding the program model from a module that has no program
  metadata, such as one written by hand (`api/program_import.py` and the Python
  modules it relies on).
- **module documentation**: the Markdown that `debasher_doc_mod` prints about a
  module after loading it: its name, description and shared directories, and for
  each process its options, its option definition functions, its code, its
  methods and its specifications.
- **canonical form**: how Bash prints a function back with `declare -f`, without
  its comments and with its own indentation. Two functions with the same
  canonical form behave the same.
- **verbatim source**: a function exactly as it is written in its file, comments
  and indentation included, as `debasher_get_verbatim_func_source` reads it.
- **round trip**: script generation followed by import, or import followed by
  script generation (see "What the round trip preserves").

## Execution and observation

- **run**: as defined in the design of the engine.
- **launch**: the start of `debasher_exec` on a program to run it. From the web
  UI it is the last step of "Run program", after its guards and the save (see
  "Launching a run"); a run started from the command line is a launch too. A
  launch that `/run` waits for (with Slurm, and for a resident program, whose
  `debasher_exec` ends once it has launched every process) ends well when
  `debasher_exec` ends with 0; with the built-in scheduler, `/run` waits only
  for the validation before the run.
- **session of its own**: the session of the operating system (`setsid`) in
  which the backend runs a tool, with the tool as its leader: a signal meant for
  the server does not reach the tool, and the processes that the tool launches
  inherit that session, or start one of their own, never that of the server (see
  "A run that outlives the tab"). "The session of" a process (of the server, of
  a tool) is this kind of session too; "session" alone is a session of Claude
  Code, not to be confused with this one.
- **tab**: one browser tab with the web UI open, holding its own store.
- **store**: the state of the frontend in a tab (`ProgramContext`): the program
  being edited and what the tab last read of its run.
- **unsaved changes**: how the program of a tab differs from the program as it
  was last loaded or saved, its digest and home directory apart (see
  "Screens and the store").
- **edit**: one change of a program as plain data (`EditOp` in
  `models/programEdits.ts`), such as adding a process or connecting two
  options; an operation of the store applies one or more edits.
- **normalization**: what the store does to a program after every edit and
  when a program is loaded (`normalizeProgram`): it derives again from the
  edges what depends on a connection, and repairs a program saved before a
  field existed or edited by hand (see "Screens and the store").
- **structural key**: what the canvas compares to decide whether to refresh its
  list of canvas nodes from the store (`computeCanvasStructuralKey`), see
  "Keeping the canvas in step with the store".
- **run phase**: the state of the run of a program as the tab shows it
  (`ProgramRunPhase`), derived from the readings of `debasher_status`, whoever
  launched the run, and from the requests of the tab not answered yet (see
  "Following a run"). A resident program has values of its own (see "Launching a
  resident program").
- **process status**: as defined in the design of the engine, as
  `debasher_status` reports it for the output directory, whoever launched the
  run; it colors the canvas.
- **run in progress**: the state of an output directory for which
  `debasher_status` ends with 2, whoever launched the run: at least one process
  is `IN-PROGRESS`, or a `debasher_exec` holds the lock of the output directory,
  preparing the run or, with the built-in scheduler for a general program,
  running it; one that only validates the program does not count.
- **quiet reading**: a reading of `debasher_status` that does not report a run
  in progress (see "Following a run").
- **ordered shutdown**: as defined in the design of resident programs: the stop
  of a whole durable program that loses nothing a resume cannot bring back,
  which `debasher_stop_resident` performs as a halt of every node in one round
  followed by a stop signal to each. A non-durable program has none: "Stop
  program" stops its nodes without a halt.
- **stop in order**: a stop of a resident program with `debasher_stop_resident`
  in which every node ends cleanly: an ordered shutdown in a durable program,
  every node stopped without a halt in a non-durable one. "Stop program" makes
  one, and so does the escalation of the `Supervisor` for the nodes it does not
  give up on (see "Stopping a resident program").
- **hard kill**: the stop of a program with `debasher_stop`, which stops the
  `debasher_exec` of the run if it still runs and then kills every process,
  the `Supervisor` of a resident program first, with no time for any of them to
  save its state; for a resident program, what its FIFOs held may be lost.
- **down**: of a task of a resident program, the state in which it has no
  completion marker and the PID in its `.id` file, in the exec directory of
  its process, no longer exists: the test with which the `Supervisor` decides
  to relaunch a node, which the web UI applies too.
- **relaunch lock**: `.debasher_webui_relaunch.lock` in the output directory of
  a resident program, a file that the backend locks while it relaunches the
  tasks of a node that are down (for "Restart node", from the stop on), so
  that two tabs never relaunch the same task.
- **mirror log**: as defined in the design of the engine: the log in which a
  mirror tap copies every line that a process writes into a FIFO defined with
  `--mirror`, which can be read without taking the data from the FIFO's reader.
- **notice**: as defined in the design of resident programs: the one message,
  `info` or `warning`, that the code of a node leaves for whoever watches the
  program, and which the canvas node shows with a mark.
- **envelope**: as defined in the design of resident programs: one JSON line on
  a channel, `{"type": ..., "payload": ...}`; a `DATA` envelope carries a packet
  of the business data, and the other types (`BARRIER`, `INTERACT`, `CLOSE`,
  `HELLO`) belong to the runtime.
- **input log**: as defined in the design of resident programs: the log, one per
  node of a durable program, of every envelope that the node queues (`DATA`,
  `BARRIER`, `INTERACT`, `CLOSE`), in the order in which it processes them; the
  node replays its `DATA` from it after a crash, and "Show node state" shows it.
- **durability mode**: as defined in the design of resident programs (see "The
  non-durable mode" in `doc/design_doc_resident.md`): the **durable mode**,
  where every node keeps checkpoints and an input log and comes back from a
  crash or a stop with its state, or the **non-durable mode**, where it keeps
  neither and starts afresh; `Program.durability`.
- **unconnected FIFO**: a FIFO option with no edge and whose label does not name
  a fanout family, whose other end is an external end in the sense of the
  engine, left to someone outside the program, such as a person using "Talk to
  FIFOs".

## Business tests

See "Business tests in the web UI". The business tests themselves, the program
directory, the test directory, process tests, node tests, the node harness, the
test helpers and the test runner are defined in the glossary of
`doc/design_doc_engine.md`.

- **test outcome**: what "Run tests" reports, from the exit status of the test
  runner, or `timedOut` when the wait runs out: `passed`, `failed`, `noTests`,
  `notRun` or `timedOut`.
- **test skeleton**: the file that "Add test" writes for a process, once the
  user confirms its name: a process test or a node test whose `TODO` marks the
  user fills in, and which fails until the user removes the line that makes it
  fail.

## The code prompt

See "A prompt for the code of a process".

- **AI tool**: an application driven by a model, outside the web UI, that the
  user chooses and copies a code prompt into; an agent may serve as one.
- **code prompt**: the text that a code editor (the code editor of a process,
  the editors of the code of its options handler and of its additional methods,
  or the node code editor) composes for an AI tool, and that the MCP tool
  `get_code_prompt` composes the same way, asking for the code and giving what
  the program model knows of the process or the node.
- **node code editor**: the editor of the code of a node of a resident
  program, part by part (`NodeCodeEditor`; see "The code of a node").
- **language rules**: the part of a code prompt, fixed for each language, that
  says how the engine runs the code of a process of that language.
- **template**: the first code that the code editor gives a process that
  has no code, in the language of the process, which reads every option of
  the process, a fanout family included. For a fanout family whose count
  source is a number of tasks, the template counts the options of the family
  among the arguments (see "Building the code prompt").
- **template marker**: the comment `ADD YOUR CODE HERE` of a template, where
  the code of the process goes, and which the code prompt asks to remove.
- **code request**: the text that the user writes in the prompt panel to say
  what the code should do, or that an agent gives to `get_code_prompt`, which
  the code prompt carries.
- **prompt panel**: the part of a code editor that shows the code prompt and
  copies it.
- **node reference**: the part of the code prompt of a node that documents
  what the code of a node uses of the runtime library, read from the library
  itself (see "The code prompt of a node").

## The MCP server

See "Editing a program from an agent: the MCP server".

- **MCP server**: the program, run as `debasher_mcp`, that offers the editing,
  running and following of programs to an agent through the Model Context
  Protocol; a client of the backend, like the frontend.
- **agent**: an AI application, driven by a model, that calls the MCP tools,
  such as Claude Code.
- **MCP tool**: an operation that the MCP server offers to an agent, with
  named parameters and an answer in text. A bare "tool" is still a command
  line tool of the engine.
- **library**: the processes, or in a resident program the nodes, that the
  modules loaded by the preamble of a program define, which a new process of
  the same name takes its description, options and code from.
- **named edit**: an edit written with names instead of ids: a process or a
  sequential process by its name, an option by its process and its label, an
  edge by its two ends.
- **proposal**: what an MCP tool called with `dry_run` answers: the edits it
  would apply, resolved and validated, and what they would change, with nothing
  saved.

## Claude Code on a program

See "Claude Code on a program".

- **session**: a session of Claude Code on a program, started by
  `debasher_claude`, from a terminal of the user or by the backend for the page
  (a session in the page); unqualified,
  the word always has this meaning (see "session of its own" for the session
  of the operating system in which the backend runs a tool).
- **launcher of Claude Code**: the command, run as `debasher_claude`, that
  starts Claude Code on one program with the MCP server, the permissions of its
  MCP tools and the plugin of DeBasher. In the sections on Claude Code, "the
  launcher" alone always means `debasher_claude`; `debasher_webui`, which starts
  the backend, is always called by its name, and a `ProgramLauncher` is a
  launcher node.
- **plugin of DeBasher**: the plugin of Claude Code that DeBasher installs,
  which holds its skills and the reference they share
  (`reference/concepts.md`).
- **skill**: a set of instructions of the plugin of DeBasher that Claude Code
  follows for one kind of work, called in a session as `/debasher:<name>`.
- **session mode**: the skill that a session of `debasher_claude` starts with
  (`--mode`): `help`, `design`, `implement` or `review`, or none.

## Claude Code in the page

See "Claude Code in the page".

- **session in the page**: a session of Claude Code that the backend runs with
  `debasher_claude` in a pseudo-terminal, for the terminal panel of one tab,
  and that ends with the WebSocket that carries it; a backend runs at most one
  per program.
- **terminal panel**: the panel at the bottom of the editor that shows a
  session in the page: a terminal emulator draws what Claude Code writes and
  sends what the user types to the backend, through the WebSocket of the
  session. It is the side of the terminal that the user sees.
- **pseudo-terminal**: a pair of connected devices of the operating system: a
  program takes one end for its terminal, and another program, here the
  backend, reads through the other end what that program writes and gives it
  what is typed. In a session in the page, Claude Code holds the first end, the
  side of the terminal that it sees.
- **registry of sessions**: what the backend keeps in memory of the sessions in
  the page: at most one per home directory, pending or running (see "The ticket
  and the pending session").
- **takeover**: a request for a session in the page on a program that has one,
  which ends the session of the other tab, waits for its process to end, and
  starts with the last conversation.
- **mini window**: what a hidden terminal panel leaves in the bottom left
  corner of the canvas: the state of its session, and "Show", which brings the
  panel back.
- **WebSocket**: a connection that a page opens to a server and keeps open, over
  which either side sends a message whenever it has one to send, unlike a
  request over HTTP, which gets one answer and ends.
- **ticket**: a secret random text that serves once, within 5 seconds, which
  the backend gives to a request with the token for a session in the page, and
  which the WebSocket of the session carries instead of the token. A ticket
  opens the pending session that the backend keeps under it.
- **pending session**: a session in the page that was asked for and whose
  WebSocket has not come yet: its program, its command and the size of its
  terminal, which the backend keeps in memory under the ticket that opens the
  session, until the ticket is used or expires.

# Architecture

The web UI is made of parts that run apart from each other, in the browser and
on the machine of the backend. The editor and the MCP server talk to the backend
over three channels, and the state of the web UI lies on disk and in the page,
not in the backend, with one exception: the sessions in the page. This section
describes the parts of the web UI, the channels to the backend, why the backend
keeps no state, and where the state lives.

## The parts of the web UI

The web UI is made of these parts:

- **The frontend** (`frontend/src`), a single-page React application that runs
  in the browser. Its build is one self-contained `index.html`, which holds all
  the scripts and styles, beside two icons and the licenses of the npm packages
  that it bundles. The frontend holds the program being edited in its store,
  with its unsaved changes, and draws it on a canvas, where each process is a
  canvas node and each connection an edge between two of them. The frontend also
  checks the edits and writes the code prompts in the browser, and polls the
  backend for the state of a run: the backend renders no page.
- **The backend** (`api/`), a FastAPI application served by uvicorn, which does
  all that touches the disk and the engine: it generates and imports the script
  of a program, stores the artifact in its home directory, and runs the engine's
  tools.
- **The engine**, which is not a library of the backend: the backend runs its
  command line tools (`debasher_exec`, `debasher_status`, `debasher_stop`,
  `debasher_doc_mod`, ...) as subprocesses and reads what they print and the
  files they leave. The backend finds the tools with `api/paths.py`: in the
  directories that the installed `debasher_webui` exports, else in `engine/` of
  a build that has not been installed.
- **`debasher_webui`**, a Bash script (`api/debasher_webui.sh`) that picks the
  Python interpreter, checks that the interpreter has the packages of the
  backend, exports the directories of the installation (the built frontend, the
  engine's tools, the runtime library of resident programs), and replaces itself
  with `api/serve.py`. The script handles two options itself: `--help`, and
  `--token`, whose value it puts in `DEBASHER_WEBUI_TOKEN` (see "The token").
  The script passes every other argument on to `api/serve.py`, which applies the
  defaults of the address and the port, and refuses an option that is unknown,
  abbreviated or without a valid value, so that a misspelt option never starts
  the backend with a default in its place. `api/serve.py` takes the token, binds
  the address, writes the token file, prints the token URL and runs uvicorn,
  which serves the backend (see "The token file").
  `test/api/test_debasher_webui.py` runs the script with a stand-in for the
  Python interpreter. The stand-in writes down the arguments and the token that
  `api/serve.py` would get; `test/api/test_serve.py` tests what `api/serve.py`
  refuses.
- **The MCP server** (`frontend/mcp/`), a second client of the backend, for AI
  agents. It runs under Node.js the parts of the frontend that hold no React:
  the program model and its functions (`src/models/`) and the clients of the
  backend (`src/api/`, `src/storage/`) (see "Editing a program from an agent:
  the MCP server").

The backend is made of two pieces, which a standard interface of Python (ASGI,
see the Glossary) joins. uvicorn is the server: it listens on the socket that
`api/serve.py` binds, reads the bytes of each HTTP request and of each WebSocket
message, describes the request (its type, method, path and headers) and hands it
to the application, then turns the answer of the application back into bytes.
uvicorn runs one process, with an event loop that serves many requests at once,
and knows nothing of DeBasher. FastAPI is the application (`app` in
`api/main.py`): it finds the endpoint that the method and the path name, checks
the body of the request against the model that the endpoint declares (a body
that does not fit is answered with 422 before the endpoint runs), and turns what
the endpoint returns, or the `HTTPException` that it raises, into a JSON answer
(`{"detail": ...}` for an error); the same `app` also serves the files of the
built frontend (see below). Inside `app`, a middleware sees every request, over
HTTP or WebSocket, before FastAPI picks its endpoint (see "What the backend
checks").

uvicorn is the one that listens, so nothing tells the application its port when
the application starts. The application does not need the port to answer:
uvicorn brings each request to the application and takes the answer back. The
application needs the port only to tell someone else how to reach the backend,
as when the backend starts Claude Code, whose MCP server has to call the
backend. `api/serve.py`, which gets the address and the port as options,
therefore puts both in the environment of the backend (`DEBASHER_WEBUI_HOST` and
`DEBASHER_WEBUI_PORT`) before it runs uvicorn. The middleware also uses the
address, to check the `Host` header (see "What the backend checks").

When a developer runs uvicorn by hand, `api/serve.py` takes no part, and the
application never learns its port: that backend serves the web UI as any other,
but cannot give its own URL (see "Running the web UI from the source tree").

The backend groups its endpoints in routers, by what they act on:

- `programs`: save, load and import a program, give the digest of its
  artifact, and ask the engine for the shared directories it reaches and for
  its environment variables.
- `processes`: validate a process name, saying why the engine would refuse it,
  and suggest or describe the processes that the preamble's modules already
  define, refusing a preamble that the engine cannot read (see "Script
  generation and import of a resident program").
- `execution`: run, observe and stop a program, inspect what its processes
  left, talk to its FIFOs, and reset its output directory.
- `program-files`: browse and manage the user files of the home directory.
- `fs`: browse the file system from the dialogs that ask for a path.
- `webui`: what the web UI offers that depends on where the backend runs.
- `claude`: open a session of Claude Code in the page and carry its terminal.

One server process serves both the API and the built frontend. It serves the
files of the built frontend with `Cache-Control: no-cache`, so that a browser
keeps its copy of the page but asks the backend whether it is still current each
time the page is opened. Otherwise a browser may take the page from its cache
without asking, and show the web UI of a version that an installation has
replaced, even when the address carries a new token after `#`, since the part
after `#` is not sent with the request. The server also forbids other pages to
show the page of the web UI in a frame (see "What the backend checks").
`debasher_webui` starts the server,
listening only on `127.0.0.1` unless told otherwise. It runs every tool as the
user who launched it, so it obeys only the requests that carry its token (see
"Access to the backend: the token"). During development the dev server of Vite
serves the frontend and forwards `/api` to a backend started by hand.

## The channels to the backend

The diagram shows who talks to the backend, over what, and what the backend runs
and reads:

```
 browser                               terminal of the user
+------------------------------+      +------------------------+
| the page (frontend)          |      | debasher_claude        |
|   editor     terminal panel  |      |   Claude Code          |
+-----|---------------|--------+      |     MCP server         |
      |               |               +---------|--------------+
      | HTTP          | WebSocket               | HTTP
      | (token)       | (ticket)                | (token)
      v               v                         v
+--------------------------------------------------------------+
| backend: uvicorn, middleware, FastAPI                        |
+-----|---------------|--------------------^----|--------------+
      |               |                    |    |
      | subprocess    | pseudo-terminal    |    | reads, writes
      v               v                    |    v
  tools of the    debasher_claude          |  home directory,
  engine            Claude Code            |  output directory
                      MCP server ----------+
                                 HTTP (token)
```

The MCP server appears twice, since Claude Code runs either in a terminal of the
user or in a session in the page. In a session in the page, the backend runs
Claude Code in a pseudo-terminal, and the MCP server that Claude Code starts
calls the backend over HTTP, through the same channel as from a terminal of the
user. The tools of the engine also read and write both directories, which the
diagram leaves out.

Two clients talk to the backend, the editor and the MCP server, over three
channels, all under `/api`:

- **The requests of the editor**, from the page in the browser: requests over
  HTTP, most with JSON bodies, which every module of the frontend that talks to
  the backend (`src/api/`, `src/storage/`) sends through one function,
  `apiFetch`. What those modules share, sending JSON and reading the reason of
  an error, is in `src/api/backendRequests.ts`.
- **The WebSocket** (see the Glossary) **of the terminal panel** of the editor,
  where the backend runs Claude Code on the open program (see "Claude Code in
  the page"): the one connection that does not go through `apiFetch`.
- **The requests of the MCP server** (`debasher_mcp`): requests over HTTP,
  through the same `apiFetch`, which the MCP server runs under Node.js. Claude
  Code reaches the backend only through the MCP server (see "Claude Code on a
  program").

The requests carry the token of the backend, and the WebSocket a ticket, which
the editor first gets with a request that carries the token (see "How a request
carries the token").

The terminal panel is the one use of a WebSocket in the backend, and the reason
for it lies in what a page can do. The scripts of a page run in the sandbox of
the browser, with no access to the processes, terminals or files of the machine,
so a page cannot run Claude Code. Claude Code needs a terminal of the operating
system to draw its screen and read the keys. Claude Code runs on the machine of
the backend, in a pseudo-terminal that the backend opens (see "The
pseudo-terminal"). The terminal panel runs no program: it is a terminal emulator
(xterm.js), which draws the bytes that it receives and captures the keys that
the user types. Claude Code in the backend and the terminal panel in the page
need a channel between them.

A request over HTTP does not fit that channel: the page asks and the backend
answers once, while Claude Code writes whenever it has something to show, and
the backend has to send it at once, unasked. Over HTTP the page would have to
poll many times a second for the screen not to lag, and every key would be a
request of its own. A WebSocket is a connection that the page opens to the
backend and keeps open, over which either side sends a message whenever it has a
message to send: the screen of Claude Code reaches the terminal panel as soon as
Claude Code writes it, and each key reaches Claude Code as soon as the user
types it. The WebSocket lasts as long as the session in the page (see the
Glossary): when the page closes the WebSocket, the backend hangs up Claude Code,
and when Claude Code ends, the backend closes the WebSocket (see "The
pseudo-terminal"). A stream from the server for the screen and a request for
each key would also work, but as two channels to keep in step, where the
WebSocket is one that already goes both ways. The rest of the editor, which
follows a run or a FIFO, polls every few seconds and needs no WebSocket.

The WebSocket carries only the terminal of the session (its bytes, and the
messages that resize it or report its end), never what Claude Code does to the
program.

While a session in the page runs, the editor and the MCP server of the session
are two clients of the backend at once, and meet only on disk, through the
digest of the artifact (see "The digest of the artifact").

## The backend keeps no state

The backend keeps nothing between two requests. Every request carries what it
needs, in most cases the whole program model, and the backend acts on the disk
and on the engine's tools and answers. `/run` is the clearest case: it saves
the program, generates its script, starts `debasher_exec` in a session of its
own, with its output in `.debasher_webui_run.log` under the output directory,
and answers without keeping a handle on the process. What happened to the run
is asked later of the engine itself, with `debasher_status` on the output
directory.

Two things follow. Restarting the backend loses nothing, since there is nothing
in it to lose, but for the sessions in the page (see below). And the backend
does not coordinate two tabs that act on the same directories: the engine's
files are the only truth they share, and the guards against a conflict read
them. `/run` refuses to start while a `debasher_exec` holds the lock of the
output directory, or while `debasher_status` reports a run in progress there.

A guard reads and then acts, with nothing held between the two, so short spans
stay unguarded: from the guard to the moment `debasher_exec` takes the lock
(tens of milliseconds, longer for a large program, since the save comes first)
and, for a general program under the built-in scheduler, between the validation
and the run, while nothing holds the lock. The engine still never runs two
programs at once in one output directory: a second `debasher_exec` waits up to
two seconds for the lock and then ends with its error, or, under Slurm, with the
error of processes in progress, and most of the time that error is the answer
of `/run`. Under the built-in scheduler, when both validations pass before
either run takes the lock, both launches are answered "started" and only the run
log, which the second launch empties, shows the error. Two launches with
different changes from the same home directory are kept apart by the digest
(see "The digest of the artifact"). What is left is an accepted limit: a launch
with no changes, at the same moment as one with changes from another tab or
from an agent through the MCP server, may run either version of the program
while both are answered "started".

The sessions in the page (see the Glossary and "Claude Code in the page") are
the one exception. Unlike the processes of a run, the process of a session is a
child of the backend, and its terminal goes through the backend (one side of the
pseudo-terminal, and the WebSocket of the session), so the backend keeps in
memory the process of each session and the pending sessions (see the Glossary),
and gives a program one session at most, whatever tab asks for it. Restarting
the backend ends the sessions and loses the answer that Claude Code was writing
in each, while the conversations of Claude Code, which it keeps on disk, stay
(see "The session in the page").

## Where the state lives

The lasting state lives in two places only. The store of each tab holds the
program being edited and what the tab last read of its run. The disk holds the
rest: the home directory keeps the artifact, the local state, the generated
script and the user files, and the output directory keeps what the engine writes
during a run. The frontend keeps nothing in the local storage of the browser but
the token (see "How a request carries the token"), so a program that has not
been saved is lost when its tab is closed.

A run lives in its output directory, not in the tab that launched it. Nothing
that happens to a tab stops it, and a tab follows any run of its output
directory through the process statuses, whoever launched it (see "A run that
outlives the tab").

What the user keeps follows from where each thing lives: the token in the local
storage (see the Glossary), the unsaved changes in the tab, a run in its output
directory, and a session in the page in the backend, tied to its tab.

| The user | The token | Unsaved changes | A run | A session in the page |
|----------|-----------|-----------------|-------|-----------------------|
| reloads the tab | kept | lost | goes on | ends |
| closes the tab, and opens the web UI later | kept | lost | goes on | ends |
| opens another tab | shared by both tabs | stay in the first tab | goes on, and both tabs can follow it | stays in the first tab; the other can take it over |
| restarts the backend | a new one, unless the user gave it | stay | goes on | ends |

The browser asks first when reloading or closing the tab would lose unsaved
changes or end a session (see "Screens and the store"). The token is kept for
the address at which the web UI was opened: the local storage of
`http://127.0.0.1:8000` is not that of `http://localhost:8000`. In a browser
that refuses the local storage, the token lives in the memory of the tab, so a
reload or a close loses the token, and another tab does not share it (see "How a
request carries the token"). Whenever the token is lost or new, the user has to
open the token URL again. The conversation of a session that ended stays on
disk, and a new session can continue it (see "The session in the page").

# Access to the backend: the token

The backend runs as the user who started it. The engine's tools that the
backend runs, and the Bash of the program, run as that user too. So a request
to the backend can run any command as that user.

Listening only on the local machine does not keep such requests out. Another
user of the same machine reaches `127.0.0.1` as well. Any page open in the
user's browser reaches the backend too, since the scripts of the page can send
requests to the backend.

The backend therefore obeys only the requests that carry its token: a random
secret that only the user who started the backend knows, as in Jupyter.

This section describes the token and how a request carries it, what the backend
checks, the token file from which the MCP server reads the token, how to run the
web UI from the source tree, the editor without a valid token, and what the
token does not protect.

## The token

`debasher_webui` starts the backend with a token and prints the token URL, the
address of the web UI with the token in its fragment:

```
http://127.0.0.1:8000/#token=<token>
```

The user opens that URL once, and the browser keeps the token from then on (see
"How a request carries the token").

The token comes from one of three places:

- **Drawn at every start**, the default: 24 random bytes from the secure
  generator of Python (`secrets.token_hex`). The token dies with its backend,
  and an open tab needs the new token URL after a restart.
- **`DEBASHER_WEBUI_TOKEN`**, set by the user: the token stays the same across
  restarts, so the open tabs keep working.
- **`--token` of `debasher_webui`**: the same, but the token shows to every user
  of the machine in the command line of `debasher_webui`, until `debasher_webui`
  gives way to `api/serve.py`, and stays in the history of the shell, so the
  variable, set without typing the token (from a file, say), is the one to
  prefer.

A token that stays the same has a cost (see "What the token does not
protect").

The backend (`api/main.py`) reads its token from the variable
`DEBASHER_WEBUI_TOKEN` alone, and refuses to start when the variable is unset or
empty: there is no way to run the backend without a token. `debasher_webui` sets
the variable only when the user gives `--token`. In every case, `debasher_webui`
then runs `api/serve.py`, which draws a token when the variable is unset or
empty, sets the variable with the drawn token, and starts the backend. So
`python3 -m api.serve`, run from the source tree without `debasher_webui`, draws
a token as well.

The host of the token URL follows the address that the backend listens on,
given with `--host`:

| The backend listens on (`--host`)          | The token URL names               |
|--------------------------------------------|-----------------------------------|
| every address, `0.0.0.0` or `::`           | `localhost`                       |
| the loopback address `127.0.0.1` (default) | `127.0.0.1`                       |
| another IPv4 address of the machine        | that address                      |
| another IPv6 address, such as `::1`        | the address between brackets, `[::1]` |

`0.0.0.0` and `::` are not the address of any machine: they tell the backend to
accept connections on all the addresses of its machine. A machine has addresses
on each of its network interfaces: the loopback addresses (`127.0.0.1`, `::1`),
which only the machine itself reaches, and an address on each network that the
machine is connected to (a cable, a Wi-Fi network, a VPN, the bridges that
Docker creates towards its containers). The other machines of a network reach
the machine by its address on that network. `0.0.0.0` stands for every IPv4
address of the machine, and `::` for every IPv6 address and, on most systems,
every IPv4 address as well. A browser cannot connect to `0.0.0.0` or `::`. Nor
can the backend know by which of its addresses the browser will reach the
backend, all the more since those addresses change as the machine moves to
another network. So the token URL names `localhost`, the name of the loopback
address. Listening on every address includes the loopback address, so
`localhost` reaches the backend from the machine of the backend. `localhost` is
also the name by which a person knows the machine and opens the web UI again,
which matters because the page keeps the token in the local storage of its
origin:

```
http://localhost:8000/#token=<token>
```

The token URL that the user opens depends on where the browser and the backend
run:

- **The browser and the backend on one machine.** This is the default: the
  backend listens on the loopback address `127.0.0.1`, which only that machine
  reaches, and the user opens the token URL as printed.
- **The backend in a container**, as in the Docker image of DeBasher (see
  `DOCKER.md`), and the browser on the user's machine, which runs the container.
  A container behaves like a small machine inside the user's machine, with two
  interfaces of its own:
  - a loopback interface, where `127.0.0.1` is the container itself, not the
    user's machine;
  - an interface on a bridge that Docker creates between the user's machine and
    the containers, where the container has an address of its own (such as
    `172.18.0.2`).

  Docker maps no port by itself: the configuration with which the container is
  started (`ports:` in `docker-compose.yml`, `-p` of `docker run`) says which
  port of the user's machine leads to which port of the container. The browser
  opens `localhost:8000` on the user's machine, whose port 8000
  `docker-compose.yml` maps to the port 8000 of the container, and Docker
  forwards each connection to that port on to the address of the container on
  the bridge. So the connection reaches that address, not the
  loopback address of the container, and a backend that listened on `127.0.0.1`
  inside the container would see no connection from the browser. The backend
  therefore has to listen on every address of the container: the Docker image
  starts the backend with `--host 0.0.0.0`, and the token URL names `localhost`,
  which on the user's machine reaches the port that Docker maps. The user opens
  the token URL as printed, or, with another port on the user's machine (`-p
  127.0.0.1:9000:8000`), changes the port in the URL (see `DOCKER.md`). The
  mapping names the loopback address (`127.0.0.1:8000:8000`), so only the user's
  machine reaches the backend. With `8000:8000`, Docker would open the port on
  every address of that machine, and so to the other machines of its networks.
  `.github/workflows/docker.yml` checks that the token URL of the image reaches
  the backend from outside the container.
- **The browser on another machine.** The safe way is an SSH tunnel to a backend
  that listens on its loopback address: the tunnel carries a port of the user's
  machine to the loopback address of the backend, and the user opens the token
  URL as printed (with the local port of the tunnel, if it is another). A
  backend that listens on an address of the network can also be reached
  directly. With that address alone, the token URL works as printed, but Claude
  Code does not work with the backend (see "The token file"); with every
  address, the user replaces `localhost` in the URL by the name or the address
  of the machine where the backend runs (for a container, the machine that runs
  the container, whose port has to be mapped without `127.0.0.1`). A backend
  that listens on every address does not check the `Host` header, so only the
  token keeps out a page that uses DNS rebinding (see "What the backend
  checks"). Over the network, the token travels in clear: HTTP is not encrypted,
  so whoever can watch the traffic between the browser and the backend (another
  computer on the same Wi-Fi network, a router on the way) reads the token and
  every other request and answer (see "What the token does not protect").

## How a request carries the token

Each channel to the backend (see "The channels to the backend") carries the
token in its own way:

- **The requests of the editor** carry the token in their `Authorization` header
  (`Bearer <token>`), through `apiFetch` (see below), which takes the token from
  the local storage of the browser, or from the memory of the tab.
- **The requests of the MCP server** carry the same header, through the same
  `apiFetch`, with the token of the token file (see "The token file").
- **The WebSocket of the terminal panel** carries a ticket instead, which the
  editor first gets with a request that carries the token (see "The ticket
  and the pending session").

The backend compares the token of a request with its own in constant time
(`secrets.compare_digest`).

When the page of the web UI loads, it:

1. takes the token from the fragment of its address;
2. keeps the token in the local storage of the browser (`localStorage`), or,
   in a browser that refuses the local storage (some private windows do), in
   the memory of the tab, and the tab then works alone: another tab needs the
   token URL again;
3. takes the fragment out of the address (`history.replaceState`), so that the
   token stays neither in the address bar, nor in the history of the browser,
   nor in a link copied from it.

The browser never sends the fragment of an address to the server, so the token
is never in a request line either, nor in the access log of the backend.

Every request of the editor and of the MCP server goes through `apiFetch`
(`src/api/apiFetch.ts`; see "The channels to the backend"), which is therefore
the one place that adds the token and the one place that marks the token refused
when the backend answers 401 (see "The editor without a valid token"): no module
adds the token or handles its refusal on its own. `apiFetch` adds the header
with the token of its token source and calls the `fetch` of the moment.

`apiFetch` adds the header only to a request whose address starts with a single
`/`, such as `/api/webui/info`, which names a path of the backend itself. A
request to another site (`https://...`, or `//...`), which never reaches the
backend, goes out without the token, on purpose: the token opens the backend to
whoever holds it, so no other site may receive it. The editor sends no such
request today; the rule keeps a mistake from giving the token away.

The token is kept in the local storage, not in a cookie, because the browser
keeps a cookie per host and sends it to every port of that host. A cookie of a
backend on `localhost:8000` would reach any server on another port of
`localhost`, such as one that another user of the machine runs, as soon as the
browser is made to open it, which any page can do. The local storage belongs to
one origin: no page on another port reads it, and the browser sends nothing
from it on its own.

## What the backend checks

The check of the host rests on two things that a browser does. A browser reaches
a server by a name, such as `localhost` or `example.org`, which the DNS (the
directory of the names of the Internet) translates into an address. The browser
writes that name, as the user or the page gave it, in the `Host` header of every
request, so a server learns by which name it was asked for, whatever address the
request arrived at. And the browser keeps the pages of different origins apart
(the same-origin policy): the scripts of a page may send requests to any server,
but may read only the answers that come from the origin of the page. The browser
compares origins by the name written in them, never by the address that the name
stands for.

DNS rebinding is an attack that turns the second point against the user, because
the browser judges an origin by its name. A page of `attacker.example` reaches a
backend on the user's machine in four steps:

1. the user opens a page of `attacker.example`, whose DNS server, run by the
   attacker, answers with the address of the attacker's server, which sends the
   page, and tells the browser to keep that answer only a few seconds;
2. the attacker's DNS server now answers `127.0.0.1`, the loopback address of
   whoever looks the name up;
3. the scripts of the page send requests to
   `http://attacker.example:8000/api/...`: the browser, its first answer
   expired, looks the name up again, gets `127.0.0.1`, and sends the requests to
   the backend on the user's own machine;
4. the browser takes the answers for answers of the origin of the page, since
   the name has not changed, and lets the scripts read them.

The attacker cannot reach the backend from outside: `127.0.0.1` is, on each
machine, the machine itself. The user's browser runs on that machine, and so
does the page. Without DNS rebinding, a page of `attacker.example` can send a
request to `http://127.0.0.1:8000/`, but that address is another origin: the
page cannot read the answer, nor send the token, which the page does not know.
With DNS rebinding the backend is, for the browser, of the same origin as the
page, so the page reads every answer and adds any header but those that the
browser writes itself, such as `Host`.

The scripts of the page run in the sandbox of the browser and cannot touch the
machine themselves, but the backend runs any command that they ask for. Without
the check of the host and without the token, the scripts of the page could, once
`attacker.example` stands for `127.0.0.1`:

1. list the directories of the user (`/api/fs/list-dirs`) and read the text
   files of any of them (`/api/program-files/content`);
2. run a program (`/api/execution/run`, which saves the program first) whose one
   process copies the SSH keys and the documents of the user to the server of
   the attacker, or deletes them;
3. read what the process printed (`/api/execution/process-stdout`) and send it
   to another name of the attacker's (such as `collect.attacker.example`), since
   `attacker.example` now stands for `127.0.0.1` in the browser.

Sending the data out, in the third step, needs no help from the backend. The
same-origin policy keeps a page from reading the answers of another origin, not
from sending requests to another origin: any page can send data to any server in
a request without headers of its own (a form, `fetch` with `no-cors`,
`navigator.sendBeacon`), as long as the page does not read the answer. The data
then leaves through the browser, even where only the browser may reach outside
(through a proxy, for example); the process of the second step, by contrast,
sends the files from the machine, without the browser.

The attack needs nothing unusual from the user, nor any knowledge of the user's
machine:

- **How the page of the attacker gets there.** The user only has to open a page
  that loads something of `attacker.example`: a page that a link in a message
  leads to, an advertisement that a legitimate site shows, a legitimate site
  whose pages someone has changed, or an invisible frame in any such page. The
  tab has to stay open for a few seconds or minutes, while the DNS answer
  changes and the scripts try ports and paths.
- **How the attacker finds the backend.** The attacker does not have to know
  that the user runs DeBasher. The port of `debasher_webui` (8000 by default)
  and the paths of its API are public, a page can often tell which ports of
  `127.0.0.1` answer, and the scripts of the page can try every likely port and
  path in turn. Such attacks are aimed at whoever opens the page, not at one
  user.

The requests reach the address of the backend, but their `Host` header still
names `attacker.example`. A backend that compares the `Host` header with the
names that it is known by refuses them.

The backend thus relies on no secret of its port or of its paths: the check of
the host and the token each keep the page out, whatever the attacker knows.

A middleware of the backend (see the Glossary), `TokenAuthMiddleware` of
`api/token_auth.py`, checks every request. Every request goes through the
middleware before it reaches an endpoint, and the middleware either lets the
request on or answers it with a refusal, so that no endpoint checks the host or
the token on its own. The middleware makes two checks, in this order:

1. **The `Host` header**. A backend that listens on a single address accepts
   `localhost`, `127.0.0.1`, `[::1]` and the address given with `--host`, with
   any port. A backend that listens on every address checks nothing, since its
   machine can be reached by any of its addresses, and by any name that points
   to one of those addresses; the backend cannot list those names. A request
   with another host, or with none, is answered with 400, which stops DNS
   rebinding. The token stops the page of `attacker.example` as well, since that
   page holds no token of the backend; the check of the host keeps the page out
   even of a path that a mistake would leave open.
2. **The token**, in the `Authorization` header. A request without it, or with
   another, is answered with 401 and the usual error body of the API
   (`{"detail": "..."}`).

Two kinds of request are spared the check of the token, and only that check:

- **The page**: a `GET` or `HEAD` of `/` or of a file of the built frontend
  (`index.html`, with the scripts in it, its icons and the licenses of the npm
  packages it bundles), which is the same for every user and holds none of their
  data. Every other request asks for the token, so a path that is added later is
  closed until it is opened on purpose. The pages that FastAPI adds on its own
  to describe the API (`/docs`, `/redoc`, `/openapi.json`) are turned off.
- **The WebSocket of a session in the page** (`/api/claude/terminal`), whose
  route checks its ticket instead (see "Opening a session in the page"). The
  exception lets in nothing that the token did not: only a request with the
  token gets a ticket (see the Glossary), and the check of the host still
  applies to the WebSocket.

A WebSocket is refused by the middleware in two cases: when its `Host` header is
missing or names another host, and when the WebSocket asks for a path other than
that of a session without the right token. The refusal comes before the backend
accepts the WebSocket, and the answer is neither 400 nor 401: uvicorn answers
403 in both cases. The page of the web UI never meets this refusal. The page
opens no WebSocket but that of a session, and first asks for its ticket, a
request that goes through the same check of the host.

Sending a request, which the same-origin policy allows, is not enough either. A
page of another origin cannot act through the user's browser (cross-site request
forgery): it has no token to send, the browser adds none on its own, and it
cannot even add an `Authorization` header to a request to another origin without
first asking the backend, which grants no such request (it answers no
cross-origin request with permission). A form, which sends no header of its own,
is refused for the same reason. No check of the `Origin` header is needed.

The two checks do not stop an attack in which the editor itself sends the
request. A page can show another page inside an area of its own, called a frame.
The page of an attacker could show the editor in an invisible frame, laid over a
visible button of that page. The user, who means to press the visible button,
would press a button of the editor instead (clickjacking), and the editor would
send a request with the right host and, where the browser gives the editor in
the frame its token, with the right token. The backend therefore sends the page
of the web UI with the header `X-Frame-Options: DENY` (`api/page_files.py`),
which tells the browser to show the page in no frame. No use of DeBasher shows
the editor inside another page.

The address that the backend listens on reaches the middleware from
`api/serve.py`, which binds it (see "The token file"). A backend that uvicorn
starts by hand, as in development, does not know the address that uvicorn
listens on, and the middleware assumes `127.0.0.1`, the default of uvicorn. With
another address (`uvicorn --host 192.168.1.5`), the backend answers 400 to every
request whose `Host` header names that address, unless the developer gives the
address in `DEBASHER_WEBUI_HOST` too.

The page of the web UI works only as the backend serves it. Opened from a file,
it reaches no backend: its requests to `/api` resolve against no server.

## The token file

The MCP server is not a browser, and the user should not have to give it the
token, which changes at every start. The backend writes the token into the token
file, named after the port, which the MCP server (`debasher_mcp`) reads by
itself.

The token file is kept, where the system offers one, in the runtime directory of
the user. The XDG Base Directory Specification names, in environment variables,
the directories where programs keep their files, and most Linux systems follow
it: systemd sets the variables at every login, by SSH too. `XDG_RUNTIME_DIR`
names the directory for the files of the current session, such as sockets and
secrets (`/run/user/<uid>` on Linux). The system creates the runtime directory
when the user logs in, for that user alone (mode 700), on a filesystem in memory
under systemd, and removes it when the last session of the user ends: a secret
kept there never reaches the disk and does not outlive the session.

The token file lies in the first of these two directories that the environment
gives:

- **`$XDG_RUNTIME_DIR/debasher/webui-<port>.token`**, in the runtime directory
  of the user;
- **`~/.debasher/run/webui-<port>.token`**, when `XDG_RUNTIME_DIR` is unset: on
  macOS, which does not follow the specification, and on Linux where no login
  set the variable (a job of `cron`, some containers). This directory is on
  disk.

The token file holds the token and the PID of the backend that wrote it, with
the time at which that process started, as `ps -o lstart=` prints it in the C
locale and in UTC, so that the backend and `debasher_mcp` read the same text
whatever their environment.

Without `ps` the backend cannot tell when it started, so it writes no token
file, on purpose. Without the start time, the MCP server could not tell the
backend from a later process with the same PID (see the example below). The
backend still runs with its token, prints the token URL and serves the editor;
only the MCP server, and so Claude Code, cannot reach the backend. For the same
reason, such a backend offers no session in the page (see "Where the session
runs"). The backend says so when it starts ("cannot tell when this process
started (is ps installed?)"), and the error of the MCP server names the token
file in which it found no token. The MCP server needs `ps` as well, to compare
the start time. `ps` comes with the system on Linux (the package `procps`) and
on macOS. So the case arises in a slim container image without `procps`, and
installing `procps` is the remedy. The Docker image of DeBasher installs it; the
conda package of DeBasher uses the `ps` of the system and does not depend on one
of its own.

`debasher_webui` starts the backend through `api/serve.py` instead of running
uvicorn itself, so that the token file always belongs to the backend that holds
the port:

1. it binds the address and port, and ends if it cannot, without touching the
   token file, which may belong to a backend already running on that port; the
   socket never takes `SO_REUSEPORT`, which would let a second process bind the
   same port;
2. it creates the directory of the token file with mode 700 if it is missing,
   and writes nothing if the directory belongs to another user or anyone else
   has access to it, saying so, as for a backend started from a shell of `su`,
   which keeps the `XDG_RUNTIME_DIR` of the user who called `su`;
3. it writes the token file: into a new temporary file of the same directory,
   created with mode 600 (`O_CREAT | O_EXCL`), which it then renames, so that
   the file is never readable by others and a reader never sees half of it;
4. it hands the bound socket to uvicorn, which serves on it, and keeps a copy of
   it;
5. when uvicorn stops, which closes its own copy of the socket, it removes the
   token file if the file still holds its own token, and only then closes its
   copy, so that no other backend can bind the port and write its token file
   in between. It stops so on `SIGINT`, on `SIGTERM` and on `SIGHUP`, which a
   closed terminal sends.

The token source of `debasher_mcp` (`frontend/mcp/src/tokenFile.ts`) uses the
token file so:

- it reads the token file of the port of its URL, again for every request,
  since the backend may restart with another token while the agent works, and
  `apiFetch` sends the token with the request;
- it uses the token only if the host of the URL is a loopback address, so that
  it never sends the token to another machine;
- it uses the token only while the backend that wrote the token file is alive,
  since a backend killed with no chance to clean up leaves its token file
  behind, and the token would then go to whatever listens on the port. Two
  checks tell whether the process of the PID is still that backend:
  - the process exists and is the user's own. The MCP server sends the process a
    signal 0, which does nothing to the process: the system only answers whether
    a signal could be sent. The signal fails if no process has that PID, or if
    the process is of another user, who cannot have started this backend;
  - the process started at the time that the token file records (see the example
    below); a token file with an empty start time is never used;
- without a token file that it can use, it sends the request with no token, and
  the backend refuses the request with 401. The MCP server turns each such
  refusal into an error for the agent, which says that the backend refused the
  request and, for a loopback address, ends so:

  ```
  debasher_mcp found no token of a live backend in <token file>, which
  debasher_webui writes when it starts on this machine with port <port>:
  is it running there?
  ```

  For any other host, the error says instead that the token goes only to a
  loopback address, and names the host.

The start time is compared because a PID does not identify a process for good:
once a process dies, the system may give its PID to another. Suppose that a
backend with the PID 4321, started at 10:00, is killed and leaves its token file
behind, and that an editor that the user opens at 12:30 gets the PID 4321. The
signal 0 succeeds, since the process 4321 exists and is the user's own, but the
token file says 10:00 and the process started at 12:30, so the process is not
the backend.

The mistake would matter because the port of a dead backend is free, and another
user of the machine may listen there and receive the token. A token drawn at the
start dies with its backend, but a token given with `--token` or
`DEBASHER_WEBUI_TOKEN` is valid again when the user starts the next backend with
it (see "What the token does not protect").

Further properties of the token file:

- The next backend on a port writes over a token file that a killed backend left
  there.
- Neither the command that the "Claude Code" dialog of the Help menu gives (see
  "Claude Code on a program") nor a server registered with Claude Code holds the
  token, so neither changes when the backend restarts with another token.
- The token file of another user is in that user's private directory, out of
  reach.
- Claude Code works, whether in a terminal of the user's own or in the terminal
  panel, only with a backend of the same machine and of the same user (for the
  Docker image, inside its container, see "Claude Code in the Docker image"),
  whose token file the MCP server can read. For a backend on another machine,
  the MCP server sends no token: it sends none to a host that is not a loopback
  one, and through an SSH tunnel it looks for the token file on its own machine,
  while the token file is on the machine of the backend. In the terminal panel,
  Claude Code and its MCP server run on the machine of the backend and reach the
  backend at `127.0.0.1`, or at the loopback address that the backend listens
  on, so the session in the page works whatever machine the browser is on,
  through an SSH tunnel included.
- Claude Code does not work with a backend that listens on one address that is
  not a loopback one (`--host 192.168.1.5`), even on the same machine. The MCP
  server cannot tell from such an address whether it belongs to its own machine:
  a laptop that moves to another network, for example, leaves the address to
  another machine. So the MCP server sends no token to it. Such a backend offers
  no session in the page, and, in a terminal of the user's own, every MCP tool
  fails with an error that says why. The remedy is to start the backend with
  `--host 127.0.0.1` or, to reach it from the network too, `--host 0.0.0.0`.
- The token file is named after the port alone: two backends on the same port
  of two addresses (such as `127.0.0.1` and `[::1]`) write the same token file,
  and the last one to start wins. The backend that started first then offers no
  session in the page (see "Where the session runs"), unless the user gave both
  the same token. The last one removes the token file when it stops, and the
  other one has none until it starts again.

## Running the web UI from the source tree

A developer of the web UI wants to see a change of the code at once. The
installed web UI does not allow it: `debasher_webui` serves an installed copy of
the built frontend and runs an installed copy of the backend, so each change has
to be built and installed again (`make install`). Development therefore runs the
code of the source tree, in up to two servers:

- **The dev server of Vite** (`npm run dev`, on the port 5173) serves the
  frontend from its sources, with no build, and updates the page in the browser
  when a source changes.
- **The backend** (on the port 8000) serves the API. Started by uvicorn with
  `--reload`, it restarts when a source of `api/` changes.

The browser opens the page of the dev server. The page names the backend by a
path (`/api/...`), so the requests of the page go to the dev server too. The dev
server forwards `/api` to the backend, the WebSocket of a session in the page
included. The browser therefore sees a single origin, and the backend needs no
header that lets a page of another origin read its answers (CORS).

There are three ways to run the code of the source tree. Each suits a kind of
work, and each gets its token in its own way:

1. **`npm run dev` and `uvicorn api.main:app --reload`**, to work on the editor
   or on the endpoints of the backend:
   - it gives: a change of the frontend or of the backend is seen at once;
   - it costs: no token file is written, so the MCP server does not reach the
     backend. Only `api/serve.py` writes the token file, and `api/serve.py` has
     no `--reload`, so this way runs uvicorn directly on `api.main`. `api.main`
     does not know the port that uvicorn listens on, so `api.main` could not
     name the token file. For the same reason, the backend does not know its own
     address, and offers no session in the page;
   - the token: uvicorn draws none, so the developer sets `DEBASHER_WEBUI_TOKEN`
     in the shell, and opens `http://localhost:5173/#token=<token>` once. The
     token stays the same while uvicorn reloads the code, since every new
     process of uvicorn inherits the variable.
2. **`npm run dev` and `python3 -m api.serve`**, to work on the terminal panel,
   or on the editor while an agent changes the program:
   - it gives: a change of the frontend is seen at once; the token file is
     written, so the MCP server reaches the backend; and the backend offers the
     session in the page, if `bin/` of the source tree holds `debasher_claude`
     (an installation with the source tree as its prefix);
   - it costs: the backend has to be started again after a change of its code;
   - the token: `api/serve.py` draws one at every start and prints it in the
     token URL. That URL names the port 8000, so the developer copies the token
     and opens `http://localhost:5173/#token=<token>` instead. With
     `DEBASHER_WEBUI_TOKEN` set in the shell, the token is the same at every
     start, and the open tabs keep working.
3. **`npm run build` and `python3 -m api.serve`**, to try the web UI as it will
   be installed, with no dev server:
   - it gives: one server, on the port 8000, which serves the built frontend and
     the API; the token file is written; and the backend offers the session in
     the page, if `bin/` holds `debasher_claude`, as in the second way;
   - it costs: a build after each change of the frontend, the first one before
     the backend starts, and a new start after each change of the backend;
   - the token: as under `debasher_webui`, the developer opens the token URL
     that `api/serve.py` prints.

In every way the backend obeys no request without the token. In the first two,
the dev server forwards each request as it comes, with the `Authorization`
header that the page gave the request and with its `Host`, so the backend makes
the same checks as without a dev server (see "What the backend checks"). The
page itself comes from the dev server, without the header of the backend that
forbids showing the page in a frame.

The dev server could add the token to the requests itself. That would be more
convenient: the developer would give the token to the dev server once, and the
page would work at `http://localhost:5173/`, with no token in its address. But
the token would then protect nothing. Every user of the machine reaches the port
5173, as any other port of `localhost`. A request that another user sends to the
dev server, with no token, would reach the backend with the token that the dev
server added, and the backend would obey the request as one of the developer.
The token has to come from whoever makes the request, so the dev server adds
nothing: the request of the other user reaches the backend without a token, and
is refused with 401.

## The editor without a valid token

The editor needs the token from its first request. A page that has none, opened
without the token URL in a browser that never kept one, shows a notice that says
to open the token URL that `debasher_webui` printed, instead of failing request
after request.

A tab whose token the backend no longer knows, because the backend restarted
with a new one, gets 401 for every request, and `apiFetch` marks the token
refused (see "How a request carries the token"). The tab
(`components/TokenNotice.tsx`):

- shows a notice that stays over every screen, saying that the backend no
  longer knows this tab, that it restarted with another token, and that the
  token URL it printed has to be opened;
- stops its polling (the digest of the program, the list of the user files of
  the home directory, the process statuses, a FIFO whose content the tab shows;
  see "Following a run" and "FIFOs"), which would only get 401 again every few
  seconds;
- leaves the program in the store as it is, with its unsaved changes, and
  offers "Retry", which asks the backend again (`/api/webui/info`) with the
  token that the local storage holds then and, if the backend takes it, takes
  the notice away and starts the polling again. The notice stays when the
  backend refuses the token again, and when the backend does not answer.

The token URL can be opened in the tab itself: it differs from the address of
the tab in its fragment alone, so the browser loads nothing again and only
tells the page (`hashchange`), which takes the token, asks the backend as
"Retry" does, and goes on with its unsaved changes. Opened in another tab, it
stores the new token, which every tab of the same origin shares, and "Retry"
then succeeds in the first one.

## What the token does not protect

The token answers one question: whether the sender of a request knows the secret
of the backend. The backend takes such a sender for the user who started it, or
for a program of that user. The sections above say how the token keeps out
whoever does not hold it: the other users of the machine, the pages of other
origins, and the other machines. This section gathers what is left out of that
protection, for the user to know what to take care of. It is of two kinds: what
the holder of a token can do, which the token does not limit, and the ways in
which the token may reach someone else.

The token does not limit its holder:

- **Whoever holds the token can do anything.** The backend has no users and no
  permissions: the token gives everything that the user who started it can do.
  It is a secret, to keep like a password.
- **Whoever holds the token can spend the account of Claude Code.** The token
  opens a session in the page, which runs Claude Code with the account of the
  user who started the backend. The token already lets its holder run any
  command as that user; the session also spends what the account allows (see
  "Claude Code in the page").

The token may reach someone else:

- **Any program of the user can take the token.** The token file is closed to
  the other users, not to the programs of its owner (see "The token file"). Such
  a program already runs as the user, so the token gives it nothing new on that
  machine.
- **A script in the page reads the token.** The local storage is open to every
  script of the page, so a malicious script that got into the page would read
  the token. Keeping the token elsewhere would not stop such a script: the
  script runs where the editor runs, and can send requests to the backend as the
  editor does. What the script gains by reading the token is to send it out, and
  so to let someone use the token once the tab is closed. The page loads no
  script from another site: its scripts are all in the `index.html` that the
  backend serves.
- **A token that stays the same outlives its backend.** While no backend
  listens on the port, another user of the machine can listen there. A tab or a
  token URL opened then loads that user's page, which reads the token from the
  local storage of the origin. A token drawn at the start dies with its backend,
  so stealing it gives nothing; a token given with `--token` or
  `DEBASHER_WEBUI_TOKEN` stays valid, so it is best kept for a machine that the
  user does not share. `debasher_mcp` does not send it there, since the backend
  of the token file is gone. That user's page can also leave a token of its own
  in the local storage, which harms nothing: once the backend is back, the tab
  gets 401 and asks for the token URL (see "The editor without a valid
  token").
- **The token travels in clear over HTTP.** On the local machine, travelling in
  clear exposes the token to nobody. A backend that listens on a network, on one
  of its addresses or on every address, is reached directly by any machine of
  that network, which writes whatever `Host` header it likes: the token is then
  the one barrier of the backend. The main risk is then the network rather than
  DNS rebinding: every request carries the token unencrypted, like the rest of
  its content. The safe way to reach a remote backend is an SSH tunnel to a
  backend that listens on its loopback address.
- **The token URL is printed.** It stays in the terminal that started
  `debasher_webui`, and in its log where one is kept. A token given with
  `--token` also stays in the history of the shell (see "The token").

# The program model

The program model is what the frontend edits, what the backend receives in every
request, what the artifact stores, what script generation reads and what import
produces. Its two definitions, Pydantic and TypeScript, have to change together,
in the same change: a field on one side only is dropped by Pydantic, or never
sent by the frontend, with no error. `test/api/test_model_definitions.py` checks
that each Pydantic model of `api/models.py` has a TypeScript type of the same
name under `frontend/src/models/`, with the same fields.

Every program, process, option and edge has an `id`, a UUID assigned when the
element is created or imported. It is the element's identity inside the model
(edges name processes and options by it) and never reaches the generated
script, which names processes and options by their name and label. Renaming a
process or an option therefore keeps its connections.

A program carries, besides its processes and edges:

- `name`, the module's name: it prefixes the module's own functions
  (`<name>_program`, `<name>_document`, `<name>_shared_dirs`) and names the
  generated script.
- `description` and `preamble`.
- `envVars`, the environment the backend gives the engine's tools, of which only
  `DEBASHER_MOD_DIR` is used today: where to look for the modules the preamble
  loads. It is kept the way the engine reads it, the directories separated by
  colons. The environment variables editor and the import dialog show it one
  directory per line and save it back joined with colons, without blanks
  around a directory and without empty entries: an empty entry would make the
  engine look for modules in the root directory. "Add program", which appends
  the directory of the program it adds, keeps the same form.
- `homeDir`, `outputDir` and `importDir`, the home directory, the output
  directory and the import directory.
- `executionOptions`, the scheduler and the other flags given to
  `debasher_exec`, and `programOptions`.
- `sharedDirs`, the shared directories the module declares. The shared
  directories of the modules that the program loads are not in the model:
  the editor asks the backend for them (see "Shared directories of a
  program").

## Processes and options

**The fields of a process.** A process has:

- A `name`, which is the engine's name for it and follows the engine's rules.
  When the editor or an agent names a process, the backend checks the name
  against the same pattern, reserved suffixes and reserved marker as the engine
  (`find_process_name_problem` in `api/process_names.py`, the only copy of the
  rule), and answers with the reason of a refusal; the dialog that names a
  process and the MCP server show that reason as `"<name>" cannot name a
  process: <reason>`, and the dialog of sequential processes as `"<name>" cannot
  name a sequential process, ...`. The name differs from those of the other
  processes and of the sequential processes of the program, whatever the case:
  the output directory of a process and its code file are named after it, and a
  file system that ignores case, as that of macOS by default, takes `count` and
  `COUNT` for the same name. The editor, `validateEdits` and script generation
  compare names without regard to case.
- A `description` and a `position` on the canvas.
- Its `options` and its `optionsHandler`.
- Its specifications, `computationalSpecs` and `additionalSpecs`. Its `cpus` and
  `mem`, when given, are positive whole numbers. For `cpus` the engine asks the
  same: Slurm takes whole numbers, and the built-in scheduler compares them with
  the integer arithmetic of Bash. For `mem`, a whole number of megabytes, the
  rule is a limit of the web UI: the engine also takes a unit suffix (`4G`) and,
  under Slurm, a list of values, one for each attempt, and the model holds
  neither (see "Future work"). The model, loading the topology file, the editor,
  `validateEdits`, the MCP tools and the SDK refuse any other value, and import
  refuses a module that gives one.
- Its code.

**Its code.** The code has three parts:

- `language` and `code`, the process's own work: a Bash function, or the source
  for another interpreter, which the engine wraps in a function.
- `additionalMethods`, the bodies of the other methods a process may define
  (`_post`, `_skip`, `_conda_envs`, ...).
- The option methods, which script generation derives from the options and the
  options handler.

Three additional methods take more than a Bash body:

- **Skip.** Its body is Bash or Python, as `additionalMethods.skipLanguage`
  says. In Python, it is the text of the skip file, which the module calls.
- **Conda environments and Docker images.** They are given either as the bodies
  of `_conda_envs` and `_docker_imgs`, or as data: `additionalMethods.condaEnvs`
  (a name and a YAML file each) and `additionalMethods.dockerImgs`. From the
  data, script generation writes one `define_conda_env` or `pull_docker_img` per
  entry.

The editor of an additional method follows the same split:

- That of `skip` has a language selector, Bash or Python, which in Python starts
  a skip file from a `skip(task)` that runs every task.
- Those of `conda_envs` and `docker_imgs` offer the data, a row per environment
  (a name and a YAML file) or per image, or the Bash body: the data by default,
  or the body when the process has one. Saving the one empties the other, so a
  process never holds both, and a row with an empty field cannot be saved.

Each editor keeps a draft per language, or the data beside the body, until Save,
so switching back and forth loses nothing.

**The fields of an option.** An option has a `label`, a `direction`, a
`dataType`, an option channel, a `description`, a `value` and a `subpath`,
besides the field of a fanout family, `countSourceOptionId` (see "Option
definitions"), and the fifo tag of a resident program, `fifoTag` (see "The
program model of a resident program"). It also has five boolean fields:

| Field | The option is |
|---|---|
| `commandLine` | a command line option |
| `mandatory` | a command line option that the command line has to give |
| `taskShaping` | a task shaping option |
| `fromProcessSpec` | one whose value is an attribute of the process's own specifications, such as `cpus` |
| `mirror` | a FIFO output whose lines the process writes are also copied to its mirror log, which the web UI can show without taking data from the reader |

The direction of an option always follows from its label, by the engine's
convention: output if the label starts with `-out` or `--out`, input
otherwise.

**Labels.** A label is `-` or `--` followed by an ASCII letter or an
underscore, with no spaces around it: the rule of the engine, which fails the
run on any other label when it defines the options of the process. The editor
drops the spaces around what the user types, and the editor and `validateEdits`
refuse any other label (`findOptionLabelProblem` in `models/process.ts`, with
`isValidOptionLabel` in `models/option.ts`); script generation refuses a program
that holds one, such as one edited by hand (`find_option_label_problem` in
`api/process_names.py`, which the SDK shares).

The labels of the options of a process are distinct, compared without the spaces
around them, case included. The engine treats a label as the key of an option of
a process: it merges two options with the same label into one, and fails at run
time if they get different values.

- The editor refuses a label that the process already has, and `validateEdits`
  refuses it too (`findOptionLabelProblem` in `models/process.ts`), for an
  option added or relabeled, and for each option of a new process: an edit
  that adds a process brings all the options of the process at once.
- A program held against the rule, such as one in a `.debasher/program.json`
  of before the artifact, or a topology file whose labels differ only in the
  spaces around them, still loads (a topology file that gives a label twice
  does not: see "Loading a program"). The canvas node and the inspector of
  each such process name the repeated labels, so that the user relabels or
  removes all but one. Until
  then, script generation refuses the program, and so does a save: the
  topology file keys the options of a process by their labels, and would keep
  only one of the options that share a label.

**What `value` holds.** It depends on the other fields. Except for a connected
input that is not on `shared_dir`, it is what the generated script has to
write, not what the process will receive at run time:

| Option | `value` holds |
|---|---|
| on option channel `none`, neither connected nor a command line option | a literal value |
| a flag | nothing |
| a connected input, but one on `shared_dir` | a connection sentinel, which script generation does not read (see "Connections") |
| on option channel `fifo` | the FIFO's name |
| on option channel `value_desc` | nothing: the engine gives the path of the value descriptor |
| on option channel `shared_dir` | the shared directory's name, never a path, or, in an imported option that the engine did not confirm, the reference as the module writes it (a name or a variable such as `${DATA_NAME}`, see "Building the program"); its subpath, if any, is in `subpath` |
| on option channel `process_outdir` | nothing; its subpath, if any, is in `subpath` |
| with `fromProcessSpec` set | the attribute's name, such as `cpus` |
| a command line option | nothing that script generation uses: its value comes from the program options at run time |

**Combinations that make no sense.** The model keeps them out. The editor of an
option offers only the valid combinations. The checks of the edits that an
agent makes (see "Edits from an agent") refuse some of them, and script
generation checks again those whose violation would produce a wrong module,
refusing to generate it:

| Rule | Reason | Agent | Script generation |
|--------------------|-----------------|---|--------|
| A flag (an option of data type `None`) is an input | it carries no data | yes, and the canvas connects no flag to an input | no |
| A flag takes only the option channel `none` | it carries no data | yes | no |
| `mirror` only on a `fifo` output | it copies what the process writes into a FIFO | no | no: it ignores it elsewhere, and refuses it on a fanout family |
| `value_desc` only on an output | the consumer of a value descriptor just connects to it | yes | yes |
| `process_outdir` only on an output | the consumer of a process output directory just connects to it | yes | yes |
| `subpath` only with `shared_dir` or `process_outdir` | it names a directory below that directory | yes | yes |
| `fromProcessSpec` only on an input | an output names what the process produces | yes | yes |
| `fromProcessSpec` and `commandLine` exclude each other | the value would come from two places | no | yes |
| A command line option takes only the option channel `none` | its value comes only from the command line | no | yes |
| A task shaping option is a mandatory command line input with a value, and not a fanout family | only the options handler of its process reads it | no | yes |
| A fanout family exists only on a `standard` process, and its count source is a command line option of the same process that is not a task shaping option, named in `countSourceOptionId`, or, without one, the number of tasks of the process at the other end of its connections | on a process of another mode, a label that ends in `-ith` is an ordinary option; a task shaping option reaches no task | in part: a connection to a process in another mode, or to another family | yes |

Script generation checks the options whose definitions it writes: in `manual`
mode it writes the user's function as it is, and checks only the task shaping
options, besides the label of every option, which it checks in every mode (see
the paragraph on labels above).

## Data type and option channel

The data type of an option is the type of the data that it carries, and its
option channel is how the data gets to the process. What the process receives,
and what the data type then describes, depend on the channel:

| Option channel | The process receives | The data type describes |
|---|---|---|
| `none` | the data itself | the data |
| `fifo` | the path of the FIFO | each line of the FIFO |
| `value_desc` | the path of the descriptor | the value that the descriptor holds |
| `shared_dir`, `process_outdir` | the path of the directory | the directory, whatever is in it: always `dir` |

A FIFO of data type `int` carries an integer on each line; one of data type
`file`, the path of a file. A connected input receives through the option
channel of the output that it reads (see below), so the row of that channel
says what it receives and what its data type describes. A Bash process is the
exception for an input that reads a value descriptor:
`read_opt_value_from_func_args` gives the value, not the path.

**The data type that the user does not choose.** Two things fix it:

- A directory channel names a directory, whatever is in it, so its data type is
  `dir`.
- A connected input carries the data of the output that it reads, so its data
  type is that of the output, and follows it when the output changes.

Three places keep it:

- The editor of an option shows the fixed data type instead of a choice.
- `normalizeProgram` sets it after every edit and when a program is loaded. This
  also repairs a program saved against the rule, for example one edited by
  hand.
- The checks of the edits that an agent makes refuse an `updateOption` that
  names another data type. An option that an agent adds on a directory channel
  simply takes `dir`, whatever data type it names; a flag aside, which takes no
  channel but `none`.

**Where the data type matters.**

- The engine checks it only where the process receives the data itself: an
  input of data type `file` or `dir` with a literal value, or a command line
  option, has to name an existing regular file or directory.
- The template of the code parses what the process receives: it reads the path
  of a FIFO, of a value descriptor or of a directory as a string, whatever its
  data type, but for the exception of Bash above. The code prompt says, for
  each option, whether the code receives the data or its path (see "What the
  code prompt says").

**The channel of a connected input.** A connected input does not choose its
option channel: it receives what the output delivers, through the channel of
the output, such as the path of the FIFO that the output writes or of its value
descriptor. Its channel follows from its connection, as its data type does:

- `shared_dir`, with the directory of the output, when the output names a
  shared directory; the input keeps a subpath of its own, which names a
  subdirectory of that directory;
- `none` otherwise, and always for the input of a fanout family, which reads
  each task of the process at the other end.

The editor of an option shows "From connection" instead of a choice, so the
user never sets it. The edges are the one source of truth about what is
connected, so `ProgramOption.channel` of a connected input is derived from
them, as its connection sentinel is, and the web UI never lets it hide the
connection:

| Where | What it does |
|---|---|
| The canvas and `connect` | accept a connection into an input on a channel of its own, which the connection replaces: `connect` gives the input the channel and the value that the connection gives it. A resident program is the exception: only an input on `none` that the class of its node does not read by name takes a connection, which makes it a business input (see "The program model of a resident program") |
| The checks of the edits that an agent makes | refuse an `updateOption` that gives a connected input another channel, or another directory, than its connection gives it: the refusal says which, so that the agent learns it rather than seeing its edit undone |
| `normalizeProgram` | puts every connected input on the channel that its connection gives it, without the fifo tag, the mirror and the subpath that only the channel it leaves takes, when a program is loaded and after every edit: it keeps the directory of an input in step with its output, makes an input follow its output when the output leaves `shared_dir`, and repairs a program saved against the rule |
| Script generation | applies the same rule to the program it receives (`normalize_connected_inputs` in `api/option_handler_generation.py`), so that it never writes the channel field of a connected input, even in a program edited by hand; in a resident program, after the refusals of "What script generation refuses of a resident program" (in "Script generation and import of a resident program"), which see the fields as the program holds them |

## Connections

An edge goes from an output option of a process to an input option of another
process or of the same one. The edges are the one source of truth about what is
connected. The value of a connected input, its connection sentinel, is derived
from them: the store recomputes it from the edges after every change to the
program, so renaming a process or an option never leaves a sentinel that names
the old one, and a connected input whose value, in a program loaded from disk,
is out of step with the edges gets its sentinel on load. A sentinel is cleared
only when its edge goes (see "Screens and the store"). Script generation reads
only the edges, and emits one definition per edge. The sentinel is what the
editor shows, never what makes an option connected, and the topology file does
not keep it (it writes the connection as `from:` and an empty value), so the
backend never computes it: import, which builds the edges, leaves the value of a
connected input empty, and the normalization of the store (`normalizeProgram`,
see "Screens and the store") derives the sentinel on every program the store
loads. A `shared_dir` input is the exception: its value stays the name of its
directory, and its edges only document on the canvas how the processes share it,
while the engine derives the dependencies on its own, from the paths (see
"Directory channels and subpaths").

The canvas accepts a new connection only when it keeps the program valid for
the engine:

- It goes from an output to an input. Both may belong to the same process,
  a self-loop, so that a process can feed itself.
- It does not come from a flag, which carries no data. Only a program edited
  by hand holds a flag that is an output, since the editor of an option and
  the checks of the edits of an agent refuse one.
- The input takes its value from nowhere else. It is not a flag, which takes
  no value, nor a command line option, nor an option taken from the process
  specifications: script generation writes all of these before it looks at
  any connection. The editor of an option does not turn a connected input into
  any of these either, and script generation refuses such a connection in a
  program edited by hand, which would otherwise be left out of the module
  without a word. An input on an option channel of its own takes the
  connection, which gives it its channel (see "Data type and option
  channel").
- An output may feed any number of inputs, but for one on the option channel
  `fifo`, which feeds a single one (see "One reader for a FIFO" below).
- An input accepts only one connection, since the engine could not tell which
  value it should take. The exception is fan-in between `shared_dir` options
  that name the same directory, whose edges only document how the processes
  share it (see "Directory channels and subpaths"). Script generation refuses
  any other input with several connections, such as one whose writers no longer
  name the same directory, or one in a topology file edited by hand.
- An input that a `shared_dir` output already feeds takes another writer only
  of the same directory, whatever their subpaths; an input not connected yet
  takes the directory of the output it reads. A `shared_dir` output that names
  no directory feeds no input.
- A fanout family pairs only with a process in `array` or `generator` mode,
  and never with another fanout family.
- It closes no cycle, a self-loop included, made only of edges that do not
  come from a FIFO.

**One reader for a FIFO.** A file can be read by several processes, and each one
sees all of it. Each line written into a FIFO reaches only one of the processes
that read it, so the engine refuses a FIFO with two readers when it prepares the
run. The canvas and the MCP tools refuse the second connection from an output on
the option channel `fifo`, and script generation refuses a program that has two,
such as one edited by hand, or one where an output with two readers was put on
`fifo`. The user gives the process one FIFO output for each reader or, in a
general program, uses a file. Two cases are left to the engine:

- a writer or a reader in `manual` mode, whose options only its own code
  defines: the writer may give a file in place of the FIFO, and the reader may
  read the FIFO of one task or of another;
- a process of several tasks that reads the FIFO of a process of one: a single
  edge, whose tasks would all read the same FIFO, and whose number of tasks may
  not be known until the run.

A single edge is enough for a fanout family on `fifo`, whose members are read by
one task each, and for two processes of several tasks, read task by task.

The last rule of the list follows the engine too. A connection that does not
come from a FIFO makes its target wait for its source to finish, while one from
a FIFO makes no dependency at all, so that both ends run at the same time. The
engine refuses a cycle of dependencies when it loads the program, and so accepts
a cycle only when at least one of its edges comes from a FIFO. It does not
refuse a self-loop that does not come from a FIFO, since it drops the dependency
of a process on itself, but such a process would only read the file it writes,
and the canvas refuses it with the rest.

Every cycle has at least one edge whose target sits at or above its source on
the canvas, a self-loop included. The canvas routes such an edge around the
processes instead of through them, and a self-loop around its own process. For
two processes that answer each other through FIFOs, it instead moves the handles
of the answering pair to the other side, so that the edge stays short
(`computeFlippedOptionIds` of `models/optionLayout.ts`, whose `optionRow` says
whether an option goes along the top or the bottom of its canvas node, for the
canvas and for the list of the Inspector that reorders the options).

## Directory channels and subpaths

Two option channels give an option a directory that the engine manages:

| Option channel | The directory | Direction |
|---|---|---|
| `shared_dir` | a shared directory of the program, named in `value` (or an imported reference that the engine did not confirm, see "Building the program") | input or output |
| `process_outdir` | the process output directory of the option's own process | output only |

**The subpath.** Either channel may name, in `subpath`, a directory below that
directory instead: a shared subdirectory below a shared directory, or a task
subdirectory below a process output directory. The engine creates it before the
process runs, and empties a task subdirectory before each task, unless the
process has a `_reset_outfiles` method or belongs to a resident program, whose
nodes keep their state from one run to the next.

- The subpath is a Bash word, like a literal value (see "Values are Bash words,
  descriptions are text"), so that it can name the directory of each task, such
  as `${task_idx}` or `${array[$task_idx]}`.
- Script generation writes it with `--subdir` (see "Option definitions"). An
  empty subpath means no subdirectory: the option names the directory itself,
  and script generation writes no `--subdir`.
- The engine checks, when the run is prepared, that the subpath stays below its
  directory.
- The editor of an option offers the subpath next to the directory name of a
  `shared_dir` option, and next to the channel of a `process_outdir` one, in
  `standard`, `array` and `generator` mode, with the variables that the mode
  provides as a hint. Its selector of the directory offers the shared
  directories that the program reaches (see "Shared directories of a program")
  and the one that the option holds, so an imported reference that the engine
  did not confirm is shown there too; choosing another directory replaces it.

A subpath serves the principle of the design of the engine that the code of a
process does not depend on its number of tasks. A process in `array` or
`generator` mode whose `process_outdir` output has subpath `${task_idx}` finds
in it, when each task starts, a directory that exists and is empty, unless it
has a `_reset_outfiles` method, as a process in `standard` mode finds its
process output directory, and writes there the same files under the same names.

**Reading a process output directory.** The directory that a `process_outdir`
output names is what the process produces, and another process reads it through
an ordinary connection to that output:

| Reader | What it reads |
|---|---|
| a process in `array` or `generator` mode | the task subdirectory of the task with the same index |
| a fanout family of a process in `standard` mode | the task subdirectory of every task, one option for each (see "Option definitions") |
| an ordinary input of any other process | the value of the first task of the source only (see "Options handler modes") |

A process that gathers the results of every task therefore reads them through a
fanout family, with either channel. That also makes it wait for every task,
since each of its options holds the path of the output of one task.

**A subdivided shared or process output directory belongs to its
subdirectories.** It follows two rules of the design of the engine:

- a task writes only into its own subdirectories, or into a path that one of
  its output options names;
- an output option that holds the whole directory stops the run.

The editor does not check these rules, which depend on the values of every task.
The engine checks the second, in a validation too, and removes what a task
leaves elsewhere: from a subdivided shared directory on the next run, and from a
subdivided process output directory when its process is next prepared, unless
it has a `_reset_outfiles` method or belongs to a resident program.

**Connections between shared directories.** Two connected `shared_dir` options
name the same shared directory, whatever their subpaths. An output that writes
the shared subdirectory `${task_idx}` of `data` may feed an input that reads the
whole of `data`, as a process that gathers the results of every task does, or an
input that reads the same subdirectory. Connecting a `shared_dir` output to an
input (except the input of a fanout family) gives the input the name of the
directory, not the subpath, and keeps the two in step, since the connection
gives the input its directory (see "Data type and option channel"): an input
that had no subpath reads the whole directory until the user gives it one, and
one that had a subpath keeps it.

The edge only documents how the processes share the directory. Script generation
writes the definition of each option from its name and subpath, the directory of
a connected input being that of its output, and the engine infers a dependency
only between an output and an input that hold the same path. So the readers of a
shared directory depend on its writers as follows:

| Reader | Dependency on the writers |
|---|---|
| an input with subpath `${task_idx}` that reads an output with the same subpath, both in `array` or `generator` mode | task by task (`aftercorr`) |
| an input that reads the whole directory | none on the writers of its subdirectories: its process has to be ordered after them with explicit dependencies, which replace its inferred ones (see "Future work") |
| a fanout family that reads the shared subdirectory of every task | after all of them, with no explicit dependency |

**Import.** Import recovers the channel and the subpath of each option, and the
edges between `shared_dir` options (see "Recovering the options handler" and
"Building the program").

## Options handler modes

The options handler mode says how a process defines its options, and so how
many tasks it runs:

- `standard`: one task. Script generation writes one `_define_opts` function
  that defines the options of that task (see "Option definitions").
- `array`: one task per element of a Bash array named `array`, which the
  user's code (`arrayCode`) builds. The generated `_define_opts` loops over
  the array with the index `task_idx`, which option values can use.
- `generator`: one task per index, from 0 up to the count that the user's code
  (`generatorSizeCode`) prints. Script generation writes that code as
  `_generate_opts_size`, and a `_generate_opts` that the engine calls once per
  index, with the index in `task_idx`.
- `manual`: the user writes the option definition function whole
  (`manualCode`), and script generation copies it as it is. The options are
  still explained and documented from the model, but they are not used to
  define the option values.

The index of a task has the same name, `task_idx`, in `array` and `generator`
mode, so an option value written for one of them, such as
`${process_outdir}/${task_idx}`, means the same in the other.

**The language of the code that shapes the tasks.** In `array` and `generator`
mode the user's code is Bash or Python, as `optionsHandler.language` says:

- In Bash, script generation writes the code as it is.
- In Python, the code is the text of a Python function file that defines
  `tasks(run)`, which returns the elements of the array or the number of tasks.
  Script generation writes, in place of the code, the call of the engine that
  runs the file: `local array` and `tasks_from_file` before the loop of `array`
  mode, and `num_tasks_from_file` as the body of `_generate_opts_size` (see
  "Python function files" in `doc/design_doc_engine.md`).

The rest of the option definition functions is the same in both languages, so
the options of each task are defined in the module whatever language shapes the
tasks. The code of `manual` mode is always Bash: script generation refuses a
`manual` process whose options handler is in Python.

The configuration dialog of `array` and `generator` mode has a language
selector: choosing Python in it starts a tasks file from a `tasks(run)` that
returns no elements, or one task. Choosing `manual` mode in the inspector sets
the language back to Bash.

**Connections between tasks.** When both ends of a connection run in `array` or
`generator` mode, each task reads the output of the task with the same index at
the other end. In every other case the connection names the output of the
source process as a whole, not that of one of its tasks: the model does not know
the tasks of a `manual` process, and a `standard` process has only one. A fanout
family is the exception: each task of an `array` or `generator` process reads
the member of the family that its index names, and a family of inputs reads the
tasks at the other end one by one (see "Option definitions").

## Groups

"Add program" brings the processes, the sequential processes and the connections
of another program saved with the web UI into the current one, in one operation.
It refuses a program of another type, and one that brings a process or a
sequential process with a name that the current program already has, since
`debasher::add_debasher_program` declares each one under its own name. In a
general program it makes what it brings a group:

- It loads the other program from its home directory, as loading does, not from
  its module.
- It marks each of its processes and sequential processes with the same
  `groupSource`: the other program's name, a `groupId` shared by all of them,
  the `groupSize`, and the other program's home directory.
- It adds that home directory to `DEBASHER_MOD_DIR`, so that the engine finds
  the other program's generated script.
- It adds `debasher::load_debasher_module "<other program>"` to the preamble,
  unless a line of the preamble is already that load, with or without the
  prefix `debasher::`, since `debasher::add_debasher_program` adds only the
  program of a module already loaded. The preamble is the one place where a
  module loads other modules, as in a module written by hand, and import reads
  the loads there.

A resident program takes the processes one by one, never as a group, and adds
nothing to `DEBASHER_MOD_DIR` or to the preamble (see "The program model of a
resident program").
How a group treats its sequential processes is in "Generating and importing a
sequential process".

**One declaration while the group is intact.** While every member of a group
still carries its `groupSource`, which an edit that touches the group clears
first (see below), script generation declares them with a single
`debasher::add_debasher_program` of the other program's module, which the
preamble loads. That module stays the one place where the members of the group
are defined. A preamble from which the user removed the load gives a module that
the engine refuses whenever it runs the program function (a run, a validation,
the import), with a message that names the missing load.

**Dissolving a group.** The engine cannot express a module minus one process, or
with one process changed. So each of these edits first asks the user, and then
dissolves the whole group:

- editing the content of a process of the group, its options included, or
  changing a sequential process of it;
- removing a process or a sequential process of the group;
- adding or removing a connection into an input of a process of the group;
- removing an output that a process of the group reads, or the process that
  has it, also when they are outside the group: that removes the connection
  too.

The members of a dissolved group are then generated one by one, like any
other, and the load of its module stays in the preamble. So the code of a
member that is unchanged is left out, since the loaded module defines it
identically (see "Code that a loaded module already provides"), and the
function of an edited member, written later in the module, is the one that
runs. Once the user removes the load, the next save writes the code of every
member.
Moving a process of the group, and connecting one of its outputs to a process
outside it, leave the group whole: that connection is defined in the function
of its target.

# From the model to a module: script generation

Script generation (`generate_script()` in `api/script_generation.py`) turns a
program into the text of a DeBasher module. The backend runs it on every save
and before every run, and writes the result as the generated script. It
depends on nothing but the program model, except for one check that queries
the engine (see "Code that a loaded module already provides"). The generated
script starts with the line `# AUTOMATICALLY GENERATED DEBASHER SCRIPT`: the
next save overwrites any change made to it by hand, and the way to bring such a
change into the program is to import the script.

## Layout of the generated module

The generated module holds, in this order:

1. The header line, then the preamble, as it is, which loads the modules that
   the program builds on, those of its groups included (see "Groups"), and
   holds the functions that an alias runs and no process defines.
2. `<name>_document`, with the program's description, `<name>_shared_dirs`,
   with one `define_shared_dir` per shared directory, and, for a resident
   program, `<name>_program_type` (see "The program model of a resident
   program").
3. For each process, in the order of the model:
   - `_document`;
   - `_explain_opts`, with one `explain_opt` per option that is not a task
     shaping option, or `explain_flag` for a flag;
   - `_explain_task_shaping_opts`, with one `explain_task_shaping_opt` per
     task shaping option, only for a process that has one;
   - `_identify_cmdline_opts`, with one `opt_is_cmdline` or
     `opt_is_non_mandatory_cmdline` per other command line option;
   - the option definition functions of its options handler mode (see
     "Option definitions");
   - its code;
   - one function for each additional method that has a body or, for the
     Conda environments and the Docker images, data.
4. For each sequential process, its `_document` function and its code (see
   "Generating and importing a sequential process").
5. `<name>_program`, with one `debasher::add_debasher_process` per process,
   carrying its computational specifications (`cpus=... mem=... time=...`,
   with the default specifications for those of the three that the process
   does not give, since the engine requires them) and its additional
   specifications (`force=yes;processdeps=...;alias=...`), then one
   `debasher::add_debasher_seq_process` per sequential process. The members of
   a group that is still whole, of either kind, give way to one
   `debasher::add_debasher_program` for the group.

The documentation functions of the module and of each process, the
`_shared_dirs` function, `_explain_opts`, which the engine requires,
`_identify_cmdline_opts`, and the `_program` function of a program without
processes get the body `:` when they have nothing to say; the option definition
function of `standard`, `array` and `generator` mode always holds at least its
header and its `debasher::save_opt_list`. Three functions are left out instead:
the code of a process that has no code (see the table below), the option
definition function of a `manual` process whose code is empty, and an additional
method without a body, which the engine does not require. The first two are
saved as they are, so that a program still being written can be saved, and the
engine refuses them when it loads the module or validates the run, unless a
module that the preamble loads defines the code of the process.

The code of a node of a resident program is the one that script generation
assembles for it, embedded as a Python heredoc function `<process>_heredoc_py`,
whatever the model holds (see "The code of a node"). The code of a process or a
sequential process of a general program is written by the first row of this
table that applies to it:

| The process | What the module holds |
|---|---|
| an `alias`, or an `ext_alias` to an external file of any language, Bash included | no function of its code: the engine builds it from the function that `alias=` names, or runs the file that `ext_alias=` names with the interpreter of its extension, from the additional specifications of `debasher::add_debasher_process` or `debasher::add_debasher_seq_process` |
| code in Bash | the function as it is, embedded, unless a module that the preamble loads defines it identically (see "Code that a loaded module already provides") |
| code in another language | no function: `ext_alias=` with the path of its process file, which the engine runs with the interpreter of its language |
| no code | nothing, and the engine refuses to load the module unless a module of the preamble defines the function |

The table is a choice of script generation, not a limit of the engine: the
engine runs a heredoc function in a general program too, and import reads one
as the code of the process, in its language, which script generation then
writes as an external alias of the process file (see "Embedded code and
external aliases" for why). The engine also accepts the older form of a
heredoc, a variable `<process>_<suffix>`, which import reads, but a Bash
variable name cannot contain the dot of a namespaced process, so script
generation never writes it.
A tasks file or a skip file in Python is not embedded either: the function
calls it, so the module needs it beside it at run time, as it needs the process
files of other languages.

What the model holds about runs or about the canvas stays out of the module:
`envVars`, `executionOptions` and `programOptions` go to the engine's tools
when they run (see "Execution and observation"), and positions, ids and the
two directories only matter to the web UI.

## Option definitions

Script generation writes the option definition functions of a process with the
functions of `api/option_handler_generation.py`, which also maps the connections
and the readers of each option, and normalizes and refuses connected inputs. In
`standard`, `array` and `generator` mode, it writes one definition for each
option that is not a task shaping option, taken from the first rule that
applies:

1. A flag: `define_flag`, or `define_cmdline_flag_if_given` if it is a
   command line option.
2. Option channel `value_desc`: `define_value_desc_opt`.
3. Option channel `fifo`: `define_fifo_opt` with the FIFO's name, and
   `--mirror` if `mirror` is set.
4. Option channel `shared_dir`: `define_opt_from_shared_dir` with the
   directory's name, whatever its edges; option channel `process_outdir`:
   `define_opt_from_process_outdir`. Either takes `--subdir` and the subpath
   when the option has one.
5. `fromProcessSpec`: `define_procspec_opt` with the attribute's name.
6. A command line option: `define_cmdline_opt`, `define_cmdline_infile_opt`
   for a file, or `define_cmdline_indir_opt` for a directory, with the suffix
   `_if_given` when it is not mandatory.
7. A connected option: `define_opt_from_proc_out` for its connection,
   `define_opt_from_proc_task_out` with the task index when both ends run in
   `array` or `generator` mode, or `define_opt_from_proc_out` on the member
   `<base>${task_idx}` when it reads a fanout family of a process in
   `standard` mode.
8. An input file or directory: `define_infile_opt` or `define_indir_opt`, which
   resolve a relative path against the module's own directory, so that a file
   or a directory shipped with the program can be named portably.
9. Anything else: `define_opt` with the literal value.

Two kinds of option always get their definition from one or two fixed rules:

- A connected input takes the channel that its connection gives it (see "Data
  type and option channel"), so it gets its definition from rule 4, on
  `shared_dir` with the directory of the output it reads, or from rule 7: the
  channel field that a program holds for it is never written. A connection
  into an input that takes its value from elsewhere (a flag, an option taken
  from the process specifications, a command line option, a task shaping
  option included), which rules 1, 5 or 6 would write or no rule writes, is
  refused (see "What script generation refuses").
- A command line option gets its definition from rule 6, or from rule 1 for a
  flag, since one with an option channel other than `none` is refused (see
  "What script generation refuses").

**A fanout family.** It becomes a loop instead of one line: the loop reads the
count of the family and defines one option per index, `define_opt` or
`define_fifo_opt` on the writing side, `define_opt_from_proc_task_out` on the
reading side. The count is that of the count source of the family:

- A count source option is read from the command line.
- Without one, the loop asks the engine, with `get_process_num_tasks`, for the
  number of tasks of the process at the other end of the connections of the
  family: the process that an input family reads, or the one process that
  reads an output family, in `array` or `generator` mode, the modes whose tasks
  a family connects to one by one. The engine answers about either, but
  counting an `array` process that is not defined yet runs its whole option
  definition function again, so a `generator` is the cheaper process to count
  (see "Arrays and option generators" in `doc/design_doc_engine.md`).

The variable that holds the count is named after the count source option, as
`count_w` for `-w`, or, without one, after the family, as `n_ind` for
`-ind-ith`: the prefix keeps it apart from the variables of the option
definition function (`cmdline`, `optlist`, the loop's `i`), which a count
source option labeled `-i` or `-cmdline` would otherwise overwrite.

A number that the engine cannot give has to stop the function, so the count is
assigned apart from the `local` that declares it, with `|| return 1`:

```bash
local n_ind
n_ind=$(debasher::get_process_num_tasks "worker") || return 1
for ((i=0; i<n_ind; i++)); do
    debasher::define_opt_from_proc_task_out "-ind${i}" "worker" "${i}" "-outd" optlist || return 1
done
```

A task does not receive that number as an option, so the template of its code
counts the options of the family among its arguments. Whether the counted
process gives the same number of tasks every time, which depends on the files
and directories that its options handler reads, is left to whoever runs the
program, as the design of the engine says.

**A task shaping option.** It gets no definition, since no task receives it:
the options handler reads it from the command line, in the code that builds
`array`, in the code that counts the tasks of a generator, or in the user's own
function in `manual` mode. It cannot count a fanout family, although the engine
would accept one: the task of the family needs the count to read the options of
the family, and the template of the code reads it for that.

**Where the definitions go, by mode.**

| Mode | Functions written | Definitions |
|---|---|---|
| `standard` | `_define_opts` | each written once |
| `generator` | `_generate_opts_size`, `_generate_opts` | each written once, in `_generate_opts` |
| `array` | `_define_opts` | the user's code that builds `array`, then every option inside `for task_idx in "${!array[@]}"`, one task per iteration, even an option whose value does not depend on `task_idx` |
| `manual` | the user's function, as it is | the rules above do not apply |

In `array` mode the loop variable is declared `local` right before the loop,
so that the loop never changes a variable of the same name in a function of
the engine that calls `_define_opts`. Import recognizes this shape, with or
without that declaration, and takes everything before the declaration, or
before the loop when there is none, as `arrayCode`.

## Values are Bash words, descriptions are text

Option values, and subpaths, are written between double quotes as they are,
without escaping. This is deliberate: a value is a Bash word, evaluated when the
options are defined, so it can use the variables that script generation provides
(`${task_idx}` in `array` and `generator` mode, `${array[$task_idx]}` in `array`
mode, `$i` in a fanout family) and those of the preamble. It also means that a
double quote, a backslash or a `$` meant literally has to be escaped by the
user, and script generation does not check that the result is valid Bash.

Descriptions (of the program, of each process and of each option) are text,
never expressions, and script generation escapes the characters that keep a
special meaning between double quotes (`\`, `"`, `$` and the backquote). A
description therefore reaches the module documentation exactly as it was
written, and a backquote in it is never run as a command.

## Code that a loaded module already provides

A process imported from a module can carry code that one of the modules its
preamble loads already defines. Before writing the Bash code of each process or
sequential process of a general program, script generation asks
`debasher_get_proc_info` for the canonical form of the process's code as the
preamble alone defines it, and for the canonical form of the process's own code.
The generated module leaves the code out, and relies on the loaded module, only
when three things hold:

- the two canonical forms exist and are equal;
- the code of the process holds nothing but functions, comments and blanks. A
  statement out of every function, such as `LIMIT=5` above the function that
  reads it, is in no canonical form, and leaving the code out would lose the
  statement;
- each of its functions is equal to that of the loaded module. The canonical
  form holds the helper functions that the engine sees the process call, and
  not one that is named only in a text, as `cleanup` in `trap "cleanup" EXIT`:
  such a function is asked about on its own.

If a check fails or cannot be made, script generation writes the code: the check
can only save a duplicate, never lose code. One duplicate is known: a function
with a line of four blanks and a closing brace inside a here-document or a
string, as in an indented JSON text, is written even when the loaded module
defines it identically. Bash itself lists the functions of the code, and this
step does not run the code (`_list_functions_if_alone` of
`api/script_generation.py`), while the query of the canonical form loads the
code, and so runs its statements out of every function.

With an empty preamble, which provides nothing, no query is made. Otherwise the
check costs one or two runs of `debasher_get_proc_info` for each process or
sequential process with Bash code, and up to two more for each function that the
engine does not see called, one after another, on every save, including the one
that comes before a run, a validation, a check of the program options and a run
of the business tests: a limit, since one query for all the names would take a
change of the tool. The query of the environment variables of a program skips
the check (see "Environment variables of a program"). A process with an `alias`
or an `ext_alias` gets no code of its own, since the engine builds its function
from the aliased one.

The engine reports, as the code of an `alias` (not an `ext_alias`), the code of
the function it runs, with the helpers of the same file that it calls (see "What
the engine reports"). When that function is a plain function of the imported
module, neither a process nor a sequential process, the model has no process to
hold it, and every alias of it would hold a copy. Import moves that code, Bash
that defines a function of the name of the target, into the preamble instead,
once, with its comments and its helpers, unless a module of the preamble already
defines the same function, by the comparison above, which costs one or two runs
of `debasher_get_proc_info` for each such function; the aliases keep no code of
their own. The preamble is then the one place where the function is written,
read and edited, as for a function of a library, and the generated module
defines it before the program function adds the aliases. A function that a
module of the preamble defines otherwise goes into the preamble too, after the
loads, since in the imported module its own definition, loaded later, was the
one that ran.

Since import reads as the preamble the text before the first function, what the
user writes in the preamble after such a function is not read back when the
generated module is imported again: a limit, which holds for any function
written in the preamble.

## What script generation refuses

Script generation raises an error, and writes no module, for a program that
would produce a wrong one. The save generates the script before it writes
anything, so a program that script generation refuses leaves the home
directory as it was; the save answers with the reason of the refusal, which
the frontend shows. A connected input is judged on the channel that its
connection gives it (see "Data type and option channel"), so the rules below
judge the channel and the subpath of an input only when it is not connected.
Script generation refuses what this table lists, by subject:

| Subject | Refused |
|------|----------------|
| The label of an option (any mode) | a label that the engine refuses; a label that another option of the same process has (see "Processes and options") |
| The source of a value (a process not in `manual` mode) | an option both `fromProcessSpec` and a command line option; an output taken from the process specifications; a command line option with an option channel other than `none` |
| The option channel and the subpath (a process not in `manual` mode) | an input on `process_outdir`; an option on `value_desc` whose label does not start with `-out` or `--out`, the label by which the engine tells an output; a subpath on an option channel other than `shared_dir` and `process_outdir`, a fanout family included |
| Connections | more than one into an input of a process not in `manual` mode, unless every one comes from an output that names the same shared directory (never into a fanout family, see the kind of a fanout family below); one from a fanout family into an input of a process in `standard` mode (a process in `manual` mode is written as it is); one into an input of a process not in `manual` mode that takes its value from elsewhere: a flag, a command line option (a task shaping option included) or an option taken from the process specifications; more than one from an output on `fifo`, unless the process at either end is in `manual` mode (see "Connections") |
| A task shaping option (any mode) | one that is not a mandatory command line input with a value taken from the command line alone (no option channel, not from the process specifications); one that is a fanout family |
| The kind of a fanout family | a flag, a command line option or one taken from the process specifications; an output that is the target of a connection, mirrored, or on an option channel other than `none` or `fifo`; an input on an option channel other than `none`, not connected to a process in `array` or `generator` mode, or connected to more than one output, since a family reads one output of the tasks of one process |
| The count of a fanout family | a `countSourceOptionId` that names no option of the process, or one that is not a command line option or is a task shaping option; without a count source option, a family not connected to exactly one process, in `array` or `generator` mode, at the other end of its connections |
| Names | a process or a sequential process named as its program, or as its program followed by the suffix of a module method (`_document`, `_program`, `_shared_dirs`, `_program_type`); two processes or sequential processes with the same name, whatever the case (see "Processes and options") |
| A sequential process | one in a resident program (see "Generating and importing a sequential process"); one with a list of values for its time (see "Sequential processes in the program model") |
| The options handler and the methods | an options handler in `manual` mode whose language is Python; Conda environments or Docker images given both as data and as the body of their method |
| The words written into the module | a path of a Python tasks file or skip file, the name or the YAML file of a Conda environment, or a Docker image that is empty or holds a double quote, `$`, a backquote, a backslash or a newline |

Three of the rules need a reason:

- A process in `manual` mode is left out of the checks of the source of a
  value, of the option channel and the subpath, of the connections into one
  input, and of the readers of a FIFO, since its function is written as it is.
- Several connections into one input are refused because the engine could not
  tell which value the input takes.
- A process named as its program would have, as its `_document` method,
  that of the module, and one named as the program followed by the suffix of
  a module method would have that module method as its function. The rule
  that checks a process name catches neither, since both depend on the name
  of the module.

Import keeps a module whose processes or sequential processes have names that
differ only in case, which the engine runs; the first save refuses the program,
and the user renames one of them.

## Environment variables of a program

The environment variables editor shows, besides the program's own `envVars`,
every variable that the module and the modules it loads define. Those values
exist only once Bash loads the code, so the backend asks the engine, in these
steps:

1. It gives each process and sequential process that has no code and no alias
   a function that does nothing, in a copy of the program, since the engine
   refuses to load a module with a process without code, as a process still
   being written is.
2. In a temporary directory, it writes the files that the module refers to
   (the process files, and the files of relative external aliases, copied from
   where a save takes them, see "Saving a program"), since the engine resolves
   them against the directory of the module.
3. It generates the module there, since the program being edited may not be
   saved, or may differ from what is saved. That module never reaches the home
   directory.
4. It runs `debasher_doc_mod --show-all-envvars` on it, and discards the
   directory.

The generation skips the check of "Code that a loaded module already
provides", which would only cost time on a module that is thrown away. For a
program that script generation refuses, the editor shows the refusal in place
of the list; a program with no name, or a failure of the tool, leaves the
list empty.

## Shared directories of a program

An option on the channel `shared_dir` names a shared directory that the program
declares (`sharedDirs`) or that a module of its preamble declares, directly or
through another module. A module declares its shared directories in Bash, so
only the engine knows those of the modules. Two editors ask the backend for them
(`/reachable-shared-dirs`): the shared directories editor, when it opens, and
the option editor, once its option is on that channel and not connected, whether
the editor opens so or the user chooses the channel there.

The backend generates the module of the program without its processes and
connections in a temporary directory, which it discards, and runs
`debasher_doc_mod --show-all-shdirs` on it. The shared directories depend on the
preamble, on `DEBASHER_MOD_DIR` and on `sharedDirs`, and on no process: a
process still being written stops nothing.

The answer only feeds a list: loading, drawing and saving a program never depend
on the answer. The option editor shows from the start the shared directories of
the program and the one that the option holds, and adds those of the modules
when the answer arrives. When the query fails, for example because a module
cannot be loaded, the shared directories editor shows the reason, and so does
the option editor next to its selector of the directory; a failure is never
shown as an empty list, unlike that of the environment variables. A program with
no name gives an empty list.

# From a module to the model: import

Import (`import_program_from_script()` in `api/program_import.py`) rebuilds a
program from an existing module. It does not interpret the module itself: it
asks the engine, which loads the module and describes it, and reads the answer.
Only the option definition functions and the preamble are read as text. The
imported program is not saved: it opens in the editor, and the user saves it
into a home directory.

Import is how a module that the web UI did not produce enters it: a module
written by hand, without the web UI, or a generated script that was changed by
hand after the web UI wrote it. A program built and saved with the web UI is
never imported: loading it, or adding it to another program with "Add program",
reads its artifact, from which loading rebuilds the whole program model, while
import can only rebuild what the module says (see "What the round trip
preserves").

## What the engine reports

Import runs `debasher_doc_mod` on the module with every section of the module
documentation turned on, and reads from it the program's name, description and
shared directories, and for each process its description, its explained
options (label, data type, description, command line and mandatory flags), its
option definition functions, its code and its language, its additional
methods and its specifications.

`debasher_doc_mod` learns the processes by loading the module and running its
`_program` function, which has two consequences. The module has to load, and the
engine finds the modules that it loads through `DEBASHER_MOD_DIR`. Import passes
to the engine the `DEBASHER_MOD_DIR` given in the import dialog, and keeps it in
the program's `envVars`, since the engine loads the module again whenever the
program runs, is saved or shows its environment variables. And a module that
composes others with `add_debasher_program` comes back flattened: the processes
of the modules it composes become ordinary processes of the imported program,
and are not a group.

The functions in the module documentation are in canonical form, without
comments. Import replaces each one by its verbatim source, read from the module
with the engine tool `debasher_get_verbatim_func_source`, through
`api/verbatim_source.py` (which every part of import that keeps a function or a
body as written goes through), and keeps the canonical form of a function whose
verbatim source it cannot find. The code of a process may bundle several
functions (the engine includes the helpers of the same file that the process
calls), and each is replaced on its own. Import tells one function from the next
by the blank line between a line `}` and the header that the engine writes for
the next one (`name () `, then `{ `), not by any blank line, since a Bash
here-document or a quoted string of several lines keeps its blank lines, and the
engine adds one after the terminator of a here-document. A here-document whose
text holds that very sequence (Bash functions written in the canonical form, one
after another) is cut there, and its code comes back broken (the part after the
cut follows the whole function once more), a limit of import. A body that the
model keeps apart from its function (`arrayCode`, `generatorSizeCode` and the
additional methods) loses the indentation that all its lines share, since script
generation indents it again when it writes the function back.

## Recovering the options handler

The option definition functions are the one part of a module that import parses
(`api/option_handler_import.py`). It matches them against a closed grammar: the
calls that define an option (`define_opt`, `define_fifo_opt`,
`define_opt_from_proc_out`, `define_cmdline_opt`, `define_opt_from_shared_dir`
and `define_opt_from_process_outdir` with their optional `--subdir`, and the
rest of that family) with literal arguments, or with values given through a
`local` assigned earlier in the function (in `array` mode, also in `arrayCode`),
between the fixed lines that open and close the function. The functions decide
the mode as this table says, row by row; once `_generate_opts_size` exists, only
its row applies:

| The option definition functions | Mode | What goes into the model |
|------------|------|----------------|
| `_generate_opts_size`, starting with its fixed opening lines, and `_generate_opts` missing or fitting the grammar | `generator` | the body of `_generate_opts_size` without those lines, verbatim, as `generatorSizeCode`; the options of `_generate_opts`, none when it is missing; otherwise `manual`, with both functions verbatim |
| `_define_opts` made only of calls of the grammar, with loops of fanout families among them, whose count is read from a command line option or asked for with `get_process_num_tasks` | `standard` | the options |
| `_define_opts` made of the fixed opening lines without `local optlist=""`, any code, an optional `local task_idx`, and a loop `for task_idx in "${!array[@]}"` that ends the function and whose body fits the grammar (the `local optlist=""` and `debasher::save_opt_list optlist` that script generation writes in it may be left out) | `array` | the code before the loop, verbatim, as `arrayCode`; the options of the body of the loop, whose values may use the locals of `arrayCode` |
| neither `_define_opts` nor `_generate_opts_size` | `standard` | none (a `_generate_opts` alone is ignored) |
| anything else | `manual` | the functions, verbatim |

Every call of the grammar, and of the second table below, is taken with or
without the prefix `debasher::` (see "Modules and how they load" in
`doc/design_doc_engine.md`).

What the grammar recognizes gives the values, the subpaths, the option channels,
the flags `mirror` and `fromProcessSpec`, the fifo tag, and the connections. A
fanout family whose `define_fifo_opt` ends with `--mirror`, which script
generation refuses, is outside the grammar. A function kept in `manual` mode is
still scanned anywhere in its text for the calls that make connections and
option channels (with their subpaths, FIFOs, mirrors and fifo tags, and
`fromProcessSpec`), so that the canvas can draw them; script generation writes
that function as it is, so a connection that the scan misses or invents costs a
wrong line on the canvas, never a wrong module.

The tasks of an `array` or `generator` process may come from a Python function
file, and the skip method of any process too; the Conda environments and the
Docker images may come as data. Import recognizes the bodies that script
generation writes for them (see "Options handler modes" and "Processes and
options"), with the fixed arguments that it gives each call, compared once
their indentation, blank lines and comment lines are left out
(`api/function_files_import.py`):

| The body | What goes into the model |
|------------|----------------|
| `arrayCode` that is `local array` and the call of `tasks_from_file` on a path | `arrayCode` in Python, the text of the file, with its path as that of the tasks file |
| `generatorSizeCode` that is the call of `num_tasks_from_file` on a path | `generatorSizeCode` in Python, the text of the file, with its path as that of the tasks file |
| the skip method that is the call of `skip_from_file` for the process itself, on a path | the skip method in Python, the text of the file, with its path as that of the skip file |
| `_conda_envs` or `_docker_imgs` made only of `define_conda_env` or `pull_docker_img` calls with literal arguments | the environments or the images, as data |

The path in the first three rows, a literal word, has to be a relative path
inside the directory of the module that names a `.py` file that can be read as
UTF-8 text. Any other body stays Bash, which runs the same: a call of a Python
file that cannot be read, or that is outside that directory, is still a Bash
body that makes it. A save would refuse to write a file outside the home
directory (see "The process files").

## Building the program

With the processes read, import assembles the program:

- **Options.** Each explained option becomes an option, its direction taken from
  its label and its data type from the type of its explanation (a type for
  which the model has no data type, such as `<fifo>` or `<value>`, taken as
  `string`, and an option explained with `explain_flag` as a flag), and each
  one that the module documentation lists among the task shaping options
  becomes one with `taskShaping` set. An option that a connection names but
  that no `explain_opt` declares, common in `array` mode, gets a minimal
  option of type `string` so that the edge has somewhere to attach.
- **Connections.** Each recovered connection becomes an edge, and a connection
  to a process outside the program is dropped, since the engine refuses such a
  module anyway: the value of the input cannot be determined. A connection by
  task index whose source is outside the program, or does not run in `array` or
  `generator` mode, cannot be written again as it was, so its target falls back
  to `manual` mode, with its functions verbatim. Neither can a fanout family
  whose loop asks for the number of tasks of a process that is not the one at
  the other end of its connections, or that is not in `array` or `generator`
  mode, so its process falls back to `manual` mode too. An input of a process in
  another mode that a module reads from several outputs, other than writers of
  the same shared directory, is refused when the program is saved, until all its
  connections but one are removed (see "What script generation refuses"). So is
  a FIFO output that two processes read, with none of the three in `manual`
  mode, until one of the two connections is removed.
- **Shared directories.** An option whose value names a shared directory,
  literally or through a variable that the engine resolves, becomes a
  `shared_dir` option with that directory, and import adds an edge from each
  writer of a directory to each of its readers in another process, whatever
  their subpaths. A reference that the engine does not confirm (a name that no
  `define_shared_dir` declares, or a variable that holds something else) becomes
  a `shared_dir` option too, with the reference as the module writes it and its
  subpath, so that script generation writes the same
  `define_opt_from_shared_dir` again (options with the same reference are
  connected as writers and readers of one directory): the engine then checks the
  directory and creates its subdirectory as it did for the module.
- **Preamble.** The module documentation has no notion of a preamble, so
  import takes the text of the module before its first function definition,
  leaving out the header line of a generated script. It then appends to it,
  once, each plain function of the module that an alias runs (see "Code that a
  loaded module already provides").
- **Specifications.** They come from the module documentation. The engine
  attributes that the model does not hold (`nodes`, `account`, `partition`,
  `throttle`) are dropped.
- **Layout.** The module says nothing about positions, so import leaves them
  to the frontend, which places the imported processes in layers by their
  connections (see "From the store to the canvas").
- **Sequential processes.** Each section of a sequential process in the module
  documentation becomes one (see "Generating and importing a sequential
  process").
- **What the module does not say.** `importDir` records the import directory, so
  that the first save copies the files of the module's relative external aliases
  into the home directory (`copy_ext_alias_files`). The home and output
  directories are left empty, for the user to choose when saving and running.
  The scheduler is `BUILTIN`, the default of a new program, so that a run gets a
  `--sched` without the execution options being opened. There are no program
  options, since a module declares its command line options but holds no values
  for a run.

## What the round trip preserves

The two translations are designed so that each can read what the other
writes.

**From the model to a module and back.** Import recognizes the shapes that
script generation writes: the flat definitions of `standard` mode, the fixed
loop of `array` mode, the pair of functions of `generator` mode, and the
functions of `manual` mode. What the program holds comes back as this table
says:

| What the program holds | After the round trip |
|------------|----------------|
| the name, the description, the shared directories, the program type and the durability mode | the same |
| the preamble | the same, up to its first function definition; a function of the preamble that an alias runs comes back, and the rest of the preamble after a function is lost (see "Code that a loaded module already provides") |
| the processes, their options with their values, subpaths, option channels and flags, the connections and the modes | the same, in an order of the processes and of their options that follows the module documentation |
| a function in `manual` mode | the same, or `standard` mode when it fits its grammar, which defines the same options |
| the code in Bash | the same, but for a statement out of every function and a helper function that the engine does not see called, which are lost, and for an alias, which comes back with no code of its own, or with that of its target when the target is a process of the program |
| the code in another language | an external alias of its process file, which runs the same, unless the process has an alias of its own or is a node of a resident program, which keeps its code |
| the additional methods, the languages of the tasks and of the skip method, the Conda environments and Docker images given as data, the specifications, the descriptions (but for the three cases below) and the sequential processes | the same |
| a newline in the description of an option | one blank for the newline, the blanks around it and the blank lines after it: the engine prints the lines of the description inside the item of the option, and import joins them to it |
| blanks and blank lines at the start or the end of the description of the program or of a process | lost |
| a line of a description that starts like the heading of a process (`## `), or, in the description of a process, like the heading of one of its sections (`### `), or, in that of an option, like the item of an option (``- ` ``) | read as that heading or item: a `## ` line starts a process of that name, which takes the options and sections that follow it, and the rest of the description is lost |
| the ids | given anew |
| the positions | laid out again |
| the label edges | drawn as lines |
| the groups | flattened |
| the connection sentinels | derived again from the connections when the program is loaded |
| the environment variables | lost, but for the `DEBASHER_MOD_DIR` given to import |
| the execution options and program options, the home and output directories | lost |

What does not come back the same, from the ids on, lives only in the program
metadata.

**From a module to the model and back.** A module that import recognizes comes
back with the same behavior, written the way script generation writes it:

| What the module holds | How it comes back |
|------------|----------------|
| the option definition functions of a recognized mode | the same definitions, written by script generation, without their comments and layout; `arrayCode` and `generatorSizeCode` keep their verbatim source |
| the functions kept in `manual` mode, the code and the methods | their verbatim source, but for the two cases below |
| a `_conda_envs` or `_docker_imgs` body made only of `define_conda_env` or `pull_docker_img` calls | those calls, as script generation writes them |
| a call of a Python tasks file or skip file | that file |
| the `_program_type` function | the same type and durability mode, written by script generation (see "Script generation and import of a resident program") |
| code in another language held in a heredoc | the code of the process in its language, which script generation writes as an external alias of its process file (see "Embedded code and external aliases"), and import gives back as a script file; the round trip takes it for the same process |
| the dependency types of `_define_opt_deps` and the termination handler `_slurm_sigterm_handler`, which the module documentation shows | lost |
| code after the first function of the module that belongs to no process or sequential process, but for a Bash function that an alias runs, which import moves into the preamble (see "Code that a loaded module already provides") | lost |
| an option explained with a type for which the model has no data type, such as `<fifo>` | an option with a value, of data type `string`; an option explained with `explain_flag`, or with a type that is not one word in angle brackets, comes back as a flag |
| a shared directory named through a variable that the engine resolves to a declared directory | the name of that directory |
| the specifications that the model has no field for (`throttle`, `nodes`, `account`, `partition`) | lost |
| `cpus` or `mem` that is not a positive whole number, `mem` with a unit suffix such as `4G`, or a list of values of `mem`, one for each attempt under Slurm (see "Processes and options") | refused: import names the process and the value, and says how to change it |

`test/api/test_round_trip.py` checks both directions. From the model to a module
and back, it builds programs that cover every options handler mode, option
channel and kind of connection, generates and imports them, and compares the
result with the program, leaving out what a module cannot carry: the ids, which
import gives anew, and what lives only in the artifact, such as the positions,
the groups and the execution options. From a module to the model and back, it
imports every module of `data/programs/`, generates it and imports it again, and
requires the same model both times, a process of another language taken as the
module writes it: import is a fixed point of the round trip, so nothing is lost,
added or changed by going through it once more. The type and the durability mode
of a resident program are checked apart, on the resident reference modules of
`test/engine`.

# The artifact: the topology file and the process files

A hand-written module holds two things in one Bash file: the topology of the
program (its processes, their options, their connections and their
specifications) and the code of every process. The artifact keeps them apart:
the program is saved as a **topology file**, `program.yaml` in the home
directory, and one **process file** per process beside it, in its own language
with its own extension. The topology file is small, readable and diffable; each
process is a file that is tested, reviewed and edited with the tools of its
language, by a person or by an agent, as any file; and the generated script
becomes what a compiled form is, built from the artifact and never edited. The
artifact is the authoritative form of the program: what every door writes (see
"The doors and the regeneration tool"), what git versions, and what the
engine's module is built from. The program metadata, version 0 of the artifact,
holds the topology, the code and the editor's own state in one JSON file;
loading still reads it (see "The schema and its versions").

## The topology file

The topology file is YAML, named `program.yaml`, one per home directory, so that
a tool given a directory finds it without a search. It holds what the program
is and how it runs. Of the editor it keeps only the positions and the display
of the canvas, and of the machine only the paths that the program itself names
(its environment variables, the absolute path of a script); nothing of the tab
that edits it.

The keys of the program:

| Key | What it holds |
|---|---|
| `schema_version` | the version of the schema it is written in (see "The schema and its versions"); required |
| `name` | the name of the program; required |
| `type` | `resident`; absent for a general program |
| `durability` | `non-durable` for a resident program in the non-durable mode; absent otherwise |
| `description` | the description of the program |
| `preamble` | the preamble, as a block of Bash |
| `env` | the environment variables, `DEBASHER_MOD_DIR` among them |
| `shared_dirs` | the shared directories |
| `execution` | the execution options, by the names of the model in snake case: `scheduler`, `rerun_outdated_procs`, `snapshot_every_secs`, ... |
| `program_options` | a map from label to value |
| `processes` | a map from name to process, in the order of the module |
| `seq_processes` | a map from name to sequential process |

The keys of a process:

| Key | What it holds |
|---|---|
| `description` | the description of the process |
| `code`, `script`, `alias` | where its code is, one of them at most: the path of its process file, the path of its script file, or the name of another process (see "The process files"); with none, the code comes from a module that the preamble loads, or, for the Supervisor, from script generation |
| `alias_opt_map` | the option map of an alias, with `script` or `alias` only |
| `language` | `bash`, for a Bash process file whose extension says no language |
| `mode` | its options handler: `array`, `generator` or `manual`; absent for the standard mode |
| `tasks` | the path of its tasks file, given with a `mode` and only then |
| `methods` | a map from the name of an additional method (`skip`, `post`, `reset_outfiles`, `conda_envs`, `docker_imgs`) to the path of its method file |
| `conda_envs`, `docker_imgs` | the environments of the process given as data, in place of the method files of the same names: a map from the name of a Conda environment to its YAML file, and a list of Docker images |
| `specs` | one map with the names that the engine gives the computational and additional specifications: `cpus`, `mem`, `time`, `processdeps`, `force`, and the limits of a node |
| `group` | for a process that "Add program" brought in: the name of that program (`program`), the id of the group and its size (`id`, `size`); a `dir` is read from a file saved with it, and neither used nor written |
| `kind`, `initiator` | for a node of a resident program |
| `position` | its position on the canvas |
| `options` | a map from label to option, in their order |

The keys of an option are `type` (the data type, with `flag` for an option that
takes no value), `description`, `value`, `channel`, `subpath`, `mirror`,
`fifo_tag`, `cmdline`, `mandatory`, `shaping`, `from_spec`, `count_source` (the
label of the count source option), and, for a connected input, `from` and
`display`. A connected input names what it reads with `from`,
`<process>.<label>`, or a list of them for a fan-in, as a module and the SDK
name it: the connections belong to the inputs, and the file has no list of
edges. An input whose connections the canvas draws as label edges says
`display: label`, which holds for every connection into the input (see "Label
edges").

A sequential process holds its `description`, where its code is (the same keys
as a process, `language` included), `specs` (`cpus`, `mem`, `time` and `sched`)
and `group`.

`position` and `display` are the two keys of the canvas: optional, and read by
no executor. A process without a position is placed as an imported one is (see
"Building the program"). They are kept in the topology file, as the Galaxy
workflow format keeps them, so that the canvas of a shared program is the one
its author saw.

Every key of the program but `schema_version` and `name` is optional, with the
default of the model, and so is every key of a process and of an option but the
`type` of an option; a `group` gives its three keys, and a `position` both of
its own. The writer leaves out every key that holds its default, so that an
option written as `-l: {type: int, description: Length, cmdline: true}` says all
there is to say about it. A command line option that takes a value is mandatory
unless it says `mandatory: false`; a flag is not, unless it says
`mandatory: true`.

The topology file of the example `webui_dynamic_fanout_fifos` reads as
follows, abridged to two of its six processes (the whole file is about a
hundred and fifty lines):

```yaml
# yaml-language-server: $schema=https://debasher.readthedocs.io/en/latest/_static/schema/program-1.json
schema_version: 1
name: webui_dynamic_fanout_fifos
description: >-
  Example built with the web UI: a generated file is counted and cut into fragments,
  which a dispatcher streams through FIFOs to a pool of workers, and a last process
  merges their counts.
program_options:
  -l: '200'
  -c: '20'
  -b: '20'
  -w: '4'
processes:
  dispatch:
    description: Dispatches file blocks to workers.
    script: ./dynamic_fanout_dispatcher.py
    specs: {cpus: 1, mem: 32, time: '00:01:00'}
    position: {x: 360, y: 400}
    options:
      -outf-ith:
        type: file
        description: i'th output fifo
        value: dispatch_fifo_${i}
        channel: fifo
        count_source: -w
      -w:
        type: int
        description: Number of workers.
        cmdline: true
      -inf:
        type: file
        description: input fifo
        from: fragment.-outf
      --log-level:
        type: string
        description: >-
          Logging verbosity. Choices: DEBUG, INFO, WARNING, ERROR, CRITICAL (default:
          INFO).
        cmdline: true
        mandatory: false
  worker:
    description: >-
      Executes an array of w tasks. Each task takes a list of text files and generates
      another file for each one.
    code: worker.sh
    mode: array
    tasks: worker_tasks.py
    specs: {cpus: 1, mem: 32, time: '00:01:00'}
    position: {x: 360, y: 580}
    options:
      -outd:
        type: dir
        description: >-
          directory of the task, below the output directory of the process
        channel: process_outdir
        subpath: ${task_idx}
      -inf:
        type: file
        description: input fifo
        from: dispatch.-outf-ith
      -w:
        type: int
        description: Number of workers.
        cmdline: true
        shaping: true
```

The backend goes from the program model to the files and back in two steps each
way (`api/topology.py`; `api/persistence.py` reads and writes the files):

- **Writing.** `make_artifact` takes the program model apart into an `Artifact`:
  the topology (`Topology`, the model of the file) and the texts of the files
  that the editor writes, by path. `format_topology_text` writes the topology as
  YAML.
- **Reading.** `parse_topology_text` builds the topology from the YAML, and
  refuses a text that is not YAML or does not fit the schema. `make_program`
  builds the program model from the `Artifact` that holds the topology and the
  texts of its files, with the ids from the names and the connections from the
  `from` of the inputs, and refuses a topology whose parts do not fit together
  or with its files (see "Loading a program").

The two ways are inverse but for what the topology file leaves out (see "What
the topology file leaves out"). A topology file in the form the backend writes
comes back as it was, and a program comes back with what the artifact holds. The
artifact that `make_artifact` returns holds no text of a script, since the
scripts are the user's files. Reading takes the texts of the scripts from the
disk, for the editor to show, and a missing script leaves only its copy empty.

## What the topology file leaves out

What the program model holds and the topology file does not, and where it is
instead:

| Field of the model | Where it is |
|---|---|
| the ids of the program, the processes, the options and the edges | nowhere: loading assigns them from the names (`uuid5` of the program name, the process name and the label, the rule of `api/topology.py`, which the SDK shares), so that two loads of the same program give the same ids and nothing reads an id as a name |
| `direction` of an option | its label |
| `language` of a process | the extension of its file, since the engine runs a file by its extension; `language: bash` only when the extension says none (see "The process files") |
| the code of a process, of its options handler, of its additional methods and of a node | the process files |
| the copy of the text of an external alias | the script file, which the editor shows and does not write |
| `homeDir` | the directory the program is loaded from (see "Loading a program") |
| `outputDir` | the local state (see "The home directory") |
| `importDir` | nowhere: the first save after import copies the scripts of the program from the import directory into the home directory (see "Saving a program"); a program loaded from its home directory has none and needs none, since its scripts are in its home directory |
| the value of a connected input, its connection sentinel, but on `shared_dir` | nowhere: the store derives it from the connections when it loads the program (see "Connections") |
| the code of the modes of an options handler that are not in use, and the code of a process with an alias | nowhere: lost when the program is loaded again |
| the language of a process without code or with an alias, of an options handler in `standard` mode and of a skip method without a body | nowhere: Bash when the program is loaded again |
| the newlines that end a code | nowhere: its file ends with one newline, which loading removes |

## Why YAML

The topology file is read, reviewed and versioned by people, beside the code
of the processes, and edited by hand or by an agent as well as by the editor.
Those uses decided its format, YAML, rather than JSON, the candidate that the
web UI already had: the program model travels as JSON between the frontend and
the backend (see "program model" in the Glossary), and the program metadata
holds it as one JSON file. YAML is the better fit for those uses:

- A person reads it without quotes around every key, and with the
  descriptions and the preamble as blocks of text.
- A change to one field is a change to one line, which reads well in a diff.
- It takes comments.
- It is what CWL, the Galaxy workflow format, nf-core and Kubeflow chose for
  the same thing.

YAML brings three problems; two have an answer, and the third is a limit:

| Problem | Answer |
|---|---|
| YAML reads a plain `200` as a number and `yes` or `no` as a boolean, while a value or a description is a Bash word or a text | The writer quotes every scalar that YAML would not read back as the string it is, and the reader reads every plain scalar as a string, which the model converts only for its typed fields (a count, a flag). |
| PyYAML, which the backend already depends on, keeps the last of two equal keys in silence | The reader refuses any key given twice, with its line. |
| PyYAML drops the comments when it reads the file, and a save from the editor, or `debasher_build`, writes the file again from the program model | None: a comment written by hand is lost at the next save or build. Keeping it needs a library that reads and writes the file keeping its comments and its order (see "Keeping the comments that the user writes in the topology file" in "Future work"). |

JSON stays where it was: the frontend and the backend exchange the program
model in it and never see YAML, and the schema of the topology file is written
in it (see "The schema and its versions").

## The process files

The topology file names four kinds of file:

| File | Key | Who writes it | What it holds |
|---|---|---|---|
| process file | `code` | the editor, from the code of the process, on every save | a Bash function named as the process with its helper functions, as the code box of the editor holds it; the whole script of another language; the whole class file of a node of a resident program |
| script file | `script` | the user: the editor shows a copy and never writes it | a script that the module runs as it is, the external alias of the engine (`AdditionalSpecs.externalAlias`), in any language, Bash included |
| tasks file | `tasks` | the editor | the code of the options handler as the editor keeps it: the code that builds the array of an `array` process, that prints the task count of a `generator` process, or the whole option definition function of a `manual` process |
| method file | under `methods` | the editor | the body of one additional method |

**Language of a process file and of a script.** The extension says the
language, as the engine reads it for an external alias: `.sh` Bash, `.py`
Python, `.pl` Perl, `.r` or `.R` R, `.groovy` Groovy. A `language` that
contradicts the extension is refused. A process file whose extension says no
language is a Bash function, and carries `language: bash` in the topology
file; any other process file, and every script, needs the extension of its
language.

**Language of a tasks file and of a method file.** Each is Bash or Python, by
its extension (`.py` Python, any other Bash), but only the tasks file of an
`array` or `generator` process and the skip file may be Python. In Bash it
holds a body, not a function, as the program model keeps it and as the SDK
takes it; in Python it is a Python function file of the engine (see "Python
function files" in `doc/design_doc_engine.md`):

| File | In Bash | In Python |
|---|---|---|
| tasks file of an `array` process | the body that builds the array of the tasks | a Python function file whose `tasks(run)` returns the elements of the array |
| tasks file of a `generator` process | the body that prints the task count | a Python function file whose `tasks(run)` returns the task count |
| tasks file of a `manual` process | the whole option definition function, the one exception to the body | refused |
| skip file | the body of the method | a Python function file whose `skip(task)` says whether a task is skipped |
| any other method file (`post`, `reset_outfiles`, `conda_envs`, `docker_imgs`) | the body of the method | refused |

The Conda environments and Docker images given as data (the `conda_envs` and
`docker_imgs` keys of the process in the topology file, not entries of
`methods`) have no method file.

**The process file of a node.** The process file of a node of a resident
program holds its whole class file, while the editor edits a node in parts:
the node preamble before the class, the class body, and one body for each
hook (see "The code of a node"). The editor splits the
file into those parts when it loads the program, and writes the file again
from them when it saves, with the code of import and of script generation for
the heredoc of a node; the class declaration and the last line, which runs the
node, are written from the kind of the node and its name. A file edited
outside the editor into something the parts cannot hold (two classes of the
runtime library, a decorator on the class, code after the class, a Supervisor
with code of its own) is refused when the program is loaded, with one message
for each problem and its line.

**Paths.** A path is relative to the topology file. The files that the editor
writes (the process files, the tasks files and the method files) have a
relative path inside the home directory. A save writes the path of each of them
normalized (`./post.sh` as `post.sh`), so that two spellings of one path count
as one path. A script, which the editor never writes, may be anywhere, and its
path is kept as it was given; a path that leaves the home directory makes the
program as portable as that path. Within the home directory the paths are free:
the SDK keeps the paths of the Python description (see "Writing the program" in
`doc/design_doc_sdk.md`), and a user may name a file as they like. When the
editor and import create a file, they name it as follows, which is also the
name a file gets when its language changes and the name it was loaded with no
longer says it:

| File | Name |
|---|---|
| process file | `<process>.<ext>` |
| tasks file | `<process>_tasks.sh`, or `<process>_tasks.py` in Python |
| method file | `<process>_<method>.sh`, or `<process>_skip.py` for a skip file in Python |

The name of a process file is never that of the generated script, since script
generation refuses a process named as its program (see "What script generation
refuses"). Because a user may name a file as they like, saving refuses, before
it writes anything:

- two different texts at one path, which would leave one file with the text of
  another (checked by `make_artifact` of `api/topology.py`, the function that
  takes the program apart into its topology file and its files);
- a process file, a tasks file or a method file at an absolute path, even one
  inside the home directory, or at a relative path that leaves the home
  directory, where the save would write over whatever is there (checked by
  `_check_paths` of `api/persistence.py` on the text of the path, with no
  symbolic link resolved);
- a script whose extension says no language, which loading would refuse, and the
  engine too (checked by `make_artifact`);
- a process file, a tasks file, a method file or a script at the path of the
  generated script or of the topology file, or at a reserved name (see
  "Reserved names and user files"), which the save or the engine would write
  over (checked by `check_artifact_path` of `api/persistence.py`); the path
  of a script that is absolute, or leaves the home directory, is not checked
  against those names.

## Embedded code and external aliases

The module that script generation writes gives the engine the code of every
process in one of three forms:

- a Bash function, written into the module;
- a heredoc, also written into the module: the code of a heredoc process of
  the engine, a function (`<process>_heredoc_py`, or of another language)
  that prints the code, which the engine hands to the interpreter as text;
- an external alias (`ext_alias`): the name of a file that the engine runs
  with the interpreter of its extension.

Script generation chooses the form by the language, as the table of "Layout
of the generated module" says: a Bash process is a function, a process of
another language an external alias of its process file, and a node of a
resident program a heredoc.

The artifact and the module hold the code differently. In the artifact, every
process with code has a file of its own, whatever the form; the module either
copies that code, and then the file is the source and the copy is rebuilt from
it at every save, or only names the file:

| The process | In the artifact | In the module |
|---|---|---|
| Bash | `code`: its process file, which the editor writes | the function, copied |
| another language | `code`: its process file, which the editor writes | `ext_alias=` naming the process file |
| a node of a resident program | `code`: its whole class file, which the editor writes from the parts of the node | a heredoc, the class file copied |
| a script of the user | `script`: the script file, which the editor never writes | `ext_alias=` naming the script file |
| an alias of another process | `alias`: the name of that process, no file | `alias=` naming that process |

The keys `code` and `script` say only who owns the file, the editor or the
user; the form follows from the language. The reasons for each choice follow.

**A Bash process is embedded.** Its process file holds a function that relies on
the library of the engine (`read_opt_value_from_func_args` and the rest), which
the module has loaded and a file run on its own would not have. A Bash program
meant to run on its own is a script file (`script`), not a process file.

**A process of another language is an external alias of its process file**
(`refer_to_process_files` in `api/script_generation.py`), not a heredoc. At
run time both give the interpreter the code and the arguments, `"$@"`, but a
heredoc gives the code as text (`python3 -c "<code>"`) and an external alias as
a file (`python3 <file>`), and only a file knows where it is:

- Imports. Python looks first for the modules that the code imports in one
  directory: that of the file, for a file; the current directory, for code given
  with `-c`, which is the directory where `debasher_exec` runs, not the home
  directory. Only the file can import a user file kept beside it.
- Data and errors. Only the file has a path of its own (`__file__` in Python,
  `$0` in Perl), with which it finds the data beside it, and its errors name the
  file and the line, not `<string>`.
- Running by hand. Only the file can be run as any script, without the module.

**A node of a resident program keeps its heredoc**, for two reasons:

- Its code imports `debasher_runtime_lib`, the runtime library of the engine,
  which is in the Python directory of the engine. The engine adds that directory
  to the module search path of a Python heredoc, with a line put ahead of its
  code, and adds nothing for a file run as an external alias.
- The web UI tells whether a resident program changed since its last launch by
  its generated script: the launch record keeps the generated script of the last
  launch, descriptions left out, and the next launch compares the script of the
  program with it (see "The directories of a resident program"). A change of the
  code of a node is seen only when that code is in the script; with an external
  alias the script would name the same file before and after the change.

**Bash as a file, later.** Running Bash process files as external aliases too
would treat every language alike, but such a file, run on its own, lacks the
library of the engine that its function relies on: it would have to load the
library itself, as a process that keeps to the process contract of the engine
does (see "Running a Bash process from its own file" in "Future work").

## The schema and its versions

The topology file has a model of its own, Pydantic as the program model is, with
no ids and with the connections on the inputs, which refuses an unknown key, so
that a misspelt key is an error and not a silently ignored one; the backend
converts between it and the program model in both directions (see "The topology
file"). Its JSON Schema is exported from it (`get_json_schema` of
`api/topology.py`, printed by `debasher_build --schema`), published with the
documentation (`rtdocs/source/_static/schema/program-<version>.json`, a copy
that `test/api/test_topology.py` keeps equal to the model's), and named on the
first line of every topology file written by the backend, for the editors that
validate against a schema. The frontend defines nothing of it: the program model
stays the one form it edits and receives.

`schema_version` is an integer. A reader reads every version up to its own and
refuses a newer one with a message that says so. Version 1 is the only one so
far; a reader of a later version migrates an older file in memory. The version
is raised when the meaning of a key changes or a key goes; a key added with a
default does not raise it, since a file without it reads the same under the old
version and the new one, and a reader older than the key refuses the file as it
refuses any unknown key. Narrowing a key to the values that a run accepts does
not raise the version either, as taking `cpus` and `mem` as positive whole
numbers does not: a file with another value could not run, and loading refuses
that file with the key named, while a whole number written as `2.0` still reads
as `2`.

The program metadata is version 0 of the artifact. Loading reads it when the
home directory has no topology file, and the next save writes the artifact
(see "Saving a program"): the code of every process, options handler, method
and node into its file under the default names, the copy of an external alias
dropped since the file is there.

# Persistence and the program's directories

A program uses two directories with different owners. The home directory belongs
to the program and to the user: the web UI writes the program there, and the
user keeps there the files the program needs. The output directory belongs to
the engine: a run writes its results and the engine's own files there, and the
web UI mostly reads it. The two are to be kept apart: a home directory must not
be the output directory of its program, nor a directory inside it. Otherwise a
run would mix the engine's files with the program, and the output directory
could not be reset, since a reset refuses a directory that holds the program
(see "The output directory"). The backend refuses every request to save that
breaks the rule (see "Saving a program"), comparing the directories as resolved,
links followed. Loading a program does not check the rule, and neither do
`debasher_build` and the SDK. The dialog of "Set output directory" in the Run
menu, which saves nothing, only compares the text of the two paths, and refuses
the home directory when they are equal. An output directory inside the home
directory is allowed: resetting it deletes that subdirectory alone, which should
hold nothing of the program.

## The home directory

What a home directory holds:

| Path | What it is | Who writes it |
|---|---|---|
| `program.yaml` and the files it names | the artifact (see "The artifact: the topology file and the process files") | every save, each file only when its text changed; a script file is the user's, copied into it by the first save after import, by a save of the program from another home directory, and by the SDK |
| `<name>.sh` | the generated script, the module that `debasher_exec` runs, from whose name the engine derives the name of the program | every save, and `debasher_build` |
| any other path without a reserved name | the user files (see "Reserved names and user files") | the user, through the program files panel or any tool |
| `.debasher/program.lock` | the lock of the home directory | every save |
| `.debasher/local.json` | the local state: the path of the output directory that the user set for the program on this machine (`{"outputDir": "<path>"}`) | a save that changes it |
| `.debasher/program.json` | the program metadata, version 0 of the artifact (see "The schema and its versions") | nothing: loading reads it, and the next save removes it (see "Saving a program") |

The generated script is a build product: it need not be versioned, and a
program can be deleted down to its artifact and built again identically (see
"The doors and the regeneration tool").

`.debasher/` holds the local state: what belongs to the editor on this machine
and not to the program. The output directory is part of the local state
because the output directory is a path of this machine, given to every run on
the command line of `debasher_exec`. A program cloned from a repository that
does not version `.debasher/` therefore has no output directory, and neither
do the example programs built with the web UI: the user sets the output
directory, and `local.json` keeps it from then on.

The execution options (the scheduler, the limits of the built-in scheduler,
...) and the environment variables also depend on the machine, but they stay in
the topology file, since they say how the program is run, and the SDK and
import set them. An execution option or an environment variable that does not
suit another machine, such as the Slurm scheduler where there is no Slurm, or a
`DEBASHER_MOD_DIR` that does not exist there, does not stop the program from
loading: the user changes that value before running the program. The dialog of
the execution options offers Slurm only where the backend finds `sbatch`, as
the engine chooses when no scheduler is given. A scheduler of the program that
the dialog does not offer stays shown, marked as not found on this machine, and
the engine refuses a run with it.

## Saving a program

The user saves into a directory of their choice, which becomes the program's
home directory. The dialogs that ask for a directory or for a module show the
directories of the machine of the backend (`api/routers/fs_browse.py`): any that
the user who started the backend can read, since the home directory of a program
may be anywhere. Every save goes through one function, `save` of
`api/persistence.py`, whether it comes from the editor, the MCP server, the SDK
or `debasher_build`, and takes these steps:

1. It generates the script, takes the program apart into its topology file and
   its files, and checks their paths (see "The process files"), so that a
   program refused at any of them leaves the home directory as it was.
2. Under the lock of the home directory, which it holds to the end of the
   save, it compares the artifact and the local state there with what it would
   write. When they differ, and a program is saved in the program's own home
   directory, it compares the digests (see "The digest of the artifact"); then
   it deletes the generated
   script of the old name when the program was renamed since the last save,
   before the topology file, from which it reads that name (the process files
   keep their names, since the topology file names them by path); writes the
   files of the artifact whose text changed, each ending with one newline, so
   that a file that holds what the editor would write keeps its modification
   time and what git sees;
   writes the topology file, and the local state when the output directory
   changed; and removes the program metadata, so that a home directory never
   holds both forms. When they are the same, it writes none of them.
3. It copies the script of each `ext_alias` given as a relative path into the
   directory of the save, at the same relative path: from the home directory of
   the program, or, at the first save after import, when the program has no home
   directory yet, from its import directory. A save into the program's own home
   directory therefore copies no script, and leaves the scripts there as the
   user edited them.
4. It reads the digest of the program saved, which the copied scripts are part
   of, to answer with it.
5. It writes the generated script, on every save.

The copy of the third step is needed because the engine resolves a relative
`ext_alias` against the directory of the module that declares it: without the
copy, a program imported, or saved into another directory, would lose its
aliased scripts. A relative path with a `..` in it is not copied: its copy could
land outside the home directory, over whatever is there. The program saved
elsewhere then looks for the script at that path from its new home directory,
and its run stops with an error when no file is there.

A save is refused:

- by script generation, and by the checks of the paths of the artifact (the
  first step);
- with a conflict, when the program goes into its own home directory, the
  artifact or the output directory saved there changed since the program was
  loaded, and the save would change either (see "The digest of the artifact");
- into the output directory of the program, or a directory inside it, whether
  the request is `/save` or one that saves before it runs (`save_or_refuse` of
  `api/saving.py`, which every request that saves goes through);
- while there is a run in progress on the output directory. The engine reads
  the generated script again each time it starts a process, so overwriting it
  during a run would leave the processes already started on one version and
  the rest on another, with nothing to show it. The frontend checks this before
  sending the save, and the backend checks it again with `debasher_status`,
  whenever it finds that tool, so that a request from another tab or another
  client of the backend is refused too (the guard of `api/run_guard.py`,
  which every endpoint that writes the program calls);
- while a `debasher_exec` holds the lock of the output directory, which the
  backend tests by taking the lock for an instant, as `debasher_status` does.
  This covers a `debasher_exec` that only validates the program, for "Validate
  program" or for the validation that "Run program" makes with the built-in
  scheduler before it launches: it reads the script and writes into the output
  directory, but `debasher_status` does not count it as a run in progress (see
  "Following a run"), so the frontend lets the save go and the backend refuses
  it;
- while there is a run in progress in the output directory named by the local
  state already saved in the home directory (or by the program metadata, for a
  program still saved as one): a save that changes the output directory still
  writes the script that a run in the old one reads.

The last four are refusals of the endpoints of the backend: `debasher_build`
and the SDK save without them (see "The doors and the regeneration tool"). The
"Save" dialog also refuses another directory while the program has a session of
Claude Code in the page, which the backend does not check (see "The session in
the page").

Running also saves. "Run program", "Validate program", "Check program options"
and running the business tests (see "Running the tests") all save the program
into the home directory, as a save does and with its digest, before calling the
engine (see "Launching a run"), so that the engine always runs the program as
it is in the editor. All four are refused while there is a run in progress:
the frontend disables them, and the backend refuses them with the same guard
as a save, the one of `api/run_guard.py` (a run in progress, or a
`debasher_exec` that holds the lock, in the output directory of the program or
in the one last saved in the home directory).

## Loading a program

Loading, the function `load_program` of `api/persistence.py`, reads the
topology file and every file it names, and gives the editor the program model,
with:

- the ids from the names (see "What the topology file leaves out"), so that two
  loads of the same program agree;
- `homeDir`, the absolute path of the directory it is loaded from, whatever was
  recorded when it was saved;
- `outputDir`, what the local state of that directory holds, with a leading `~`
  expanded; when the local state names none, what the program metadata names, if
  an older save left it beside the topology file; nothing otherwise;
- the digest of what it read (see "The digest of the artifact").

A home directory that was copied or moved is therefore saved and run where it
now is. Copied or moved with its artifact alone (a clone of a repository that
does not version `.debasher/`), it has no output directory until the user sets
one; copied with `.debasher/`, it keeps the output directory of the original,
which the user changes before running both. A program still saved as program
metadata keeps the output directory and the ids that the metadata records.

Loading refuses a topology file, with a message that names the problem:

- that is not YAML, holds no mapping, names no `schema_version` or a version it
  does not read, or does not fit the schema, an unknown key included (see "The
  schema and its versions");
- that gives a name or a label twice (see "Why YAML");
- that names a process file, a tasks file or a method file that is missing; a
  missing script only leaves the editor nothing to show;
- with a process that gives more than one of `code`, `script` and `alias`,
  `alias_opt_map` without `script` or `alias`, a `mode` without `tasks` or
  `tasks` without `mode`, or a `code`, `script` or `alias` on the Supervisor,
  whose code script generation writes;
- with a file whose extension and `language` disagree, a process file whose
  extension says no language without `language: bash`, a script whose
  extension says no language, or a Python file where a Bash body goes (see "The
  process files");
- with a process that gives `conda_envs` or `docker_imgs` as data and the
  method file of the same name;
- with a connection that is not `<process>.<label>`, or a connection or a
  count source that names no process or no option;
- with the process file of a node that does not split into the parts of a
  node (see "The process files"), such as a file with two classes of the
  runtime library or with code after the class.

Loading does not check where the files are: a program with a process file, a
tasks file or a method file outside the home directory is loaded and shown, and
refused when it is saved or run (see "The process files").

## The digest of the artifact

Several writers may change the same program at once: two browser tabs with the
web UI open (each a tab, in the terms of the Glossary), a tab and another client
of the backend such as the MCP server, or a tab and someone who edits the files
of the artifact by hand or through git. Each tab holds a copy of the program,
loaded at some moment; without a guard, a save from a tab would overwrite
whatever another writer wrote since that tab loaded the program. The guard is
the **digest** of the artifact. A counter of saves would not do: the backend
would count the saves made through the backend, and never a file that git, a
person or an agent wrote.

**What it is.** The digest is a hash of the content of the topology file, of
every file it names, by path, and of the output directory (computed by
`compute_digest` of `api/persistence.py`). Loading computes the digest over what
it read and returns the digest with the program. A topology file that cannot be
read has the digest of its text and of the output directory alone, and a program
still saved as program metadata has the digest of that file. The store of the
tab keeps the digest, and every request that writes the program (saving, and the
requests that save before they run, such as "Run program") carries the digest
and, when the request succeeds, answers with the new digest.

The output directory is local state and not part of the artifact, so it does not
travel with the program, but every save writes it. The digest counts it, so that
a tab does not write the output directory that it holds over one that an agent
or another tab set since: the next run would leave its results in a directory
that nobody chose, over those of an earlier run. A program cloned without its
local state therefore has another digest than the original. Nothing keeps a
digest on disk, where this would matter.

**When a write is refused.** The backend refuses a write when three things hold
together:

- the write goes into the program's own home directory, the one the tab loaded
  the program from;
- the program there has another digest than the one the write carries: someone
  else wrote the program since the tab loaded it;
- the write would change a file of the artifact or the local state.

The refusal is a conflict (HTTP 409) whose detail gives the digest on disk. A
write that changes nothing is never refused, since it overwrites nobody's work,
and keeps the digest. A write into another directory is not compared either: a
save there replaces what the directory holds, the scripts that the save copies
included (see "Saving a program"), as does a save into a directory that holds
no program yet. The backend tells the two cases apart because the tab
sends the program with the home directory it was loaded from.

The comparison and the writes happen under the lock of the home directory (see
"Saving a program"), so that two writes arriving together cannot both pass the
comparison. Each file of the artifact that the save takes from the program is
written whole, through a file beside it; the copies of the scripts and the
generated script are written in place. The reading of the digest by a tab
(`/digest`) takes no lock. Such a reading during a save may therefore give a
digest that matches no saved version, since the save replaces the files one by
one; the first reading after the save corrects it. A file of the artifact
written by hand changes the digest exactly as a save does.

**The banner.** When a write is refused, the editor says that the program
changed on disk since it was loaded, and shows a banner under the toolbar with
two choices:

- "Load it (lose my changes)" replaces the program of the tab with the one on
  disk, and loses what was changed in the tab since it was loaded;
- "Save mine over it" saves the program of the tab naming the digest on disk,
  and loses what was written there since the tab loaded it; if someone wrote
  again meanwhile, that save is refused in turn, and the banner stays, now for
  the newer digest.

Until the user chooses, the tab goes on as it is, and its writes into the home
directory stay refused; a tab with no unsaved changes, which loses nothing,
loads the program again at the next reading of the digest, as below. The digest
is a guard against overwriting without knowing, not a merge.

**Reading the digest.** A tab also learns of a digest written elsewhere before
it writes. While the page is visible and the program has a home directory, the
editor reads the digest of the artifact there every few seconds (`/digest`,
which reads the files and builds no program, polled by
`store/useExternalChanges.ts`). What the editor does with the digest read is
decided by `decideDiskDigestAction` of `frontend/src/models/externalChanges.ts`:

| The digest read | What the editor does |
|---|---|
| none: the directory holds no program any more | nothing |
| the one the tab holds | closes the banner, if it is open: the tab has caught up with the disk, as after "Save mine over it", or another writer put back what the tab holds |
| another, and the tab holds no unsaved changes | loads the program again on its own, since the tab loses nothing |
| another, and the tab holds unsaved changes | opens the banner, for that digest |

Whether the tab holds unsaved changes is decided when the digest is read, from
the latest program, not from the last render, and decided again when the program
loaded on its own arrives, just before it replaces the one of the tab. If the
user edited the program while it loaded, the tab keeps its program and opens the
banner, so that an edit is never lost to a load that does not ask. A digest or a
program read while a write of the tab is in flight, or read before such a write
was answered, is set aside: it may be that write's own, which the tab has not
taken yet, or come from before it, as a program read from the home directory
that the tab has just left by saving into another. A reading never starts while
the one before has not been answered. A program loaded again keeps the selection
and the view of the canvas, and the canvas takes the positions of its processes
from it (see "Keeping the canvas in step with the store").

## Reserved names and user files

Inside the home directory, `is_reserved_name()` in `api/persistence.py` is the
one source of truth about what belongs to the engine or to the web UI: the local
state and the program metadata, the engine's files (`.conda`, `.sched_opts`,
`__exec__`, `__fifos__`, `command_line.sh`, ...) if the engine ever writes
there, and any file the engine adds later under the same conventions. It is a
rule rather than a list so that it needs no change when the engine grows. The
rule also covers the dotfiles that the user writes, which are therefore not user
files: the user manages a `.gitignore` or a `.env` of the home directory outside
the panel and the MCP server, which neither show nor write them.

The program files panel (`api/routers/program_files.py`) shows and manages the
user files: it lists the tree, shows a text file (and not a binary one), edits
an existing file (and, for "Add test" and the MCP server, creates a new one, see
"Adding a test"), creates a directory, deletes, renames or moves an entry, and
uploads files of any type, which is also how the script of an `ext_alias` added
in the editor reaches the home directory. The process files are user files: the
panel shows and edits them, and so does an agent through the MCP server or any
editor of the machine, and a change to one of them is a change to the program.

**A file that a save would change unasked.** What the panel shows of some files
is not all that they hold, and saving it would lose the rest. The panel shows
such a file read-only, with a line above it that says why and tells the user to
edit the file with another editor (`describeUneditableText` of
`models/fileText.ts`). There are three cases:

- **A long file.** Of a text file of more than 10,000 lines, the backend gives
  only the first 10,000, and says so in its answer (`truncated`).
- **A file that is not UTF-8**, such as a text written long ago in another
  encoding. The backend gives a replacement character for each byte that it
  cannot read, and says so in its answer (`replaced`). When one of those bytes
  is among the first 8192 of the file, the backend takes the file for a binary
  one, and the panel shows no text of it.
- **A file that mixes line ends**, those of Windows with those of Linux, or that
  has others. A text area of the browser holds every line end as one character,
  so the panel could not put back each one as it was. A file with the line ends
  of Windows alone is edited, and saved with them.

The generated script and the topology file, which the panel never edits, get the
line above only when they are long. The MCP tool `read_program_file` tells the
agent not to write back a file of the first two cases. The agent gets the line
ends as they are, and `write_program_file` writes those that the agent gives.

The panel keeps four guarantees:

- It never shows, enters or writes a reserved name, at any depth.
- Every path is resolved inside the home directory, following symbolic links
  (except the entry that is deleted, renamed or moved, see below), and a path
  that would leave it is refused. The panel never descends into a directory
  that is a symbolic link.
- Deleting, renaming or moving acts on the entry that the path names (with its
  contents, for a directory), and on nothing else: everything above the entry is
  resolved and has to stay inside the home directory, but the entry itself is
  not followed (`resolve_user_path_nofollow`). A symbolic link is removed or
  moved as a link, never the file or directory it points to, so removing a link
  to a place outside the home directory leaves that place as it was. A directory
  goes with the hidden files in it, such as a `.git`, which the panel does not
  show: the panel and the MCP tool `delete_program_file` say so before they
  delete a directory. A path that names no entry, such as `.` or `test/..`, is
  refused, so the home directory itself is never deleted or moved.
- The generated script and the topology file are shown, read-only: the panel
  never edits, deletes, moves or overwrites them, nor does "Add test" or the
  MCP server through it, since every save writes them again from the program.
  The canvas is the editor of the topology file, which the MCP tools also
  change, and so can anyone by hand outside the web UI. The generated script has
  the name of the saved program, which the backend reads from the topology file:
  when the user renames the program and has not saved it yet, the script of the
  old name is still protected.

**The files of the program during a run.** While a run or a validation of the
program is in progress, the backend refuses to write, delete, move or upload
over a file that the topology file names (the code of a process, its script, its
tasks file, the files of its methods), or a directory that holds one, with the
guard of a save (see "Saving a program"). The engine runs the code in another
language than Bash, and the script of an external alias, from its file when it
starts each task, so a change would leave the tasks of one run on two versions
of the program. Bash code and the code of a node are embedded in the generated
script, which no save writes during the run; their files are refused too, so
that one rule covers every file of the program. Every other file can be changed,
since preparing the data of the next run while one goes on is ordinary work. Two
changes are not seen: one made with an editor outside the web UI, and one of a
file that the code of a process uses and the topology file does not name, such
as a Python module that the code imports. With a topology file that cannot be
read, the backend does not know the files of the program, and refuses none.

The panel also follows what someone else, such as an agent through the MCP
server, writes into the home directory, by the file version of a file: its
modification time and its size, which the backend reads without reading the file
(`read_file_version` of `api/routers/program_files.py`), and which any write
that changes the file changes. The panel shows one file at a time, the one
selected in its tree, and follows the file version of that file only. While the
panel is open and the page is visible, it reads the tree again every few
seconds, and the file version of the file it shows (`/version`, which reads no
content); when the version changed, a buffer that holds no edit since the file
was read is read again in place, and a buffer with such edits shows a banner
above the file that offers to load the file, losing them, or to save the buffer
over it (only to load it, when the file was deleted). Its saves name the version
they read (`expectedVersion` of `/write-content`), and a file that holds another
version is refused with a conflict, which
`frontend/src/api/fileVersionConflict.ts` tells from the other refusals, and the
same banner, so that the editor never overwrites what someone else wrote since
it read the file unless the user chooses to. The version is compared just before
the write, with no lock, and a write that keeps both the size and the
modification time of a file goes unseen. "Add test", the MCP server and an
upload, which overwrites a user file of the same name, name no version. This
rule is the panel's; the program as a whole is guarded by the digest (see "The
digest of the artifact").

## The output directory

The output directory holds what a run writes, and has three owners (see "The
output directory" in `doc/design_doc_engine.md`, which lists the files):

| Owner | What it writes there |
|---|---|
| the engine | its own files at the top: `__exec__/` with the files of each process, `__fifos__/` with the FIFOs, its lock and its state files |
| the processes | their results: the process output directory of each process, named after it, and the shared directories |
| the web UI | the run log of a general program; a resident program has files of its own and its own reset (see "The directories of a resident program") |

The web UI reads the rest (see "Execution and observation") and changes the
output directory in one way only: "Reset output directory" deletes everything
inside it, and keeps the directory itself.

**A leading `~`.** The backend expands a leading `~` of the output directory
of every request, and of the output directory that the local state holds,
before anything uses the path. The tools of the engine get the path as an
argument, with no shell to expand it, so the run, the files that the backend
reads and the reset all name the same directory. A save that writes the local
state writes the path expanded, and a program loaded again shows the path
expanded.

**What the reset leaves alone.** The reset does nothing, rather than fail, when
the output directory:

- is blank, which would otherwise resolve to the current directory of the
  server;
- does not exist, or is not a directory;
- is the home of the user, or holds it, as the root of the file system does;
- is the program's home directory, or holds it.

Inside the output directory, the reset removes a symbolic link as itself and
never follows it.

**When the reset is refused.** While there is a run in progress, whose
processes may still use the files:

- the frontend disables the reset;
- the backend refuses it with the guard of a save (see "Saving a program"),
  asked of the output directory of the program only, since the reset writes
  no script.

**Changing the output directory.** The frontend refuses to change the output
directory while there is a run in progress, and the backend refuses to save the
change (see "Saving a program"): the status, the stop and the inspection actions
all name the output directory, so a change would leave the run out of reach of
the web UI.

## The doors and the regeneration tool

Every door writes the artifact, and nothing else reads the generated script
but the engine:

- The editor loads and saves as above.
- The MCP server operates on the program model through the backend, for an
  agent such as Claude Code, which the plugin of DeBasher tells how to use
  it: an agent edits a process file as a file, or through `update_process`,
  which writes the same file, and edits the topology through the tools,
  which keep the canvas in step, or by hand, which the digest catches.
- The SDK writes `program.yaml` and refers to the process files, the tasks
  files and the method files where they are, instead of embedding their text,
  copying them only when it writes the program into another directory (see
  "Writing the program" in `doc/design_doc_sdk.md`).
- Import reads a module and gives the editor the program model; the first
  save writes the artifact: the verbatim code of each process into its file,
  the code of a recognized options handler into the tasks file, each method
  into its file, or into `conda_envs` and `docker_imgs` when import recovered
  them as data, the file of an external alias copied. Nothing is lost that
  import does not lose (see "What the round trip preserves"); a process of
  another language held in a heredoc comes back as a file that the module
  refers to, with the same behavior and another shape of the module, and
  import stays a fixed point.

`debasher_build`, the tool of the SDK, regenerates the script from the
artifact, so that the artifact is usable without the editor, in a repository
and in a pipeline, and a program deleted down to its artifact is built again
identically:

- Given the Python file of the SDK that describes a program (a Python
  description, in `doc/design_doc_sdk.md`), it writes the artifact and then the
  script, into the directory of that file or the one that `-o` names.
- Given a topology file, a home directory, or nothing in a home directory, it
  writes the generated script again from the artifact there: the step that a
  program kept in a repository needs after its artifact changed outside the
  editor (a clone, a pull, a process file edited by hand), and the one that a
  pipeline runs to get the script without the editor. It does so by loading the
  program and saving it back, the path that a save from the editor takes, so
  that the script is the one the editor would write. The artifact stays as it
  was, but for its form: a topology file, or a file it names, not in the form
  the backend writes (a file that does not end with one newline, a path written
  `./post.sh`) is written again in that form, an empty process file or method
  file is dropped from the topology, and a home directory that holds the program
  metadata gets its artifact, as at the first save from the editor.
- It refuses any other target, with an error that names the accepted ones.
- It refuses a home directory that holds the Python description of its program
  (`<name>.py`, not a file of its artifact), since a build from the artifact
  would ignore a change to the description, and `-o` with anything but a
  Python description.
- It refuses what script generation refuses, with the same message. It does not
  ask whether a run is in progress, nor whether the home directory is the output
  directory or lies inside it (see "Saving a program"): both are left to the
  user, as with the SDK.

## Example programs built with the web UI

DeBasher installs a set of example programs built with the web UI, which a
user loads to see how a feature works or starts a program of their own from:
`data/webui_programs/` in the repository, installed under the data directory
of the package. Each is a home directory with its artifact and its generated
script. They are loaded, never imported, and so keep everything the program
model holds. None of them has a local state or an import directory,
since a path of the machine they were built on means nothing on another. An
installed one is usually not writable, so the user saves it into a home
directory of their own before changing it.

An example program may run another one: the launcher node of
`webui_batch_launcher` names `webui_batch_greet` by a path relative to its own
home directory, `../webui_batch_greet/webui_batch_greet.sh`, a path that
resolves both where the two are installed, side by side, and for a user who
saves them side by side too; a user who saves them apart edits that path.

`test/api/test_webui_programs.py` checks that each of them loads from where it
is and that its generated script is the one that script generation writes from
its artifact, and `make installcheck` runs the generated script of all of them
but three. A general program is run to its end. A resident program, which does
not end on its own, is launched, fed through its external input or the directory
it watches (`webui_readfish` through both) until its output read outside the
program carries the expected message, and stopped with `debasher_stop_resident`,
after which every node has to be finished.

The other three are run in another way: `webui_read_lengths` as the batch run of
`webui_readfish`, and `webui_skip_py` and `webui_conda_envs` through the
examples of the SDK that reproduce them, `sdk_skip_py` and `sdk_conda_envs`. The
tests of the SDK write each of these examples under the name of the program it
reproduces, and check that the generated script is the same (see "The examples"
in `doc/design_doc_sdk.md`). The checks that need conda (`webui_readfish`, and
so `webui_read_lengths`, `webui_conda_example` and `sdk_conda_envs`) are skipped
where conda is not usable, and those of the SDK where its Python dependencies
are missing.

# Execution and observation

The web UI runs a program, follows it and inspects it only through the
engine's tools and files on the output directory, and keeps no record of its
own (see "The backend keeps no state"). This section says how a general program
is launched, followed, inspected and stopped; what changes for a resident
program is in the sections from "Launching a resident program" to "The FIFOs of
a live program".

## Launching a run

"Run program" needs a home directory and an output directory. The frontend first
asks for the state of the output directory, and refuses the launch during a run
in progress. The backend (`/run`) then takes three steps:

1. It checks that nothing runs, with the guard of a save, and saves the program
   (see "Saving a program").
2. It builds the command (below).
3. It launches the run, as the scheduler requires (below).

**The command** holds, in this order:

| Part | Where it comes from |
|---|---|
| `--pfile`, `--outdir` | the generated script and the output directory |
| `--sched`, `--builtinsched-cpus`, `--builtinsched-mem`, `--dflt-nodes`, `--dflt-throttle`, `--rerun-outdated-procs`, `--conda-support`, `--docker-support` | `executionOptions`; but for `--sched`, only those that are set |
| `--validate` or `--check-proc-opts` | an action that only checks the program, or the validation before a run |
| the program options | each label followed by its value, or alone for a flag; an option whose value is empty is left out |

`--wait` is never given: with the built-in scheduler it changes nothing, and
with Slurm it would keep `debasher_exec` alive for the whole run, only to wait.
The command runs with `DEBASHER_MOD_DIR` taken from the `envVars` of the
program (empty when `envVars` holds none), never from the environment of the
server.

**The launch.** `debasher_exec` runs in a session of its own, with its output in
the run log (see "A run that outlives the tab"). Whether `/run` waits for it
depends on how long it lives:

| Scheduler | `debasher_exec` ends | `/run` |
|---|---|---|
| built-in | with the run, whose scheduler it is | validates the program with `debasher_exec --validate` and waits for it; then starts the run detached and answers at once |
| Slurm | once it has submitted a job for each process, with its dependencies | waits for it |

When the command that `/run` waits for fails, `/run` answers with its exit code
and what it printed, and the frontend shows them. So a program that the engine
refuses is reported at once, with either scheduler. Without the validation, a
program refused under the built-in scheduler would leave the output directory as
it was, which the run phase would take for the end of a run.

- **What the validation costs.** With conda or docker support in the execution
  options, it prepares the conda environments and the docker images of the
  program, so the request may last as long as that takes. It writes into the run
  log too, which the run then overwrites.
- **What the validation cannot see.** A first round of the scheduler that can
  choose no task comes after `debasher_exec` has reset the completion markers
  of the processes it runs again, and so shows in the run phase as
  `unfinished`, and in the run log.

Beyond a failed launch, nothing in the web UI shows the run log, which is there
for diagnosis by hand. The indicator of a run that the tab launched with the
built-in scheduler, and that did not finish, names the path of the run log (see
"Following a run").

**Checking without running.** "Validate program" and "Check program options"
save the program as a launch does, run to the end within the request, and show
what the engine prints:

| Action | Command | What it checks |
|---|---|---|
| "Validate program" | `debasher_exec --validate` | everything that a run does before it launches its processes; with the built-in scheduler, also the CPUs and memory of each process against the budget of the scheduler |
| "Check program options" | `debasher_exec --check-proc-opts` | the options of each process |

Both run in the session of the server and write into a pipe, so they end with
the backend, unlike what launches or stops a run (see "A run that outlives the
tab").

## Following a run

The frontend reads `debasher_status` on the output directory whenever the
program has an output directory, whoever launched the run: the first reading at
once, and each later reading five seconds after the previous reading is
answered, so that a slow reading never overlaps the next reading. Polling is
deliberate: the backend has nothing that could push a change, and the engine
records state in files. "Get program status" shows what `debasher_status` prints
at that moment. A reading that fails, as when the backend restarts, changes
nothing: the tab keeps what it showed until a reading is answered. A change of
the output directory, or of `DEBASHER_MOD_DIR`, clears what the tab showed and
starts the readings again, and a late answer to a reading of the previous output
directory is dropped: the colors of the canvas and the run phase only ever come
from the output directory of the program.

A reading holds three things, each used by its own part of the tab. The first
two overlap: a run in progress is, most of the time, a process `IN-PROGRESS`.

| What the reading holds | Where it comes from | Who uses it |
|---|---|---|
| the process statuses | the line of each process, `PROCESS: <name> ; STATUS: <status>` | the colors of the canvas nodes |
| whether a run is in progress | the exit code of `debasher_status`: 2 for a process in progress, or for a `debasher_exec` that holds the lock for a run | the guards of the frontend, and the run phase |
| the output of `debasher_status` | what it prints | the indicator, with `unfinished` of a run that the tab did not stop |

- The canvas colors each canvas node by the status of its process:
  `FINISHED`, `IN-PROGRESS`, `UNFINISHED`, `UNFINISHED_BUT_RUNNABLE` or
  `TO-DO`, and no color when there is nothing to report.
- A run is in progress from before any process is in progress, while
  `debasher_exec` prepares the run and every process may still show its status
  from the run before, or `TO-DO`. It is not while a `debasher_exec` only
  validates the program. The guards of the frontend (on a save, a launch, a
  stop, a reset of the output directory or a change of it) read this and not the
  run phase, so they also hold for a run launched from another tab or from the
  command line.

**The run phase** (whether the run is being launched, runs, is being stopped,
or how it ended) is derived from the readings and from the requests of the tab
not answered yet. A request not answered yet decides the phase, whatever the
readings say:

| Run phase | When |
|---|---|
| `idle` | no run is in progress, and no process has a status to report: the output directory holds no run, or `debasher_status` could not read it |
| `launching` | a request of the tab to launch the program has not been answered; then, if the run started, until the first reading that reports a run in progress, or two readings that do not, when the run ended or failed at once |
| `running` | the reading reports a run in progress |
| `stopping` | a request of the tab to stop the program has not been answered |
| `finished` | no run is in progress, and every process has finished |
| `unfinished` | no run is in progress and not every process has finished, in two readings in a row |

**Quiet readings.** A reading that does not report a run in progress is quiet.
The phase waits for two of them at the end of `launching` and for
`unfinished`, and for one otherwise, as for `finished` and after a stop of the
tab:

- **The end of `launching`.** With the built-in scheduler, `/run` answers once
  `debasher_exec` is started, and a reading answered before `debasher_exec`
  takes the lock (a few tens of milliseconds) is quiet. After an earlier run it
  shows the statuses of that run, so a single reading would end the launch with
  a false `unfinished` after a run that failed, or a false `finished` after one
  that ended well; with no earlier run it would give `idle` and take the
  indicator away.
- **`unfinished`.** Under Slurm, `debasher_status` takes a job for ended when
  `squeue -j` fails, and `squeue -j` fails both for a job that ended and for a
  controller that does not answer. A moment of a stalled controller would then
  look like the end of the run; the second quiet reading keeps that moment from
  ending the phase. Such a false end always shows a process that did not
  finish, so `finished` needs a single reading.
- **After a stop of the tab.** Once "Stop program" of this tab has been
  answered, `debasher_stop` has stopped `debasher_exec` and every process, so
  the first quiet reading is the end of the run.

**What the tab shows.** An indicator on the canvas shows the run phase:

- `launching`, `running` and `stopping` always;
- `finished` and `unfinished` only when the tab saw the run end, going there
  from `launching` or `running`, so that a program opened with the results of an
  old run shows no indicator; `unfinished` comes with the output of the last
  reading, to show why the run did not finish, unless "Stop program" of the tab
  ended the run (see "Stopping"). When the tab launched the run with the
  built-in scheduler, the indicator also names the path of the run log, which
  holds what `debasher_status` does not say, such as a first round that could
  choose no task.

A run that ended before the tab saw it, such as the run of a program just
opened, shows only the colors of the canvas nodes; "Get program status" gives
the output of `debasher_status`.

The "Hide" button of the indicator hides it until the run phase changes, and
stops nothing: the next phase shows again, even one hidden before. While the run
phase is `launching` or `stopping`, the Run menu offers no other action that
acts on the program.

## Inspecting a process

The context menu of a canvas node shows what its process did in the run in the
output directory, during the run or after it, mostly to find out why a process
failed. What it shows of a task comes from the files that the engine leaves for
each process in its directory under `__exec__` (see "The output directory" in
`doc/design_doc_engine.md`):

| File | What it holds |
|---|---|
| `<process>.stdout` | the standard output of the process |
| `<process>.sched_out` | under the built-in scheduler, the log of its task: its standard error and the messages of the engine; under Slurm the log is the file that Slurm writes |
| `<process>.opts` | the options that it was given, one per line |

A process with more than one task, which a process in `array`, `generator` or
`manual` mode can be, has one set of these files per task, named
`<process>_<index>.stdout` and so on; a process with a single task, whatever its
mode, has no index in their names. Two actions read elsewhere: "Watch FIFO"
reads the mirror log, and a value of "Show inputs and outputs" opens the file or
directory that it names.

**The actions.** Each of these actions reads one task:

| Action | What it shows | Where it comes from |
|---|---|---|
| "Show options" | the options that the task was given | the `.opts` file |
| "Show stdout" | the standard output of the task | `debasher_get_stdout` |
| "Show scheduler output" | the log of the task | `debasher_get_sched_out` |
| "Show inputs and outputs" | the value of each option, as the engine resolved it | the `.opts` file, parsed |
| "Watch FIFO" | what the task writes into a FIFO (see "FIFOs") | the mirror log |

**Choosing the task.** The backend lists the task indices from the names of the
files in the directory of the process, which stays cheap for thousands of
tasks. With more than one index the user picks one, from the indices or by
typing it; past 60 indices only the first and the last ten are offered to
pick. With one index, or none for a process that ran as a single task or has
not run, the action goes ahead with no choice.

**Inputs and outputs.** The dialog lists the inputs and the outputs of the
process apart, each with its value:

- **The value shown.** It is the value that the engine resolved, from the
  `.opts` file: for a FIFO, a shared directory, a process output directory or
  a value descriptor, the path that the engine chose, not the `value` of the
  model. The `value` of the model is shown only for an option that the `.opts`
  file does not hold: every option before the process has run, and later an
  option that the task was not given. A fanout family shown one index at a
  time has no such fallback.
- **Which options.** All of them but the specifications of the process and its
  task shaping options, which are not options of a task. A fanout family of a
  process in `standard` mode shows one option for each index, up to ten, and
  one index at a time past ten. Its count is the value of its count source, as
  resolved or, before a run, as in the model; a family without a count source
  counts the options of the family that the task was given. While the count is
  unknown, as before a run for a family without a count source, the family
  shows as one option.
- **What can be opened.** A value that names a file or a directory can be
  opened, anywhere the server's user can read: an option whose data type is
  `file` or `dir`, and one whose data arrives through a value descriptor, a
  shared directory or a process output directory. A file shows its content,
  unless it looks binary, and a directory its listing. A value descriptor is
  a file, whatever the data type of the value it holds. A FIFO is never
  opened, whether the option defines it or is an input connected to it, since
  reading it would take its data from its reader; the backend, asked for a path
  that is not a regular file or a directory, answers that there is nothing to
  show. A path that the server cannot read, a directory included, is answered
  with its error.

**Limits.**

- **Long outputs.** The output of a tool ("Show stdout", "Show scheduler
  output", "Watch FIFO", the error of "Inspect node", the answer of a launch
  that the backend waits for, of a stop, a restart or a relaunch, the report of
  the tests) shows its last 10,000 lines, where the error of a process and the
  newest lines of a FIFO are. The `.opts` file of "Show options", a file opened
  and a listing show their first 10,000 lines. A warning comes first when lines
  were left out. The answers of a validation and of `debasher_status` are not
  cut.
- **The names of the engine's files.** The `.opts` files and the task indices
  are read directly, not through a tool, and the FIFOs of "Watch FIFO" and "Talk
  to FIFOs" are found through the `.opts` files. The backend follows the names
  that the engine gives to these files in the output directory
  (`<process>.opts`, `<process>_<index>.opts`), and would have to change with
  them. The backend also reads each line of an `.opts` file as Bash reads the
  words that `printf '%q'` writes, a word quoted as `$'...'` included (a value
  with a control character or, in the C locale, a letter that is not ASCII), and
  would have to change with the way the engine quotes that file. For a resident
  program the backend reads the last line of `command_line.sh` the same way, and
  tells a program option from an option of `debasher_exec` by a list of the
  options of `debasher_exec` (`DEBASHER_EXEC_OPTIONS` in
  `api/launch_record.py`), which has to change with its parser; a test checks
  the list against `debasher_exec.sh`.

## FIFOs

**Watch FIFO** shows what a process writes into a FIFO defined with
`--mirror`. It reads the mirror log with `debasher_get_fifo_mirror` every two
seconds while the page is visible, and so never takes anything from the FIFO's
real reader. Nothing is lost while the page is hidden, since each reading brings
the whole mirror log. For a process that runs as several tasks, it asks which
task, as the other actions of the context menu do.

**Talk to FIFOs** lets a person act as the other end of the unconnected FIFOs of
a running program. The user picks an input to write into and an output to read
from, and the two are paired: for each line written, one line is read, and the
next one is written only then. A FIFO of a process that runs as several tasks
is offered once for each task that has started when the dialog opens, since
each task gives the FIFO a name of its own; the dialog is opened again to see
the tasks that started later.

- **What is offered.** The dialog is offered only while there is a run in
  progress, and only for unconnected FIFOs that are not part of a fanout family,
  since reading a FIFO that another process also reads would steal its data. A
  second reader from outside the program, such as another tab, is not kept
  apart: the two readers compete for the lines. The backend refuses too a FIFO
  connected inside the program, a path that is not a FIFO, and a resident
  program, whose FIFOs have endpoints of their own (see "The FIFOs of a live
  program").
- **Which program decides.** The user may go on editing the program during a
  run, and may remove a connection that the run still uses. So the dialog and
  the backend judge the connections of the program that runs, not of the one in
  the tab: the saved one, since every launch saves the program first and no save
  goes through during a run. The dialog takes the program that the tab last
  loaded or saved (`programOfRun` of the store), and the backend loads the one
  in the home directory (`_get_program_of_run` of `api/routers/execution.py`).
  So do the other actions on a run that depend on the program: those of the
  context menu of a process, "Show node state", "Take snapshot", and what the
  Run menu says that a stop or a kill loses. Two limits: a program never saved
  has only the version of the tab, as when the user follows a run launched from
  the command line; and a topology file edited by hand during the run is no
  longer what runs. When the saved program cannot be read, the backend goes by
  the program of the request.
- **Finding the FIFO.** "Watch FIFO" and "Talk to FIFOs" name a FIFO by its
  process, the label of its option and the task; the dialog that talks to a
  resident program, and the MCP tools that do, name it by its process and the
  label only. The backend takes the path of the FIFO from the `.opts` file of
  that task, which holds the value that the task gave the option: the value in
  the program model may be an expression that only the task expands, such as
  the name of a FIFO of an array, which differs by task. "Watch FIFO" passes
  the name of the FIFO under the directory of its process to
  `debasher_get_fifo_mirror`, with no task index, since that name already tells
  the tasks apart. The backend answers with an error that names the cause when
  no task is named for a process that runs as several, and when no `.opts` file
  of the task holds the option.
- **Bounded waits.** Opening a FIFO blocks until the other end is open, so the
  backend bounds each attempt to eight seconds. A write that times out means
  that no process is reading. A read that times out only means that nothing has
  been written yet, and the frontend tries again.
- **One open for each line.** Each line written opens the FIFO and closes it,
  and so does each line read. The process at the other end has to open its
  FIFO again for each line, as the process `echo_fifo` of
  `data/programs/debasher_echo_fifo.sh` does with
  `while IFS= read -r line < "${inf}"`. A process that reads its input in one
  loop gets the end of the file once the first line has been written, and ends;
  the next write then times out with an error that says so. A conversation that
  needs the FIFOs open between two lines is one with a resident program (see
  "The FIFOs of a live program").
- **A dialog closed during a read.** Closing the dialog aborts the pending
  request of the browser, but the read of the backend goes on until its bound:
  a line that arrives meanwhile is taken from the FIFO and shown to nobody.

## Stopping

Two actions stop a run or a part of it, both with `debasher_stop` on the output
directory:

| Action | Where | Command | What it stops |
|---|---|---|---|
| "Stop program" | Run menu | `debasher_stop` | the `debasher_exec` of the run, if it still runs, so that it launches nothing more, and then every process |
| "Stop process" | context menu of a canvas node | `debasher_stop -p` | every task of that process; the rest of the run goes on |

Both are offered only while a run is in progress, and run in a session of their
own, with their output in a temporary file (see "A run that outlives the tab").
The frontend shows what they print, with their exit code when it is not 0. The
run phase is `stopping` until "Stop program" is answered. The end of the run
that follows, unless a reading first reports the run in progress again, counts
as stopped by the tab: the indicator says "Program stopped." in place of how
the run ended, without the output of `debasher_status`, which would only list
what was stopped.

## A run that outlives the tab

A run of a general program may last days, and a resident program is meant to
live until it is stopped. A run lives in its output directory (see "Where the
state lives"), and once it is launched it depends on neither the tab nor the
backend. This section says what happens to it when either of them goes away
and comes back.

**The tab.** Nothing that happens to a tab stops a run: closing or reloading it,
leaving the editor, or hiding the indicator of the run. Only "Stop program"
stops it, and "Stop process" one of its processes, besides the actions that stop
a resident program (see "Stopping a resident program").

The editor can be left in two ways, and only one of them can say that the run
goes on:

- **Closing or reloading the tab** of the browser ends the page. The only
  warning a page can give then is that of the browser, with a generic text that
  the page cannot change: it could not say that the run goes on, and would come
  at every close. The tab asks nothing about the run (what it does ask about is
  in "Screens and the store").
- **Leaving the editor**, with "Close" in its toolbar, keeps the tab and goes
  back to the home screen, which then shows a short message while there is a
  run in progress: where the run goes on, and that it is followed or stopped by
  loading its program again. The message blocks nothing, and it is the only
  moment at which the web UI can say where the run lives.

After either of them:

- **Finding the run again** means loading its program from its home directory.
  The local state there (or the program metadata, for a program still saved as
  one) names the output directory, whose process statuses give the run phase.
- **A request still pending**, to launch or to stop a run, goes on in the
  backend to its end. The tab loses the answer, and whichever tab opens the
  program next sees the result in the process statuses.

**The backend.** What launches or stops a run must not die with the backend, nor
in the middle of what it was doing. Two rules ensure it:

| Rule | What would happen without it |
|---|---|
| The tool runs in a session of its own. | It would belong to the session of the server, and a signal that stops the server, from its terminal for example, would reach it. A `debasher_exec` of the built-in scheduler killed that way would never launch the processes that were still waiting. |
| The tool writes into a file, never into a pipe. | A tool whose output goes into a pipe read by the backend dies of `SIGPIPE` at its next line once the backend is gone. |

`debasher_exec` writes into the run log, and `debasher_stop` into a temporary
file of its own, since two tabs may run it at the same time; the backend reads
that file when the tool ends, and deletes it. With the built-in scheduler,
whatever the run launches inherits the session of `debasher_exec`, away from the
server; with Slurm, the jobs run in Slurm. The tools of a resident program
follow the same rules (see "A program that outlives the tab").

A tool whose request the backend does not finish, because it went away in the
middle, still reaches its end:

- A stop ends with the run stopped. Its temporary file stays in the temporary
  directory of the system, with no other effect.
- A launch with Slurm goes on.
- A launch with the built-in scheduler goes on if the run had started. If the
  backend went away during the validation, the validation ends and the run is
  not started.

When the backend comes back there is nothing to recover: the next reading of the
process statuses shows the run as it is.

**What is not guaranteed.**

- **A restart of the machine.** Every process of a run of the built-in scheduler
  dies with it, `debasher_exec` included, and nothing launches the run again
  when the machine starts. A run in Slurm follows the rules of Slurm.
- **Stopping the container or the service of the backend.** A container, such as
  that of the Docker image, ends every process inside it when it is stopped, and
  so does a service of the operating system in which the backend runs. The runs
  of the built-in scheduler, and the resident programs, live there, so they end
  too, as in a restart of the machine.
- **Being told that a run ended.** A run that ends while no tab follows it is
  reported to no one; the next tab that opens its program sees it in the process
  statuses.
- **A list of the runs in progress.** The home screen cannot show one, since the
  backend does not know which output directories exist.

# Frontend state and the canvas

The frontend keeps the program being edited in a store, and every change goes
through an operation of the store; the canvas draws the program from the store
and changes it through those operations too, the positions that the user drags
included. This section says how the store holds and changes the program
("Screens and the store"), how the program becomes what the canvas draws ("From
the store to the canvas"), how an edge can be drawn as a stub at each end
instead of a line ("Label edges"), how the canvas keeps its own list of canvas
nodes in step with the store ("Keeping the canvas in step with the store"), and
what the Help menu offers ("The Help menu"). What changes on the canvas of a
resident program is in "The canvas of a resident program".

## Screens and the store

The frontend has two screens: the home screen, which creates, loads or imports a
program, and the editor. Opening a program in the editor creates a store with it
(`ProgramProvider` in `store/ProgramContext.tsx`); leaving the editor discards
the store, which stops nothing (see "A run that outlives the tab"). The store
holds:

- the program, and the program as it was last loaded or saved, by which what
  acts on a run goes (see "Which program decides" in "FIFOs");
- the selected process;
- what follows the run, kept apart from the edits, in `store/useProgramRun.ts`:
  the polling of the process statuses, the run phase derived from them, and the
  last output of `debasher_status`, whether a run is in progress, and the
  requests to launch, stop or kill the run, to validate the program, check its
  options or run its tests, and to reset the output directory or the program
  state.

A dialog edits a draft of its own and hands it to the store only when the user
accepts it.

**Operations and edits.** Every change to the program goes through an operation
of the store (`addProcess`, `connect`, `updateOption`, ...). Each operation is
one or more edits, plain data (`EditOp`) with everything they need, the ids of
what they add included, applied by the plain functions of the program model in
`models/programEdits.ts`. Each function takes a program and returns the edited
one without changing its input, and depends on nothing outside the model,
neither React nor the browser. The same holds for every file of
`frontend/src/models/` but the tests (see "One code for the editor and the
agent"). What the store adds around them needs the tab: asking the user before a
group is dissolved, generating the ids, and keeping the result as the program of
the tab. Code outside the store that edits a program reuses these functions, and
so obeys the same rules as the editor. A list of edits can be built in one
place, shown, and applied in another as one change (`applyEdits`).

**Normalization.** Every operation passes its result through `normalizeProgram`
(`applyEdits` does it once at the end), so the rules of "Connections" hold after
every change, not only when the program is saved. The edges are the one source
of truth about what is connected, and the normalization derives again from them
everything that depends on a connection, in this order:

1. it drops the edges that no longer join an output to an input (one whose
   process or option is gone, or whose option changed direction with its
   label), and clears the connection sentinel of each option, but one on
   `shared_dir`, that the dropped edges reached and that no other edge
   reaches;
2. it draws the edges into each input alike: as label edges when one of them
   is a label edge (see "Label edges");
3. it puts every connected input on the option channel that its connection
   gives it;
4. it sets the connection sentinel of every connected input;
5. it sets the data type that a connection fixes, and the one that an option
   channel fixes, on a connected option or not (see "Data type and option
   channel").

Besides, it repairs a program saved before a field existed, or edited by hand:
a missing durability mode gets its default, `durable`, and a blank scheduler
the default scheduler.

Removing an edge, or a process or an option with the edges that leave it or
reach it, clears the connection sentinel of each input that those edges reached
and that no other edge reaches (`dropEdges`); a `shared_dir` input keeps the
name of its directory. A sentinel is cleared only when its edge goes, never
recognized by its form: a value between brackets, such as `[1,2]`, in an input
that no edge reaches is a valid Bash word, and stays.

**Groups.** An operation that would change a process or a sequential process of
a group first asks the user, and dissolves the whole group if the user agrees;
if not, the program is left as it was (see "Groups"). `findGroupsTouchedBy`
tells which groups a list of edits touches, and `dissolveGroups` dissolves them
before the list is applied. One action of the user asks once, for all the
groups it touches: deleting a selection on the canvas removes its processes and
edges in one operation, asked before the canvas drops anything, so a declined
deletion leaves them drawn; renaming a process along with the definition that a
loaded module provides for the new name is one operation too. Every operation
applies to the latest program, not to the one of the last render, so the
operations of one event build on each other, and once the first has dissolved a
group the next ones do not ask again.

**Checking a list of edits.** `validateEdits` (`models/editValidation.ts`)
checks a list of edits for code that builds them without the dialogs and the
canvas. Each edit is checked against the program that the edits before it
leave; an edit refused is left out, and the next ones are checked without it.
It refuses:

| What is refused | Checked by |
|---|---|
| a name of a process or a sequential process, a label of an option, a second Supervisor, a list of sequential processes that their dialog would refuse (see "Sequential processes in the editor") | the same functions as the dialogs |
| a connection | `isValidEdge` (`models/connections.ts`), as the canvas while an edge is drawn, plus a flag as the source and, in a resident program, an input on another option channel than `none` or an input that the class of its node reads by name; `validateEdits` gives the reason of each refusal |
| fields of an option that make no sense together; a data type, option channel or shared directory of a connected input other than those that its option channel or its connection fix | functions of `validateEdits` alone, since the dialogs do not offer these combinations |
| a `manual` options handler in Python, Conda environments or Docker images given both as data and as a body, a durability mode on a general program, sequential processes in a resident program | functions of `validateEdits` alone, ahead of script generation, which refuses them too |
| given to the `Supervisor`: an option, an options handler mode other than `standard`, or code of its own | functions of `validateEdits` alone; script generation refuses the options and the mode too, and ignores the code |
| an id that an edit refers to and does not exist, or that it adds and is taken | functions of `validateEdits` alone, since the dialogs make the ids themselves |
| `cpus` or `mem` of a process or a sequential process, or `max_concurrent_runs` of a node, that is not a positive whole number; a limit or a timeout of a node that is not a positive number | `findSpecsNumberProblem` (`models/process.ts`), which `findSeqProcessesProblem` (`models/seqProcess.ts`) calls too; the dialog of the specifications of a process checks the text typed |

Whether the engine accepts the name of a process is left to the backend, and
what "Add program" brings is checked before its edit is built
(`findMergeRefusal`). The editor, `validateEdits` and script generation compare
the names of processes and sequential processes without regard to case (see
"Processes and options").

**Unsaved changes.** The store keeps no history, so there is no undo. The
program holds unsaved changes when it differs from the program as it was last
loaded or saved in anything but the digest and the home directory
(`hasUnsavedChanges` in `models/externalChanges.ts`). The comparison ignores the
order of the keys of an object and leaves out a field that holds `undefined`,
since a saved program cannot hold one. A save writes the latest program, as the
operations read it, and what it keeps as saved is the program it wrote, not the
one the tab holds when the save is answered, since the user may have kept
editing meanwhile. Leaving the editor with "Close", or closing or reloading the
tab of the browser, asks first when the program holds unsaved changes or has a
session of Claude Code in the page, which leaving the editor ends (see "The
terminal panel").

## From the store to the canvas

The canvas draws the program as a graph: a canvas node for each process, and
an edge for each connection between two options. The program model knows
nothing of the library that draws the canvas (React Flow); an adapter,
`adapters/reactFlowAdapter.ts`, turns the program into what the library draws.
This section says what that is, what a canvas node shows, what is saved of the
canvas, and where a process goes when nobody chose its position.

**Handles.** Each process becomes a canvas node, with the process's id and
position, and a handle for each option, with the option's id: the inputs along
the top and the outputs along the bottom, except the pair of handles that the
canvas moves to keep a short edge between two processes that answer each other
(see "Connections").

**Edges.** Each edge becomes a canvas edge between two handles, drawn in the
first of five ways that applies; an edge from a FIFO is dashed.

| Drawing | When |
|---|---|
| label edge (see "Label edges") | the edge says so, whatever its route would be |
| fanout edge: a wedge, narrow at the end of the fanout family | one end is a fanout family; it follows the route of a back edge when it goes back up |
| self-loop, around the right side of its own process, clear of its box (see "The canvas of a resident program") | source and target are the same process |
| back edge, along a lane to the right of every process | the target sits at or above the source, unless the canvas moved their handles to face each other (see "Connections") |
| plain edge | otherwise |

The lane of the back edges sits a fixed margin to the right of the left edge of
the process placed farthest right, since the program model holds the position of
a canvas node but not its width; a canvas node with many options may reach past
the lane, and a back edge then crosses that node.

**Canvas nodes.** A canvas node shows:

- the process's name and options;
- its options handler mode: a double border for `array` and `generator`, a
  dashed one for `manual`;
- its group: a border color derived from the `groupId`, and a badge with the
  module's name; while the canvas node is selected, its border takes the color
  of the selection instead, and the badge, in the color of the group, still
  names the group;
- as its background, the process status.

Some inputs get their value from elsewhere than a connection. Script generation
writes the value of most of them before it looks at any connection (see
"Connections"), and never writes that of a task shaping option. Such an input
has a hollow handle, which takes no connection, and a tag after its label that
says where its value comes from:

| Tag | The input |
|---|---|
| `shaping` | a task shaping option |
| `cmdline` | any other command line option, a flag included |
| `spec` | an option taken from the process specifications |
| `flag` | a flag that the module always gives |

**The legend.** The canvas has a legend, which the user can fold. It says what
each process status means (see "Process status" in `doc/design_doc_engine.md`),
and what the canvas draws to tell processes and edges apart: the borders of a
canvas node, a hollow handle and its tag, an edge from a file or a value and one
from a FIFO, a fanout edge, the route of an edge that goes back up and of a
self-loop, a label edge, and the label of a fanout family. The legend sits in
the top right corner and stops above the minimap in the bottom right one: a
legend taller than the room between them scrolls inside, while the button that
folds it stays in view.

**What is saved.** Of what the canvas shows, only the positions and which edges
are label edges belong to the program model and are saved. The selection, the
part of the canvas in view (fitted to the program when the editor opens),
whether the legend is folded and the colors are not.

**Positions nobody chose.** Two functions of the model
(`models/programLayout.ts`) choose the position of the processes whose position
nobody chose:

- `layoutProcesses` places the processes of an imported program, whose module
  says nothing about positions, in layers by the depth of their connections: a
  process that feeds another is placed above it, so that edges run down the
  canvas, and the processes of one layer are placed side by side, in their order
  in the program. The number of passes is bounded, so a cycle ends with some
  layering rather than none, and a self-loop, which says nothing about the order
  of two processes, is left out. `api/layout.py` holds the same rule for the
  processes to which a topology file gives no position, such as those of a
  program described with the SDK, which the backend places when it loads the
  file: a change of one goes in the other too.
- `findNextFreePosition` gives the place to the right of the rightmost process,
  at the height of the first layer. A process that the user or an agent adds
  goes there, and "Add program" moves there the processes it brings, as a
  block that keeps their layout.

## Label edges

Moving processes and reordering options does not always remove the crossings of
a program's edges: some graphs have no drawing in the plane without one (three
processes that each feed the same three others, for instance). For the edges
that still cross, the canvas can draw a label edge instead of a line, as the net
labels of an electronic schematic do: a short stub at each handle, a ring at its
far end, and a text that names the option at the other end as
`<process> <option>`. The text runs vertically away from the node, so that the
stubs of neighboring handles never overlap however long their texts are; a long
text is cut, and the tooltip of the stub has it whole.

The field `display` of an edge (`ProgramEdge.display`) says how the edge is
drawn: `line`, a line between its two handles (the default for an edge saved
without the field), or `label`, a label edge. The edges that leave one output
may be drawn differently: those that would cross others can be label edges while
the rest stay lines. The edges into one input are always drawn alike, since the
topology file keeps the field per input, as `display: label` (see "The topology
file"). The editor keeps that rule: `setEdgeDisplay` changes, with the edges it
is given, every other edge into the same inputs, and the normalization, after
every edit and at every load, draws the edges into an input as label edges when
one of them is one (a line connected into an input of label edges, a program
edited by hand). So what the canvas shows is what a save and a load give back.

The field `display` is part of the program model and is saved, but it only
changes the drawing: script generation ignores it, and so does every check of
the connections. Changing it does not dissolve a group, since it is no part of
what `add_debasher_program` declares.

**Several label edges at one handle.** One stub per label edge would put the
stubs of an output on top of each other, so an output draws a single source
stub, from the first of its label edges in the program. The stub names the input
when the output has one label edge, and otherwise says how many inputs its label
edges reach (`3 inputs`), with the list of the inputs in the tooltip of the
stub. When several label edges reach one input (a fan-in, see "Connections"),
the input draws one stub for each, side by side.

**Finding the other end.** A label edge draws a faint ghost of the line it
stands for while one of its stubs is under the pointer, while it is selected,
and while its source or its target is the selected process. Hovering the source
stub shared by several label edges shows the ghosts of all of them. A double
click on a stub brings the other end into view, never zooming in: the source
from the target stub, every target from the source stub.

**Selecting a label edge and changing how edges are drawn.** A click on a stub
selects its edge, which the delete key then removes like any other, except the
source stub shared by several label edges, which selects none, so that the
delete key never removes an edge that the user did not pick. The context menu of
an edge (`listEdgeDisplayActions`) offers:

| Entry | When it is offered |
|---|---|
| "Show as line" or "Show as label" | for the edge itself, the other way of drawing it, when it is the only edge into its input |
| "Show the N edges into `<input>` as lines" (or as labels) | for the edge itself, when other edges reach its input (a fan-in): the other way of drawing all of them |
| "Show the N edges of `<output>` as labels" | when the output has more than one edge, and at least one of them is a line |
| "Show the N edges of `<output>` as lines" | when the output has more than one edge, and at least one of them is a label edge |

Opened from a source stub shared by several label edges, which stands for no
single edge, the menu has only the entries for the whole output.

**Connecting by name.** An edge between two processes far apart on the canvas
can be made without drawing it across. For each input that some output can be
connected to, the inspector offers a dialog in which the user types the output
as `<process> <option>`. As the user types, the dialog lists the outputs that
the input can be connected to (`listConnectionCandidates`): those that the rules
of an edge drawn on the canvas allow (see "Connections"), and that are not
connected to the input already. Since the two processes are usually far apart,
the dialog draws the new edge as a label edge unless the user unticks its box
"Draw as a label edge"; an edge drawn on the canvas is a line. Into an input
that other edges reach, the normalization then draws them all alike, as label
edges when one of them is one: a new label edge turns the lines into that input
into label edges, and a new line into an input of label edges becomes one.

## Keeping the canvas in step with the store

The canvas library draws from its own list of canvas nodes, which it updates on
every frame of a drag. The canvas keeps that list and writes each new position
into the store as the drag goes. Refreshing the list on every change of the
store would fight with the drag, so the canvas refreshes it from the store only
in three cases:

| The canvas refreshes its list when | Where each canvas node gets its position |
|---|---|
| the program's structural key changes (`computeCanvasStructuralKey`): for each process its id, name and mode, and for each option its id, label and direction and, for an input, where its value comes from when no connection can give it | from the list: the position that the canvas already draws, ahead of the store while a process is dragged; a process new to the list takes its position from the store |
| the pair of handles that the canvas moves to keep a short edge between two processes that answer each other changes side (see "Connections") | from the list, as above |
| the program was loaded again from its home directory (see "The digest of the artifact") | from the store: the positions that someone else saved, a process moved there included |

`mergeCanvasNodes` (`adapters/reactFlowAdapter.ts`) gives each canvas node its
position on a refresh, as the second column says, and its tests cover each
source of a position. A test of `ProcessNode` checks that a canvas node draws
its process as the store holds it.

A canvas node draws its process as the store holds it, not as the copy in the
list: every canvas node renders again at each change of the store, so whatever
it draws, the group of the process included, is fresh at once. The list matters
for the handles. An edge is drawn from the places of its handles that the canvas
library measures in the page, and the library measures the handles of a canvas
node again only in three cases: when the library receives a canvas node that it
has not measured, which every refresh of the list hands it; when the canvas node
changes size; and when the canvas asks it to, which the canvas never does. The
rule that follows is that whatever changes the handles of a canvas node must
refresh the list: an option added, removed, relabeled or moved and where the
value of an input comes from, through the structural key, and the pair of
handles that changes side, through the second row of the table. Otherwise an
edge would go on reaching the place where a handle was. The process status and
the edges do not go through the list either: each canvas node reads the status
from the store, and the edges are derived again from the store on every change.

## The Help menu

The Help menu, at the right of the toolbar of the editor, before "Close",
offers:

- links to the documentation of DeBasher (its contents and the page on the web
  UI) and to the repository (the source code and its issues);
- "How to cite DeBasher", a dialog with a link to the article that describes
  DeBasher and its reference, as text and as BibTeX, each with a "Copy" that
  behaves as the one of the prompt panel when the browser refuses the clipboard
  (see "The prompt panel");
- "Claude Code", a dialog that gives the command that starts Claude Code on the
  program, where the backend offers that command (see "The command in the Help
  menu"), or opens Claude Code in the terminal panel (see "The terminal
  panel").

The links and the reference are data, in `models/helpLinks.ts`, and the command
and the skills it lists in `models/claudeCommand.ts`. Every link opens in a new
tab of the browser, with no access back to the tab of the editor, so that the
editor stays as it is, with any unsaved changes (see "Screens and the store").

A link to a page of the documentation of DeBasher names a page of
`rtdocs/source` by the name of its source. The tests of the frontend check:

- that the page exists in the repository, where the sources of the
  documentation are present (they are not distributed with the package), so
  that a renamed page breaks a test instead of a link;
- that the reference is the one that `README.md` asks to cite.

The links lead to the published documentation of DeBasher (its latest version),
not to that of the version that serves the web UI, so a link may lead to pages
newer than the installed version (see "Future work").

# Sequential processes in the web UI

A sequential process is a function with a name and a process specification that
the engine never schedules: a task runs it as a step, with `seq_execute` or
`seq_execute_slurm`, which waits for the step to end (see "Sequential processes"
in `doc/design_doc_engine.md`). Giving the code of a step a name and a process
specification lets that code be written in another language, be an alias, or ask
Slurm for its own resources. A program whose processes run sequential processes
keeps them through the web UI: this section describes how a sequential process
enters the program model, how it is generated and imported, and where the editor
shows it. A resident program has no sequential processes (see "The program model
of a resident program").

## Sequential processes in the program model

A program carries its sequential processes in `Program.seqProcesses`, a list of
`SeqProcess`, beside its processes and not inside any of them, since a step can
be run by any process of the program. A sequential process has an `id`, a
`name`, a `description`, its code (`language` and `code`, as a process has
them), its specifications and, when it came with "Add program", a
`groupSource`. It has no options, no options handler, no additional methods and
no position: the engine calls nothing of it but its process function, and it is
not part of the dependency graph that the canvas draws.

Its name follows the rules of a process name, and is unique across the processes
and the sequential processes of the program, whatever the case (see "Processes
and options"). Its specifications are those that the engine accepts on a
sequential process, each optional:

| Kind | Specifications |
|---|---|
| computational | `cpus`, `mem`, `time` |
| additional | `alias`, `externalAlias`, `aliasOptMap`, and `sched`, the scheduler of its steps (`BUILTIN` or `SLURM`, or none, which the engine takes as the built-in scheduler) |

The model has no place for `processdeps` and `force`, which the engine refuses
on a sequential process, and, as for a process, none for `nodes`, `account` and
`partition`. The engine also refuses a list of values in `mem` or `time` of a
sequential process, since a step runs only once
(`debasher::_check_seq_process_specs`). `mem` is a number in the model, so only
`time` can hold a list of values; the editor, `validateEdits` and script
generation refuse such a list. `cpus` and `mem` are positive whole numbers, as
for a process (see "Processes and options").

## Generating and importing a sequential process

A sequential process goes through the two translations between the program model
and a module as a process does. What sets it apart: script generation writes a
sequential process after the processes and declares it with
`debasher::add_debasher_seq_process`, and the module documentation gives each
sequential process a section of its own, which import reads back into the
program model. This section says what script generation, the module
documentation and import do with a sequential process, and how a sequential
process belongs to a group.

**Script generation.** After the functions of the processes, the generated
module holds, for each sequential process in the order of the model, its
`_document` function and its code, written as the code of a process is: a Bash
function as it is, and code in another language as an external alias of its
process file (see "Embedded code and external aliases"). Besides:

- a sequential process with an alias gets no code of its own, the code of the
  function it runs is written as for a process, and the check of "Code that a
  loaded module already provides" applies to it as to a process;
- `<name>_program` has one `debasher::add_debasher_seq_process` for each
  sequential process, after the `debasher::add_debasher_process` lines, with
  its specifications;
- when the module is generated to read its environment variables (see
  "Environment variables of a program"), a sequential process without code gets
  a function that does nothing, like a process;
- saving copies the file of a relative `externalAlias` of a sequential process
  into the home directory, under the same conditions as that of a process (see
  "Saving a program").

Script generation refuses a program in which a sequential process and a process,
or two sequential processes, share a name, whatever the case (see "Processes and
options"). It also refuses a resident program with sequential processes, and a
sequential process with a list of values for its time.

**The module documentation.** `debasher_doc_mod` has the flag
`--show-seq-procs`, which import adds to the flags it always gives. With it,
after the processes, the module documentation has one section for each
sequential process that the `_program` method adds, in the order of their
names, under a heading of its own (`Sequential Process: <name>`), which the
parser of the module documentation tells apart from that of a process, since a
process name has no blank. The section holds what the other flags ask for and a
sequential process has: its description, its implementation (its code and
language, or the target of its alias) and its specifications. The engine finds
the sequential processes in the same `_program` run that gives the processes,
so nothing new has to load.

When the engine reports the code of a process, it adds the functions of the same
file that the process calls (see "What the engine reports"). A sequential
process in Bash is a function of the module, which a process that runs it as a
step calls by name (`seq_execute <name>`), so that function would be added to
the code of the process too, and import would bring it back twice: in the
process and in the sequential process. The engine therefore leaves the
sequential processes out of the functions that it adds, and the code of a
sequential process comes back once, in that sequential process. A sequential
process in another language, or an alias, has a function that the engine
creates, which is not of the file and is never added. A function that a process
runs with `seq_execute` without declaring it as a sequential process is still
added to the code of the process, as any other function it calls.

**Import.** Each section of a sequential process becomes a `SeqProcess`, with
its code replaced by its verbatim source as the code of a process is (see "What
the engine reports"), and the specifications that the model does not hold
dropped. For a sequential process with an external alias, the engine reports the
text of the script that the alias names as the code of the sequential process,
and the language that the extension of the script gives as its language (see
"The process files"); import keeps both. The round trip keeps the sequential
processes, their code and the specifications that the model holds, in both
directions, but not their order: import gives them in the order of their names.
`test/api/test_round_trip.py` imports every module of `data/programs/`,
generates a module from each program model and imports it again, and checks that
the second program model is equal to the first. That check would pass even if
import lost every sequential process, since both program models would then lack
it; so the test also checks that the import of `debasher_cycle_dyn_sched.sh` has
its sequential process. No module of `data/programs/` holds a sequential process
with an external alias, so the test builds such a sequential process, with an
option map (`alias_opt_map`), and checks that the sequential process survives
the round trip.

**Groups.** "Add program" brings the sequential processes of the other program
with its processes, marked with the same `groupSource`, and `groupSize` counts
both. While the group is whole, with every process and sequential process still
present and none edited, its `debasher::add_debasher_program` adds them too, and
changing or removing a sequential process of the group dissolves it, as changing
a process of the group does (see "Groups"). "Add program" refuses a program that
brings a process or a sequential process with a name that the current program
already has, whatever its kind, as `debasher::add_debasher_program` declares
each one under its own name.

## Sequential processes in the editor

A sequential process is not drawn on the canvas, which shows the processes and
their connections, and a sequential process has neither. The toolbar opens a
"Sequential processes" dialog, beside those of the preamble, the shared
directories and the environment variables, which lists them and adds, renames or
removes one. The one selected in the list is edited beside it: its name,
description and specifications, its alias and the scheduler of its steps
included, and its code, in an editor that highlights its language, without the
prompt panel of the code of a process. For one with an alias or an external
alias, a note that its own code is not used takes the place of the editor.

A new sequential process starts with a Bash function of its name that does
nothing, and this code follows its name and its language (no code in another
language) until it is edited. As every dialog, the dialog of sequential
processes edits a draft of the whole list, and hands the draft to the store when
the user accepts it, once the draft is checked. The fields of the specifications
(CPUs, memory, time, alias, external alias and the option map of the alias) keep
the text as the user types it, and accepting the draft reads each field from
its text (`parseSeqProcessDraft`): the spaces around the text are left out and
the spaces inside it kept, a field left as it was keeps its value, and a field
left blank is unset. The check refuses:

- a blank name;
- a name shared by two sequential processes, or by a sequential process and a
  process, whatever the case;
- a new or changed name that is not valid as a process name, which the backend
  checks and whose reason the dialog shows;
- a sequential process with both an alias and an external alias;
- one in Bash, without an alias or an external alias, whose code defines no
  function of its name, which the engine would refuse;
- a list of values for the time, which the engine would refuse;
- CPUs or memory that is not a positive whole number (see "Processes and
  options"): a value such as `0.5` is refused, never rounded;
- an entry of the option map of the alias without a colon, or with a blank
  label on either side of the first one. The dialog of the additional
  specifications of a process, which shows each entry as a row with its two
  labels, refuses a row with only one of them too, and so do the edits of an
  agent.

These checks of the text apply to the fields that the user changed: the value of
a field left as it was is already valid in the model.

A sequential process that "Add program" brought belongs to a group (see
"Groups"). Pressing "Save" in the dialog hands the draft to the store and writes
nothing to disk. When the draft passes these checks and changes or removes such
a sequential process, the editor first asks, once for all the groups touched,
whether to dissolve them, so that each member of a group is written on its own
and the change is kept. If the user declines, nothing changes and the dialog
stays open.

The web UI does not read the code of the processes, and so does not know which
of them run which sequential process: renaming or removing a sequential process
leaves the calls to `seq_execute` that name it as they are, and the program
fails when such a call runs.

# Resident programs in the web UI

The extension of the web UI to resident programs. A resident program is not a
run that starts and finishes: its processes stay alive, keep state, recover from
crashes and go through rounds. The UI has to build such a program, launch it,
observe it while it lives and act on it.

The sections before this one describe general programs only (see the
Introduction). This section is where a resident program departs from them: for
each part of that design (the program model, script generation and import, the
program's directories, execution and observation, and the canvas), it says
whether the part applies unchanged, changes, or is replaced by a rule of its
own.

## The program model of a resident program

A resident program is edited with the same program model as a general one. The
model gains a few fields, and some of what a general program may hold is not
offered.

**Program type.** `Program.programType` is `general` or `resident`. A topology
file without `type: resident` gives a general program, and so does program
metadata saved without the field. The user chooses the type in the dialog that
creates a program, and the type never changes afterwards: the two types accept
different processes and connections, so turning one into the other would leave
in the program what the new type refuses. For a resident program, script
generation writes the `_program_type` function of the module, and import reads
the type back (see "The program type" in "Script generation and import of a
resident program").

**Durability mode.** `Program.durability` is `durable` or `non-durable` (see
"The non-durable mode" in `doc/design_doc_resident.md`). Only a resident program
has a durability mode; a general program ignores the field. The mode is
`durable` unless the topology file says `durability: non-durable`, and program
metadata saved without the field is durable too. The user chooses the mode in
the dialog that creates a resident program, and may change it later in "Set
execution options": unlike the type, the mode is a property that a user may want
to change once the program exists. How the mode is written and read:

- script generation writes `non-durable` as the second argument of
  `debasher::program_type`, and no second argument for a durable program;
- import reads the mode from the section "Durability" of the module
  documentation that `debasher_doc_mod` prints;
- `program.yaml` holds `durability: non-durable` only for a non-durable
  program, and leaves the field out otherwise.

**Node kinds.** Every process of a resident program is a node of one node kind
(`ProgramProcess.nodeKind`), chosen when the process is added. The node kinds
are the classes of the runtime library of the engine with the same names (see
"Defining a node" in `doc/design_doc_resident.md`):

- `FBPProcess`, a business node;
- `ProgramLauncher`, which launches a general program for every request it
  receives;
- `DirectoryWatcher`, which brings in the files that arrive in a directory;
- `Supervisor`, which a program has at most once.

The engine derives the role of a process from the base of its class, and the
web UI stores the node kind instead. The user never writes the class
declaration: script generation writes it from the node kind, so the node kind
and the code cannot disagree.

A new `DirectoryWatcher` or `ProgramLauncher` that no module of the preamble
defines is created with the options that its class needs, since without them
the node runs and does nothing useful:

- a `DirectoryWatcher`: `-watchdir`, a mandatory command line option, and the
  output port `-outrequests`. Until the program options give `-watchdir` a
  value, the head of the canvas node of the watcher says, in the color of a
  warning, that the watcher has no directory to watch (see "The canvas of a
  resident program");
- a `ProgramLauncher`: `-pfile`, the general program to run, whose value the
  user gives; an input option `-requests`, which becomes a port when a
  connection reaches it; and the output port `-outdone`. A launcher takes a
  request from any input, so `-requests` is only the label that a new launcher
  is created with. Until `-pfile` has a value (its own value or, when `-pfile`
  is a command line option, the value that the program options give it), the
  head of the canvas node of the launcher says, in the color of a warning, that
  the launcher has no general program to run (see "The canvas of a resident
  program").

The user removes the options that the node does not need. When an agent adds
a node and gives it, in the same edit, an option with the label of one of the
options that the node is created with, no second option with that label is
added: the option that the node was created with takes the fields that the
agent gives (its description or its value, say) and keeps the others. The
labels of the options that the classes name are constants of the frontend, and
a test keeps them in step with the runtime library (`_WATCH_DIR_OPTION`,
`REQUESTS_PORT`, `DONE_PORT`, `_PFILE_OPTION`, `_PROCESS_OPTION` and
`_RUNS_ROOT_OPTION`).

**Initiators.** `ProgramProcess.initiator` marks a node as an initiator, where
a round starts. A program made of independent subgraphs needs one initiator in
each. The engine refuses, when it loads the program, one with a node that no
initiator reaches through the business channels, and the editor leaves that
check to it.

**Options of a node.** The options of a node other than the `Supervisor` are of
four sorts:

- a business output: an output with option channel `fifo` and no fifo tag,
  which the node writes. With no connection, its reader is outside the
  program, as for a node that writes its results out;
- a business input: an input connected to a business output, of another node
  or of the same one through a self-loop;
- an external input: an input with option channel `fifo` and the fifo tag
  `external` (`ProgramOption.fifoTag`), written by a source outside the
  program, which takes no connection. A node acts only on what it receives,
  so what starts the activity of a program always comes in through an
  external input;
- a configuration option: an option with option channel `none` that no
  connection feeds (a literal value, a flag, a command line option or an
  attribute of the process specifications), which the node reads from its
  options. An input that the class of the node reads by name is a
  configuration option too, and takes no connection, since a connection
  would give the class the path of a FIFO in place of its value: `-watchdir`
  of a `DirectoryWatcher`, and `-pfile`, `-process` and `-runsdir` of a
  `ProgramLauncher`.

The fifo tag `control` is never set by the user: only the Supervisor wiring
writes it. The option channels `value_desc` and `shared_dir` and the flag
`mirror` are not offered: the engine refuses `--mirror` in a resident program,
and a connection that is not a FIFO makes the reader wait for the writer to
finish, a dependency that the engine refuses in a resident program, whose
processes it launches all at once. Nor is `process_outdir`: the engine never
resets the process output directory of a node, which holds what the node has
done so far, so a task subdirectory would give a node nothing that its process
output directory does not.

**Connections.** The canvas accepts a connection in a resident program only from
a business output to a business input, of another node or of the same node. Each
business output feeds a single business input (see "One reader for a FIFO" in
"Connections"), so a node that sends the same data to two nodes has two business
outputs. An external input takes none, nor does a flag, which takes no value,
nor an input that the class of its node reads by name, and the Supervisor wiring
is never drawn by hand. `validateEdits` and script generation refuse such a
connection too, both with the message that it would give the class the path of a
FIFO in place of the value of the input.

**Options handler modes.** `standard`, `array` and `generator` apply as in a
general program, and each task of an `array` or `generator` process is a node
of its own. `manual` is not offered, since in that mode the user writes the
option definition function whole, and the Supervisor wiring has to be added to
the function of every node. Fanout families apply unchanged.

**Specifications.** `ComputationalSpecs` gains optional fields, shown only for
the node kinds that read them: the limits of a node (`input_log_max_mb`,
`out_backlog_max_mb`, `out_backlog_fail_mb`, `gil_switch_interval_ms` and
`inbound_queue_max_mb`) and `startup_timeout_s` for every node,
`max_concurrent_runs`, `batch_sched`, `batch_conda_support` and
`batch_docker_support` for a `ProgramLauncher`, and `heartbeat_timeout_s` and
`startup_timeout_s` for the `Supervisor`. The engine checks their values when it
loads the program, and the dialog of the specifications and the edits of an
agent refuse the same ones before (`findSpecNumberRule` of `models/process.ts`):
`max_concurrent_runs` has to be a positive whole number, and each limit and
timeout a positive number. The editor offers `batch_conda_support` and
`batch_docker_support` as yes or no. They are the support of the batch runs that
the launcher node starts, while `condaSupport` and `dockerSupport` of the
execution options are that of the runs the web UI starts: setting one does not
set the other, since each belongs to its own invoker of `debasher_exec`.

**Additional specifications and methods.** A process of a resident program
offers neither the additional specifications of a general process nor its
additional methods. Of the first, `processdeps` is a dependency, which the
engine refuses in a resident program, whose processes it launches all at once;
`force` reruns a process that finished, where every launch of a resident
program already starts every node again; and an alias or an external alias
takes the code of the process from another one, which the engine does not
follow in a resident program, since it looks for the Python heredoc of each
process under the name of that process (see "Future work"). Of the second,
`reset_outfiles`, `skip` and `post` act before or after a run of a process
that finishes, which a node never does; `conda_envs` and `docker_imgs` give
environments that a resident program is not launched with (see "Launching a
resident program").

**Groups.** "Add program" brings in only a program of the same type. In a
resident program it brings in the processes one by one, never as a group: a
module added with `add_debasher_program` carries its own Supervisor wiring,
while the wiring of the whole program has to be derived again with the new
nodes. A program that already has a `Supervisor` refuses a program that brings
another.

**Sequential processes.** "Sequential processes in the web UI" does not apply:
the engine refuses a sequential process in a resident program (see "Defining a
node" in `doc/design_doc_resident.md`), so the toolbar of a resident program has
no "Sequential processes" dialog, and `validateEdits` and script generation
refuse a resident program with any.

**What applies unchanged.** The ids, names and positions of the processes, the
rule that gives an option its direction, command line options and program
options, the preamble of the program and its environment variables.

## The code of a node

A node is always written in Python, with no choice of language. Its code is made
of parts, each edited on its own, which script generation assembles into the
process's heredoc, ending with the lines that create the object and call
`run()`:

- the node preamble: the code before the class, such as imports, helper
  functions and constants;
- the class body: the class attributes (the interval of the heartbeat, the
  directory that a `DirectoryWatcher` watches, the general program of a
  `ProgramLauncher`, ...), the constructor, which gives the node state its
  first value, and helper methods;
- one body for each hook: `process_data`, `capture_node_state`,
  `restore_node_state`, `initialize_runtime` and `observe`.

An `FBPProcess` has to give `process_data` and `initialize_runtime`, and in the
durable mode also `capture_node_state` and `restore_node_state`: the non-durable
mode never calls the hooks of the state (see "The non-durable mode" in
`doc/design_doc_resident.md`), and the node code editor marks the two as never
called. An `FBPProcess` gives `observe` only if the node watches something
outside the program, together with its observe port in the class body. A
`ProgramLauncher` and a `DirectoryWatcher` already implement every hook, so each
body given for them overrides that of their class, and what they mostly need are
class attributes. The class body never declares the ports of the node: the
engine gives each node its ports from the options of the module, and stops a
node whose class declares them.

The node code editor makes the inheritance visible. Next to each
hook of a `ProgramLauncher` or a `DirectoryWatcher` it says whether the node
runs the hook of its class (when the body is empty) or replaces it (when the
body has code), and names the call that keeps what the class does, such as
`super().process_data(port_name, packet)`. Below the body it shows, read only
and in gray, the code that the node inherits, which is what a body would
replace. That code is read from the runtime library itself, never from a copy
kept apart from it: the installed library first, since that is the one a node
imports, and the sources in `engine/` only in a build that has not been
installed. The module is parsed, never imported. When the library cannot be
read, the editor says so, and the hooks are edited as usual.

The class is named after the process, in CamelCase (`counter` gives `Counter`,
`org.ns.count_words` gives `OrgNsCountWords`), as the engine requires (see
"Defining a node" in `doc/design_doc_resident.md`), and the editor shows its
declaration above the class body, read only. The model therefore holds no name
for it, and import needs none: a module that loads already names its class this
way. A process named in CamelCase, as the nodes of a resident program are by
convention (`Counter`), shares its name with its class, since turning a name
into CamelCase leaves such a name as it is; a namespaced one always differs from
its class. The editor refuses a process name whose class would hide a class of
the runtime library or a Python builtin, such as `supervisor` or `type_error`.
Whether the class hides a name that the node preamble binds depends on the
preamble, which may change after the process is named, so the engine checks it
when it loads the program.

## The Supervisor and its wiring

A resident program has at most one `Supervisor`, which the user adds as a node.
This section says what the user edits of the `Supervisor`, and which channels
join the `Supervisor` to the nodes.

**The `Supervisor`.** It is added like any node, with the node kind
`Supervisor`, and refused when the program already has one. The user edits
nothing of it but its name, its description and its computational
specifications, `heartbeat_timeout_s` and `startup_timeout_s` among them:
script generation writes its whole class and all its options. The inspector
offers nothing else, and `validateEdits` refuses an edit that gives the
`Supervisor` an option, an options handler mode other than `standard` or code
of its own. Script generation refuses such options and modes as well; it
ignores code given to the `Supervisor`, so that code would be lost without the
refusal. Among the options of the `Supervisor` is the flag
`-no-hold-fifos`, a command line option, so that each run can choose whether
the `Supervisor` holds the business channels (see "Holding the business
channels" in `doc/design_doc_resident.md`).

**The Supervisor wiring.** The channels between the `Supervisor` and the nodes
are not part of the program model. Script generation derives them every time
from whether the program has a `Supervisor`, from its nodes and from which of
them are initiators, so adding or removing a node needs no change to the
`Supervisor`. They are:

- a heartbeat channel from every node, one for each task of an `array` or
  `generator` process: an output of the node, read by an input of the
  `Supervisor`;
- an initiator port to every initiator: an output of the `Supervisor` with
  the fifo tag `control`, read by the control port of the initiator;
- the manual trigger port: an input of the `Supervisor` with the fifo tag
  `control`, written from outside the program.

Without a `Supervisor`, each initiator gets instead an input of its own with
the fifo tag `control`, written from outside the program, where
`debasher_snapshot_resident` and `debasher_stop_resident` write their triggers.
The labels of these options are reserved, and no option of the user may take
them.

How many tasks an `array` or `generator` process has is only known when its
options are defined, so the `Supervisor` reads the heartbeat channels of such a
node as a fanout family, as a `standard` process reads the tasks of an array
(see "Option definitions"), and sends to the tasks of an initiator of that kind
the same way. The family is counted by the command line option that counts the
fanout family the node is connected to, directly or through the tasks of another
array. A node that reaches no such family gives the count itself: the families
of the `Supervisor` that face it have no count source option, and count its
tasks, which the `Supervisor` asks the engine for; for an `array` node not
defined yet, the engine answers by running its option definition function again
(see "Option definitions").

A node counted by an option has to create exactly as many tasks as the option
says, or the engine refuses the program:

- with fewer tasks, the `Supervisor` would read the heartbeat channel of a task
  that does not exist;
- with more tasks, a task beyond the count would have no heartbeat channel, and
  in a program with a `Supervisor` the engine refuses a task with no heartbeat
  channel, which would otherwise run unsupervised.

## Script generation and import of a resident program

This section says what script generation writes and import reads for any
resident program. The code of a node and the Supervisor wiring follow in
sections of their own.

**The program type.** For a resident program, script generation writes the
module's `<name>_program_type` function, with the body
`program_type "resident"`, after `<name>_shared_dirs`. For a general program it
writes none, since a module without one is general. Import reads the type from
the section "Program Type" of the module documentation, where
`debasher_doc_mod` prints the type that the engine resolved, so a module that
declares `program_type "general"` comes back as a general program without the
function, which behaves the same.

**The fifo tags.** Script generation writes the fifo tag `--external` as the
last argument of the `define_fifo_opt` of an external input, and `--control`
only in the Supervisor wiring; a general program writes `--mirror` in that
place, and when both are present `--mirror` comes first. The grammar of
import reads the trailing flags of a `define_fifo_opt` in that order, the tag
last, for a single option and for a fanout family alike; a call with the tag
before `--mirror` is outside the grammar. A function outside the grammar, kept
in `manual` mode, gets the flags from a scan of its text. An `--external`
becomes the `fifoTag` of the option. A `--control` is always part of the
Supervisor wiring, which import removes: the engine refuses, when it loads the
program, a fifo tagged `--control` that neither the `Supervisor` writes to a
node nor a node reads from outside the program, and those two are the
initiator ports and the control ports of the wiring.

**What script generation refuses of a resident program.** Besides what it
refuses in a general program, with the same answer (see "What script generation
refuses"), script generation refuses a resident program with more than one
`Supervisor`; a process with no node kind; a node in `manual` mode; an option of
the user that takes a label of the Supervisor wiring, uses the option channel
`value_desc`, `shared_dir` or `process_outdir`, is mirrored or has the fifo tag
`control`; a connection into an input that the class of its node reads by name
(`-watchdir` of a `DirectoryWatcher`; `-pfile`, `-process` and `-runsdir` of a
`ProgramLauncher`, labels that a test of the API keeps in step with the
runtime library); and a `Supervisor` with options of its own, or in `array` or
`generator` mode. The editor offers none of them, and script generation refuses
them in an artifact written by hand or by another tool, such as the SDK. Code
given to the `Supervisor` is not refused but ignored: script generation writes
its class, and a save writes no code file for it. Import refuses a node in
`manual` mode (see "What import refuses" in "Generating and importing the code
of a node"), but does not check the options and the connections of a node: a
module that has one of the others is imported, and the first save refuses it.

**A node of a module, reused.** In a general program the dialog that names a
new process suggests the processes that the modules of the preamble define,
and copies the description, the options and the code of the one chosen. In a
resident program it suggests only the nodes among them: the processes whose
Python heredoc declares a class that derives from a class of the runtime
library, never a `Supervisor`, which the user does not edit and which a
program has once, each with its node kind, which the dialog then shows instead
of offering a choice. A node is told from the processes around it, since its
heartbeat channel is recognized by the `Supervisor` that reads it, so the
processes that the preamble defines are read together, as a resident module
made of the preamble and a program that adds all of them. The node chosen is
copied by the rules of import: its node kind comes from the base of its class,
its code is decomposed into the parts of a node, and its options lose the
Supervisor wiring, which script generation derives again, and their
connections, which belong to the program it came from; its description and
the mode of its options handler come with it. A node that does not fit is
refused with the same explanation as import gives, which the dialog shows;
only its own problems count, whatever the other processes of the preamble
hold. Its name is kept, so its class keeps the name that the engine
requires.

A preamble that the tools of the engine cannot read, such as one that loads a
module that is not found, is refused by the backend with the reason that the
tools give (`/suggest-names`, `/get-info`, `/suggest-nodes` and
`/get-node-info` answer 422), rather than taken for a preamble that defines
nothing, in a general program as in a resident one; the dialog that names a
new process then suggests nothing, since its suggestions are a convenience. A
preamble with an error of syntax is not refused: sourcing it stops at the
error without making those tools fail, so the preamble is read as defining the
processes that come before the error.

## Generating and importing the code of a node

The code of a node travels inside the module as a heredoc. Script generation
writes the heredoc from the parts of the code in the model, and import splits
the heredoc back into those parts.

**The code of a node, generated.** Script generation writes the code of a node
as the heredoc function of its process, `<process>_heredoc_py` (see "Layout of
the generated module"), which holds, in this order:

1. `from debasher_runtime_lib import <kind>`, for its node kind;
2. the node preamble;
3. `class <Name>(<kind>):`, with the name of the class derived from the
   process (see "The code of a node");
4. the class body;
5. each hook that has a body, with its fixed signature:
   `process_data(self, port_name, packet)`, `capture_node_state(self)`,
   `restore_node_state(self, node_state)`, `initialize_runtime(self)` and
   `observe(self)`;
6. `<Name>().run()`.

The class body and the bodies of the hooks are kept without the indentation
that all their lines share, and script generation indents them again. The
`Supervisor` has no parts: its class is written as `class <Name>(Supervisor):`
with the body `pass`, followed by the line that runs it.

**The code of a node, imported.** Import reads the heredoc of each node, as
the engine prints it, and parses it with Python's `ast` module, without
running it. The class of the node is the one class that derives from a class of
the runtime library, as the engine requires, and its base gives the node kind.
From it:

- the node preamble is the text before the class, comments included, less the
  line `from debasher_runtime_lib import <kind>` when it has exactly that form;
- a method of the class is a hook when it has the name of a hook, its fixed
  signature with no annotation, no decorator and a body on lines of its own,
  and its body is kept, comments included;
- the class body is the rest of the class, in its order. A method with the name
  of a hook and another signature, such as `process_data(self, port, pkt)`,
  stays in it as an ordinary method, and works as it did;
- after the class comes only the line that runs it, which script generation
  writes again. The same line under `if __name__ == "__main__":` is taken for
  it, since the engine runs the heredoc as the main module.

**What import refuses.** Import refuses a heredoc that script generation
could not write again from its parts, and a process that uses what a resident
program does not offer:

- code that is not valid Python;
- a heredoc without exactly one class that derives from a class of the runtime
  library;
- code after the class other than the line that runs the node;
- a class with a decorator, with more than one base, or with a keyword such as
  `metaclass=`;
- a class with its body on the line of its declaration;
- a statement of the class body that uses a hook it follows, such as
  `handler = process_data`, which would come before the hook once script
  generation writes the hooks after the rest of the class body;
- a part with a string of several lines that would change when script
  generation writes the part back with 4 spaces per level: a line of the
  string less indented than its code, code not indented with 4 spaces per
  level, or a line of the string that holds only spaces;
- a process in `manual` mode, or with additional specifications or additional
  methods (see "The program model of a resident program");
- a process whose code is not a Python heredoc.

Import finds the bounds of each part from the syntax of the code, not from the
indentation of its lines; only the comments that follow a part are placed by
their column. What import refuses of the `Supervisor` and of the wiring is in
"What import refuses of the Supervisor wiring".

A node that does not fit makes import refuse the whole program, with a list of
every node that does not fit, each with its line, the shape that the web UI
expects and how to change the code to fit it. Unless the module lacks the line
that starts a node (see "Defining a node" in `doc/design_doc_resident.md`), the
module is a valid resident program, which the engine runs; only the web UI
cannot hold it.

This is where import departs from "What import does not understand, it keeps":
the code of a node has no counterpart of the `manual` mode of the options
handler, since the parts of a node already cover what a node can do, and a mode
of its own would need an editor of its own.

**The round trip of the code of a node.** A node built with the web UI comes
back from script generation and import with the same parts. A node written by
hand comes back with the same behavior, but laid out the way script generation
writes it: the hooks follow the rest of the class body, and the blank lines
between the parts are those that script generation writes.

## Generating and importing the Supervisor wiring

Script generation writes the options of the Supervisor wiring from the nodes,
and import recognizes those options and leaves them out of the program model.

**The Supervisor wiring, generated.** Script generation writes the options of
the Supervisor wiring with fixed labels, which no option of the user may take:

| Option | On | What it is |
|---|---|---|
| `-outhb` | every node of a program with a `Supervisor` | the output of its heartbeat channel, which nothing would read in a program without one |
| `-<process>_hb`, or the fanout family `-<process>_hb-ith` for an `array` or `generator` process | the `Supervisor` | the input that reads the heartbeat channel of a node |
| `-out<process>_initiator`, or the fanout family `-out<process>_initiator-ith` | the `Supervisor` | the initiator port to an initiator |
| `-control` | every initiator | the input of its control port, connected to the initiator port of the `Supervisor` or, without one, written from outside the program |
| `-manual` | the `Supervisor` | its manual trigger port |
| `-no-hold-fifos` | the `Supervisor` | the flag with which a run tells the `Supervisor` not to hold the business channels |
| the count source option of a fanout family of the `Supervisor`, when the family has one | the `Supervisor` | the command line option that gives how many tasks the family faces |

**The Supervisor wiring, imported.** Import recognizes the Supervisor wiring of
a module by the rules with which the engine gives each process its ports (see
"Ports from the engine" in `doc/design_doc_resident.md`), from what it already
reads of the options, and from the node kind of each process: which process
defines each fifo, which one uses it, and with which fifo tag. It removes from
the program every option of it, whatever its label, and keeps only what the
program model holds:

| What import finds | What it is | What import does |
|---|---|---|
| a fifo without a tag that a node writes and the `Supervisor` reads | a heartbeat channel | removes both of its options |
| a fifo tagged `--control` that the `Supervisor` writes and a node reads | an initiator port | removes both of its options, and makes the node an initiator |
| a fifo tagged `--control` that the `Supervisor` defines and reads, written from outside the program | the manual trigger port | removes it |
| without a `Supervisor`, an input of a node tagged `--control` and written from outside the program | the control port of an initiator | removes it, and makes the node an initiator |
| the flag `-no-hold-fifos` of the `Supervisor`, and the command line options that only count its fanout families | options of the wiring that are not channels | removes them |

The labels and the fifo names of the wiring that script generation writes
again may differ from those of the module, and a manual trigger port and
`-no-hold-fifos` are added when the module had none. None of this changes what
the program does, since the runtime takes the ports of a process from the
engine by their role, not by their label. The one exception is the code of a
node that names an option of the wiring, such as `self.opts["outhb"]`: import
finds the port name quoted in the heredoc of the node and refuses it, since
the label may change.

**What import refuses of the Supervisor wiring.** With the same kind of
explanation as for the code of a node, import refuses a program whose
`Supervisor` has code of its own (a method or an attribute in its class, such
as its own `on_node_down`), since the web UI does not edit the `Supervisor`
and has nowhere to keep it; a program whose `Supervisor` has an option that is
none of the above; in a program with a `Supervisor`, an input of a node tagged
`--control` and written from outside the program, which the engine accepts but
the program model cannot hold, since the web UI gives every initiator an
initiator port of the `Supervisor`; and a node whose option definition functions
are outside the grammar of import, which in a general program would become
`manual` mode, a mode that a resident program does not offer. A program whose
wiring is incomplete, a node without a heartbeat channel for example, never
reaches import: the engine refuses to load it.

## The directories of a resident program

A resident program has the two directories of a general program, the home
directory and the output directory. The home directory keeps its role. The
output directory takes a new role: it holds the program state, from which
every launch resumes the program. So the web UI resets that state instead of
emptying the output directory, and before a launch resumes that state, the
web UI compares the program and its options with those of the last launch,
kept in the launch record and in the command line that the engine saved. This
section describes the two directories, the reset and that comparison.

**The home directory** is the same as for a general program (see "The home
directory"): the artifact, the local state, the generated script and the user
files, with the same guarantees.

**The output directory** holds, besides what a general run leaves there, the
program state: what each node keeps across runs, its checkpoints, its input log,
its halted marker and its notice, in its execdir, and what its process left in
its own output directory, which the engine does not empty when it launches a
node again (see "Ordered shutdown" in `doc/design_doc_resident.md`). A resident
program is resumed from that state every time it is launched on the same output
directory, so the output directory of a resident program is part of the program
in a way that the output directory of a general program is not. The rules that
keep the two directories apart apply unchanged. Besides the run log, the web UI
adds to it the launch record (see below) and the snapshot log (see "Snapshots of
a resident program").

**Resetting.** "Reset output directory" gives way to "Reset program state",
which runs `debasher_reset_resident` on the output directory: it takes the
program state away, for every task of every process, and the next launch starts
every node afresh. By default the tool sets the state aside under
`__reset__/<timestamp>/` in the output directory, since a checkpoint that is
lost cannot be made again, and the dialog offers to delete it instead
(`--delete`). As for a general program, the frontend refuses to reset while
there is a run in progress, and the backend and the tool refuse it too. The
backend refuses it also while a `debasher_exec` only validates the program, and
the tool while a batch run of a launcher node is still running (see
"`debasher_reset_resident`: a clean start" in `doc/design_doc_resident.md`).
The action is offered while the program is `stopped`, since a program that is
`new` has nothing to reset. What is set aside stays in the output directory
until the user deletes it. The backend refuses to empty the output directory
of a resident program (`/reset-output-dir`) and names "Reset program state" in
its answer. Emptying it would delete the program state with nothing set aside.
It would also delete the run directory of a batch run of a launcher node
placed there, which goes on after a stop and which the check of a run in
progress does not see. The MCP tool `reset_output_dir`, which goes through the
backend, is refused too.

**Launching a program with state.** A launch over program state resumes each
node from its checkpoint and replays its input log, with the code that the
program has at that launch, not the code that produced the state. So a
program changed since its state was produced may not resume correctly:

- a new `restore_node_state` may not read an old node state;
- a new `process_data` replays the input log to another result;
- a checkpoint keys its bookkeeping by the names of the ports, and the engine
  does not compare those names with the ports that the node has now;
- a change of the command line options, such as the number of tasks of an
  array, needs a fresh start.

The program cannot change while it runs, since a save is refused while there
is a run in progress. Between a stop and the next launch the program can
change, and the web UI lets the user save it. So the web UI checks the
program when the program is launched, not when it is saved.

The output directory alone does not say which program produced the state.
The engine saves there, in `command_line.sh`, the command of `debasher_exec`:
the module by its path, the output directory and the program options, not
the code of the program. The generated script in the home directory is
replaced at each save, so it does not keep the code of the last launch
either. For a general program this is enough: the engine compares the
options of each process with those of the previous run and runs again the
processes whose options changed. A change of code alone goes unseen, unless
the run asks for `--rerun-outdated-procs`, which compares the modification
times of the files, not their code; at worst a stale result is left, which
the user can run again. A resident program cannot afford to miss a change of
code, since its nodes would resume their state with the new code (see the
list above). So the web UI keeps, beside the state, the generated script of
the last launch: the launch record. The program options and the durability
mode of the last launch need no copy: the web UI reads them from
`command_line.sh`, where the engine reads the mode too. Unlike a copy,
`command_line.sh` also records a launch from outside the web UI.

Before "Run program" launches a resident program over program state, the web UI
checks that the program is that of the last launch from the web UI that ended
well on the output directory, whose state the nodes would resume, and that its
program options are those of the last command line saved there. The list that
follows says what the launch record holds, what the command line of the last
launch gives, when "Run program" asks the user, what the comparison leaves out,
and two cases that change the question: no launch record, and a change of the
durability mode.

- **The launch record.** Every launch from the web UI that ends well writes the
  launch record in the output directory. The launch record holds the generated
  script of the program, without its descriptions (see "What is compared"), and
  the text of the tasks files in Python, which the script only names: such a
  file gives the tasks of a node, and another number of tasks needs a fresh
  start.
- **The command line of the last launch.** `debasher_exec` saves its
  command in `command_line.sh` once the preparation of a launch has passed,
  before it launches any process. The web UI reads there the program options
  of the last launch (every word of the command that is not an option of
  `debasher_exec` or its value) and the durability mode of the last launch.
- **When "Run program" asks.** When the output directory holds program
  state, "Run program" asks in any of these cases:
  - there is no launch record;
  - the command line was saved after the launch record, by a launch that did
    not end well or by a launch from outside the web UI;
  - the program differs from the launch record;
  - its program options, in the order in which the web UI gives them, differ
    from those of the command line.

  The dialog then offers two choices, besides cancelling:
  - resume the program state with the program as it is now, the user
    answering for whether this program can still read that state;
  - reset the program state and start afresh.
- **What is compared.** Every description is left out, of the program, of
  its processes and of their options, so that a change of a description asks
  nothing: the launch record holds the script generated without them, and the
  program is compared the same way. The positions on the canvas are not in
  the script either.
- **No launch record.** With program state and no launch record, as when the
  state comes from a run launched outside the web UI, "Run program" asks all
  the same, and says that it cannot tell which program produced the state.
- **A change of the durability mode.** When the durability mode of the
  program differs from the one of the last launch (the `--durability` that
  the engine adds to the saved command line of a resident program), the
  engine refuses the launch over the state (see "The non-durable mode" in
  `doc/design_doc_resident.md`). So the dialog says that the mode changed and
  offers only the second choice, the reset, with or without a launch record.
  `/launch-check` says so in `durabilityChanged`.

The backend finds the program state by the names that the engine gives to it in
the output directory, the same that `debasher_reset_resident` takes away, and
has to change with them. `test/api/test_execution.py` checks that the entries of
the execdir that the backend counts are those that the engine lists for a reset;
the rule for the output directory of a process is not checked against the
engine. The comparison sees only the generated script, the tasks files in Python
and the program options. Any other file that the script only names goes unseen,
and the program resumes without a question: a change in a module that the
preamble loads, or in a Python module that the code of a node imports, and a
change of `DEBASHER_MOD_DIR`, which says where the modules of the preamble are
and may now point to others.

## Launching a resident program

A resident program is launched with `debasher_exec` and followed with
`debasher_status`, as a general one, but a run of it never finishes on its own:
its nodes run until they are stopped, and each launch on the same output
directory resumes them. This section says, for the launch of a program, its
run phase and the guards of "Execution and observation", whether each applies
unchanged, changes, or is replaced. Stopping the program, restarting and
relaunching a node, and snapshots follow in sections of their own.

**Launching and resuming.** "Run program" launches a resident program with
`debasher_exec` (see "Launching a run"), and resumes it with the same command:
on an output directory with program state, the engine launches again every
process that is not in progress, and each node resumes from its checkpoint.
For a resident program the engine forces the built-in scheduler in oneshot
mode, in which `debasher_exec` launches every process at once and ends without
waiting for any. The command changes accordingly:

- `--sched BUILTIN` always, since the engine refuses any other scheduler, and
  the execution options offer no choice of scheduler;
- `--builtinsched-cpus` and `--builtinsched-mem` as for a general program: the
  engine refuses the launch, before starting any process, when the processes
  do not all fit in them at once;
- no `--dflt-throttle`, since every task of a node has to run at once, nor
  `--rerun-outdated-procs`, since a resume already launches every process
  again;
- no `--dflt-nodes`, which only the Slurm scheduler reads, nor
  `--conda-support` or `--docker-support`, all three meant for general
  programs. The batch runs that a `ProgramLauncher` launches are general
  programs, where these options would apply, but a `ProgramLauncher` cannot
  give them today (see "Future work" in `doc/design_doc_resident.md`).

**The launch within the request.** Since `debasher_exec` ends as soon as every
process is launched, `/run` waits for it, as for a general program with Slurm,
and answers with its exit code and what it printed, which the frontend shows
when the launch fails. A program that the engine refuses when it loads it, such
as a node that no initiator reaches, is thus reported at once, as "Validate
program" reports it, and not only in the run log. The output of
`debasher_exec` goes to a file, the run log, and not to a pipe: the processes
that `debasher_exec` launches inherit its output, so a pipe would stay open
and the request would wait until every process launched had ended, which for
a resident program happens only at a stop. With a file, the backend waits
only for `debasher_exec` to end, and then reads the file.

**The launch record at launch time.** `/run` goes through these steps:

1. With a run in progress, it answers with a conflict and does nothing, as for
   a general program.
2. With program state in the output directory and a launch record that differs
   from the program, or none, or a command line saved after the launch record,
   or one whose program options differ from those of the request, it answers
   with a conflict, unless the request says that the user chose to resume with
   the changed program (see "The directories of a resident program"). The
   frontend asks before sending the request, and the backend checks again, since
   it keeps no state and another tab may have launched the program in between. A
   user who chooses to start afresh has the frontend reset the program state
   first, setting it aside as "Reset program state" does by default, and then
   send the request.
3. It saves the program and generates the script.
4. It runs `debasher_exec`.
5. It writes the launch record only when `debasher_exec` ends with 0, and
   leaves the previous one otherwise.

**Why the launch record is written only after a launch that ended well.**
The launch record has to describe the program that produced the program
state, and a launch that fails leaves in doubt which program produced it.
When there is no launch record, or it differs from the program, or the
command line is newer than it or gives other program options, "Run
program" asks the user whether to resume the program state with the program
as it is now or to reset it and start afresh (see step 2 and "The
directories of a resident program"). Take a program P1 that left program
state and the launch record R1, changed into P2 and launched:

- When the launch of P2 fails before any process starts, the state is still
  that of P1. R1 stays, so the next launch of P2 asks again whether to
  resume that state, as it should.
- When the launch of P2 fails after some node started, the state is partly that
  of P2 and partly that of P1. R1 stays, and the command line that the launch of
  P2 saved is newer than R1, so the next launch of P2 asks, even when P2 changed
  only its program options. The nodes that had not started still need that
  question; when every node had started, the question is one too many.
- When the launch of P2 ends well, every node resumed with P2, and the
  launch record R2 replaces R1.

A launch record written before the launch, or after every launch whether or
not it ended well, would be wrong in the first case: it would describe P2
while the state is that of P1, and the next launch would resume that state
without asking. So the web UI prefers one question too many to one question
missed. For the same reason, a launch of P1 itself that fails once its command
line is saved, or a launch from outside the web UI, makes every later launch
ask until one from the web UI ends well.

"Validate program" and "Check program options" apply unchanged.

**The run phase of a resident program.** The run phase of a general program
becomes `finished` once every process has finished (see "Following a run"). That
does not fit a resident program: after a stop in order every node has ended
cleanly, and `debasher_status` reports every process finished, although the
program has not finished but stopped, and resumes at the next launch. The run
phase of a resident program is therefore derived from the same readings, whoever
launched the program, with values of its own:

- `new`: there is no run in progress and no program state in the output
  directory, and the next launch starts every node afresh.
- `live`: at least one process is in progress. A node that is down, or being
  relaunched by the `Supervisor`, shows in the color of its canvas node, not
  in the run phase.
- `stopped`: there is no run in progress, and there is program state. The
  frontend tells a program stopped in order, every process of which is
  finished, from one stopped abruptly, some process of which is not: after a
  hard kill, a `Supervisor` that gave up on a node, which stays down, or a node
  that failed in a program without a `Supervisor`. The user thus knows,
  before launching it again, whether the program may have lost something
  when it stopped.
- `launching` and `stopping`: while a request of the tab to launch the
  program, or to stop or kill it, has not been answered. The program is also
  `launching` while there is a run in progress with no process in progress
  yet, whoever launched the run: a `debasher_exec` holds the lock of the output
  directory and prepares the program, and another tab or an agent sees it as
  `launching`, not as `stopped` or `new`.

A program may stop with no action of the web UI, when its `Supervisor` gives up
on a node, and the run phase goes from `live` to `stopped` at the next reading.
The rule of two quiet readings in a row does not apply: it covers the moment
after a launch, before `debasher_exec` takes the lock, and a Slurm controller
that does not answer for a moment (see "Following a run"), while the launch of a
resident program is waited for and the program runs under the built-in
scheduler only.

**The guards.** The guards that depend on a run in progress apply unchanged,
since they read the engine's files (whether `debasher_status` reports a run in
progress, and, in the backend, the lock of the output directory), and not the
run phase: while there is a run in progress (the program is `live`, or
`launching`, whoever launches it), the frontend refuses to save, to reset the
program state and to change the output directory, and the backend refuses them
too, also while a `debasher_exec` only validates the program, and `/run` refuses
to launch. What changes is which actions are offered only while the program is
`live`: "Stop program", "Kill program", "Restart node", "Relaunch node" and
"Take snapshot", while "Reset program state" is offered only while it is
`stopped`. What the tab does with a live program when it is closed, reloaded or
leaves the editor is in "A run that outlives the tab", and what a resident
program adds to it in "A program that outlives the tab".

## Stopping a resident program

A resident program is stopped in one of two ways: in order, with every node
halted in the same round (stopped without a halt in a non-durable program), or
at once, with the hard kill.

**Stopping in order.** "Stop program" runs `debasher_stop_resident -d <output
directory>` with its default timeout, which in a durable program performs the
ordered shutdown: the tool halts every node in one round, then stops the nodes,
the `Supervisor` first (see "`debasher_stop_resident`: the ordered shutdown
tool" in `doc/design_doc_resident.md`). It runs within the request, which lasts
until the program has stopped, up to about the timeout of the tool, and the
frontend shows the program as stopping and offers no other action on it
meanwhile. A tab closed during the stop does not interrupt it. The options `-x`,
`--kill` and `--keep-supervisor` are not offered, since they exist for the
escalation of the `Supervisor`. The frontend tells the user what the exit code
of the tool means:

- 0: a stop in order. In a durable program, an ordered shutdown: every node
  halted in the same round, and the next launch resumes the program with nothing
  lost. In a non-durable program, where the tool stops the nodes without a halt,
  the text says instead that every node ended and that the next launch starts
  every node afresh.
- 2: the stop did not end (in a durable program, a node ended before it halted
  or the timeout passed; in a non-durable one, the timeout passed), and the tool
  fell back to the hard kill of `debasher_stop`. The program has ended, but was
  killed. In a durable program each node resumes from its last checkpoint and
  its input log, and what the FIFOs held may be lost, at most what a pipe holds
  for each business channel, which the nodes that read them report as a gap in
  the sequence numbers when they resume. In a non-durable program, what the
  nodes and the FIFOs held is lost, nothing reports it, and the next launch
  starts every node afresh.
- 1: an error of usage or setup, reported with what the tool printed.

**Killing.** "Kill program" runs `debasher_stop` on the output directory, the
hard kill, after the user confirms it with the same warning as for exit code 2.
It stays as an action of its own, next to "Stop program", for a program known to
be stuck, whose stop with `debasher_stop_resident` would only reach the hard
kill after the timeout. The warning depends on the mode: in a durable program,
each node resumes from its checkpoint and its input log and a gap in the FIFOs
is reported; in a non-durable one, what the nodes held and what the FIFOs held
is lost, nothing reports it, and the next launch starts every node afresh.

**The indicator of the run.** The indicator shows the run phase of the
program and, once the program has stopped, how it stopped, in order or
abruptly, and what the next launch starts from, which depends on the mode as
for the warning above. Its "Hide" button hides the indicator until what the
indicator shows changes, as for a general program (see "Following a run"):
here, the run phase and, for `stopped`, whether the program stopped in
order. So a launch, a stop, or a change in how the program stopped shows the
indicator again.

Both actions are offered only while the program is `live` (see "Launching a
resident program"), unlike "Stop program" of a general program, which is offered
while there is a run in progress (see "Stopping" in "Execution and
observation"). In a durable program, a stop with `debasher_stop_resident` with
no node alive would find no reader for its triggers, and would end in a hard
kill that kills nothing, reported as exit code 2.

## Restarting and relaunching a node

One node of a live program can be stopped and launched again while the
others go on. "Restart node" kills a node, which then resumes from its last
checkpoint and its input log, or, in a non-durable program, starts with its
initial state; "Relaunch node" launches again, in the same way, a node that
went down in a program without a `Supervisor`.

Both act only on a `live` program: the context menu offers them disabled
otherwise, and the backend and the MCP tools `restart_node` and `relaunch_node`
refuse them. The backend refuses also while a `debasher_exec` holds the lock of
the output directory: a launch may not have launched the node yet. The `.id` of
the node, left by the run before, then names a process that is gone, and a
relaunch would give the node a second incarnation. A node relaunched alone in a
stopped program would run outside any `debasher_exec`, and leave the output
directory with a run in progress, so that "Run program" refuses to launch until
the node is stopped. `/restart-node` also refuses a general program and the
`Supervisor`, for which the context menu does not offer "Restart node";
`/relaunch-node` refuses any program but a resident one without a `Supervisor`.

Whether the program has a `Supervisor`, and its other nodes and connections, are
those of the program that runs, the saved one, and not of the program of the
tab, where the user may have removed the `Supervisor` during the run (see "Which
program decides" in "FIFOs"). Otherwise the backend and the `Supervisor` could
relaunch the same node at the same time.

**Restarting a node.** "Stop process" runs `debasher_stop -p <process>`, which
kills every task of the process at once. In a resident program that is a crash
of the node, not a stop: the node leaves no mark of a clean end, and once it is
launched again it resumes from its last checkpoint and its input log, or, in a
non-durable program, starts with its initial state. The action is named for what
it does, "Restart node". It is offered on every node but the `Supervisor`, which
nothing supervises: the nodes would go on without anyone to relaunch them or to
hold their FIFOs, until the next stop. The user confirms it with a warning,
which depends on the durability mode: the node restarts from its last checkpoint
and replays its input log, or restarts with its initial state and loses the
state it held; in both modes, the peers at the other ends of its FIFOs keep what
the FIFOs hold (see "Ghost connections" in `doc/design_doc_resident.md`). Only a
channel whose two ends are restarted together, a self-loop of the node or a
channel between two tasks of the process, has no peer to hold it. The action
serves to free a node that is stuck, or to try the recovery of a program. Who
launches the node again depends on the program:

- In a program with a `Supervisor`, the `Supervisor` relaunches it (see
  "Relaunching a downed node" in `doc/design_doc_resident.md`). The `Supervisor`
  also holds a channel whose two ends are restarted together, unless the program
  was launched with `-no-hold-fifos`: such a channel may then lose what it held,
  which the warning says. A node restarted again and again before it sends a
  heartbeat counts for the `Supervisor` as a node that crashes after every
  relaunch, and after a few times the `Supervisor` gives up on it and stops the
  program (see "Escalation on a permanent node failure" in
  `doc/design_doc_resident.md`), which the warning says too.
- In a program without a `Supervisor`, the backend relaunches it as "Relaunch
  node" does (see below), once no task of the process runs, and holds the
  relaunch lock from the stop to the relaunch. When some task still runs a
  few seconds after the stop, it reports an error and relaunches nothing.
  Nothing holds a channel whose two ends are restarted together, which may
  lose what it held: the warning says so when the node has one.

On an `array` or `generator` process the action restarts every task, since
`debasher_stop` stops a process as a whole.

**Relaunching a node.** In a program without a `Supervisor`, a node that goes
down stays down: nothing relaunches it, and "Run program" launches nothing
while there is a run in progress. Meanwhile a node that writes to the downed
node goes on sending: once the pipe between the two is full, its writes
block, and its outbound backlog grows until a message would take the
backlog over `OUT_BACKLOG_FAIL_BYTES`. The writing node then fails too (see
"Checkpoint persistence" in `doc/design_doc_resident.md`). "Relaunch node",
in the context menu of a node of such a program, relaunches the downed node
as the `Supervisor` would:

- The backend relaunches each task of the process that is down, and only
  those, with `debasher_launch_process -d <output directory> -p <process>`,
  and `-t <task index>` for a task of an `array` or `generator` process. A
  task that ended cleanly, as a node does after a stop in order, is not down,
  and neither is a task with no `.id` file or whose PID exists: relaunching a
  task that runs would give two incarnations of it reading the same FIFOs.
  The backend looks for the tasks that are down and relaunches them under the
  relaunch lock.
- The relaunched node resumes from its last checkpoint and its input log,
  or, in a non-durable program, starts with its initial state. Its peers
  held its FIFOs while it was down, so only a channel whose two ends were
  down together may have lost what it held.
- The frontend says which tasks were relaunched, and from what, or that none was
  down. The action asks for no confirmation, since it acts only on what is down.
  It is offered on every node while the program is `live`, whatever the color of
  the node: the process status of an `array` or `generator` process shows it in
  progress while any of its tasks runs, even with others down.

The relaunch rewrites the scheduler output of each task, where the cause of
its crash is. Nothing keeps it, unlike a relaunch by the `Supervisor`, which
copies its last lines into its own log. So it is read first ("Show scheduler
output").

It is not offered in a program with a `Supervisor`, whose own relaunches it
would compete with. The backend reads the `.id` and `.finished` files by the
names that the engine gives to them, as the `Supervisor` does, and would have
to change with them.

## Snapshots of a resident program

The nodes of a durable resident program write checkpoints and prune their input
logs only when a round closes, and a round starts only when a trigger comes from
outside the program. `debasher_snapshot_resident` writes that trigger (see
"`debasher_snapshot_resident`: rounds from outside the program" in
`doc/design_doc_resident.md`). With no rounds, the input logs grow until their
size cap stops the nodes. A non-durable program takes no snapshots: the run menu
does not offer "Take snapshot", `/snapshot` refuses it as the tool does, the
dialog of the execution options hides the snapshot period, and `/run` starts no
periodic snapshots whatever snapshot period its execution options hold.

The web UI starts rounds in two ways:

- **"Take snapshot"** starts one round. It runs
  `debasher_snapshot_resident -d <output directory>` within the request, with
  the default timeout of the tool, and shows what its exit code means:
  - 0: the round closed at every node, and the frontend shows its epoch.
  - 2: the round did not close at some node, because the timeout passed (the
    node is down or has a halt open, or is an initiator that has halted or is
    reached only through one), or a trigger could not be written, or the
    program stopped meanwhile. The frontend names the nodes only when the
    timeout passed.
  - 1: an error of usage or setup.

  The action is offered only while the program is `live`, and works as well
  on a program launched from the command line.
- **Periodic snapshots** are off by default, and the user turns them on with
  `executionOptions.snapshotEverySecs`, a field of the execution options of a
  resident program, saved in the topology file. The dialog says what an empty
  field means (no rounds but those of "Take snapshot", and input logs that
  grow until their size cap), and that the period has to be longer than a
  round takes, or each round replaces the one before it and none closes.
  With a period, `/run`, once `debasher_exec` has ended with 0, starts
  `debasher_snapshot_resident -d <output directory> --every <period>`
  detached, in a session of its own, with its output in the snapshot log,
  and answers without waiting for it. The tool ends by itself once no node
  of the program runs, whatever stopped the program, so nothing has to stop
  it and the backend keeps nothing of it. Every launch from the web UI
  starts the tool again, as a program that is resumed needs.

Four rules hold for the periodic snapshots:

- The period cannot change while the program lives, since changing it would
  mean finding the running tool, which leaves no PID on disk. A new period
  applies from the next launch.
- The period is not part of the launch record: it does not change which
  program state the program can resume from.
- The web UI starts one periodic tool for each launch. A second one, started
  by hand on the same output directory, would start rounds that replace the
  rounds of the first. The tool does not refuse it today (see "Future work"
  in `doc/design_doc_resident.md`).
- A round of "Take snapshot" during periodic snapshots replaces the open
  periodic round, or is replaced by the next one, and the tool reports which
  round did not close.

## Observing a live program

A resident program is observed through the same process statuses as a general
one, and through what each node keeps in its execdir: its checkpoints, its input
log, its halted marker and its notice. This section says which actions of
"Execution and observation" apply to a live program and which change.
"Inspecting a node" says what the web UI reads of the state of a node, and "The
FIFOs of a live program" how the user talks to the channels.

**The process statuses.** The canvas colors each node by the status of its
process, read with `debasher_status` every five seconds, as for a general
program (see "Following a run"). The statuses are the same, but mean something
of their own in a resident program. The legend of the canvas says what each
means, except `UNFINISHED_BUT_RUNNABLE`, which the canvas never receives:

- `IN-PROGRESS`: the node is alive, which it still is after a halt and until
  its stop signal.
- `FINISHED`: the node ended cleanly, after a stop in order, by "Stop program"
  or by the escalation of the `Supervisor` after it gave up on another node.
- `UNFINISHED`: the node is down. In a live program, the `Supervisor` is
  relaunching it or has given up on it, or, without a `Supervisor`, it stays
  down until "Relaunch node" relaunches it. In a program that is not live, it
  stopped abruptly.
- `UNFINISHED_BUT_RUNNABLE`: given as `UNFINISHED` by the backend, to the
  canvas and to `get_status` of the MCP server alike, since in a resident
  program no process waits to be run later; the output of `debasher_status`
  is left as the tool printed it.
- `TO-DO`: the node has not been launched.

The status is that of a process, not of each of its tasks: an `array` or
`generator` process is `IN-PROGRESS` while any of its tasks is alive, even
with another one down. What the status does not tell is shown by "Show node
state" (see "Inspecting a node"), for each task, and not on the canvas,
where a status for each task would multiply the reading every five seconds by
the number of tasks. Whether a node that is down is being relaunched or has
been given up is known only to the `Supervisor`, which writes it in its log,
and the web UI does not guess it.

**Inspecting a process.** The actions of "Inspecting a process" apply
unchanged to a node: "Show stdout", "Show scheduler output", which for the
`Supervisor` is its log, "Show options" and "Show inputs and outputs". On a
`standard` process, each action reads the files of its only task; on an
`array` or `generator` process, the action first asks for the task when the
process ran as more than one, as for a general program.

**The notices of the nodes.** A node may leave one notice for whoever watches
the program, `info` or `warning`, which says how it is now, such as that its
configuration file is missing (see "Notices" in `doc/design_doc_resident.md`).
The web UI reads the notices with the process statuses: for a resident program,
the backend runs `debasher_inspect_resident -d <output directory> notices`
together with `debasher_status`, one call for the whole program, and answers
with both. A canvas node with a notice shows a mark of its level, whose tooltip
gives the text, and the summary of "Show node state" shows it, with when it was
set. An `array` or `generator` process has one canvas node for all its tasks: it
shows the mark of the highest level among the notices of its tasks, and the
tooltip lists them, each with its task index, as many as the tooltip can hold.
The mark is dimmed while the process of the canvas node is not `IN-PROGRESS`:
its notice is then that of the latest incarnation of a node that no longer runs,
still worth reading after a failure (a configuration file that is missing, for
example), until a relaunch of the node removes it. A failure of the tool leaves
the canvas without notices, and the statuses are shown as usual.

## Inspecting a node

The process statuses say whether the process of a node runs, not what the
node holds: its checkpoints, its input log and its outbound backlog. This
section describes how the web UI shows them, read only: "Show node state" on
any node but the `Supervisor`, "Show batch runs" on a `ProgramLauncher`, and,
for a `DirectoryWatcher`, which has no view of its own, "Show node state" and
"Show inputs and outputs".

"Show node state", an action of the context menu of a node, shows what the
node keeps in its execdir, read only, in three views:

- The summary: whether the task is alive, finished or down, read as
  `debasher_status` reads it but for the task alone, the epoch of the latest
  checkpoint and when it was written, the halted marker, the size of the input
  log against its cap, how many records lie above the `capture_pos` of the
  latest checkpoint (what the node would replay if it crashed now), the size of
  the outbound backlog against its limits, the cap and the limits being those in
  force for the node, which it writes into its node info file. These are the
  figures that warn of a coming failure: with no rounds, the input log grows
  until its cap stops the node, and with a reader that does not read, the
  outbound backlog grows until its limit stops the node too. The summary also
  shows the notice of the node, if it has one (see the notices of the nodes in
  "Observing a live program"). A node info file older than two heartbeat
  intervals has stopped being written: in a node that is alive, this means
  that it is still replaying its input log or that it runs but does not tick
  (suspended, kept off the CPU, or inside a call that keeps the GIL), and the
  summary shows the age of that file in red, as a warning; in a node that is
  not alive, it is simply the file of its latest incarnation, its age shown as
  any other figure.
- The checkpoints: the list of those that the node retains and, for the one
  chosen, its `node_state`, formatted, together with the messages in transit
  that it holds, `channel_state` and `out_backlog`, counted by port.
- The input log: its latest records, which the user can filter by port, cut at
  the same number of lines as the other outputs. The records above the
  `capture_pos` of the latest checkpoint, all of them when the node has no
  checkpoint, are highlighted. The ports to filter by are the input ports that
  the program model knows (its external inputs and its connected inputs, named
  as the input log records them: the option name without its leading dashes),
  together with the ports of the records read. These add the control port of an
  initiator, the port on which the initiator receives its triggers from the
  `Supervisor` or from a tool: the Supervisor wiring is derived at each
  generation and is not in the program model (see "The Supervisor and its
  wiring").

In a non-durable program the node keeps no checkpoints and no input log, and
`debasher_inspect_resident` refuses the commands that show them (see below), so
the dialog offers the summary alone. The summary says the mode in a row of its
own, in place of the rows of the checkpoints, the halt, the input log and the
replay, and gives `inbound_queue_max_bytes`, the limit that this mode has
instead of the cap of the log. The mode comes from the node info file, which
the node writes, or from the program when the node has written none yet.

The action is offered on every node but the `Supervisor`, which keeps no node
state, and enabled once the node has been launched, whatever the run phase: a
stopped node keeps what it held, which is when it is most worth reading. The
summary shows a figure in red only when it crosses a limit that the engine sets
(a node that is down, a live node whose node info file is older than two
heartbeat intervals, an outbound backlog over the size above which checkpoints
are skipped, skipped checkpoints, an input log at its cap or that cannot be
read), never a threshold that the web UI sets. Each view is read when it is
shown and again when the user asks, never polled, so that a view left open does
not start the engine tool every few seconds.

The backend reads none of these files itself. An engine tool,
`debasher_inspect_resident -d <output directory> -p <process> [-t <index>]`,
reads them for it, with a command for each view (`summary`,
`checkpoint <epoch>` and `log`), and prints what it reads as JSON. The files
of a node follow rules that the tool applies as the node does when it
recovers: a last record torn by a crash does not count, a segment of the input
log that the node prunes while the tool reads it is skipped, and a checkpoint
of another schema version is reported as such. The same tool serves from the
command line (see "`debasher_inspect_resident`: what a node keeps" in
`doc/design_doc_resident.md`).

**The batch runs of a `ProgramLauncher`.** "Show batch runs", an action of the
context menu of a launcher node, lists the batch runs that the node has
registered, one row each: its name, its run directory, its state (registered,
running, finished, failed with its exit code, or stopped before it ended) and
its exit code. From a row the user can read its `launcher.log`, read what
`debasher_status` says of its run directory when the batch run is a whole
general program, and open the run directory as any other path (see "Inspecting a
process"). The state of a batch run is the one that the node itself deduces from
the run directory (see "Launching from the queue on disk" in
`doc/design_doc_resident.md`), and the same engine tool computes it, with a
command of its own, `runs`, from the code of the launcher node, so that the
function that decides the state is written once. Whether a batch run is a whole
general program, or the single process that the option `-process` of the
launcher node names (see "A single process" in `doc/design_doc_resident.md`),
comes from the node info file of the launcher node, as `summary` gives it. The
action is enabled when "Show node state" is. The list of batch runs is read when
the dialog opens and again with Refresh, never polled, as each view of "Show
node state" is. Starting again a batch run that failed is not offered until the
engine has a command for it (see "Future work" in `doc/design_doc_resident.md`).

**A `DirectoryWatcher`** has no view of its own. The files that it has asked
to launch are in its node state, which "Show node state" shows, and the
directory it watches is the value of its option `-watchdir`, which "Show inputs
and outputs" opens.

## The FIFOs of a live program

In a general program the user watches a FIFO defined with `--mirror` through its
mirror log, and talks to a FIFO with plain lines (see "FIFOs"). A resident
program changes both. The engine refuses `--mirror` in a resident program, so
there is no mirror log; the nodes of a resident program read the channels
themselves and keep what they read in their input log, which takes the place of
watching a FIFO for the channels read inside the program. And every line on the
channels of a resident program is an envelope, a JSON object of one line (see
"Control envelope" in `doc/design_doc_resident.md`), so talking to a FIFO writes
and reads envelopes. This section describes both, and then how a line is written
and how it is read.

**Watching a FIFO.** "Watch FIFO" is not offered, since the engine refuses
`--mirror` in a resident program, and there is no mirror log to read. The
input log of a node takes its place for the channels read inside the program:
the records of one port are what arrived through that channel, and reading them
takes nothing from it. What a node writes out of the program, through a
business output with no reader, is recorded nowhere; "Talk to FIFOs" reads it.

**Talking to FIFOs.** "Talk to FIFOs" stays, and changes in what it offers and
in what it writes and reads: envelopes. It is offered while the program is
`live`, whoever launched the program (as for a general program, where the dialog
is offered while a run is in progress on the output directory), and only for two
sorts of FIFO:

- An external input, into which the user writes.
- A business output with no connection, from which the user reads.

The dialog names a FIFO by its process and its label, with no task, so it offers
nothing of a node of an array or a generator, whose FIFOs differ by task (see
"FIFOs"). The MCP tools that talk to a resident program list and reach the same
FIFOs. The backend refuses to write into or read from any other FIFO of the
program, whatever FIFO the client names (`get_talk_role` in
`api/resident_fifos.py`), judged by the saved program and not by the one that
the request carries, which may hold edits made during the run (see "Which
program decides" in "FIFOs"): a write into a business input would mix with the
messages of the node that writes into it, and a read from an output that a node
reads would take messages from that node. The rule is kept in two copies, in the
backend and in the models of the frontend (`listTalkCandidates`), and a shared
case, `test/api/talk_candidates_case.json`, checks both.

The control ports, the manual trigger port of the `Supervisor` and the rest of
the Supervisor wiring are not offered. Their commands have actions of their
own, "Take snapshot" and "Stop program", which number a trigger and send it to
every initiator at once, where a command written by hand into one port would
open a round that never closes.

The dialog has two halves: one writes into an external input, the other reads
from a business output. Unlike the dialog of a general program, the two halves
are not paired, and the user may use either one alone. In a general program a
line written into an input usually brings one line back from an output, and the
dialog pairs them: it writes, and waits for the answer (see "FIFOs"). A node of
a resident program owes no such answer. It may send nothing for a message, or
several messages, or send on its own, from `observe`, and its business output
also carries the `BARRIER` of every round, which answers nothing the user wrote.
A dialog that waited for an answer to each write would block on a node that
sends every third message, and would take a `BARRIER`, or the answer to an
earlier write, for the answer to the last one. And a program may offer only one
of the two sorts of FIFO: a node fed from outside that writes only files, or a
node that sends on its own and takes nothing in. So the user picks an external
input to write into, a business output to read from, or both; writing never
waits for a read, a loop reads the output while the dialog is open, unless the
user pauses it (see below), and what is written and what is read go into one
transcript, in the order in which they happened.

**Writing.** The user gives the payload, and the backend wraps it in a `DATA`
envelope with no sequence number, since what comes from outside the program is
not numbered, and writes it as one line: `{"type": "DATA", "payload": ...}`. The
dialog has two modes. In JSON mode, the default, the user writes any JSON value,
over several lines if need be, which the backend parses and serializes again on
one line, and `process_data` receives it with its type: an object, a list, a
number. Text that is not strict JSON is refused (also `NaN`, `Infinity`, or a
number too large for a float such as `1e999`, which Python's parser takes), and
so is a payload that cannot be written in UTF-8; nothing is written. In text
mode what the user writes is sent as a JSON string. A raw line, text that is not
JSON, is never written, since it would bring the node down. The reader thread of
a port takes a line that does not parse for the fragment that a writer leaves
when it is killed in the middle of a message, and drops it only if the next line
is the `HELLO` with which the next incarnation of that writer starts; in any
other case the line is an error, which ends the reader thread of the port, and
with it the node (see "The resync line (`HELLO`)" in
`doc/design_doc_resident.md`). What comes from outside the program is followed
by no `HELLO`, so one raw line is enough, once anything else follows it.

For the same reason a line is never written in part. The backend writes it with
a single `write()` on a FIFO opened without blocking, which POSIX makes atomic
up to `PIPE_BUF` bytes (at least 512, 4096 on Linux): the whole line goes into
the pipe or nothing does, even when the attempt is given up, and it never
interleaves with a line of another writer of the same input. A message whose
line is longer than that is refused immediately, before the FIFO is opened,
since waiting for a reader would not make it fit. The open and the write are
tried again for eight seconds, and what makes them fail says what is wrong:
nothing holds the read end of the FIFO (its node is down: the `Supervisor` holds
only the business channels between two nodes, never an external input), or the
pipe is full (its node is not reading it). A write ends once the line is in the
pipe, not once the node has logged it, which its input log shows afterwards.

The web UI never writes a `CLOSE` into an external input. A `CLOSE` closes the
port for good, across every resume until the program state is reset, and the
code of the node never learns of it, since no hook reports it (see "Future work"
in `doc/design_doc_resident.md`). An outside source that has nothing more to
send, and wants the node to know it, says so in a `DATA` message instead, with a
payload that the code of the node recognizes, such as `{"end": true}`:
`process_data` receives that message as any other, and decides what to do. That
convention is one between the source and the code of the node, not a mechanism
of the engine.

**Reading.** The backend reads the FIFO one byte at a time, so that it never
takes anything past the line it reads, and decodes each line as an envelope. It
skips the blank lines and the `HELLO` with which every incarnation of a writer
starts, and answers with the type, the sequence number and the payload of the
first other envelope, or with a line that is not one, as it was read (with
replacement characters where it is not UTF-8). The frontend shows the payload of
a `DATA`, with its sequence number, marks a `BARRIER` as the marker of a round
and a `CLOSE` as the end of the writer. The backend opens the FIFO without
blocking, so opening it never waits, and a read sees no end of file while the
node holds the FIFO (see "Ghost connections" in `doc/design_doc_resident.md`);
without it, a read finds nothing, as when nothing has been written. A read waits
two seconds for the first byte of a line, and the frontend reads again at once.
A line started is read to its end, within thirty seconds: its writer writes it
whole, and only a writer that died in the middle of it leaves it cut, which the
dialog reports, pausing the reading.

Reading takes the message from the channel, as it does for a general program,
and so competes with any other reader outside the program. Since each read waits
at most two seconds for a line to start, and the frontend sends the next read as
soon as a read is answered, one read is always in flight while the loop runs.
The user can pause the loop, and nothing is then taken; the read in flight still
ends, and what it took is shown. Closing the dialog ends the loop but does not
stop the read in flight: that read may still take a message from the channel,
and nobody sees that message. The read in flight takes no line that starts more
than two seconds after that read began, and no read follows it, so the loss is
at most one message: the one that the read is taking when the dialog closes, or
the first to start arriving within its two seconds. A business output that
nobody reads fills its pipe, and then the outbound backlog of its node, until
the node fails; "Show node state" shows the backlog growing.

## A program that outlives the tab

A resident program is meant to live longer than any tab that follows it, and
longer than the backend that launched it. The rules of "A run that outlives the
tab" hold for it unchanged; this subsection says what a resident program adds to
them.

**The tab.** Besides "Stop program", "Kill program" and the escalation of the
`Supervisor` also stop the program (see "Stopping a resident program", and
"Restarting and relaunching a node" for the escalation). The message shown when
leaving the editor speaks of a program that is `live`.

**The backend.** The backend going away, by a restart, a crash or a Ctrl-C
in its terminal, neither stops a live program nor cuts a tool that acts on
it in the middle:

- The program runs on its own. Once `debasher_exec` has ended, the nodes,
  the `Supervisor` and the periodic `debasher_snapshot_resident` need
  nothing of the backend.
- Each tool that acts on the program runs in a session of its own
  (`debasher_exec`, `debasher_stop_resident`, `debasher_stop`,
  `debasher_launch_process` and `debasher_snapshot_resident`, once or with
  `--every`), as the batch runs of a `ProgramLauncher` do, so a signal sent
  to the session of the server does not reach the tool. What a tool launches
  inherits the session of the tool, not that of the server: the nodes and
  what the `Supervisor` relaunches, that of `debasher_exec`; a node that the
  web UI relaunches, that of its `debasher_launch_process`.
- Each of those tools writes into a file, never into a pipe, which would
  break when the backend goes away: `debasher_exec` into the run log, the
  periodic snapshots into the snapshot log, and the stop, the hard kill, a
  relaunch and a single snapshot into a temporary file of their own.

Without a session of its own and a file for its output, a stop with
`debasher_stop_resident` cut by the backend going away could leave the
`Supervisor` stopped and the nodes alive, with nobody to relaunch them.

When the backend goes away in the middle of a request, the tool that the
request started still runs to its end, as for a general program: what is
lost is the answer, which the tab never gets. For most requests that is all.
Three requests lose more than their answer:

- A launch: `debasher_exec` ends, but the backend does not write the launch
  record, nor start the periodic snapshots that the execution options ask
  for, both of which it does only once `debasher_exec` has ended with 0. The
  program then takes no rounds but those of "Take snapshot" until its next
  launch, and that launch compares the program with the record of the launch
  before, which errs on the side of asking (see "Launching a resident
  program").
- A round of "Take snapshot": the round closes or not, and the tab is not
  told which. "Show node state" shows whether each node wrote a checkpoint of
  that round.
- A restart of a node in a program without a `Supervisor`: the backend runs
  the stop and then the relaunch, and if the backend goes away between the
  two, the node stays down until "Relaunch node" brings it back (see
  "Restarting and relaunching a node").

**Opening a live program again.** A tab opens a live program by loading it from
its home directory, like any program: its local state (or its program metadata,
for a program still saved as one) gives the output directory, the process
statuses give the run phase `live` (or `launching` while a `debasher_exec` still
prepares it), and every action on a live program is offered, whoever launched
it, another tab or the command line. What the tab does not have is the answer to
a request of another tab; the run log of a launch that it did not make is still
there to read. The period of the periodic snapshots comes from the topology
file, which a save cannot change while the program is `live`, so it is the
period of the launch, unless the program was launched from the command line,
with no periodic snapshots of the web UI; the dialog of the execution options
therefore says that a period applies from the next launch from the web UI.

A live program can be edited in the tab, but not saved (see "Launching a
resident program"). Its changes are saved once it has stopped, and the next
launch compares them with the launch record.

Two tabs on the same live program are not coordinated by the web UI, with
one exception, as for a general program (see "Non-goals" in "Guarantees and
non-goals"). Some of what two tabs could do at once is still kept apart, and
some is not:

- A second launch is refused while there is a run in progress, whichever
  tab asks. Before a launch, the backend and `debasher_exec` both look at
  the lock of the output directory, which `debasher_exec` holds while it
  prepares and launches a run, and at the files that each process leaves in
  its exec directory, which `debasher_status` reads to report the processes
  in progress.
- A restart or a relaunch of a node is refused while another tab launches
  the program: the backend looks at the lock of the output directory (see
  "Restarting and relaunching a node").
- Two relaunches of the same task, the exception, are kept apart by the web
  UI itself: the relaunch lock lets one tab relaunch the task at a time (see
  "Restarting and relaunching a node").
- Two stops with `debasher_stop_resident` at the same time, or one and "Restart
  node", are not kept apart: a single ordered shutdown at a time for each output
  directory is left to the engine (see "Future work" in
  `doc/design_doc_resident.md`).

**What is not guaranteed**, besides what "A run that outlives the tab" says:

- **A restart of the machine.** The program then shows as stopped abruptly,
  since its processes did not end, and "Run program" resumes it. As after a hard
  kill, what the pipes held is lost, which the nodes that read them report as a
  gap in the sequence numbers. Nothing launches the program again when the
  machine starts. That would mean registering the program with the service
  manager of the operating system (systemd on Linux, launchd on macOS), and each
  system has its own. The web UI uses only what works the same way on every
  system.
- **Being told that the program stopped.** A program that stops by itself, when
  its `Supervisor` gives up on a node, while no tab follows it, is not reported
  to anyone. The next tab that opens it sees it in its run phase.
- **A `Supervisor` that nothing supervises.** If the `Supervisor` dies, its
  canvas node shows `UNFINISHED`, and the web UI does not relaunch it: the
  program goes on without relaunches until its next stop, as the failure model
  of `doc/design_doc_resident.md` says (see "Supervising the `Supervisor`" in
  its Future work).

## The canvas of a resident program

The canvas of a resident program draws the same processes and connections as
that of a general one (see "From the store to the canvas"), and shows besides
what a resident program adds: the node kind and the role of each node, the
handles that its options take or not, the Supervisor wiring and the self-loop.
As for the rest of the canvas, this subsection says what the canvas shows and
the rules it keeps, not how it looks: a mark may be an icon, a label or a
shape.

**What a canvas node shows.** A canvas node of a general program already gives
its background to the process status, the style of its border to the options
handler mode and the color of its border, with a badge, to its group. A
resident program has no groups and no `manual` mode, and what it adds is shown
with marks of its own, which take none of those:

| What | How | Why |
|---|---|---|
| the node kind: `FBPProcess`, `ProgramLauncher`, `DirectoryWatcher` or `Supervisor` | a mark in the head of the canvas node, always; that of the `Supervisor` stands apart at a glance | the `Supervisor` is not a business node, and the user does not edit its code |
| an initiator | a mark of its own | rounds start there, and the engine refuses, when it loads the program, a node that no initiator reaches; the user sees it without showing the Supervisor wiring |
| a node that observes the outside world: an `FBPProcess` with a body for `observe`, and every `ProgramLauncher` and `DirectoryWatcher` | a mark of its own | the observe port is a name, not a fifo, and has no handle (see "Observing the outside world" in `doc/design_doc_resident.md`) |
| an `array` or `generator` process | the double border, as in a general program | each of its tasks is a node of its own |
| a notice, `info` or `warning` | a mark of its level in the head of the canvas node, dimmed while its process is not `IN-PROGRESS` | a dimmed notice is that of the latest incarnation of a node that no longer runs (see "Observing a live program") |
| the general program that a `ProgramLauncher` launches, or the directory that a `DirectoryWatcher` watches | a line in the head of the canvas node, one of: the base name of the value of `-pfile` or `-watchdir`, with the whole value in the tooltip (for a command line option, the value that the program options give it for the next run, never the value of the `.opts` of a run, which "Show options" shows); or, in the color of a warning, a note that nothing gives the option a value | the line tells one launcher or watcher from another, and a launcher without a value of `-pfile` stops at its start; without the line, the general program or the directory would show only as a value in the inspector or in the program options |

The color of the border and the badge of a group stay unused in a resident
program, rather than taken for the node kind, so that the same mark never
means two things depending on the type of the program.

**The handles of a node.** Every option has a handle, the inputs along the top
and the outputs along the bottom, as in a general program. A connection can
reach fewer of them in a resident program, only a business output and a
business input (see "The program model of a resident program"), and a handle
shows what the option is:

| Option | Handle | Takes a connection | Mark |
|---|---|---|---|
| business output | along the bottom | yes, as its source | read outside the program, while no connection leaves it |
| business input, or an input that a connection can reach | along the top | one, from a business output | none |
| external input | along the top, with the other inputs | none | written from outside the program |
| configuration option that no connection can reach | hollow | none | a tag after its label: where its value comes from |
| option of the Supervisor wiring, which the program model does not hold | none, unless the wiring is shown | none | marks of its own (see the Supervisor wiring below) |

A business output that no connection leaves has to be read by something
outside the program, or the outbound backlog of the node grows until the node
fails; it is where "Talk to FIFOs" reads. An external input is where "Talk to
FIFOs" writes, and where the activity of the program comes in, which the canvas
thus shows. An input that a connection can reach has its handle before it is
connected too, even while it holds a literal value, such as the index of a task
(`-id ${task_idx}`), which the editor of the option shows.

The handle of a configuration option is hollow so that it does not look like
an input left unconnected. Its tag says where its value comes from: `shaping`
for a task shaping option, `cmdline` for any other command line option, a flag
included, `spec` for an option taken from the process specifications, `flag`
for a flag that the module always gives, and `fixed` for any other value that
the module gives (an output with option channel `none`, or an input that the
class of its node reads by name). The `Supervisor` has among its options the
flag `-no-hold-fifos`, a command line option that script generation writes and
each run sets, although the program model does not hold it.

The side of each handle, and the pair of handles that the canvas moves between
two processes that answer each other, are as in a general program. Every edge
of a resident program comes from a FIFO, so every edge is dashed, which tells
nothing apart here, but keeps one convention for both types of program.

**The Supervisor wiring.** The Supervisor wiring is hidden by default: with
many nodes its heartbeat channels would fill the canvas, and the user edits
none of it. An action of the context menu of the `Supervisor` shows it and
hides it again. Whether it is shown belongs to the tab, like the selection, and
is not saved. A program without a `Supervisor` has nothing to show: the control
ports of its initiators are written by the tools, not by the user, and the mark
of an initiator already says where they are.

The wiring shown is derived from the store, by the same rule with which script
generation derives it: from whether the program has a `Supervisor`, from its
nodes and from which of them are initiators (see "The Supervisor and its
wiring"). The rule exists twice, in the frontend and in script generation, and a
test of each copy reads the same case of a program and its wiring, which keeps
the two topologies in step. Drawing the wiring needs only that topology (whether
there is a `Supervisor`, the nodes and the initiators), not the labels that
script generation gives to its channels, which the frontend therefore does not
repeat: each handle of the wiring on the `Supervisor` is named after its node,
with a small tag after the name that says which channel it is, `heartbeat` or
`initiator`, since both channels of an initiator carry its name; the control
port of an initiator is labeled `control`. The canvas draws:

- a heartbeat channel from every node to the `Supervisor`, a single edge for an
  `array` or `generator` process, drawn as a fanout edge, since the
  `Supervisor` reads its heartbeat channels as a fanout family;
- an initiator port from the `Supervisor` to every initiator, a fanout edge too
  for an initiator of that kind, whose handles, on the initiator and on the
  `Supervisor`, carry a mark of their own instead of the round handle;
- the manual trigger port of the `Supervisor`, as a handle marked as written
  from outside the program, like an external input.

The edges and handles of the wiring are read only: they are drawn apart from
the business channels, cannot be selected or deleted, and accept no
connection, so that the Supervisor wiring is never drawn by hand on the canvas
either. The `Supervisor` itself is placed and moved like any node, and its
position is saved; only its wiring is derived.

**The self-loop.** A self-loop is how a node of a resident program feeds
itself (see "The program model of a resident program"), and the canvas draws it
next to its node: from its output handle, along the bottom, around the right
side of the node, clear of its box, to its input handle, along the top. It
does not take the lane of the back edges to the right of every process, which
joins processes far apart, and along which a node that feeds itself would be
hard to tell in a wide program. Several self-loops of the same node are drawn
apart from each other, each at a height and a distance that follow the place
of its handles, as the back edges that leave the same node are. The same
drawing applies to a self-loop of a general program (see "From the store to
the canvas").

**The structural key and the legend.** The rule of "Keeping the canvas in step
with the store" holds: whatever changes the handles of a canvas node refreshes
the list of canvas nodes, mostly through the structural key, and the canvas
node reads the rest from the store. What a resident program adds follows it
this way:

- The structural key gains, for each process, its node kind, whether it is an
  initiator and whether it observes the outside world, which for an
  `FBPProcess` depends on whether its body of `observe` is empty; for each
  option, which of the sorts of "The program model of a resident program" it
  is (a business output, an input that a connection can reach, an external
  input or a configuration option) and, for a configuration option, where its
  value comes from, which decide how its handle is drawn; and whether the
  Supervisor wiring is shown. The last
  belongs to the tab, not to the program, but it adds and removes handles on
  the canvas nodes, which the canvas library takes only when the list of
  canvas nodes is refreshed.
- One mark is left out of the structural key: the mark that says that a business
  output is read outside the program. Whether the mark is shown depends on
  whether an edge leaves the output, and the edges change with every connection.
  With the edges in the structural key, each connection would refresh the whole
  list of canvas nodes, only to show or hide a mark that adds or removes no
  handle. So the edges stay out of the key, and a canvas node computes the mark
  itself, from the program that the store holds, each time the store changes: a
  connection shows or hides the mark, and the list of canvas nodes is not
  refreshed.

The canvas of a resident program has a legend of its own, which the user folds
as that of a general program (see "From the store to the canvas"). It says what
each process status means in a resident program (see "Observing a live
program"), and what each mark means: the node kind, an initiator, a node that
observes the outside world, a notice and its level, the double border of a node
in `array` or `generator` mode, each task a node of its own, an external input,
a business output read outside the program, a hollow handle and its tag, a port
of a channel of triggers (an initiator port or the control port of an
initiator), and the edges: a FIFO from a business output to a business input,
the route of an edge that goes back up and of a self-loop, a label edge, the
edges of the Supervisor wiring and a fanout edge; and the label of a fanout
family.

# Business tests in the web UI

A program can carry business tests: tests of what each of its processes does
with the values of its options, run on its own, outside any run (see "Business
tests of a program" in `doc/design_doc_engine.md`). The home directory of a
program of the web UI is a program directory for the engine, whatever its name,
since its topology file names the program, and with it the generated script. Its
tests are therefore user files under `test/` in the home directory, which the
program files panel shows and edits. The web UI adds two things on top: it runs
the tests of the program and shows their result, and it writes a test skeleton
for a process, so that a test does not start from an empty file. The MCP server
offers both to an agent, together with the management of user files, so that an
agent that writes a process can also write its tests (see "The MCP tools").

## Running the tests

"Run tests", in the Run menu, runs the tests of the program in its home
directory, in five steps, the last four in the backend (`/run-tests`):

1. **Refuse when the program cannot be tested now.**
   - A program without a home directory: the Run menu asks to save it first
     ("Save the program before running this action.").
   - Another action of the Run menu pending: the Run menu disables all its
     items.
   - A launch or a stop of the tab not answered yet, or, for a resident
     program, a launch of anyone that prepares it: the Run menu disables
     "Run tests", as it does every action that acts on the program.
   - A run in progress: the frontend disables it, and the backend refuses it,
     during a validation too, with the same guard as a save (see "Saving a
     program"). A save is refused during a run, so a test run then could only
     test what was saved before, which may not be what the editor shows; and
     a program whose run lasts days is better tested once it is stopped than
     against a script that the run may not be running.
2. **Find the test runner.** A backend that cannot find `debasher_test`
   refuses the request before the save, so that a refused request writes
   nothing.
3. **Save.** Like "Validate program", "Run tests" saves the program first,
   with its digest (see "The digest of the artifact"), so that the tests run
   the program as it is in the editor: a test reads the generated script,
   never the program model.
4. **Run the test runner.** The backend runs `debasher_test <home directory>` in
   a session of its own (`api/tool_sessions.py`), with the environment of a run
   of the program (its `DEBASHER_MOD_DIR`, see "Environment variables of a
   program"). A program with conda or docker support in its execution options
   gets `--conda-support` or `--docker-support` too, so that the test runner
   prepares its Conda environments and Docker images before the tests, as a run
   would (see "The test runner: `debasher_test`" in `doc/design_doc_engine.md`).
5. **Wait, within a bound.** The tests of a program are meant to be quick, so
   the backend waits for them within the request, as it does for a validation,
   rather than starting them in the background and following them. After
   `RUN_TESTS_TIMEOUT_SECS` (ten minutes) the backend kills `debasher_test` and
   the tests that it runs, all in one process group. Preparing a Conda
   environment or a Docker image for the first time counts in that wait.

   **Limit: a test that runs the whole program.** A test usually runs one
   process, which is killed with it. A test may also run the whole program with
   `debasher_exec`, which starts each process in a process group of its own.
   When the time runs out, the test is killed, but the processes of that run go
   on, and the web UI does not show them. What to do: stop them by hand with
   `debasher_stop -d <output directory>`, giving the output directory that the
   test used.

The answer gives an outcome, from the exit status of `debasher_test`, and its
output, the reports of bats and pytest, cut like the output of any other tool to
its last 10,000 lines (see "Inspecting a process"), where the summary of a
report is:

- `passed` (0), every test passed;
- `failed` (1), a test failed, or bats or pytest could not load a test file;
- `noTests` (77), the program has no test files, with a hint that "Add test"
  writes a first one (`add_test`, for an agent);
- `notRun` (2, or any other status), the tests could not be run, for example
  because bats or pytest is missing from the machine of the backend, or the
  home directory is not a program directory that the test runner
  understands;
- `timedOut`, the wait ran out.

The frontend shows them in the dialog that shows the output of a validation,
with the outcome as its message.

## Adding a test

"Add test", in the context menu of a process, offers to write a test skeleton
for that process into the test directory, and opens it in the program files
panel. It writes nothing on its own: it opens a dialog that names the file it
would write and says what the skeleton is, and the file is written only when the
user confirms. The dialog:

- **Proposes a name**, which the user may change, for example to keep a
  second test file for the same process:
  - for a process of a general program, `<process>.bats`, a process test;
  - for a node whose node kind is `FBPProcess` or `DirectoryWatcher`,
    `test_<process>.py`, a node test, with every dot of a qualified name
    turned into an underscore, since pytest imports a test file as a module
    and a dot would make its name a package path.
- **Refuses a name that the test runner would not run**, before anything is
  written: the name has to be `<name>.bats` in a general program, and
  `test_<name>.py` with a name that Python can import in a resident one,
  always in the test directory itself (`findTestFileNameProblem`). A test file
  under any other name would hold a test that never runs, which is worse
  than an error.
- **Never writes over a file that it finds.** When the named file already
  exists, the dialog says so and offers to open it instead, and writes
  nothing, so that a test the user wrote is not lost. The dialog checks when
  it opens and again on Create, then writes: a file that another client of
  the backend writes between that check and the write is replaced, a limit
  kept since it needs two clients creating the same test at the same moment.
- **Opens what it wrote.** Once the skeleton is written, the program files
  panel shows it, with a line above it that names the file and says to fill
  in its `TODO` marks and then remove the line that makes each test fail.

"Add test" is not offered on a `Supervisor` or a `ProgramLauncher`, which the
node harness does not build (see "Testing a node without the engine" in
`doc/design_doc_resident.md`). It needs a program that has been saved, since
the file goes into its home directory, and it writes the skeleton from the
program as it is in the editor, without saving it.

A test skeleton is written from the options of the process, by a function of
the program model (`frontend/src/models/testSkeleton.ts`), so that the MCP
server writes the same one. Every place that the user has to fill in carries a
comment that starts with `TODO:` and says what goes there, so that a search for
`TODO` finds all of them:

- A process test loads the test helpers and runs the process with
  `debasher_process`, giving each of its options but the flags, in the order of
  the process, one per line: an output option a path under the temporary
  directory of the test, named after its label, and any other input a
  placeholder, `TODO`. A comment above the command lists the description of
  each option, and the flags, which the user adds to the command if the test
  needs them, since Bash ends a command split over several lines at a line
  that is a comment, so a flag commented out in the middle would cut the
  command in two. The test then checks that the process ended with status 0,
  and leaves a `TODO` where it should check what the process wrote.
- A node test builds the node with `load_node`, naming as its inputs the
  business inputs and the external inputs of the node and as its outputs its
  business outputs (see "The program model of a resident program"), and lists
  in a comment the configuration options that `opts` could give. For an
  `FBPProcess`, one test feeds a placeholder packet on the first input and
  checks what the first output sent. In a program in the durable mode, it gets
  two more: one restarts the node after it, and, for a node with an input, one
  checks a replay (`check_replay` with two placeholder messages). A program in
  the non-durable mode gets neither, since its node is never restored from its
  state, and the node harness refuses both. A node with a body for `observe`
  gets one more test, which calls `observe()` and checks what it brought in
  and what the node sent.
- A `DirectoryWatcher` has no input to feed, and cannot be built without the
  directory it watches, so its node test has none of the tests that feed the
  node. Instead, its node test has a test that calls `observe()` and checks
  what the node brings in when a file arrives in the directory, and, in a
  program in the durable mode, one that restarts the node and checks that it
  requests no file twice. Each test gives the node the temporary directory of
  the test as its `-watchdir`, and writes a placeholder file in it. Each
  observes twice before it checks, since a file is complete only once it has
  stayed the same for two observations in a row by default. So a skeleton
  never fails because the node cannot be built, only on the line that makes it
  fail or on a placeholder.

A skeleton is a starting point, not a test, and it says so by failing: each of
its tests ends with a line that fails on purpose (`false` in bats,
`pytest.fail(...)` in pytest), under a `TODO` that tells the user to remove it
once the checks of the test are written. A placeholder alone could not promise
that, since a process may accept any value and end with status 0, so "Run
tests" never reports a skeleton as a test that passes.

The file is written through the program files of the backend, whose
`/write-content`, when the request says `create`, creates a file that does not
exist, with the directories above it, or replaces one that does, keeping the
guarantees of the program files panel (see "Reserved names and user files");
without `create` it writes only a file that exists. After "Add test", the
program files panel reads the tree again at once, without waiting for its next
reading.

# A prompt for the code of a process

The code editor of a process, the editors of the code of its options handler and
of its additional methods, and the node code editor help the user to have an AI
tool write the code. Each composes a code prompt, a text that asks for the code
and gives what the program model knows of the process or the node, for the user
to copy into an AI tool of their choice. The code comes back the way any code
reaches the editor: the user copies it from the answer of the AI tool and pastes
it into the code editor. The web UI calls no AI service and keeps no key:
nothing leaves the machine through the web UI, and the user sees the whole code
prompt before sending it anywhere. The MCP server offers the same code prompt to
an agent, which sends it to its own model, and may not show it to the user first
(see "The code prompt from the MCP server").

The code prompt is offered for:

- the code of a process of a general program (see "What the code prompt
  says");
- the code of the options handler of a process or a node in `array` or
  `generator` mode (see "The code prompt of an array or a generator");
- the additional methods of a process of a general program (see "The code
  prompt of an additional method");
- the code of a node of a resident program other than the `Supervisor`,
  whose code has parts and a contract of its own (see "The code prompt of a
  node").

It is not offered for a sequential process, which has no options to describe,
nor, yet, for the option definition function of a `manual` process or for the
preamble (see "Future work").

## What the code prompt says

A code prompt gives an AI tool what a person would need to write the code
without seeing the editor. After a title that names the process and a sentence
on what DeBasher is, it goes from the general to the particular, each part
under a heading of its own:

1. **The language rules.** How the engine runs the code of a process of the
   language of the process:
   - A Bash process is a function named after the process, which the engine
     calls with the option list as its arguments, and which reads an option
     with `debasher::read_opt_value_from_func_args` and a flag with
     `debasher::read_flag_from_func_args`. It calls the functions of the
     engine by their `debasher::` names, and leaves existing code that uses
     the names without the prefix as it is, since every function that a
     process calls answers to those too (see "Modules and how they load" in
     `doc/design_doc_engine.md`). The function declares its variables with
     `local`, and ends with `return 0` on success and another status on
     failure.
   - The code of any other language is a whole program, in the process file
     that the topology file names, which the engine runs with the interpreter
     of the language (`python3`, `perl`, `Rscript`, `groovy`) as
     `<interpreter> <file>`, with the option list as its command line
     arguments. The program runs from its process file, so it may import a
     file that lies beside that file in the home directory (a Python module,
     for example).
   - In the option list, each option is its label followed by its value, and
     a flag its label alone.
   - What holds for every language: the value of an output option names
     where the process writes what it produces (a file, a directory or a
     FIFO), and what it prints to its standard output goes to a file of the
     task that no other process reads; a FIFO is read until its end, and an
     output FIFO is closed once everything is written, since only then does
     its reader see the end; the processes at the two ends of a FIFO run at
     the same time; and the process ends with status 0 when it succeeds, and
     with another status when it fails.
2. **The program.** Its name and its description.
3. **The process.** Its name, its description and its language, and, in any
   options handler mode but `standard`, that the code runs once for each task,
   with the option list of that task.
4. **The options.** For each option of the process, in its order:
   - its label, its direction and what the code receives for it (the data
     itself, of its data type, or the path of a FIFO or of a value
     descriptor, with the data type of what it holds, or the path of a
     directory), or that it is a flag;
   - its description, and whether it is mandatory, a command line option or a
     task shaping option (which the code cannot read, since no task receives
     it);
   - its literal value if it has one, or where its value comes from: the
     specifications of the process, a shared directory or the process output
     directory, with its subpath;
   - what an option channel other than `none` means for the code. A FIFO is
     closed once written, or read until its end. A value descriptor is
     written, in Bash, with `write_value_to_desc`, and read with
     `read_opt_value_from_func_args`, which gives the value and not the path;
     in another language it is written into the file that the option names,
     and its reader gets the path of that file. A task subdirectory, or the
     process output directory of a process in `standard` mode, exists and is
     empty when the code starts, unless the process has a `reset_outfiles`
     method, which the prompt then says, so the code may write files of fixed
     names into it; the process output directory of a process in `array` or
     `generator` mode, without a subpath, is shared by its tasks and not
     emptied, which the prompt says too. For a process in `manual` mode the
     prompt gives both cases, since only its options handler knows how many
     tasks the process has: with a single task, the process output directory
     is as in `standard` mode; with several, it is shared and not emptied. An
     option on a shared directory gives its path: without a subpath, the
     shared directory itself, shared by every process that names it ("...,
     which every process that names it shares."); with a subpath, a directory
     of the task's own below the shared directory, which exists when the code
     starts and is the only place where the code writes ("... write only into
     it, never elsewhere in the shared directory.");
   - its connections. A connected output names the options that read it,
     with their descriptions, and an unconnected FIFO says that someone
     outside the program is at its other end. A connected input names the
     process and the output option it reads from, with their descriptions,
     and says what the output is: a FIFO, read as it arrives; a value
     descriptor; or else a file. A
     connection between `shared_dir` options pairs no tasks and gets nothing
     more; any other connection to a file gets a sentence on when the process
     runs with respect to its writer, and so how complete the file is:
     - once the writer has finished ("This process runs once `A` has
       finished.");
     - task by task, for two processes in `array` or `generator` mode, or
       `processdeps` that ask for `aftercorr` ("Each task of this process
       runs once the task of `A` with the same index has finished, ...");
       for a `manual` reader of an `array` or a `generator`, once the writer
       has finished unless its options handler connects each task with
       `define_opt_from_proc_task_out` ("..., in which case each task waits
       only for that task of `A`.");
     - when the `processdeps` of the process do not wait for the writer to
       finish well, that the file may not be there whole ("This process runs
       once `A` has failed, so the file may be incomplete or missing."), and
       when they ask the writer both to succeed and to fail, that the engine
       refuses them;
   - for an option of a fanout family, how many options the family has (its
     count source), in one of two ways:
     - the value of a count source option, which the task receives too, since
       it is never a task shaping option ("A fanout family: the options
       `-in0`, `-in1`, ..., as many as the value of `-n`.");
     - without one, the number of tasks of the process at the other end of
       the connections of the family ("... as many as the tasks of
       `split`."). The task then does not receive the number, and the prompt
       adds that it counts the options of the family among its arguments
       ("The task does not receive that number: count the options of the
       family among the arguments.").
5. **The sequential processes**, only for a Bash process of a program that has
   any, since only Bash code can call `seq_execute`:
   - that the process can run each sequential process as a step with
     `seq_execute <name> <args>`, which passes the arguments as they are
     given, waits for the step to end and returns a status other than 0 when
     it fails;
   - each sequential process with its language, or the target of its alias or
     external alias and the labels that its option map renames, whether its
     steps go to Slurm (`sched` is `SLURM`), and its description, the only
     place that tells the arguments it takes, since it has no options, or
     that its arguments are not described;
   - the rules that close the part:
     - call `seq_execute`, not `seq_execute_slurm`: the sequential process
       sets where its steps run;
     - inside a loop that reads its standard input, give a step `/dev/null`
       as its standard input, or the step takes the rest of the loop's input;
     - the engine keeps no record of a step, so a task that runs again runs
       all its steps again: mark each step done with `mark_step_done`, test
       it with `is_step_done`, with an id that holds what the step depends
       on, remove with `unmark_steps` the markers that other inputs left, and
       keep the markers out of the reset with a `reset_outfiles` method;
     - when the steps of a sequential process go to Slurm, such a step runs
       in a new shell, possibly on another machine, so it gets everything it
       needs as arguments, and files, never a FIFO.
6. **The code to complete.** The draft of the code editor, which starts as the
   template when the process has no code, and is the template again when the
   user has emptied the draft, in a fenced code block tagged with the language
   and longer than any run of backquotes in the code. The template already
   reads every option that a task receives, so the code prompt asks to keep
   those lines, to write the code where the template marker is, and to remove
   the marker; without the marker, it asks to change the code as the code
   request says and to keep the rest.
7. **The code request.** What the user wrote in the prompt panel, or, when it
   is blank, to write the code that the description of the process asks for.
8. **How to comment the code**, for whoever reads the code later, in the style
   of the code of DeBasher itself: before each helper function, in Bash, a block
   of `#` comments with what it does, its arguments and what it prints or
   returns, as the modules of the engine and of `data/programs` have; in Python,
   a docstring for each helper function and class; in another language, a
   comment. A comment for each step whose reason does not follow from the code
   (the format of an input, why something is skipped or dropped, a choice made
   so that the code can run again on what an earlier run left), and none that
   only repeats the code. What the comments say is what the program model does
   not hold, and they reach the code editor with the code.
9. **What the AI tool returns.** The whole code (for a Bash process, including
   the line that names its function) in a single fenced code block tagged with
   the language, with nothing else inside the block. The user copies the code
   from the answer and pastes it over the draft, so the answer has to hold all
   of it in one piece: a single block, which the copy button that AI tools
   commonly give each block copies whole; the whole code, not only what changed,
   since what the answer leaves out would be lost; and, in Bash, the line that
   names the function, without which the module would define no function for the
   process.

   Before the form of the code, the code prompt asks the AI tool to ask rather
   than guess: when something that the code depends on is missing or
   ambiguous, such as the format of an input, it puts all its questions at
   once before writing any code, and the user answers them in the AI tool.
   The program model describes the processes and their connections, never
   what the data hold, so an AI tool that had to answer with code at once
   would make up what it does not know. Whether it asks first or not, what
   reaches the code editor is only the code.

The code prompt is in English, whatever the language of the code request,
like the rest of the web UI. It leaves out what does not change the code: the
position of the process, the values of its specifications but `processdeps`
(which decide the sentence on how complete a file read is), its additional
methods but whether it has a `reset_outfiles` method (which decides the
sentence on the output directory: "... its `reset_outfiles` method, not the
engine, decides what is left in it from an earlier run"), and the code of its
options handler.

## Building the code prompt

A code prompt is built by a function of the program model, `buildCodePrompt`
(`frontend/src/models/codePrompt.ts`), which takes four arguments: the program
as it is in the store, the process, the draft of the code editor and the code
request. It depends on nothing outside the program model, so that a test builds
a code prompt without the editor, and the MCP server offers the same one (see
"The code prompt from the MCP server"). For that reason the templates live in
the program model (`frontend/src/models/codeTemplates.ts`), and the code editor
imports them from there. A template names the variable of an option after its
label, the same in every language: without its leading dashes, with each run of
characters other than ASCII letters and digits turned into one underscore
(`-a.b` gives `a_b`), and with `opt_` before a name that is empty, starts with a
digit, or is a reserved word of Python, R or Groovy or a name of the templates
(`-in` gives `opt_in`). Two labels of a process can thus give one name (`-a.b`
and `-a_b`): the template then reads both into the same variable, and the user
renames one of them, a limit kept since such labels are rare and the clash shows
in the template.

The function is pure: the same program, process, draft and code request give
the same code prompt, and the tests compare it with what they expect. The
language rules live in the same module as the templates, so that a change to
how a template reads the options, or to how the engine runs the code of a
language, is made in one place. A test checks, for each language, that the
code prompt carries the language rules of that language and the template of
the process.

The code prompt is built from the draft and from the program in the store, not
from the program saved on disk, so that what the user has edited and not saved,
in the editor or elsewhere in the program, is what it describes.

## The prompt panel

The header of the code editor of a process carries a button with a sparkle
icon, the mark that applications commonly give to what involves AI, and the
tooltip "Prompt for an AI tool". It opens the prompt panel inside the code
editor, beside the code, which stays editable. The prompt panel holds:

- A text box, "What should the code do? (optional)", for the code request:
  what the user wants the code to do, which the code prompt carries under its
  heading "What the code has to do", or, left blank, the code that the
  description of the process asks for. It starts empty when the code editor
  opens, and keeps what is written while the editor stays open.
- The code prompt, read only, composed again whenever the code request or the
  draft changes. The user changes it through the code request, or in the AI
  tool once it is copied.
- "Copy", which puts the code prompt on the clipboard. When the browser does
  not offer the clipboard, as on a page served over plain HTTP from another
  machine, or refuses it, the panel selects the whole code prompt and says to
  copy it with the keyboard.

The prompt panel takes nothing back. The user copies the code from the answer
of the AI tool and pastes it into the code editor, over the draft, as any code
is pasted: the code prompt asks for an answer that this copy brings whole (see
"What the code prompt says"). Pasting changes the draft and nothing else.
"Save" in the code editor hands the draft to the store, and "Cancel" drops it,
with the code that the draft held before. The template is offered only to a
process with no code: once saved, even untouched, the code is the user's, and
the code editor shows it as it is, after a later change of the options too,
and with a template marker left in it. Emptying the code brings a fresh
template back. The web UI does not check the code that an AI tool writes:
validating the program and running its tests do (see "Running the tests").

The editors of the code of a process, of its options handler and of its
additional methods share one dialog (`frontend/src/components/CodeDialog.tsx`),
which shows the draft and, when the user opens it, the prompt panel beside it.
Each editor keeps the draft, and gives the dialog the function that builds its
code prompt. The editor of a `manual` options handler gives none, so it has no
prompt panel. The node code editor, which edits several parts, has a dialog of
its own.

## The code prompt of a node

The node code editor offers the same prompt panel, with the same button, for
every node kind but the `Supervisor`, for which script generation writes all the
code (see "The Supervisor and its wiring"). The code prompt of a node
follows that of a process, with three differences that come from the code of a
node: it is made of parts, it keeps a contract with the runtime library, and it
may inherit hooks from its class. After a title and a sentence on what a
resident program is (which adds, when the program is non-durable, that its
nodes keep no checkpoint and no input log and start afresh after a crash or a
stop), it says:

1. **How the code is put together.**
   - The class of the node, named after its process, the node kind it derives
     from, and the order in which script generation assembles the parts (see
     "Script generation and import of a resident program").
   - That each part is written without the indentation of the class, and a
     hook without its `def` line, under its fixed signature; that the
     constructor calls `super().__init__()` and gives the node state its
     first value; and that the class never declares the ports.
   - For an `FBPProcess`, which hooks it has to give; for a `ProgramLauncher`
     or a `DirectoryWatcher`, that an empty body runs the hook of its class
     and a body replaces it.
   - That the code uses the methods of the runtime library rather than code
     of its own: `self.sleep()` for the pace, `observe` with `self.inject()`
     for what the node sees outside the program, and `self.set_notice()` for
     a notice. Every start of a node begins without a notice, so in the
     durable mode a notice that follows from the node state is set again in
     `restore_node_state`, and in the non-durable mode the notice is set where
     the part of the state that it follows from is set.
   - That what `self.send_data()` and `self.inject()` send is strict JSON, so
     a payload with NaN or an infinity raises ValueError.
   - The rules of a crash and of the state, which follow the durability mode
     of the program. An exception of a hook ends the node, so in both modes a
     message that the node cannot use is dropped with `self.log.warning()`
     rather than raised on, and `observe` raises only for a failure that a
     relaunch mends, such as a stalled connection. Then:
     - in the durable mode, the relaunch replays the messages since the latest
       checkpoint, so a message on which `process_data` raises makes it raise
       at every relaunch, until the `Supervisor` gives up on the node; a
       replay runs `process_data` again, so it is deterministic and the node
       state complete, which `check_replay` checks;
     - in the non-durable mode, the relaunch starts from the initial state,
       and a raise loses the whole state of the node; nothing is replayed, so
       `process_data` may use the clock or random numbers, the two hooks of
       the state stay empty, and what has to outlive the node goes into a file
       of its output directory.
2. **The runtime library.** The node reference of its node kind.
3. **The program**, its name and description, and **the node**: its name, its
   class, its node kind, its description, and whether it runs as several
   tasks.
4. **The ports and options.** Each option of the node by its sort (see "The
   program model of a resident program"), with its description:
   - a business input names the port under which what arrives reaches
     `process_data` and the option of the node that sends it;
   - a business output, the call that sends on it and the options that read
     it, or that someone outside the program reads it, and, for a fanout
     family, its ports and their count source, and, without a count source
     option, that the node counts them in `self.OUTPUT_PORTS`; when a
     `ProgramLauncher` reads it, the form of a request for a batch run, since
     the launcher drops a request that breaks it ("Each message is a request
     for a batch run: ...");
   - an external input, that someone outside the program writes it, and that
     the reader drops a line that is JSON but not a well-formed `DATA` or
     `BARRIER` envelope, so `process_data` receives only the payload of a
     `DATA` ("The reader drops, with a warning in the log, ...");
   - a configuration option, the entry of `self.opts` that gives its value
     and, for a flag, that its name goes into the class attribute `FLAGS`. An
     input that no connection reaches yet is described as a configuration
     option, which it is until one does.

   Of a `DirectoryWatcher` or a `ProgramLauncher`, an option that the class
   looks for by name says what the class does with it, and what that leaves to
   the code (see "The program model of a resident program", and "A node that
   launches a general program" in `doc/design_doc_resident.md`): of an option
   that the class reads, that the class body cannot set it, and, for
   `-watchdir` and `-pfile`, that it is required and that an empty one stops
   the node at its start; of an output that the class sends on, that the code
   does not send on it.

   | Option | Node kind | What the class does with it |
   |---|---|---|
   | `-watchdir` | `DirectoryWatcher` | reads it: the directory that it watches |
   | `-outrequests` | `DirectoryWatcher` | sends on it, for each complete file, what `request_for()` makes of its path: by default a request whose `-infile` is the path and whose run is named after the file |
   | `-pfile` | `ProgramLauncher` | reads it: the general program that it launches |
   | `-process` | `ProgramLauncher` | reads it: the process of that program to launch alone |
   | `-runsdir` | `ProgramLauncher` | reads it: where the run directories go |
   | `-outdone` | `ProgramLauncher` | sends on it the end of each batch run, with its `run_dir` |
   | any business input | `ProgramLauncher` | takes each message on it as a request for a batch run, of the form `{"opts": {...}, "run": "..."}`, both fields optional, which the code prompt gives in full with the rules that the launcher checks |

   A business input that `-outrequests` or `-outdone` reaches says what each
   message holds, so that the node that reads the ends of the batch runs
   finds their results in `run_dir`.
5. **The code to complete.** Every part, under its name: its code, or that it
   is empty (and, for a hook that an `FBPProcess` has to give, required), and,
   for a hook that the node inherits, the inherited code, which an empty body
   runs and a body replaces, or that it could not be read.
6. **The code request**, as for a process.
7. **How to comment the code**, as the runtime library documents its own
   classes: a docstring for each helper function and method, and for each hook
   or method that the node redefines (for a hook, as the first line of its body,
   since a hook part has no `def` line); a comment for each step whose reason
   does not follow from the code (the format of a message, a choice made for the
   recovery of the node or the idempotence of an effect outside the program, why
   something is dropped); a comment in the constructor on what the node state
   holds, which the constructor and the hooks that the mode calls have to
   agree on (`process_data`, `capture_node_state` and `restore_node_state` in
   the durable mode, `process_data` alone in the non-durable mode); and none
   that only repeats the code. A docstring in a part comes back unchanged
   when the module is imported, since import takes each part as text.
8. **What the AI tool returns.** Each part that changes, whole, in a fenced code
   block tagged `python`, under a heading with the name of the part, the one
   that the node code editor gives it; a part that the answer leaves out stays
   as it is. One code prompt serves both a new node, whose constructor,
   `process_data`, `capture_node_state` and `restore_node_state` have to agree
   on the node state, and a change to one hook, and the user pastes each block
   into its part. As for a process, the code prompt first asks the AI tool to
   ask rather than guess.

**The node reference.** The web UI holds no text of its own about the contract
that the code of a node keeps (a deterministic `process_data`, sending only
from it, a complete `capture_node_state` and an exact `restore_node_state`).
The runtime library states the contract, in the docstrings of its classes and
hooks, and the code prompt carries those docstrings, word for word, in its node
reference: the backend parses the modules of the library into their syntax
tree (`ast`), without running them, and takes from the tree the docstrings, the
signatures and the `#:` comments of the class attributes.

- **What it holds.** For each class from `FBPProcess` down to the class of the
  node kind: its documentation, the signature and documentation of each hook
  and method that the code of a node uses, and each class attribute with its
  value and its `#:` documentation.
- **Where it comes from.** `/node-reference` (`api/node_reference.py`), the
  installed copy of the library first, as for the inherited hooks (see "The
  code of a node"), so that what the library says reaches the code prompt with
  no change to the web UI.
- **Which names.** Those that `rtdocs/source/api_resident_nodes.rst` lists, but
  `run`, which script generation calls, and the `Supervisor`; a test keeps the
  two lists in step.
- **When it cannot be read.** A hook or method that the library no longer
  defines, or a class attribute without its `#:` comment, makes the whole node
  reference unreadable; a missing docstring only leaves that documentation
  empty. When the node reference cannot be read, the code prompt says so and
  keeps the rest.

The node code editor reads the node reference when the prompt panel first
opens. `buildNodeCodePrompt` (`frontend/src/models/nodeCodePrompt.ts`) builds
the code prompt, taking as arguments the program as it is in the store, the
node, the draft of every part, the code request and what was read from the
library. It is pure like `buildCodePrompt`; the code editors show it with the
same prompt panel (`frontend/src/components/CodePromptPanel.tsx`), and the node
code editor names the parts as `NODE_CODE_PARTS` in
`frontend/src/models/node.ts` does.

## The code prompt of an array or a generator

Of the four modes of an options handler, two have code for an AI tool to write
and a code prompt: `array` and `generator`. A `standard` options handler has no
code of its own, since script generation writes it whole, and the option
definition function of a `manual` one has no code prompt yet (see "Future
work").

The editors of the code of the options handler of a process, in `array` and
`generator` mode, offer the same prompt panel, with the same button, in a
general program and for a node of a resident program alike. The code that the
user writes there decides what a task of the process is (an element of the
array, or an index up to the number that the code prints), which the program
model holds nowhere but in the descriptions and in the values of the options, so
the code prompt brings both, and the code of the process, which says how a task
uses its options. After a title and a sentence on what a task is, it says:

1. **How the engine runs the code.**
   - For `array`, that the code is written into the `_define_opts` method of
     the process, has to build a Bash array named `array`, one element for
     each task, and is followed by the loop that defines the options of each
     task, whose values can use `${array[$task_idx]}`, `${task_idx}` and any
     variable that the code sets; and that `debasher_exec` runs it each time
     it prepares a run, and maybe more than once within one: when another
     process asks for its number of tasks with `get_process_num_tasks` before
     the code has run in its turn, the engine runs it again in a subshell and
     keeps nothing of that run, so the code builds an array of the same size
     every time, and a file or a directory that it reads stays unchanged while
     the run lasts.
   - For `generator`, that the code is written into the `_generate_opts_size`
     method, has to print the number of tasks and nothing else, and does not
     share its variables with the function that defines the options of a task
     (whose values can use `${task_idx}`), since `debasher_exec` runs it in a
     subshell; that it runs each time a run is prepared, maybe more than once
     (when another process asks for its number of tasks), so the code has to
     print the same number every time; and that, since that function runs
     again inside each task, a file or a directory that it reads has to stay
     unchanged while the run lasts (see "Arrays and option generators" in
     `doc/design_doc_engine.md`).
   - For both, the lines that script generation writes before the code
     (`cmdline`, `process_spec`, `process_name` and `process_outdir`), and how
     to read a command line option with `get_cmdline_opt`; and that a value
     that goes into an option, such as an element of the array, cannot start
     with `-` or `--` followed by an ASCII letter or `_` (a negative number
     can), nor hold a newline, since the engine refuses it and the preparation
     of the run stops.
   - That the code runs while `debasher_exec` prepares the run, before any
     process of the program. So it never opens a FIFO, of a general or a
     resident program: nothing writes it yet, and opening it for reading blocks
     until something does, which would leave `debasher_exec` waiting, and
     whatever it read would be taken from the reader of the FIFO. Nor does it
     read what a process of the program produces, which a first run does not
     find and a later run finds as an earlier run left it. It may read what
     exists before the run, such as a file or a directory given on the command
     line; the number of tasks typically comes from a command line option.
   - That a process with as many tasks as another one takes that number with
     `get_process_num_tasks` instead of computing it again, which would repeat
     the rule by which the other process counts its tasks (any process can be
     asked, once per code; one in `generator` mode is the cheaper to ask, see
     "Arrays and option generators" in `doc/design_doc_engine.md`). Then, as a
     hint for the number of tasks, the prompt names the processes whose tasks
     this process reads one by one: those in `array` or `generator` mode with
     an output connected to an input of this process, each with its own
     options handler mode, which may differ from that of this process ("This
     process reads, task by task, the tasks of: `split` (`generator` mode).").
     Their number of tasks is usually the one that this process needs. A
     connection between two `shared_dir` options is not counted: it only says
     that the two processes use the same shared directory, and pairs no task
     of one with a task of the other.
2. **The program** and **the process**, with its options handler mode.
3. **The options**, as in the code prompt of a process: their values show
   what a task needs, such as an input option whose value is
   `${array[$task_idx]}`.
4. **The code of the process**, for context only; or, since the options handler
   is often set before the code is written, when the process has no code (for
   a node, when no part has code), that the code is not written yet; or that
   the process takes its code from an alias or an external alias. For a node of
   a resident program, whose options handler may be `array` or `generator` too,
   the parts of the node that have code, under their names, each task being a
   node of its own.
5. **The code to complete**: the draft, or, when there is none, "Empty: write
   it from scratch". A draft that is still the first code of the editor counts
   as none: the comment `# TODO: return the number of tasks` of a generator, or
   the first `tasks(run)` of a tasks file in Python.
6. **The code request**, or, when it is blank, a request that follows from the
   mode: to build the array (in Python, to return its elements), or to print
   the number of tasks (in Python, to return it), as the description of the
   process and the values of its options call for.
7. **How to comment the code**, as in the code prompt of a Bash process (see
   "What the code prompt says"), with a comment at the start of the code on what
   a task of the process (or node) is, and where the number of tasks comes from.
8. **What the AI tool returns.** First, as in every code prompt, the rule to
   ask rather than guess (see "What the code prompt says"). The rule matters
   most here: what a task of the process is (for example one task for each
   file of a directory, and which directory; or where the number of tasks
   comes from) is seldom written in the descriptions or the values of the
   options, so an AI tool that guessed would make it up. Then the form of the
   answer: the whole code in a single fenced code block tagged `bash`, without
   the lines that script generation writes before it.

`buildOptionsHandlerPrompt` (`frontend/src/models/optionsHandlerPrompt.ts`)
builds the code prompt, taking as arguments the program, the process, the mode
(`array` or `generator`), the draft, the code request and the language of the
code (Bash or Python). It is pure like `buildCodePrompt`, and reuses the
description of the options of `buildCodePrompt`.

The code of an array or a generator may also be a tasks file in Python: one
function, `tasks(run)`, in a file of its own, which the engine runs in place of
the Bash code (see "Python function files" in `doc/design_doc_engine.md`).
Working out the tasks often means reading a table or a JSON file, or filtering
the files of a directory, which Python does in fewer lines and with fewer traps
than Bash. The editor of the array or of the generator chooses the language,
and the code prompt follows it: for a tasks file in Python, the same parts
carry the rules of the engine for it:

- the file defines `tasks(run)`, which returns the elements of the array
  (strings, numbers or paths) or the number of tasks;
- `run` reads the command line of the run, the name of the process and its
  output directory;
- the options of each task are still defined in Bash, from
  `${array[$task_idx]}` and `${task_idx}`;
- the function runs at the same moments as the Bash it replaces, with the
  Python of DeBasher rather than in the environment of the process, and an
  exception or a value of the wrong kind stops the preparation of the run;
- the directory of the file is first on `sys.path`, so the file can import
  files beside it, which take names of their own: a file named after a module
  of the standard library is either not the one imported, when
  `debasher_run_py_func` has loaded that module already (`os`, `re`,
  `collections`, ...), or hides the real module;
- the text of an element of the array that goes into an option follows the
  rule on the values of the options above (no leading `-` or `--` before a
  letter, no newline);
- that, since Python cannot call `get_process_num_tasks`, a process whose
  tasks follow those of another one is better shaped in Bash.

The comment asks for a docstring of `tasks`, and the answer is the whole file,
tagged `python`.

## The code prompt of an additional method

The editor of each additional method of a process (`reset_outfiles`, `post`,
`skip`, `conda_envs` and `docker_imgs`) offers the same prompt panel, with the
same button. An additional method is a Bash function, whatever the language of
the process, which script generation writes as `<process>_<method>()` around the
body that the user gives, and which the engine calls at a moment of its own,
with arguments of its own, and expects something of it:

- `skip` skips the task when it returns success;
- `post` runs whether the process function succeeded or failed;
- `conda_envs` and `docker_imgs` run once for the process and only make sure
  that an environment or an image exists.

The code prompt says so, after a title and a sentence on what a method is:

1. **How the engine runs the method.** That it is a Bash function whose body
   alone is written, and the rules of the method: when the engine calls it, with
   which arguments (the options of the task for `reset_outfiles`, `post` and
   `skip`, none for the others), what it has to return or print, and what
   follows from it, such as that a process at either end of a FIFO must not be
   skipped, since the process at the other end would wait forever for it to open
   the FIFO.
2. **The program** and **the process**, with whether it runs as several
   tasks.
3. **The options**, described as in the code prompt of a process, with one of
   two introductions. `reset_outfiles`, `post` and `skip` receive the options
   of the task as their arguments, and the method reads the options as a Bash
   function does, whatever the language of the process (a skip file in Python
   reads them through `task`, the same way): an option on a value descriptor
   gives the value that the file holds, not the path of the file. `conda_envs`
   and `docker_imgs` receive no argument; the code prompt still lists the
   options, as what the code of the process reads, since the options show what
   the method has to prepare.
4. **The code of the process**, for context, as in the code prompt of an
   options handler: a method acts on what the process does, such as the file
   that `reset_outfiles` removes or the environment that `conda_envs` declares
   and the process activates.
5. **The code to complete**, or that it is empty.
6. **The code request**, or, when it is blank, to write the method that the
   description and the code of the process call for.
7. **How to comment the code**, as in the code prompt of a Bash process (see
   "What the code prompt says"), with a comment at the start of the body on what
   the method does for this process, and why when it is not obvious.
8. **What the AI tool returns.** After the rule to ask rather than guess, the
   whole body in a single fenced code block tagged `bash`, without the line
   that names the function and the braces around the body.

For a skip file in Python, the first part says instead:

- that the file defines `skip(task)`, which returns `True` to skip the task
  and `False` to run it, with anything else or an exception failing the
  task;
- how `task` reads the options of the task (a value descriptor read for its
  value);
- that the file runs with the Python of DeBasher, with its own directory first
  on `sys.path`, and that the files beside it take names of their own rather
  than those of modules of the standard library;
- the rules of `skip` that do not depend on the language, which
  `PYTHON_SKIP_RULES` takes from the same list as `PROCESS_METHODS`.

The comment asks for a docstring of `skip`, and the answer is the whole file,
tagged `python`.

The Conda environments and the Docker images given as data have no code
prompt: while the editor shows the data, it has neither the button nor the
prompt panel. Switching from the body to the data closes the prompt panel and
drops the code request; the draft of the body and the data are both kept while
the editor stays open.

The rules of each method are those of the engine (see "Processes and their
methods", "Executing a task", "When one end fails" and "Conda and Docker
environments" in `doc/design_doc_engine.md`). Unlike the node reference, which
the backend reads from the runtime library, they cannot be read at run time, so
they are kept in one file, `frontend/src/models/processMethods.ts`, together
with what the editor of the method shows: `PROCESS_METHODS` holds the rules and
the summary of each method, and the same file holds the rules and the summary of
a skip file in Python and the summaries of the Conda environments and Docker
images given as data. A change of a rule is thus made next to the text of the
editor that states the same rule. `buildMethodPrompt`
(`frontend/src/models/methodPrompt.ts`) builds the code prompt, taking as
arguments the program, the process, the method, the draft, the code request
and, for `skip`, the language of the code (Bash or Python). It is pure like
`buildCodePrompt`, and shares parts with the code prompts of a process and of
an options handler.

# Editing a program from an agent: the MCP server

The MCP server lets an agent, such as Claude Code, work on a program as a
person does in the editor. Each thing that a person does in the editor and an
agent needs (read a program, edit the program, run the program, follow the run)
is an MCP tool, which the agent calls with named parameters and which answers in
text. To do its work, the MCP server sends the backend the requests that the
editor sends: the MCP server is a second client of the backend, beside the
frontend.

The agent is Claude Code, started on the program with `debasher_claude` (see
"Claude Code on a program"), or any other agent with which the user registers
`debasher_mcp`.

This section starts with what the editor and the agent share: the code that
edits a program, and the program itself, on disk. It then covers what an agent
knows of DeBasher, the architecture of the MCP server, how an agent names
programs, processes and options, how the edits of an agent are applied, the MCP
tools, the code prompt that the MCP server gives, and how the MCP server is
built, installed and tested.

## One code for the editor and the agent

The design of the MCP server follows from one rule: the MCP server edits a
program with the same code as the editor. The edits, their validation, the rule
of which groups the edits touch and the normalization live in
`frontend/src/models/` (see "Screens and the store"). The MCP server is
therefore written in TypeScript and imports that code, rather than repeating the
code in another language. For the same reason, the MCP server sends its requests
with the frontend's own clients of the backend (`frontend/src/api/` and
`frontend/src/storage/`).

The files of `frontend/src/models/` hold the types of the program model, the
functions on those types and the logic of the editor that needs no screen (run
phases, code prompts, what the Help menu offers). None of these files but the
tests imports React, nor the rest of the frontend that depends on React or on
the backend (the clients of the backend, the store, the components, the
adapters, React Flow), so that the MCP server can import any of those files;
`frontend/src/models/purity.test.ts` checks the imports of each file.

Apart from that code, the MCP server relies on what the editor relies on:

- the distinct option labels (see "Processes and options");
- the guards of the backend against a run in progress (see "Saving a
  program");
- the digest of the artifact (see "The digest of the artifact");
- the resolution of named edits (see "Programs, processes and options by
  name");
- the placement of processes (see "From the store to the canvas").

## The editor and the agent on one program

The program lives on disk, in its home directory, as its artifact (see "The home
directory"); neither the backend nor the MCP server keeps the program in memory
between two requests. The editor and the MCP server work on that program in two
different ways:

- **The editor**, in each tab, loads the program into its store when the
  program is opened (see "Screens and the store"), applies each edit there,
  and writes the program to disk only when the user saves it. Until then, the
  program on disk lacks the unsaved changes of the tab.
- **The MCP server** holds no program between two calls: each MCP tool that
  edits starts from the program on disk and saves its result there before it
  answers, unless called with `dry_run` (see "Edits from an agent").

The two meet on disk, through the digest of the artifact (see "The digest of
the artifact"):

- an agent sees the program only as saved, never the unsaved changes of a tab;
- the editor reads the digest every few seconds: after a save of the agent, a
  tab with no unsaved changes loads the program again on its own, and a tab
  with unsaved changes lets the user choose, in a banner, between the program
  that the agent saved and the changes of the tab;
- a save that carries another digest than the one on disk is refused, from the
  editor as from the MCP server, so that neither the editor nor the agent
  overwrites a save of the other without knowing.

## What an agent knows of DeBasher

A language model knows little of DeBasher on its own. An agent that works on a
program learns what it needs from texts that DeBasher gives it. This section
gathers those texts: what each one tells the agent, which agents get the text,
and where this document describes the text.

The MCP server only answers calls: the agent chooses which MCP tool to call, and
when to ask for a code prompt. Any agent gets three of the texts from the MCP
server. The other three come from `debasher_claude`, the command that starts
Claude Code on a program with the MCP server and the plugin of DeBasher:

| The text | What it tells the agent | Who gets it | Described in |
|----------|-------------------------|-------------|--------------|
| the description of each MCP tool and of its parameters | what the MCP tool does, what it takes and the rules it keeps, such as the channel that an input takes when the MCP tool `connect` connects it | any agent, when it connects to the MCP server | "The MCP tools" |
| the answers of the MCP tools | the program as saved, what the library offers, what a run and the tests left and, for a call that is refused, the reason | any agent, at each call | "The MCP tools" |
| the code prompt | the rules for the code of one process or node, with its options and connections | any agent, when it calls `get_code_prompt` | "The code prompt from the MCP server" |
| the reference, `reference/concepts.md` | a summary of DeBasher: programs, processes, options, connections, resident programs, business tests and running | Claude Code with the plugin, when the first skill of a session starts | "The plugin of DeBasher" |
| the skills | in which order to work, what to ask the user first, and the rules of DeBasher that matter most for that work | Claude Code with the plugin: the description of each skill from the start, the rest when the skill is called | "The plugin of DeBasher" |
| the line added to the system prompt | among other things, the home directory of the program, that the MCP tools see the program as saved, and what ends the session | Claude Code started by `debasher_claude`, at the start | "The launcher" |

Two limits follow from the table:

- **Some code has no code prompt**: the preamble, the function that defines the
  options of a process in `manual` mode (see "Options handler modes"), and the
  code of a sequential process (see "A prompt for the code of a process"). For
  that code, an agent has the descriptions and the answers of the MCP tools and,
  with the plugin, the reference and the skills. The same holds for a business
  test, which starts from the skeleton that the MCP tool `add_test` answers, and
  for the Python description of a program, for which the plugin points to the
  pages of the SDK.
- **An agent without the plugin has less to go by.** A user may register
  `debasher_mcp` with an agent by hand (see "Building, installing and testing").
  That agent gets the first three texts of the table, and none of the other
  three.

A rule of DeBasher that changes, or a new one, has to reach the agent through
these texts, and several of them may tell the same rule. A reviewer that Claude
Code runs on a change to DeBasher itself, `ai-guidance-reviewer`
(`.claude/agents/`), looks for what the change left out of date in the first
five.

## Architecture of the MCP server

The MCP server is a Node.js program, `debasher_mcp`. The agent starts the MCP
server as a child process, writes each call of an MCP tool to the standard
input of that process, in the Model Context Protocol, and reads each answer
from the standard output of the process.

Like the backend, the MCP server keeps nothing in memory from one call to the
next (see "The backend keeps no state").

The MCP server reaches the backend over HTTP:

- at a URL given on the command line of the MCP server (`--url`), by default
  the one where `debasher_webui` listens;
- through the endpoints that the frontend uses: `programs` to load, save and
  import a program; `processes` to look up the processes that the modules of
  the preamble define, to check a process name with the engine, and to read
  the node reference and the hooks that a node inherits; `execution` to run,
  observe and stop a program; and `program_files` to list, read, write, move
  and delete the user files of the home directory;
- with the requests of the frontend's own clients, which name an endpoint by
  its path alone (`/api/programs/load`). In the browser, the browser completes
  the path with the address of the page, which the backend served. Under
  Node.js there is no page, so the MCP server completes each path with the URL
  of the backend before the request is sent (`sendRequestsTo` in
  `frontend/mcp/src/backend.ts`);
- with the token of the backend, which the MCP server reads from the token file
  (see "The token file").

The backend has to be running: the MCP server starts nothing, and a call that
cannot reach the backend says so. The MCP server widens nothing either: the
backend already runs the engine's tools, as the user who started the backend,
for whoever holds the token, and the MCP server is reached only by the agent
that started the MCP server.

The code is in `frontend/mcp/src/`:

| File | What it holds |
|------|---------------|
| `backend.ts` | the clients of the backend gathered into one object; the tests replace that object with a fake one |
| `fakeBackend.ts` | the fake client of the backend that the tests use, with the programs in memory |
| `tokenFile.ts` | the source of the token: the token file of the port of the backend |
| `editing.ts` | the steps of an edit (see "Edits from an agent") |
| `describe.ts` | the text that shows a program |
| `schemas.ts` | the parameters of the MCP tools |
| `tools.ts` | the MCP tools themselves |
| `server.ts`, `main.ts` | the registration of the MCP tools with the MCP library, and the command line |

## Programs, processes and options by name

An agent names what it acts on as a person would, never by an internal id:

- a program by its home directory;
- a process by its name;
- an option by its process and its label;
- an edge by its two ends, each a process and a label.

Names of processes are unique in a program, whatever the case (sequential
processes included), and the labels of the options of a process are distinct
(see "Processes and options"), so a process name, and a process name with a
label, are enough. A program that still holds repeated labels is refused by an
MCP tool that names one of them, until the user relabels them.

A **named edit** is an edit written with names: `{op: "connect", from: {process:
"a", option: "-outf"}, to: {process: "b", option: "-in"}}`. `resolveNamedEdits`
(`models/programRefs.ts`) resolves a list of named edits into edits, giving new
ids to what they add. It resolves each named edit against the program that the
edits before it leave, so that a named edit may name a process or an option that
an earlier one added. It stops at the first name that matches nothing, or at a
label that two options of a process share (a process of the program, or one that
the named edit adds), saying which named edit it is.

Beyond the edits, a named edit:

- adds, changes or removes one sequential process by its name, which resolves
  into one edit that replaces the whole list of sequential processes;
- names the count source option of a fanout family by its label, or takes it
  away with an empty label;
- when it changes the label of an option, also gives the option the direction
  that follows from the new label, as the editor of an option does.

Of a field that holds an object, such as the computational specifications of a
process, the code of a node or the execution options of the program, a named
edit gives only the fields that it changes, and the others keep their values;
a map, such as the program options, is given whole. A named edit that adds a
process may carry what the library brings for it, as the dialog that names a
new process does. An option of such a named edit whose label is that of an
option the new process already has (an option of the library process, or one
that the class of a node relies on, such as `-outrequests` of a
`DirectoryWatcher`) gives that option its fields instead of adding a second
one.

Resolving a named edit replaces each name of something that already exists by
its id:

- a process name, by the id of that process;
- a label of an existing option, by the id of that option;
- the two ends of a new connection, each by the ids of its process and its
  option;
- the two ends of an existing connection, to remove that connection or change
  how it is drawn, by the id of that edge;
- the label of a count source option, by the id of that option of the same
  process.

For example, the named edit

```
{op: "updateOption", process: "b", option: "-ind-ith",
 changes: {countSource: "-w"}}
```

becomes

```
{op: "updateOption", processId: <id of b>, optionId: <id of -ind-ith of b>,
 changes: {countSourceOptionId: <id of -w of b>}}
```

Resolving checks names only, as above, and that the options of a new process
give each label once, since two named options of one label would fill one
option: whether the edits are allowed (a valid label, a connection that the
engine accepts, and the like) is for `validateEdits`. The answers of the MCP
tools name things the same way and show no ids.

## Edits from an agent

An MCP tool that edits a program goes through the steps below, with the
functions that the store uses (`editProgram` in `frontend/mcp/src/editing.ts`),
and answers where the store would open a dialog. A step that refuses ends the
call, and nothing is saved: the edits are applied whole or not at all.

1. Load the program from its home directory, with its digest (see
   "The digest of the artifact"), and normalize it as the store does.
2. Complete the processes that the named edits add with what the library has
   for them, as the dialog that names a new process does:
   - in a general program, a process that a module of the preamble defines
     comes with its description, options and code;
   - in a resident program, a node that a module defines comes with what that
     module brings, whatever node kind the call gives (a node kind other than
     the module's is refused), and a node that no module defines needs its
     node kind, or the call is refused;
   - a preamble that the tools of the engine cannot read (see "Script
     generation and import of a resident program") ends the call with the
     reason that the backend gives. The dialog adds the process empty in that
     case, and an agent would not notice that the library of the preamble was
     not read.
3. Ask the backend whether the engine accepts each name that the named edits
   give to a process or a sequential process. The first name that the engine
   does not accept ends the call, with the reason that the backend gives (see
   "Processes and options").
4. Resolve the named edits into edits.
5. Check them with `validateEdits`; a problem ends the call with the list of
   problems.
6. Find the groups that they touch with `findGroupsTouchedBy`. Where the store
   asks the user, the MCP tool refuses, naming the program each group came
   from, unless the call says `detach_groups`, in which case the groups are
   dissolved with the edits, as when the user agrees.
7. Apply them with `applyEdits`, which normalizes the result.
8. Save the program, naming the digest it was loaded with. A save refused
   for its digest ends the call with the message of the backend's conflict,
   followed by the instruction to read the program again with `get_program`
   and to call the tool again, the instruction that every MCP tool that saves
   the program before it acts (to run, validate or test it) gives as well
   (see "The digest of the artifact").

An MCP tool called with `dry_run` stops before the save and answers with a
**proposal**:

- the lines that the edits would add to the program and remove from it, each a
  line that says on its own what it belongs to (a process, an option of a
  process, a line of the code of a process, a connection);
- the groups that the edits would dissolve;
- as structured content beside the text, the edits themselves, already
  resolved.

A saved edit answers with the same lines and the groups that it dissolved, and
no digest: the next call loads the program again, with the digest then on disk.

A process added by an agent has no position chosen by hand. The MCP server
places it with `findNextFreePosition`, each process that a call adds after the
ones before it, and a program that it imports with `layoutProcesses`, so that
the canvas shows every process apart (see "From the store to the canvas"); an
agent can move a process afterwards, or lay out the whole program again in
layers.

## The MCP tools

Each MCP tool answers with short text, meant for the language model that drives
the agent to read, not with the program model as JSON:

- a program is shown as its processes with their options and their
  connections, one per line (a label edge marked as such);
- the output of a process is cut to its last lines unless the call asks for
  more;
- a call that is refused, or that the backend fails, answers with the reason
  as an error.

The MCP tools are grouped by what they do.

- **Reading.**
  - `get_program`: the settings of the program, its processes, its sequential
    processes and its connections.
  - `get_process`: one process or sequential process in full, its code
    included.
  - `get_code_prompt`: the code prompt of a piece of code of a process (see
    "The code prompt from the MCP server").
  - `import_module`: imports a DeBasher module (a `.sh` file), places its
    processes and derives its connection sentinels as the store does on load,
    and saves the program into a new home directory.
- **The library.** `search_library` and `get_library_process` list and describe
  the processes, or in a resident program the nodes, that the modules of the
  preamble define, through the `processes` endpoints. `get_library_process`
  shows each option as `get_process` shows it once `add_process` has added the
  process, since it describes the process that `add_process` would make. A
  preamble that the tools of the engine cannot read makes both fail with the
  reason that the backend gives, as `add_process` does (see "Edits from an
  agent").
- **Editing.** Each tool of this group but `create_program` takes `dry_run` and
  `detach_groups`.
  "Add program" is not offered.
  - `create_program`, which takes the durability mode of a resident program
    and, like `import_module`, refuses a directory that already holds a
    program, since a save of a program not loaded from a directory replaces
    what is there (see "The digest of the artifact").
  - `add_process`, `update_process`, `remove_process` and `move_process`
    (which, with `layout`, lays out every process again in layers).
  - `add_option`, `update_option` and `remove_option`.
  - `connect` (which may make a label edge, see "Label edges"), `disconnect`
    and `set_connection_display`, which switches a connection, with the other
    connections into the same input, between a line and a label edge.
  - `set_program_settings`: name, description, preamble, environment
    variables, output directory, execution options, program options, shared
    directories and the durability mode of a resident program.
  - `set_seq_processes`, each of whose entries adds the sequential process it
    names, or changes or removes it if it exists.
  - `apply_edits`, which takes a list of named edits and applies them whole or
    not at all.
- **Running.**
  - `validate_program`: validates the program and checks its options, as the
    Run menu does.
  - `run_program`. The launch of a general program runs in the background,
    and the first readings of the process statuses after it may still show
    the run before, so `run_program` answers once they report a run in
    progress, or show statuses other than those before the launch (mostly of a
    run that already ended), or after a few seconds. A run in progress with no
    process `IN-PROGRESS` usually means that `debasher_exec` is still
    preparing it, and the statuses may still be those of the run before; the
    answer then says that no process is running yet, instead of listing them.
    A reading of the statuses that fails before the launch ends the call with
    nothing launched; a reading that fails after the launch gives an answer
    that says the run was launched and its statuses could not be read.
    A resident program whose output directory holds program state that this
    program may not have produced (see "The directories of a resident
    program") is launched only when the call says `resume_changed_program`, as
    the Run menu asks; the answer of the refusal says so, and that
    `reset_program_state` starts afresh instead.
  - `stop_program`: stops a resident program with `debasher_stop_resident`,
    or with a hard kill when the call says `kill` and `confirm`. A general
    program is always stopped with a hard kill (`debasher_stop`), so `kill` on
    a general program is refused. The tool is refused when a general program
    has no run in progress or a resident program is not live, as the Run menu
    offers no stop in either case.
  - `get_status`: the process statuses; for a resident program, its run phase,
    the notices of its nodes and, once stopped, whether it stopped in order or
    abruptly, with where to read the cause; for a general program, what a
    single reading says, since the run phase of a general program needs
    earlier readings, which the MCP server does not keep.
  - `get_process_output`: the standard output, the scheduler output, the
    options or the resolved options of a process, or of one of its tasks.
  - `get_process_tasks`.
  - `reset_output_dir`: deletes what a run left; refused on a resident
    program, which `reset_program_state` resets instead (see "The directories
    of a resident program").
  - `reset_program_state`: sets the program state aside or deletes it.

  `reset_output_dir`, `reset_program_state` and a hard kill with
  `stop_program` are refused unless the call says `confirm`: they delete what
  a run left, set the program state aside or delete it, and lose what the
  FIFOs held.
- **Resident programs.**
  - `inspect_node`: the summary of a node, a checkpoint, its input log, or the
    batch runs of a launcher node.
  - `snapshot`.
  - `restart_node`, refused unless the call says `confirm`, with the warning
    that "Restart node" asks the user to confirm.
  - `relaunch_node`, whose description says to read the scheduler output of the
    node first, since the relaunch rewrites it.
  - `list_fifos`, `write_fifo` and `read_fifo`, which talk to the FIFOs that
    "Talk to FIFOs" offers, with its rules, which the backend enforces too (see
    "The FIFOs of a live program").

  `restart_node` and `relaunch_node` are offered on the nodes on which the
  canvas offers them, and refused unless the program is `live`, as the canvas
  offers them disabled otherwise.

  The durability mode of a resident program changes what some MCP tools do:

  - `run_program` refuses program state that a run in the other mode left,
    which the engine does not resume: the way out is a reset of the program
    state, or another output directory;
  - `snapshot` refuses a non-durable program;
  - `inspect_node` refuses `checkpoint` and `log` on a node of a non-durable
    program, which keeps neither;
  - `restart_node` and `relaunch_node` start a node of a non-durable program
    with its initial state;
  - `stop_program` stops a non-durable program without a halt, and its next
    launch starts every node afresh.
- **Business tests.**
  - `run_tests` runs the tests of the program as "Run tests" does (see
    "Running the tests"), and answers the test outcome and the last lines of
    the output.
  - `add_test` writes the test skeleton of a process as "Add test" does (see
    "Adding a test"), under the name that "Add test" proposes or under one
    that the call gives, which follows the same rules. It refuses a file that
    exists, and answers the path and the content of the file it wrote.

  An agent writes and fixes the tests with the tools for user files, and the
  files that the tests read as well. Those tools act on any user file, not only
  on tests.
- **User files.** These tools manage the user files of the home directory as
  the program files panel does (see "Reserved names and user files"), through
  the endpoints of the backend that the panel uses.
  - `list_program_files` and `read_program_file`.
  - `write_program_file` creates or replaces a file, with the directories above
    it (`/write-content` with `create`, see "Adding a test").
  - `move_program_file` creates the directories above the new path and never
    replaces what is there.
  - `delete_program_file` deletes a file, or a directory with everything in it,
    which cannot be undone, so it is refused unless the call says `confirm`, and
    the refusal says what would be deleted.

  The backend refuses, for the MCP server as for the panel, a reserved name
  and a path that leaves the home directory, and a write, a move or a deletion
  of the topology file or the generated script, which it lists and reads.

The backend keeps the guards of the editor, and the MCP tools rely on them.
Some MCP tools also refuse before they send the request of the action, in
cases in which the Run menu offers no action:

- `run_program`, while `debasher_status` says that a run is in progress;
- `reset_output_dir`, on a resident program, before it asks for `confirm`;
- `stop_program`, when there is nothing to stop, and with `kill` on a general
  program, which is always stopped with `debasher_stop`;
- every MCP tool that acts on a run, on a program with no output directory.

The backend refuses, for any client:

- a second run on an output directory;
- the two directories of a program in one;
- a save, a reset of the output directory or a change of it while there is a
  run in progress;
- a write, a move or a deletion of a file that the topology file names, or of a
  directory that holds one, while a run or a validation is in progress (see
  "Reserved names and user files");
- a reset of the output directory of a resident program at any time.

## The code prompt from the MCP server

The MCP tool `get_code_prompt` answers with the code prompt that the code
editors compose (see "A prompt for the code of a process"), as the call names
the piece of code:

- the code of a process or of a node;
- the code of its options handler;
- one of its additional methods.

The tool builds the code prompt with the functions of the program model that
the code editors use (see "Building the code prompt"), from the program as it
is saved, with the code saved for that piece as the draft and the code request
of the call. For a node, it reads the node reference and the inherited hooks
from the backend, as the node code editor does, and says in the code prompt
what it could not read. By the language that the process holds, it composes the
Python code prompt for a tasks file or a skip file in Python. The tool refuses
what the editor does not offer:

- the code of a `Supervisor`;
- the options handler of a process in a mode other than `array` or
  `generator`;
- an additional method of a node;
- the Conda environments or Docker images that a process gives as data, which
  an agent changes with `update_process` (`additionalMethods.condaEnvs`,
  `additionalMethods.dockerImgs`).

`update_process` sets the language of the options handler and of the skip
method and the data as the editor does, and refuses, as script generation
would, a `manual` handler in Python and data given beside a body. An agent
follows the code prompt to write that code, which it then saves with the MCP
tools that edit a program, or hands it to another model.

## Building, installing and testing

The MCP server lives in `frontend/mcp/` and imports `frontend/src/models/`. It
is built and installed as follows:

- the build of the frontend (`npm run build`, which `make` runs) bundles it
  too, with the models it uses and the MCP library, into a single JavaScript
  module, `frontend/mcp/dist/debasher_mcp.mjs` (`frontend/mcp/vite.config.ts`),
  as it bundles the frontend into a single `index.html`;
- `make install` installs that module in the `mcp` directory of the package
  data, beside `web`, with a `debasher_mcp` launcher among the installed
  commands (`bindir`), and `make dist-vendored` vendors it with the built
  frontend;
- the same build writes the licenses of the npm packages bundled in the page and
  in the module, since every copy of a package has to carry its license:
  `third_party_licenses_web.md` beside the page and
  `third_party_licenses_mcp.md` beside the module. The text of a license that an
  npm package does not carry is kept by hand in `frontend/public/`
  (`third_party_licenses_uiw.md`), which the build copies beside the page. The
  three files are installed and vendored with what they describe;
- Node.js, which the frontend needs only to be built, is then needed to run the
  MCP server too: the launcher runs the module under the node named by
  `DEBASHER_MCP_NODE`, or else the one that configure found, or else the one
  in the `PATH`.

An agent registers the MCP server with the URL of the backend, for example
`claude mcp add debasher -- debasher_mcp --url http://127.0.0.1:8000`.

The tests need no backend:

- the resolution of named edits is tested with the model
  (`frontend/src/models/programRefs.test.ts`);
- that `frontend/src/models/` can be imported without React or the clients of
  the backend is checked by `frontend/src/models/purity.test.ts`;
- `frontend/src/test/licenses.test.ts` builds the page and the module and checks
  that the licenses of the packages are beside each one, with the text of every
  license but those kept by hand;
- each MCP tool, and the server over the protocol, is tested under Node.js
  (`frontend/mcp/src/tools.test.ts`) against a fake client of the backend
  (`frontend/mcp/src/fakeBackend.ts`) that keeps the programs in memory with the
  digest check of the backend; the digest check itself is tested in the
  backend's own tests. The MCP server keeps no state and changes nothing but
  through the backend, so what it decides itself can be tested apart from the
  backend: the named edits that each tool sends, its own refusals, the wait of
  `run_program`, how each error becomes an answer and the text of each answer.
  The fake client also produces at will what a real backend makes hard to
  reproduce, such as a save by another writer between the load and the save of a
  call, or a given sequence of readings of the process statuses; and the tests
  run with the other tests of the frontend, with no Python, engine or disk. What
  the backend does with each request is tested by the backend's own tests;
- the clients of the backend under Node.js are tested in
  `frontend/mcp/src/backend.test.ts`: a relative path sent to the URL of the
  backend, and the messages of a backend that cannot be reached and of a
  refused token.

What only the installed MCP server can show is checked by `make installcheck`,
against a real backend (`check_mcp_server` in
`data/debasher_check_installation.sh`): the bundle starts with nothing beside
it, the launcher finds Node.js, and, with `debasher_webui` started for the check
on a copy of `webui_hello_world`, the MCP server reads the token from the token
file of the port, answers over its standard input and output, shows the program
and saves an edit, which the topology file then holds. The check is skipped
without Node.js or without the Python packages of the web UI, and calls no MCP
tool but `get_program` and `update_process`.

# Claude Code on a program

`debasher_claude` starts Claude Code on one program, with what DeBasher gives
it: the MCP server, the permissions of its MCP tools, and the plugin of
DeBasher. Claude Code edits the program through the MCP tools while the editor
of the web UI follows what it saves (see "The digest of the artifact"). It uses
the user's own installation and account of Claude Code: the web UI calls no AI
service, and holds no key of one.

`debasher_claude` runs in one of two ways:

- **In a terminal of the user's own.** The "Claude Code" dialog of the Help
  menu gives the command, for the user to copy and run (see "The command in
  the Help menu").
- **In the page.** From the same dialog, the backend runs `debasher_claude` in
  a terminal panel at the bottom of the editor, and the browser shows its
  screen and takes its keys (see "Claude Code in the page").

Both ways run the same launcher, MCP server, permissions and plugin, and reach
the backend in the same way, through the MCP server and the token of the token
file (see "How a request carries the token" and "The token file"); they differ
only in where the terminal of Claude Code is. In both ways the MCP server is a
process of its own, which `claude` starts, and which talks to the backend over
HTTP as any other client does. What the MCP server descends from is what
differs. In a terminal of the user's own, the MCP server descends from the shell
of the user, with the environment of that shell, and the backend knows nothing
of it. In the page, the MCP server descends from the backend, through the
process of the session, and ends with the session (see "The pseudo-terminal").

This section describes the command of the Help menu, which the dialog gives for
the first way, and what both ways share: the launcher, the permissions of the
MCP tools, the plugin, how Claude Code works on a program described in Python,
the Docker image, and how `debasher_claude` is built and tested; "Claude Code in
the page" describes what the second way adds.

## The command in the Help menu

The web UI gives the command: "Claude Code" in the Help menu shows
`debasher_claude` with the home directory of the program and the URL of the
backend, for the user to copy (`components/ClaudeCodeDialog.tsx`, which builds
it with `models/claudeCommand.ts`).

- **The URL** is the one that the backend gives: the address and the port that
  `debasher_webui` listens on, as seen from the machine where it runs (the local
  machine when it listens on every address), which is where the command runs
  too, whatever address the browser reached it by (a tunnel, the port of a
  container). The URL names the local machine `127.0.0.1`, not `localhost` as
  the token URL does (see "The token"): the loopback address does not depend on
  how the machine resolves a name. On a system whose IPv6 sockets take no IPv4
  (`bindv6only`), a backend that listens on `::` is not reached through
  `127.0.0.1`, and the user corrects the URL in the dialog. A backend that
  uvicorn started by hand does not know its port and gives none; the URL is then
  the origin of the page, which the backend serves (under the dev server, which
  forwards `/api` to the backend, that origin reaches the API as well). With
  a backend that listens on one address that is not a loopback one, the dialog
  still gives the command, with that address, but the MCP tools fail: the MCP
  server sends no token to that address (see "The token file"). The user can
  change the URL in the dialog.
- **The token** is not in the command: the MCP server reads it from the token
  file (see "The token file").
- **Quoting.** The home directory and the URL are quoted for a POSIX shell when
  they hold anything that the shell would read otherwise.
- **How the session starts**, chosen with a selector of the dialog: with a new
  conversation, with the last conversation on the program (`-- --continue`),
  or with one that Claude Code lists for the user to pick (`-- --resume`).
  `debasher_claude` passes what follows `--` to Claude Code as it is, and
  Claude Code keeps its conversations by the directory where it runs, which
  `debasher_claude` makes the home directory of the program, so the
  conversations of each program are its own.
- **No session mode.** The command gives no `--mode`: the skills are listed
  for the user to know them, and Claude Code calls one on its own when the work
  asks for it.
- **An unsaved program.** A program that was never saved gets no command, since
  the MCP tools work on the program as saved, and one with unsaved changes gets
  a note that says so.

When the backend runs Claude Code in the page, the dialog also asks where Claude
Code runs, with two radio buttons below the selector of the conversation,
"Where": "In this editor", chosen when the dialog opens, or "In a terminal of
your own". The selector of the conversation applies to both. With "In this
editor", the dialog offers "Open in the page" (see "The terminal panel"); with
"In a terminal of your own", it gives the command described here. Except in a
container, that command runs with the `PATH` of the user's shell, so the command
may find Claude Code where the backend does not (see "Where the session runs").
When the backend does not run Claude Code in the page, the dialog asks nothing
and gives the command. The command that installs Claude Code, where the backend
gives one, is shown whichever way is chosen. The dialog keeps one size whichever
way is chosen, so that the choice does not make it jump, and scrolls what does
not fit; the box of the command is as tall as the command.

What the dialog shows depends on where and how the backend was started, which
the browser cannot know. Two examples: a backend whose directories are not
those of the machine where `debasher_claude` runs, where neither the launcher
nor the MCP tools would find the program by its home directory; and a backend
in a container, where the command runs through `docker compose exec`. The
backend learns this from its environment: from variables that whoever starts
it sets, and from the address and the port that `api/serve.py` puts there.
Whether the backend runs Claude Code in the page also depends on its token file
and on `debasher_claude`, for which it looks at each request.
When the dialog opens, it asks the backend (`GET /api/webui/info`,
`api/routers/webui.py`), and shows only its title and "Close" until the backend
answers. The answer holds:

| What the backend answers, and from where | What the dialog does with it |
|----------------------------------------|---------------------------|
| whether it offers Claude Code at all: not when `DEBASHER_WEBUI_CLAUDE_CODE` is `no` | gives no command, and says that the directories of the backend are not those of the machine where Claude Code would run |
| the command that `debasher_claude` is run through, to run it where the backend runs: `DEBASHER_WEBUI_CLAUDE_CODE_PREFIX`, which the Docker image sets (see "Claude Code in the Docker image") | puts it before the command, and says that Claude Code runs in the container of the web UI |
| the command that installs Claude Code where `debasher_claude` runs: `DEBASHER_WEBUI_CLAUDE_CODE_INSTALL`, which the Docker image sets too | says to run it the first time |
| the URL of the backend from its own machine: the address and the port that `api/serve.py` puts in the environment of the backend (see the URL above) | fills the field "Backend URL" with it, or with the origin of the page |
| whether it runs Claude Code in the page (see "Where the session runs" for the cases when it does not) | offers the radio buttons "Where" |

A backend that does not answer is taken to offer the command as it is, with the
origin of the page as the URL, since a command that does not work there harms
nothing. The tests of the backend check the answer for each value of the
variables, each kind of address and each state of the token file
(`test/api/test_webui_info.py`), those of the Help menu what the
dialog shows for each answer (`components/HelpMenu.test.tsx`), and those of
the model the command itself (`frontend/src/models/claudeCommand.test.ts`):
the quoting of the home directory and of the URL for a POSIX shell, the
prefix, and the options that continue or resume a conversation.

## The launcher

`debasher_claude` is the launcher that both ways of running Claude Code use
(see "Claude Code on a program"): a Bash script that checks the home directory,
gathers what DeBasher gives Claude Code and starts Claude Code there. Its
command line:

```
debasher_claude --home-dir <dir> [--url <url>] [--mode <mode>] [--prompt <text>]
                [--theme <theme>] [--dry-run] [-- <options of Claude Code>]
```

The launcher checks that a program is saved in the home directory, and starts
Claude Code there with:

- the MCP server, as a server named `debasher` that runs the installed
  `debasher_mcp` with the URL given (`--mcp-config`, as a JSON string, since the
  URL is only known when the session starts). Claude Code lets the server
  `debasher` passed with `--mcp-config` replace, for the session, a server
  named `debasher` that the user registered with Claude Code, and keeps the
  other servers that the user registered;
- the permissions of the MCP tools (`--settings`, see "The permissions of the
  MCP tools"), and, with them, the color theme given with `--theme`, if any,
  which overrides the user's own for the session alone and changes none of
  the user's settings;
- the plugin of DeBasher, from the package data (`--plugin-dir`), whose files
  Claude Code is allowed to read, and only to read, without asking
  (`--allowedTools` with a rule on Read, on the real path of the plugin, since
  Claude Code compares the paths it reads without symbolic links), for the
  skills to read its reference;
- a line added to the system prompt, which names the home directory (the MCP
  tools take it as `home_dir`) and the backend, and says:
  - that the editor of the web UI may have the program open;
  - that the MCP tools see the program only as saved: when the user names
    something that Claude Code does not find, Claude Code asks the user to
    save the program, or, for a program described in Python, to build it
    again with `debasher_build <name>.py`;
  - that the editor loads what the MCP tools save, unless its tab holds
    unsaved changes, and then offers to load the save or to save its own
    changes over it (see "The digest of the artifact");
  - that the session may run in the terminal panel of that editor.
    Reloading or closing the tab of the editor, "Close" in its toolbar, or
    stopping `debasher_webui` ends a session that runs there; the
    conversation is kept, and "Continue the last conversation" of the
    "Claude Code" dialog takes it up. So the prompt instructs Claude Code to
    warn the user before it suggests any of these actions (see "Claude Code
    in the page");
- a first message, only when `--mode` or `--prompt` is given: the skill of the
  session mode (`/debasher:<mode>`), which takes the prompt as its arguments,
  or else the prompt alone. The command of the Help menu and the session in
  the page give neither: Claude Code then calls a skill on its own when the
  work asks for it. Claude Code (the `claude` command) takes a single first
  message, which the launcher puts last, after a `--` in the command of
  Claude Code, so that an option of Claude Code that takes several values
  never takes the message as one of them. Every skill can be called later in
  the same session, so a session moves from one kind of work to another
  without losing what it holds.

The options of Claude Code given after the `--` of the command line of
`debasher_claude` (not to be confused with the `--` that the launcher itself
puts before the first message, in the item above) go to Claude Code as they
are, before that first message.
`DEBASHER_CLAUDE_CMD` names the command of Claude Code, and `--dry-run` prints
the command instead of running it. The launcher refuses a URL or a theme that
holds a control character, such as a line break: both go into the JSON that it
writes for Claude Code, whose strings cannot hold one as it is.

## The permissions of the MCP tools

Claude Code asks the user before it uses a tool, unless a rule of its
settings says otherwise. A rule names a tool, and for some tools what the tool
acts on: `mcp__debasher__get_program` for an MCP tool, `Edit(<path>)` for the
tools that edit files, `Read(<path>)` for reading. Rules come in three lists:

- **allow**: the tool runs without asking;
- **ask**: Claude Code asks every time, even when an allow rule names the same
  tool, since an ask rule wins over an allow one;
- **deny**: the tool is refused, whatever the other lists say.

When Claude Code asks, the user can allow the tool once or for good, which
adds an allow rule. The settings come from several places, the user's own
among them; `debasher_claude` passes its rules for the session alone
(`--settings`, see "The launcher"), and changes none of the user's settings.

The permissions come from the MCP server itself (`debasher_mcp
--claude-settings`, `frontend/mcp/src/claudeSettings.ts`), from what each MCP
tool says it does (its annotations), so that an MCP tool added to the server is
ruled with no other change:

- an MCP tool that only reads, changing nothing and running no code of the
  program, is allowed without asking; validating the program and running its
  tests save it and run its code, and searching the library or describing one
  of its processes runs the preamble, so these tools are not among the tools
  that only read;
- an MCP tool that deletes or stops something (resetting the output directory or
  the program state, deleting a user file, stopping a program, restarting a
  node) asks every time, even once the user chose to always allow it.
  Replacing a file or the code of a process, or moving a file, edits, as the
  tools of Claude Code that write files do: a tool deletes only when it
  removes something and puts nothing in its place;
- any other MCP tool, which edits the program or runs it, is left to Claude
  Code, which asks until the user allows it;
- the tools of Claude Code that edit files are denied the local state
  (`Edit(**/.debasher/**)`, a rule that Claude Code applies to each of them),
  which only the backend writes (with the program metadata of an older save).

What the rules leave to Claude Code:

- the artifact is not denied: an agent edits a process file or the topology
  file as any file, and the editor sees the change through the digest (see
  "The doors and the regeneration tool");
- a command of Bash is not covered by the rule on the local state, but Claude
  Code asks before running one;
- nothing denies editing the generated script, which the next save writes
  again; the reference of the plugin tells Claude Code to change the code of a
  process with `update_process` instead.

## The plugin of DeBasher

A plugin of Claude Code is a directory that adds to Claude Code what a
session of it can use. The plugin of DeBasher uses two of the things that a
plugin can hold:

- **skills**: each a `SKILL.md` file whose header gives a name and a
  description. The user calls a skill by its command, `/<plugin>:<name>`;
  Claude Code reads the descriptions of the skills it has and calls one on
  its own when the work asks for it. What the file says below its header is
  read by the model as instructions;
- **files that the skills read**, beside them in the directory of the plugin.
  A skill names such a file through `${CLAUDE_PLUGIN_ROOT}`, which Claude Code
  replaces with the directory of the plugin.

A file `.claude-plugin/plugin.json` names the plugin, and that name is the
prefix of the commands of its skills. `debasher_claude` gives the plugin to
the session alone (`--plugin-dir`, see "The launcher"), with no installation
in the user's Claude Code.

The plugin of DeBasher (`frontend/claude/plugin`, installed in the
`claude/plugin` directory of the package data) holds four skills and the
reference they share, `reference/concepts.md`. The reference is a summary of
DeBasher for an agent that works through the MCP tools (programs, processes and
their code, options, connections, resident programs, business tests, running),
which a skill reads at its start. Each skill says what it is for in its
description, and how to work below it:

- `help` answers questions on the web UI and on DeBasher, looking at the
  program with the tools that only read, and changes nothing;
- `design` asks what the program has to do, proposes its processes, options
  and connections (a file or a FIFO, and why), and builds them, once the user
  agrees, with `apply_edits`, laid out on the canvas and validated; it writes
  no code;
- `implement` writes the code of one process at a time from its code prompt
  (`get_code_prompt`), fills in a business test from the skeleton of `add_test`,
  and runs the tests until they pass; it runs the program only when the user
  agrees. It also adds tests to code that is already written, and leaves that
  code as it is: a wrong test is fixed, and a test that fails because the code
  is wrong is reported to the user, who decides whether the code changes. A test
  checks every output, the edges of the input and a failure, not only that the
  process ended;
- `review` reads the code of the processes, their code prompts and their
  tests, and reports findings ranked by how much they matter (what the code
  does against its description, the options it reads and writes, how it
  fails, FIFOs, tasks, the rules of a node, and whether its tests check
  anything); it changes nothing, and runs neither the tests nor the program
  unasked.

A skill leaves to another what is not its own, and says so to the user. What
a skill does and does not do is what the skill asks of Claude Code, in its
instructions: no skill restricts the tools that Claude Code may use. The
permissions of the session (see "The permissions of the MCP tools") keep a tool
from running unasked: an edit, a run or a test still asks until the user allows
it.

In a program described in Python, the skills change the Python description
rather than the saved program: the next build overwrites the saved program
(see "A program described in Python, from Claude Code").

## A program described in Python, from Claude Code

A program described in Python is a home directory that holds `<name>.py` beside
`<name>.sh`, unless the topology file names that file as a file of a process:
its Python description, written with the SDK (see `doc/design_doc_sdk.md`), from
which `debasher_build <name>.py` writes the artifact and the generated script.
The Python description holds the topology of the program: its processes, their
options and connections, their specifications, the environments and images given
as data, the mode of each process and the language of its tasks file or skip
file, what comes from outside the program, and the values of its options. The
code of each process lives in its process file, which the Python description and
the topology file both name.

An agent works on such a program in a cycle:

1. It writes or changes the Python description, with `write_program_file` or
   with the tools of Claude Code that write files; the user may write it too.
2. It builds the program with `debasher_build <name>.py`, which writes the
   artifact and the generated script on disk, without the backend. No MCP
   tool builds a program: Claude Code runs `debasher_build` as a Bash command,
   after asking the user, or asks the user to run it. Given the home
   directory instead, `debasher_build` refuses it, since a build from the
   artifact would ignore the Python description (see "The doors and the
   regeneration tool").
3. It works on the program with the MCP tools: validating, running and
   testing it. There is no step that loads the program: each MCP tool reads
   it from disk at each call, so the first call after a build sees the new
   artifact. The editor, if it holds the program, sees it through the digest
   (see "The digest of the artifact").

What goes where:

- a change of the topology goes into the Python description, and needs
  another build;
- the code of a process is written with `update_process` or into its process
  file, as in any program, and needs no build, since the Python description
  names the same file.

The MCP server takes no part in the build. A new program can be made from a
Python description alone, with no MCP tool, and the MCP server comes in after,
to validate, run and test it.

Limit: the MCP tools that edit a program do not refuse a change of the topology
of a program described in Python. The change is saved, and the next build loses
it. What warns Claude Code is text: the reference of the plugin and the skills,
the line that the launcher adds to the system prompt, and some texts of the MCP
tools (the fields of `update_process`, the refusal of `get_code_prompt` for a
method given as data). The refusal of such a change, with a tool that builds the
program, is future work (see "Working on a program described in Python with the
MCP server alone" in "Future work").

The skills follow the cycle: `design` changes the Python description and has
the program built again; `implement` writes the code of the processes as
usual, and goes through the Python description only for what that
description holds; `help` points to the pages of the SDK.

## Claude Code in the Docker image

In the Docker image of the web UI (`Dockerfile`, see `DOCKER.md`), Claude Code
runs inside the container, next to the backend, not on the user's computer.
There, the home directory of a program is the path that the backend saved it
under, and `debasher_mcp` finds the token file of the backend, so neither the
paths nor the token have to cross the boundary of the container. Claude Code
also sees only the container and what is mounted into it, never the rest of
the user's computer.

What the image installs for `debasher_claude`:

- `debasher_mcp`, `debasher_claude` and the plugin of DeBasher, installed with
  the rest of DeBasher: the stage that builds the frontend builds the MCP
  server too, and the stage that builds DeBasher takes both in, as a release
  tarball made with `make dist-vendored` carries them, and so needs no npm;
- the Node.js of the stage that builds the MCP server, the version that the
  MCP server is built for, which runs the MCP server.

Claude Code itself is not in the image: each user has an account of their own,
Claude Code updates itself, and not every user of the image wants it. The user
installs it once, in the running container, with the command that the
"Claude Code" dialog shows the first time, from the directory of
`docker-compose.yml`:

```
docker compose exec -it debasher install-claude-code
```

`install-claude-code` (`docker-install-claude-code.sh`) runs the official
installer of Claude Code, which puts it under `~/.local` of the `debasher`
user, first in the `PATH` of the image. Claude Code asks the user to log in on
its first start. The home directory of `debasher` is a volume, which keeps
Claude Code and its login across restarts and rebuilds of the image.

The image sets two variables of the backend, which the "Claude Code" dialog
uses (see "The command in the Help menu"):

| Variable, and its value in the image | What the dialog does with it |
|----------------------------------------|---------------------------|
| `DEBASHER_WEBUI_CLAUDE_CODE_PREFIX`: `docker compose exec -it debasher` | puts it before the command of `debasher_claude`, so that the command runs inside the container |
| `DEBASHER_WEBUI_CLAUDE_CODE_INSTALL`: `docker compose exec -it debasher install-claude-code` | shows it as the command that installs Claude Code, to run the first time |

Docker Compose starts containers from a file, `docker-compose.yml`, which
names each of them as a service and gives its image, its ports and its
volumes. The file of the image has one service, `debasher`, with the port of
the web UI and the volume of the home directory of the `debasher` user.
`docker compose up` starts it, and
`docker compose exec -it debasher <command>` runs a command inside its
container, in the terminal of the user.

The user runs both commands in a terminal of the computer, in the directory of
`docker-compose.yml`, where `docker compose` finds the file. A container
started without compose, with `docker run --name <container>` (see
`DOCKER.md`), has no service: the user then replaces
`docker compose exec -it debasher` in both commands with
`docker exec -it <container>`, as in
`docker exec -it debasher-demo install-claude-code`.

A session in the page does not go through the prefix: the backend, inside the
container, runs `debasher_claude` there itself. It needs Claude Code installed
all the same, with the command of `DEBASHER_WEBUI_CLAUDE_CODE_INSTALL`, which
the dialog shows whichever way is chosen (see "Where the session runs").

The backend listens on every address of the container (see "The token"), so the
URL of the command names the local machine, from inside the container, with the
port of the container, whatever port the host maps to it.

A workflow of the continuous integration (`.github/workflows/docker.yml`)
builds the image when a file that the image is made of changes (the
`Dockerfile`, the scripts of the image, `frontend/mcp/`, `frontend/claude/`, or
the files of `api/` that start the backend), with no conda, and checks inside it
what this section states: `debasher_mcp` starts under the Node.js copied from
the stage of the frontend, `debasher_claude` starts, the plugin is in the
package data, and `~/.local/bin` comes first in the `PATH`. The workflow then
starts a container and reaches the web UI from outside it (see "The token").

## Building and testing debasher_claude

`debasher_claude` is built from `frontend/claude/debasher_claude.sh`, as
`debasher_mcp` is, with the package data and command directories that configure
sets, and installed among the commands; `make install` installs the plugin.
The tests:

- those of `debasher_claude` (`frontend/mcp/src/debasherClaude.test.ts`).
  What the launcher does is compose the command line of Claude Code and start
  it in the home directory, so its tests check that command line. They cannot
  run the real programs: Claude Code would open an interactive session, which
  needs an account and a terminal, and the real `debasher_mcp` needs the
  bundle of the MCP server built. So each test builds the launcher as `make`
  does, into a temporary directory, with two stand-ins beside it:
  - a `debasher_mcp` that only answers `--claude-settings`, with fixed
    settings. The launcher calls `debasher_mcp` for nothing else (the session
    starts the real server later, through `--mcp-config`), and fixed settings
    let a test check that `--settings` carries them as they are, with the
    theme added when one is given;
  - a Claude Code, which `DEBASHER_CLAUDE_CMD` names, that starts no session:
    it writes down the directory it was started in and each argument it was
    given, and ends. The tests read what it wrote and check each part of the
    command: the home directory as the current directory, the plugin and the
    rule on Read (by its real path, with the package data behind a symbolic
    link too), the MCP configuration with its URL, the settings, the line
    added to the system prompt, and the first message after `--`. With
    `--dry-run`, they also check that every skill of the plugin is a mode
    that starts a session with its command;
- those of the permissions (`frontend/mcp/src/claudeSettings.test.ts`) check
  that every MCP tool is ruled by what it says it does;
- those of the plugin (`frontend/mcp/src/plugin.test.ts`) check that the
  names of the skills agree in their `SKILL.md`, in the selector of modes of
  the "Claude Code" dialog (`CLAUDE_SKILLS`) and in the prefix of
  `.claude-plugin/plugin.json`, and that the files the skills read exist.

# Claude Code in the page

This section describes the second way of running `debasher_claude` (see
"Claude Code on a program"): a terminal at the bottom of the editor, where the
backend runs Claude Code on the open program and the browser shows its screen
and takes its keys (`api/claude_sessions.py` and `api/routers/claude.py` in
the backend, `store/ClaudeTerminalContext.tsx` and
`components/ClaudeTerminalPanel.tsx` in the frontend). The backend builds the
command of a session itself (see "The session in the page"). The session runs
the same launcher, MCP server, permissions and plugin as the command that the
user copies, with the installation and account of Claude Code of the user who
started the backend (see "Where the session runs"). The section starts with the
ticket that opens a session and why a ticket is used, and then covers the
session in the page, how the page opens a session, the pseudo-terminal that
carries it, the terminal panel that shows it, where the session runs, and how it
is tested.

## The ticket and the pending session

A session starts in two steps, since a browser cannot give the token to a
WebSocket (see the end of this section):

1. The page asks for a session with an ordinary request, which carries the
   token, and gets a **ticket**: a secret random text, such as `kX3v...Q9c`,
   that serves once, within 5 seconds.
2. The page opens the WebSocket of the session with the ticket in the address,
   and the backend starts Claude Code.

Between the two steps the session is a **pending session**: the backend keeps in
memory, under the ticket, the home directory of the program, the command of the
session, the size of the terminal and when the ticket expires. The ticket itself
says nothing of the session.

A backend keeps one session in the page at most for each program, pending or
running. The registry of sessions keeps them by home directory:

| What happens                                       | The session of the program |
|----------------------------------------------------|----------------------------|
| the page asks for a session, and gets a ticket     | pending                    |
| the page opens the WebSocket with the ticket       | running                    |
| the ticket expires unused, or the session ends     | none                       |

In `api/claude_sessions.py`, the registry is the class `Registry`, a pending
session a `PendingSession`, and a running session a `TerminalSession`.

**Why a ticket and not the token.** The WebSocket of a session needs a
credential, as every other request to the backend does, but a browser cannot
give a WebSocket an `Authorization` header: the scripts of a page open a
WebSocket with the address of the WebSocket and a list of subprotocols, and
nothing else (see "How a request carries the token"). The credential has to
travel some other way. A WebSocket allows four, and none of them carries the
token well:

| Way | Why it is not taken |
|-----|---------------------|
| the token in the address (`?token=...`) | the address reaches the access log of the backend and the log of any proxy on the way, while the token lives as long as the backend, or longer when the user gives it in `DEBASHER_WEBUI_TOKEN` or with `--token` |
| the token in the header of the subprotocols (`Sec-WebSocket-Protocol`) | a proxy may log that header, which is not meant to carry a secret |
| a cookie, which the browser sends with a WebSocket on its own | the browser keeps a cookie per host and sends it to every port (see "How a request carries the token"); and the browser would also send the cookie with a WebSocket that a page of another origin opens, since the same-origin policy does not apply to a WebSocket (cross-site WebSocket hijacking), so the backend would have to check the `Origin` header |
| the token in the first message of the WebSocket | the backend would have to keep a WebSocket open, and read from it, before knowing who opened it; with the credential in the address, the backend checks the credential first, and closes a WebSocket with a bad one at once |

The first way, the address, is the simplest of the four: a page always chooses
the address of its WebSocket, the backend reads the address before it accepts
the WebSocket, and the browser sends nothing on its own. Its one problem is the
logs, where the address stays written, and the problem comes from the token, not
from the address: the token serves for every request, as long as the backend
lives or longer, so whoever reads the token in a log can do everything that the
user can.

The design therefore keeps the address and changes the secret that the address
carries. The ticket opens one session, once, within 5 seconds: the ticket still
reaches the access log, but by the time anyone reads the log, the ticket is used
or expired. The token goes on deciding who gets a session, since only a request
that carries the token, in its header, gets a ticket. The price is one more
request, and the pending session that the backend keeps in memory between the
two steps.

The ticket also keeps out a page of another origin. Such a page can open a
WebSocket to the backend (see the cookie in the table above) but cannot get a
ticket, since that page cannot read the token. No check of the `Origin` header
is needed.

## The session in the page

A session in the page runs `debasher_claude` and nothing else. The page asks for
a session on a program and says how its conversation starts: a new one, the last
one, or one that Claude Code lists for the user to pick, as the selector of the
"Claude Code" dialog offers. The backend builds the command itself:

```
debasher_claude --home-dir <home dir> --url <backend URL> --theme light
                [-- --continue | -- --resume]
```

with the URL of the backend that `GET /api/webui/info` gives (see "Claude Code
on a program"), and the light theme of Claude Code, which matches the light
terminal of the panel (see "The terminal panel"), whatever theme the user's own
settings give Claude Code elsewhere. Nothing that the page sends becomes a
command, an option or a variable of the session: the page chooses the program,
and one of the three ways of starting the conversation. A shell, where the user
would type any command, is not offered.

A session lives as long as the WebSocket that carries its terminal (see "The
pseudo-terminal"). Each of these ends a session:

- a tab that is reloaded or closed, or a program closed in the editor;
- "End" in the terminal panel;
- Claude Code that ends by itself;
- a takeover from another tab (see below);
- a backend that stops.

Claude Code keeps its conversations on disk, by the directory where it runs,
which `debasher_claude` makes the home directory of the program, so the end of
a session loses only the answer that Claude Code was writing. What Claude Code
had saved stays, and no edit is left half done, since every MCP tool saves the
program whole, under its digest (see "The digest of the artifact"). A session
started again with the last conversation takes the conversation up where it
was.

A session works on the home directory where it started. While a session is
starting or running, "Save" in the toolbar refuses to save the program into
another directory: the editor would go on with the copy in the new directory and
Claude Code with the one in the old directory, so the changes that Claude Code
makes would not show on the canvas. The "Save" dialog
(`components/SaveDialog.tsx`) gives the reason, and the user has to end the
session before saving there. A save into the home directory of the program works
as usual. The conversations stay with the old directory: a session started in
the new one does not continue them.

A tab that asks for a session on a program that already has one, in another tab
or another browser, is told so, and can take the session over (a takeover):

1. the backend ends the other session, whose WebSocket it closes with code
   4001, and the other tab says that the session was opened in another page (or
   that the connection was lost, if the other tab had stopped reading: see "The
   pseudo-terminal");
2. the backend waits for the process of the other session to end, so that the
   conversation on disk is complete;
3. the backend opens the new session with the last conversation.

A program may have no conversation yet, as when the other page had opened Claude
Code and nobody had typed anything. Claude Code then has no conversation to
continue: Claude Code says so in the terminal and ends, and the user opens a new
session from the "Claude Code" dialog.

A pending session is taken over too: the backend drops the pending session, so
the ticket of the other tab is refused when that tab opens its WebSocket. The
other tab then says that the session could not open, and that another page may
have taken the program over.

When the WebSocket of a session closes, the process of the session may take a
few seconds to end (see "The pseudo-terminal"), and the session lasts until
then: the session is ending. No page shows a session that is ending, so a
request for a new session is not refused: the request waits until the old one
has ended, and then gets its ticket. The new conversation starts as the user
asked, while a takeover always starts with the last conversation.

The registry of sessions, with its pending sessions, is the only state that the
backend keeps between two requests (see "The backend keeps no state"):
restarting the backend ends every session in the page, and their conversations
stay on disk.

A session of `debasher_claude` that the user started in a terminal of their own,
with the command that the "Claude Code" dialog shows, is not in the registry:
the backend does not know of it, and a session in the page can work on the same
program at the same time. Neither breaks the program, since the backend refuses
a write made on a stale digest, but each sees the program change under it. Both
keep their conversations in the home directory, so either can take up a
conversation of the other.

## Opening a session in the page

When the user presses "Open in the page" in the "Claude Code" dialog, the
terminal panel opens and the page starts a session (`start` in
`store/ClaudeTerminalContext.tsx`). "Bring it here" in the panel does the same
as a takeover (see "The session in the page"). The page then takes the two
steps of "The ticket and the pending session":

```
page                                             backend
 |                                                  |
 |--- POST /api/claude/session, with the token ---->|  pending session
 |<------------------ the ticket -------------------|
 |                                                  |
 |--- WebSocket, with the ticket ------------------>|  running session
 |<============ bytes of the terminal =============>|
```

The diagram leaves out the refusals. This section gives the detail of the two
steps (`request_session` and `relay_terminal` in `api/routers/claude.py`), with
what the page sends and what the backend checks and answers in each:

1. **The request for a session.** `POST /api/claude/session` gives the home
   directory, how the conversation starts, the size of the terminal (columns
   and rows, from 1 to 1000 each), and whether it is a takeover, which always
   starts with the last conversation. The token is checked as for any request,
   and the backend answers:
   - 503 when it offers no session in the page (see "Where the session runs");
   - 400 for an empty home directory, and 422 for a request that does not have
     the expected form: a size out of range, or a way of starting the
     conversation other than `new`, `continue` and `resume`;
   - 404 when no program is saved in the home directory;
   - 409 when the program already has a session, pending or running, and the
     request does not take it over. A session that is ending does not count:
     the answer waits until that session has ended (see "The session in the
     page");
   - otherwise a new ticket (`{"ticket": "kX3v...Q9c"}`): 32 random bytes from
     the secure generator of Python (`secrets.token_urlsafe`), written as 43
     characters that an address can hold. The ticket expires 5 seconds after
     its creation, and the command of its pending session is already built.
2. **The WebSocket.** The page opens `/api/claude/terminal?ticket=<ticket>`.
   The middleware lets this path alone through without the token, and still
   checks its `Host` header (see "What the backend checks"). The route takes
   the pending session of the ticket out of the memory of the backend, so that
   the ticket serves once. With a valid ticket, the route accepts the WebSocket
   and starts the pending session, and nothing else. With an unknown or expired
   ticket, the route accepts the WebSocket and closes it at once with code 1008.
   A closing code is the number with which the side that closes a WebSocket says
   why. The route accepts the WebSocket first because only a WebSocket that
   opened has a closing code from the backend. For a WebSocket refused before it
   opens, the browser itself gives the page the code 1006, the same as for a
   backend that stopped, so the page would say that the connection was lost.

Two things follow from asking first and opening afterwards:

- **Refusals in words.** The answers of the request let the terminal panel say
  what went wrong, which it could not do with the WebSocket alone: a WebSocket
  refused before it opens gives the page no reason, and one that the backend
  closes gives a closing code, not an answer with a status and its detail.
- **One session per program.** Since the pending session counts as the session
  of the program from the request on, two tabs that ask at once never both get a
  session.

A pending session can be left with no page to open it. The answer to a request
takes milliseconds, except when the request waits for another session to end,
which may take a few seconds. If the user presses "End" or reloads the tab
during that wait, the page never uses the ticket, and the backend cannot know
it. The pending session then stays until the ticket expires, 5 seconds later,
and a new request made before that is told that the program has a session in
another page, though no page shows a session. "Bring it here" opens a session at
once in that case, with the last conversation.

## The pseudo-terminal

The backend runs the command of a session and gives it a pseudo-terminal of its
own as its terminal: the command reads the keys from the pseudo-terminal, and
writes there what the screen has to show, as a program does with the window of a
terminal. The backend creates the pseudo-terminal with Python's `pty`, the same
on Linux and macOS, with the size that the request gave.

The pseudo-terminal is not a program, and no process runs it. The kernel, the
core of the operating system of the machine where the backend runs, keeps the
pseudo-terminal in memory, as the kernel does with the bytes of a FIFO. A
pseudo-terminal has two ends: the backend holds one, and Claude Code and the
commands that it runs hold the other. The browser has no pseudo-terminal: the
terminal panel only draws the bytes that reach the page, and sends the keys that
the user types:

```
browser                       machine of the backend
+----------------+            +-----------------------------------------------+
| terminal panel |<---------->| backend <--> pseudo-terminal <--> Claude Code |
| (xterm.js)     | WebSocket  |              (in the kernel)                  |
+----------------+            +-----------------------------------------------+
```

The backend and Claude Code never talk to each other directly: each one asks the
kernel to write into its own end or to read from it, and the kernel passes the
bytes from one end to the other. When the user types `h`, for example, the
backend writes `h` into its end, the kernel keeps the `h`, and Claude Code reads
the `h` from the other end, as it would read a key from any terminal. What
Claude Code writes goes the opposite way.

The kernel also does what belongs to a terminal: it keeps the size of the
terminal, and tells Claude Code with a signal when the size changes (`SIGWINCH`)
and when the terminal is gone (`SIGHUP`). The terminal is gone for Claude Code
once the backend closes its end, or dies, as when a window is closed. Since the
kernel does not depend on the backend, the signal comes in both cases.

So three things pass between the kernel and Claude Code, each in its own way:

| What passes               | Who starts                 | What it carries                             |
|---------------------------|----------------------------|---------------------------------------------|
| the bytes                 | the backend or Claude Code | the keys, or what Claude Code writes        |
| a signal                  | the kernel                 | only a number, which says what happened     |
| a question and its answer | Claude Code                | what the program asks for, such as the size |

A change of size needs the last two. Claude Code draws its screen for a given
number of columns and rows: where each line is cut, and where the box for the
text goes. As programs that draw a whole screen usually do, Claude Code asks for
the size of the terminal at the start, and again when `SIGWINCH` says that the
size changed. So, when the terminal panel changes size, the page sends the new
size to the backend, and then:

```
backend                      kernel                      Claude Code
   |                            |                             |
   |--- set the size: 120x30 -->|  keeps 120x30               |
   |                            |--- SIGWINCH --------------->|
   |                            |<-- what is the size? -------|
   |                            |--- 120x30 ----------------->|  draws again
```

The backend sets the size with the system call `ioctl` (its request
`TIOCSWINSZ`, in `set_terminal_size`), and a program asks for the size with the
same call (its request `TIOCGWINSZ`). Since a signal is only a number,
`SIGWINCH` cannot carry the size. Asking has an advantage too: when the size
changes many times in a row, as while the user drags the edge of the panel, the
answer is always the last size. Without the signal, Claude Code would not know
when to ask, and would go on drawing for the old size: with lines cut too early
in a wider panel, and lines broken in the wrong place in a narrower one.

The operating system groups the processes of the window of a terminal in a
session, a session of the operating system, not to be confused with a session in
the page. The leader of that session is the process that starts it, with
`setsid`: in the window of a terminal, the shell that the window starts. The
leader takes the terminal of the window as the controlling terminal of the
session, and gets `SIGHUP` from the kernel when that terminal goes away. The
backend starts Claude Code in the same way, as the leader of a new session of
the operating system, with the pseudo-terminal as its controlling terminal. That
is why the `SIGHUP` of the kernel reaches Claude Code, and ends it.

The process of the session inherits the environment of the backend with two
changes: `TERM` names the terminal that the terminal panel emulates
(`xterm-256color`), and `DEBASHER_WEBUI_TOKEN` is taken out, so that the token
is not in the environment of Claude Code or of the commands that it runs. The
MCP server reads the token from the token file (see "The token file"), which any
process of the user can read, as the user can.

The WebSocket carries two kinds of message:

- **Binary messages**, the bytes of the terminal: what the user types, from the
  page to the pseudo-terminal, and what Claude Code writes, from the
  pseudo-terminal to the page. The backend reads the pseudo-terminal only as
  fast as the WebSocket sends, so a slow page slows Claude Code down instead of
  filling the memory of the backend. From the page to the pseudo-terminal,
  nothing slows the page down: what the user types waits in the memory of the
  backend until Claude Code reads it. Only what the user types or pastes fills
  that memory, and the end of the session frees it.
- **Text messages**, in JSON, that control the session:
  `{"resize": [<columns>, <rows>]}` from the page, when the terminal panel
  changes size (see the diagram of the change of size above); and
  `{"exit": <status>}` from the backend, when the process ends, before the
  backend closes the WebSocket (code 1000).

How the process of a session ends:

- **The WebSocket closes first**, or another tab takes the session over: the
  backend sends `SIGHUP` to the group of the process, as a closed terminal does
  to a shell, then `SIGKILL` if the process still lives a few seconds later.
  When the process has stopped reading what the user types, the pseudo-terminal
  fills, and the backend has to wait to write more. The backend still notices
  that the WebSocket closed, since it reads the messages of the page apart from
  that writing, and neither waits for the other. While the process ends, the
  backend goes on reading what the process writes, for nobody: Claude Code may
  write to the terminal before it ends, and would otherwise wait for room in a
  full pseudo-terminal until the `SIGKILL`. On macOS not even `SIGKILL` ends a
  process whose terminal still holds output to read.
- **The process ends by itself**: the backend sends its exit status and closes
  the WebSocket, and the group still gets `SIGHUP`, for whatever the process
  left behind.
- **The backend dies** with no chance to hang up the process: the
  pseudo-terminal closes as the backend dies, and the kernel sends `SIGHUP` to
  Claude Code, the leader of its session of the operating system. No Claude Code
  outlives its backend.

In the first two cases, the backend then takes the session out of the registry
of sessions, and the program can have another one.

When the process ends by itself, or another tab takes the session over, the
backend tells the page why the session ended, with the exit status or with the
closing code 4001 (see "The session in the page"), and waits 1 second at most to
send it. A page may stop reading while Claude Code writes, for example because
its laptop sleeps. The bytes on their way to the page then pile up, up to what a
connection holds, and the message would have to wait behind them. Without the
limit of 1 second, a takeover from another tab would wait until the laptop wakes
up. If the message did not reach the page, the page says, once it reads again,
that the connection to the backend was lost.

## The terminal panel

The pseudo-terminal passes the bytes as they are and draws nothing: what Claude
Code writes is text mixed with the codes that move the cursor, set the colors or
clear the screen. Something has to read those codes and draw the screen that the
user sees. In a terminal of the user's own, that is the work of the window; in
the editor, of the terminal panel (`components/ClaudeTerminalPanel.tsx`), which
uses xterm.js, a library that emulates a terminal in a page.

The panel draws the terminal, takes the keys and shows the buttons, but the
session itself is managed in `store/ClaudeTerminalContext.tsx`, which holds the
WebSocket, gives the panel the bytes that arrive, and tells the panel whether
the session is starting, runs or ended. This section describes how the panel
looks and behaves, how the user opens the panel, what the panel says of the
session, and what the editor asks before a session is lost.

The panel looks and behaves as follows:

- **Place.** At the bottom of the editor, across its whole width, below the
  canvas and the inspector, so that Claude Code has the columns it needs and
  the canvas stays in sight while Claude Code changes the program.
- **Look.** The terminal is light, like the canvas above it (a white background
  and dark text), in a font named before the generic `monospace`: xterm.js
  measures its characters in that font, and draws nothing where the browser maps
  the generic family to no font.
- **Height.** The user drags the upper edge of the panel to change its height,
  which the tab keeps in its memory only. The panel leaves at least 200 pixels
  of the window above it, for the toolbar and some of the canvas, unless the
  window is so small that the panel would be shorter than 120 pixels, its
  minimum height. When the user makes the window smaller, the panel shrinks to
  leave that room, which keeps in sight the last rows of the terminal, where
  Claude Code has the box in which the user types. The panel gets its height
  back when the window grows again.
- **Hide.** The button "Hide", at the right of the head of the panel, folds the
  panel away while the session goes on. A hidden panel leaves a mini window in
  the bottom left corner of the canvas (`components/ClaudeTerminalMini.tsx`),
  beside the controls of the canvas, with the state of the session and the
  button "Show", which brings the panel back.
- **Keys.** The keys typed in the terminal go to Claude Code, and no key pressed
  in the panel deletes the selected process of the canvas. The canvas listens to
  the keys pressed anywhere in the page, and leaves alone the keys typed in a
  text field. The panel carries a mark (the class `nokey` of React Flow) that
  makes the canvas treat the whole panel as a text field, whatever xterm.js uses
  inside to take the keys. The browser sends a key to the element that has the
  focus, the last one that the user pressed. The panel can have the focus
  itself, so that a key typed after pressing the head of the panel goes to the
  panel, and not to the page, where the canvas would take the key. Only the keys
  that the canvas reads while they are held (Shift, and Control or Command)
  still reach the canvas.

The "Claude Code" dialog opens the panel; its choice "Where" is described in
"The command in the Help menu". With "In this editor", which the dialog
chooses when it opens, as the more direct way, "Open in the page" opens the
terminal panel and starts Claude Code the way the selector of the conversation
shows; while the tab has a session, the button reads "Show it in the page" and
shows the panel instead.

The panel says what the session is doing, and the mini window says the same
while the panel is hidden, except while the session runs:

| The session | The panel says                                               | Its buttons beside "Hide"          |
|-------------|--------------------------------------------------------------|------------------------------------|
| starting    | "Starting..."                                                | "End"                              |
| running     | nothing (the mini window says "Running")                     | "End"                              |
| refused     | why, in words: the program is not saved, the session in the page is not offered here and why, the program has a session in another page | "Close", and "Bring it here" for a session in another page (see "The session in the page") |
| ended       | why: Claude Code ended, with its exit status; the session was opened in another page; the session could not open, since its ticket was refused; the connection to the backend was lost, as when the backend stopped. The panel keeps what the terminal last showed | "Close"                            |

"End" ends a session that is starting or running and takes the panel and its
mini window away, and so does "Close" once the session ended or the request for
one was refused: a new session starts from the dialog, whose selector of the
conversation continues the last one when asked. What the launcher itself prints
reaches the terminal as it is: its errors, such as a Claude Code that it does
not find, and the login that Claude Code asks for on its first start.

The editor asks before the user leaves it while a session is starting or
running, since leaving the editor ends the session:

- **"Close" in the toolbar of the editor**, which closes the program, asks and
  says that the session of Claude Code ends.
- **Closing or reloading the tab** asks with the words of the browser, as with
  unsaved changes (see "Screens and the store").

The buttons of the panel do not ask. "End" ends the session, which is what the
user asked for, and the conversation stays on disk. The panel offers its own
"Close" only when no session is left, so "Close" ends nothing.

## Where the session runs

A session in the page runs where the backend runs: on the same machine, as the
user who started the backend, and with the environment variables of the backend,
except `TERM`, which changes, and `DEBASHER_WEBUI_TOKEN`, which is taken out
(see "The pseudo-terminal"). In the Docker image, the backend runs inside the
container, and so does the session.

To start the session, the launcher has to find the program of Claude Code,
`claude`. The launcher looks for `claude` in a list of directories, which the
variable `PATH` holds. Every process gets its own copy of the `PATH` from the
process that starts it. The session is started by the backend, so the session
has the `PATH` that the backend got when the backend started, whatever the
`PATH` of the user's shell holds now.

When the launcher does not find Claude Code, the launcher says so in the
terminal panel, and the session ends. There are two cases, each with its remedy:

- **Claude Code is not installed** on the machine of the backend. The message of
  the launcher says where to get it. In the Docker image, `install-claude-code`
  installs Claude Code in the container, and the "Claude Code" dialog gives the
  command that runs `install-claude-code` (see "Claude Code in the Docker
  image").
- **The `PATH` of the backend lacks the directory of `claude`**, most often
  because the backend started before Claude Code was installed. The user starts
  the backend again, from a shell that finds `claude`. Where the backend does
  not start from a shell of the user (a service of the operating system, for
  example), the variable `DEBASHER_CLAUDE_CMD` in the environment of the backend
  gives the launcher the path of Claude Code.

A backend offers no session in the page when:

- `DEBASHER_WEBUI_CLAUDE_CODE` is set to `no` in its environment, which also
  turns off the command that the dialog shows (see "The command in the Help
  menu");
- the backend does not know its own URL, which the command of the session has to
  give, for the MCP server to reach the backend. This is the case of a backend
  that a developer starts with uvicorn by hand (see "The parts of the web UI").
  Such a backend also writes no token file (see "Running the web UI from the
  source tree");
- the backend listens on one address that is not a loopback one, such as
  `192.168.1.5`, to which the MCP server sends no token (see "The token file").
  A backend that listens on every address (`0.0.0.0`) does offer the session,
  since the MCP server reaches the backend at `127.0.0.1`. The exception is a
  backend on `::` in a system whose IPv6 sockets take no IPv4 (see "The command
  in the Help menu"), which offers a session whose MCP tools fail;
- the token file of the port does not hold the token of the backend, so the MCP
  server would find no token, or the token of another backend. The backend may
  have written no token file when it started, as without `ps`, or another
  backend on the same port of another address may have written over it. The
  system may also have removed the runtime directory of the user, which holds
  the token file, when the user logged out, while the backend goes on (see "The
  token file"). Starting the backend again writes the token file;
- `api/paths.py` finds no `debasher_claude`.

The user opens a session in the page from the "Claude Code" dialog of the Help
menu (see "The command in the Help menu"). When the dialog opens, it asks the
backend whether the backend offers such a session (`claudeCodeInPage` in the
answer of `GET /api/webui/info`), and shows no "Open in the page" where the
backend offers none. A request for a session that reaches such a backend anyway
is refused with 503 and the reason (see "Opening a session in the page").

## Testing the session in the page

The tests run neither Claude Code, which needs an account and a user to talk to,
nor a browser. The backend and the frontend are tested apart, each with
stand-ins (simple pieces of code that take the place of the real ones during a
test, and answer as the test needs) for what is around it:

- The tests of the backend (`test/api/test_claude_sessions.py`) have two
  stand-ins: an object in the place of the page, at the other end of the
  WebSocket, and a small program in the place of `debasher_claude`, which the
  backend starts as it would start the real one. The pseudo-terminal between the
  backend and that program is a real one, so the tests check that the keys, the
  size and the output do pass through it. The program writes down its arguments,
  its environment and whether it has a controlling terminal, and answers what it
  reads. The program is in Python, not in Bash, since Bash takes a terminal on
  its standard input for its controlling one by itself, which would hide a
  session without one. The stand-ins also play the hard cases of the end of a
  session: the program can stop reading, write without end, take a moment to end
  at a `SIGHUP` or leave another process behind, and the page can stop reading.
  The tests check that the session ends all the same, and that a takeover, or a
  request made while a session is ending, waits for the process of the other
  session.
- Those tests call the functions of the backend, with no server between. Other
  tests (`test/api/test_claude_sessions_backend.py`) start the whole backend,
  with uvicorn and the middleware, and reach it through its port, as a page
  does, with the same stand-in for `debasher_claude`. They check the refusals of
  the request for a session, that a ticket opens the session, the closing code
  that an unknown ticket gets, and that the process of a session ends with its
  backend, whether the backend stops in order or is killed.
- The tests of the frontend have a stand-in for the backend: they make up its
  answers to the request for a session, and put a WebSocket of their own in the
  place of the one of the browser. `store/ClaudeTerminalContext.test.tsx` tests
  the part that manages the session, with nothing drawn: it calls the functions
  of that part (`start`, which opens a session, `end`, which ends it, or `type`,
  which sends what the user types) and checks the state of the session.
  `components/ClaudeTerminalPanel.test.tsx` tests the panel in the whole editor,
  through what the user presses and sees. The tests of the panel also have a
  stand-in for xterm.js, which draws nothing without a browser: an object that
  keeps what it is given to draw. Nothing is laid out without a browser either,
  so the tests check the height that the panel asks for, not the one that shows.

No test joins the frontend with the backend, so nothing checks that they agree
on what they say to each other, such as a closing code or the form of a message.

# Guarantees and non-goals

This section gathers the guarantees that the web UI gives today, stated in the
other sections of this document, and what it deliberately does not try to do.
Each guarantee names the section that states it, and what it does not cover
follows it as an exception. "Guarantees" and "Non-goals" are those of general
programs and of what serves both types of program, such as the code prompt, the
access to the backend and Claude Code in the page. Those of resident programs
follow, in "Guarantees and non-goals of a resident program".

## Guarantees

**The program model**

- **A connected input follows its connection.** The editor fills in the value
  and the option channel of a connected input from its connection, and does so
  again after every change: when a process is renamed, the inputs that read it
  name it anew. The canvas refuses a connection that the engine could not
  resolve (see "Connections" and "Data type and option channel").
- **A mistake that the web UI recognizes never reaches a module.** Script
  generation refuses the program and says why (see "What script generation
  refuses"). Exception: some mistakes are found only by the engine, such as Bash
  that is not valid, or a cycle of connections left with no FIFO when an option
  changes its channel.
- **A program survives being written as a module and imported again.** It comes
  back the same, but for what "What the round trip preserves" lists, such as the
  positions on the canvas. Doing it once more loses nothing else.
- **Code is left out of a module only when a loaded module already defines all
  of it.** If the web UI cannot check it, it writes the code (see "Code that a
  loaded module already provides").
- **Options defined by hand are kept as written.** When import does not
  recognize the function that defines the options of a process, it keeps its
  source, in `manual` mode (see "Recovering the options handler"). Exception: in
  a resident program, import refuses the module and says why (see "Generating
  and importing the code of a node").

**The program's directories**

- **A program is never saved inside its output directory**, where the files of a
  run would mix with its own (see "Saving a program"). Exception:
  `debasher_build` and the SDK do not check it.
- **A save never overwrites unseen what someone else saved.** If another tab or
  an agent saved the program, or chose another output directory for it, since
  this tab loaded it, the save is refused and the user chooses which version to
  keep (see "The digest of the artifact"). Exception: a save into another
  directory replaces the program that the directory holds, with no warning.
- **A file edited in the program files panel never overwrites unseen what
  someone else wrote.** The user chooses which version to keep, as for a program
  (see "Reserved names and user files").
- **Unsaved changes are never lost without asking.** The editor asks before it
  loads another version over them, and before the user closes the program or the
  tab (see "The digest of the artifact" and "Screens and the store").
- **A copied or moved program works in its new directory.** Its home directory
  is always the one it was loaded from (see "Loading a program").
- **The program files panel acts only on the files of the user.** It shows the
  generated script and the topology file but does not change them, hides the
  files of the engine, and never leaves the home directory. Deleting a link
  deletes the link, not what it points to. The MCP server keeps the same rules
  (see "Reserved names and user files").
- **The program files panel never saves a file with less than it held.** When
  the panel cannot show all that a file holds, as with a very long one, it shows
  the file read-only and says why (see "Reserved names and user files").
  Exception: the MCP server only tells an agent not to write such a file back.
- **A reset deletes only what is inside the output directory**, and refuses a
  directory that holds the program or the home of the user (see "The output
  directory").
- **A program does not change while it runs.** The web UI and the backend refuse
  to save it, to launch, validate or test it, to reset its output directory, and
  to change the files that it names, such as the code of a process (see "Saving
  a program" and "Reserved names and user files"). Exceptions: a change made
  with `debasher_build`, with the SDK or with an editor outside the web UI, and
  one of a file that the code uses and the program does not name, such as a
  Python module that the code imports.

**Execution and observation**

- **Two runs never share an output directory at the same time.** A launch is
  refused while a run is in progress there (see "Launching a run").
- **A run goes on without the tab and without the backend.** Closing the tab, or
  stopping the backend, does not stop a run: only "Stop program" and "Stop
  process" do. A launch with Slurm, or a stop, that was under way is completed
  all the same (see "A run that outlives the tab"). Exceptions: a validation, or
  a check of the program options, ends with the backend; and stopping the
  container, or the service, in which the backend runs ends the runs of the
  built-in scheduler too.
- **A program that the engine refuses is reported at the launch**, with what the
  engine printed (see "Launching a run"). Exception: when the built-in scheduler
  can choose no process to start, the run shows as `unfinished`.
- **Any run in the output directory is followed**, also one launched from
  another tab or from the command line (see "Following a run").
- **The actions on a run use the program as it was launched.** During a run the
  user can go on editing the program, but not save it. Those edits do not count
  for the actions on the run, such as talking to its FIFOs (see "FIFOs").
  Exceptions: a program never saved has only the version of the tab, and a
  topology file edited by hand during the run is taken for what runs.
- **Watching a FIFO takes nothing from it.** "Watch FIFO" reads a copy of what
  went through the FIFO, its mirror log (see "FIFOs").
- **Talking to a FIFO takes nothing from the program.** "Talk to FIFOs" offers
  only the FIFOs that no process of the program uses at the other end (see
  "FIFOs"). Exception: two people who read the same FIFO, from two tabs for
  example, share its lines.
- **The backend can be restarted at any moment.** It keeps nothing of its own:
  the program and its runs are on disk (see "The backend keeps no state").
  Exceptions: the sessions in the page end with it, the answer of a request
  under way is lost, and a run still being validated is not launched.

**Business tests**

- **A test skeleton fails until the user completes it.** "Add test" writes tests
  that end with a line that makes them fail, so "Run tests" never shows an
  unfinished one as passed (see "Adding a test").
- **"Add test" does not write over a file that it finds.** It offers to open the
  file instead (see "Adding a test"). Exception: a file that another client
  writes between that check and the write is replaced.

**The code prompt**

- **The web UI sends nothing to an AI service.** In the editor, the user reads
  the code prompt, copies it, and pastes the answer back (see "A prompt for the
  code of a process"). Exception: an agent such as Claude Code gets the code
  prompt through the MCP server and sends it to its own model.
- **Code written by an AI gets no special treatment.** It is saved and checked
  as code written by hand, whether the user pastes it or an agent writes it (see
  "The prompt panel" and "Edits from an agent").

**The MCP server**

- **The edits of a call are applied all or none.** When one of them is refused,
  the program stays as it was (see "Edits from an agent").
- **An agent has to confirm the actions that lose the most**: deleting a file,
  emptying the output directory, resetting the program state, killing a resident
  program and restarting a node. A call that does not confirm is refused, and
  says what would be lost (see "The MCP tools"). Stopping a general program and
  replacing a file need no confirmation.

**Access to the backend**

- **The API answers only to whoever holds the token** (see "What the backend
  checks"). The WebSocket of a session in the page, which cannot carry the
  token, needs a ticket that serves once (see "The ticket and the pending
  session").
- **The browser gives the token only to the backend**, and never in the address
  of a request (see "How a request carries the token"). Exceptions: over a
  network the token travels unencrypted, and a token kept from one start to the
  next can be taken by another user of the machine (see "What the token does not
  protect").
- **No other web page can use the backend through the browser of the user**, nor
  show the editor inside itself to trick the user into a click (see "What the
  backend checks").
- **Each backend that `debasher_webui` starts leaves its token in a file, for
  the programs of its user.** The file is named after the port of the backend,
  and `debasher_mcp` reads the token there. Only the user who started the
  backend can read the file, and the backend removes it when it stops in order.
  If the backend was killed and the file stayed, `debasher_mcp` does not use it
  (see "The token file"). Exceptions: two backends on the same port of two
  addresses share one file, which holds the token of the last one to start; and
  a backend writes no file when it cannot tell when it started, as without `ps`,
  or when other users can open the directory of the file.
- **Restarting the backend loses no unsaved change of an open tab.** A restarted
  backend usually has a new token, so it refuses the one that the tab holds. The
  tab then keeps the program as it is, with its unsaved changes, and shows a
  message that asks the user to open the new token URL, which `debasher_webui`
  printed when it started. Once the user opens the URL in that tab, or opens it
  in another one and presses "Retry" in the first, editing goes on where it was
  (see "The editor without a valid token").

**Claude Code on a program**

- **Claude Code asks every time before a tool that deletes a file, resets, stops
  or restarts**, also when the user chose to always allow that tool (see "The
  permissions of the MCP tools"). Removing a part of the program, such as a
  process, counts as an edit, which the user can allow for good.
- **`debasher_claude` does not touch the configuration of Claude Code.** Claude
  Code keeps the configuration of the user in files of its own, such as
  `~/.claude/settings.json`: the permissions of its tools, the color theme, the
  MCP servers and the plugins. That configuration applies to every project of
  the user. To work on a program, Claude Code also needs the MCP server of
  DeBasher, the permissions of its tools and the plugin of DeBasher.
  `debasher_claude` gives them to the session that it starts, as options of the
  command, and writes nothing in those files. So they are not there when the
  user starts Claude Code on another project (see "The launcher" and "The
  permissions of the MCP tools"). Exception: a choice that the user makes during
  the session, such as to always allow a tool, is saved by Claude Code, as in
  any other session.

**Claude Code in the page**

- **The page cannot choose the command of a session.** It names the program and
  how the conversation starts; the backend builds the command, always
  `debasher_claude` (see "The session in the page").
- **A backend keeps one session in the page at most for each program.** Another
  tab gets it only by taking it over (see "The session in the page").
- **A session ends with its tab and with its backend.** Claude Code does not go
  on alone (see "The pseudo-terminal"). A run that Claude Code launched does go
  on, as any run.
- **The editor warns the user before an action that would end the session.**
  Closing or reloading the tab, or pressing "Close" in the toolbar, also ends
  the session in the page. So the editor asks first, while the session is
  starting as well as while it runs (see "The terminal panel"). "End", in the
  terminal panel, does not ask, since ending the session is all it does.
- **The editor offers a session only when its MCP tools can work.** Those tools
  need to reach the backend and to find its token, so the backend checks both
  before it offers a session (see "Where the session runs"). Exception: a
  backend started with `--host ::`, which listens on every IPv6 address of the
  machine. Some systems do not include the IPv4 addresses in them, and the MCP
  server looks for the backend at `127.0.0.1`, an IPv4 address. On such a
  system, the session opens but its MCP tools fail.

## Non-goals

- **Security beyond the token.** The web UI trusts whoever holds the token: it
  has no users and no permissions, and it runs every tool, and reads any path,
  as the user who started it. It speaks plain HTTP, so it listens only on the
  local machine unless told otherwise (see "What the token does not
  protect").
- **Several people editing one program at the same time.** The web UI does not
  merge the changes of two people, or of a person and an agent. It only keeps
  one from overwriting the other without knowing: when both changed the program,
  the second one to save has to choose which version to keep, and loses the
  other (see "The digest of the artifact"). A file edited in the program files
  panel is protected too: if someone else changed the file since the user opened
  it, the save is refused, and the user chooses between loading the file again,
  losing their own changes, and saving over it (see "Reserved names and user
  files").
- **Keeping unsaved work.** There is no autosave and no undo: unsaved changes
  live only in the tab (see "Screens and the store").
- **Live updates.** The web UI learns what happens in a run by polling, every
  few seconds, not by being told (see "Following a run").
- **Being told that a run ended, or a list of the runs in progress.** A run is
  found, and its end seen, by opening its program (see "A run that outlives the
  tab").
- **Importing every module without loss.** A module written by hand can say
  things that the web UI has no place for. Import does one of three things with
  each of them:

  1. Import keeps that part as it is, such as the function that defines the
     options of a process, when it does not recognize the function.
  2. Import drops that part, such as the limit of how many tasks of a process
     run at the same time (`throttle`).
  3. Import refuses the whole module, when the program would come out wrong,
     such as a module that gives the memory of a process as `4G`, and says what
     to change.

  "What the round trip preserves" lists each case.
- **Choosing the output directory of a copied or moved program.** The home
  directory of a program holds its output directory as a path, in the hidden
  directory `.debasher/`. What happens to a copy depends on whether it takes
  `.debasher/` with it:

  - With `.debasher/`, as when the whole directory is copied, the copy keeps the
    output directory of the original, and the web UI does not warn about it. The
    user has to choose another one with "Set output directory". Otherwise, a run
    of the copy writes over the results of the original (see "Loading a
    program").
  - Without `.debasher/`, as when the program is cloned with git, the copy has
    no output directory until the user chooses one (see "The home directory").
- **Checking the code that an AI tool writes.** The web UI treats it as code
  written by hand; validating the program and running its tests check it
  (see "The prompt panel").

## Guarantees and non-goals of a resident program

This subsection gathers the guarantees that the design of resident programs
gives, stated in "Resident programs in the web UI", and what it deliberately
does not try to do, as "Guarantees" and "Non-goals" do for general programs and
for what serves both types. Those of general programs that "Resident programs in
the web UI" keeps, and those of what serves both types, hold for resident
programs too.

**The program model and the round trip**

- **The kind of a node and its code always match.** The kind, such as
  `FBPProcess` or `DirectoryWatcher`, is the class that the code derives from.
  Script generation writes that line from the kind chosen in the editor (see
  "The code of a node").
- **In a program with a `Supervisor`, the `Supervisor` watches every node.** Its
  connections to the nodes are worked out each time from the nodes of the
  program, never drawn by hand, so a node added later is watched too (see "The
  Supervisor and its wiring").
- **The canvas accepts only connections that the engine accepts in a resident
  program.** It joins an output of a node only to an input meant for messages,
  and the editor hides the option channels that a resident program cannot use
  (see "The program model of a resident program").
- **The code of a node is imported exactly, or not at all.** When import cannot
  hold the code as it is, it refuses the program and explains what does not fit
  in each node (see "Generating and importing the code of a node").

**The program's directories**

- **A program that changed since its last launch does not resume without
  asking.** When a resident program of the durable mode is launched again, its
  nodes go on from the state that they saved on disk. If the user changed the
  program meanwhile, for example the code of a node or a connection, that state
  may no longer fit. So the web UI keeps a copy of the program at each launch,
  compares it with the program at the next one, and asks before resuming if its
  code, its options or its connections differ. It also asks if a program option
  changed, or if it cannot compare, as when the last launch was made from the
  command line (see "The directories of a resident program"). Exceptions: a
  change in a file that the program only names is not noticed, such as a module
  that the preamble loads or a Python module that the code imports; nor is a
  change of `DEBASHER_MOD_DIR`, which says where the modules of the preamble
  are.
- **A reset moves the state aside and does not delete it, unless the user asks
  to.** After "Reset program state", the next launch starts every node from the
  beginning. The old state stays in the output directory, under `__reset__/`,
  until the user deletes it (see "The directories of a resident program").
- **A resident program does not change while it runs.** The web UI and the
  backend refuse to save it, to change the files that it names, to reset its
  state and to change its output directory (see "Launching a resident program"
  and "Reserved names and user files"). The exceptions are those of a general
  program.

**Execution and observation**

- **A launch that fails is reported at once**, with what the engine printed (see
  "Launching a resident program").
- **A program never runs twice at the same time in one output directory.** While
  the program is running there, another launch is refused, whoever asks for it
  (see "Launching a resident program").
- **The user always knows whether a stop was in order.** In a stop in order,
  each node ends by itself and, in the durable mode, saves its state first. When
  a node cannot do so, or takes too long, the program is killed, and the web UI
  says so (see "Stopping a resident program").
- **Relaunching a node never leaves two copies of it running.** Only a node that
  is down is relaunched, and one relaunch at a time (see "Restarting and
  relaunching a node").
- **Writing into an input by hand never mixes with the messages between nodes.**
  "Talk to FIFOs" lets the user write only into an input that no node writes
  into, and puts each text in a well formed message (see "The FIFOs of a live
  program"). Exception: the content is the choice of the user, and a content
  that the code of the node does not expect can make the node fail.
- **Reading an output by hand never takes a message meant for a node.** A
  message in a FIFO reaches only one reader: if the user read it, the node would
  never get it. So "Talk to FIFOs" lets the user read only an output that no
  node reads (see "The FIFOs of a live program").
- **Looking at the state of a node changes nothing.** "Show node state" only
  reads files (see "Inspecting a node").
- **Any running program is followed and controlled from the web UI**, also one
  launched from the command line (see "Observing a live program").

**A program that outlives the tab**

- **The program goes on without the tab and without the backend.** A stop that
  was under way is completed all the same (see "A program that outlives the
  tab"). Exceptions: stopping the container, or the service, in which the
  backend runs stops the program too (see "A run that outlives the tab"). And if
  the backend goes away in the middle of "Restart node", in a program with no
  `Supervisor`, the node stays down until the user presses "Relaunch node".
- **The backend can be restarted at any moment.** The nodes do not depend on the
  backend, and their state is on disk, so a program that is running goes on, and
  the web UI finds it again when the backend is back (see "The backend keeps no
  state"). Exceptions: the sessions in the page end with the backend, and the
  answer of a request under way is lost. A launch or a "Restart node" under way
  can also be left half done: the program launched runs without the periodic
  snapshots until its next launch, which asks before it resumes, and the node
  may stay down (see "A program that outlives the tab").

**Non-goals**

- **Coordinating two tabs.** Two stops of the same program at the same time, or
  a stop and "Restart node", are not coordinated by the web UI; a single ordered
  shutdown at a time is left to the engine (see "A program that outlives the
  tab").
- **Surviving a restart of the machine.** Nothing launches a resident program
  again when the machine starts (see "A program that outlives the tab").
- **Telling anyone that a program stopped by itself.** The next tab that opens
  it sees it.
- **A list of the live programs.** A live program is found by loading it.
- **Supervising the `Supervisor`.** A `Supervisor` that dies is shown, not
  relaunched (see "A program that outlives the tab").
- **Holding any resident module.** A module whose `Supervisor` has code of its
  own, or whose nodes do not fit the parts of a node, is refused, not
  approximated (see "Generating and importing the code of a node" and
  "Generating and importing the Supervisor wiring").
- **A status for each task on the canvas.** The canvas shows one status for each
  process, and "Show node state" the state of each task (see "Observing a live
  program").
- **Changing the period of the snapshots of a live program.** A new period
  applies from the next launch (see "Snapshots of a resident program").

# Future work

What is known to be missing from the design of the web UI, or left open by it.
Each entry says what happens today, what would be gained and what it needs. The
entries are grouped by what they touch.

## The editor and the canvas

- **Waiting for the processes that write inside a directory.** When a process
  reads what another one writes, the engine makes the reader wait only if both
  options hold the same path. It does not make the reader wait when one process
  writes into a subdirectory and another reads the whole directory, such as a
  process that writes `data/sample1` and one that reads all of `data`: the
  second may start too early. The most common case is a shared directory, whose
  writers the canvas even shows connected to the reader (see "Directory channels
  and subpaths"). Today the user has to write by hand which processes the reader
  waits for, and that list replaces the dependencies that the engine finds on
  its own. If the engine also looked at which paths lie inside a directory, no
  list would be needed (see "Dependencies by containment" in the future work of
  `doc/design_doc_engine.md`).
- **Showing on the canvas which processes fail their tests.** "Run tests" shows
  the output of bats and pytest as text. If the web UI read the result of each
  test from it, the canvas could mark the processes with a failed test.
- **Finding some mistakes while editing, not at the launch.** The editor accepts
  four mistakes that the engine refuses when the program is launched:

  - a value that looks like an option, such as `-x`;
  - a shared directory that the program does not declare;
  - an options handler in `manual` mode whose code does not define the functions
    that the engine calls;
  - a cycle of connections left with no FIFO, when an option changes its
    channel.

  The editor and script generation could refuse them at once. The first one
  needs care: a value can be a Bash expression, whose result is known only when
  it runs.

## Script generation, import and the artifact

- **Checking that an imported module still does the same when it runs.** When a
  module is imported and generated again, the tests compare the two descriptions
  of the program: its processes, options and connections. They do not run the
  two modules and compare the results. Doing it with the examples of
  `data/programs/` would find a difference that the description does not show.
- **Keeping the comments that the user writes in the topology file.** The user
  can edit `program.yaml` by hand and add comments, but the next save from the
  editor loses them, since it writes the whole file again. A library that
  changes only what the editor changed, such as ruamel.yaml, would keep them.
- **Running a Bash process from its own file.** A process in Python, R, Perl or
  Groovy runs from its file in the home directory, so the user can also run that
  file by hand, and its errors name the file and the line. The code of a Bash
  process is copied into the generated module instead, because it uses functions
  of the engine that only the module loads. To run from its file too, that code
  would have to load those functions itself, or do without them (see "What the
  module form adds" in `doc/design_doc_engine.md`).
- **Keeping two methods that import loses today.** A module written by hand can
  say what kind of dependency an option creates (`_define_opt_deps`), and what a
  task does when Slurm stops it because its time ran out
  (`_slurm_sigterm_handler`). The program model has no place for them, so a
  program imported from that module loses both. They need a place in the model
  and in the editor.
- **Giving the memory of a process as the engine accepts it.** The web UI takes
  the memory (`mem`) only as a whole number of megabytes, such as `4096`. The
  engine also takes a unit, such as `4G`, and, with Slurm, a list such as
  `4096,8192`: if the process fails, Slurm runs it again with the next value.
  Import refuses a module that uses either. The model would have to hold the
  memory as text, as it already does with the time.

## Resident programs and the engine

The entries use three terms of the design of resident programs. A *checkpoint*
is the state that a node of a program in the durable mode saves on disk, to go
on from there after a failure. A *round* makes every node save one for the same
moment. A *batch run* is each run of a general program that a `ProgramLauncher`,
a node that does so, launches when it gets a request.

- **Telling a node that no more messages will come.** With "Talk to FIFOs", the
  user writes messages into a node. To tell the node that they have ended, so
  that a node that adds up numbers gives the total, the user has to agree on a
  message with its code, such as `{"end": true}` (see "The FIFOs of a live
  program"). The engine has a message of its own for that, but the code of a
  node is not told when that message arrives. The engine would have to tell it
  first (see "Future work" in `doc/design_doc_resident.md`).
- **Opening a batch run on the canvas.** When a `ProgramLauncher` runs a
  program, the web UI lists its batch runs and their state. Opening one would
  show its program on the canvas, with the color of each process, as any run. It
  would be read only, since that program may not have been made with the web UI.
- **Restarting a single task.** "Restart node" restarts every task of a process.
  Restarting only the one that fails needs `debasher_stop` to stop a single
  task.
- **Changing how often the state is saved without stopping the program.** Today
  a new period applies from the next launch, because the web UI has no way to
  find the tool that starts the rounds. That tool would have to leave its PID on
  disk.
- **Seeing the whole program as it was in one round.** "Show node state" shows
  one node at a time. When no node failed during a round, the checkpoints of the
  round describe every node at the same moment, so together they could show the
  state of the whole program, with the messages that were on their way.
- **Asking before resuming when a loaded module changed.** The launch asks when
  the program changed, but not when a module that its preamble loads changed,
  nor when `DEBASHER_MOD_DIR` points to other modules. Keeping a digest of each
  module at the launch would show both.
- **Using the code of one node for several.** Two nodes with the same code and
  different options need two copies of that code today. A general program avoids
  it with an alias, which the engine does not accept in a resident one.
- **A first version of the code of a node.** When the user opens the code of a
  new process in a general program, the editor has already written the lines
  that read its options, and the user adds the rest. For a node of a resident
  program, the editor shows the methods to fill in, but all of them empty,
  although some are nearly the same in every node: the one that saves the state
  of the node, the one that recovers it, and the one that receives each message.
  The editor could write a first version of them too. The one that chooses where
  a message goes needs care: after a failure, the node has to send each message
  again to the same place.
- **What else the web UI would show or do with changes in the engine** (see
  "Future work" in `doc/design_doc_resident.md`): say whether a node that is
  down is being relaunched, or the `Supervisor` gave up on it; refuse a second
  stop while the first one goes on, and a second tool that saves the state
  periodically; choose more execution options for the batch runs; and launch
  again a batch run that failed.

## The protection of the backend

- **A reviewer that attacks the backend.** The tests check each defence of the
  backend against the attacks that its author thought of: a request without the
  token, a foreign `Host` header, a page of another origin, a ticket that does
  not serve. A reviewer that Claude Code runs on DeBasher itself, defined in
  `.claude/agents/` beside the others, would look for the attacks that nobody
  thought of. The reviewer would start a backend of its own, attack it and
  report each attack that succeeds, with the steps that repeat it, and the
  attacks that it tried without success. A report with no successful attack
  would not show that the backend is safe.

  The reviewer would be as inventive as it can. The security of the web UI turns
  on the token, but an attack does not have to go against the check of the
  token: it may go around it, through any part of the web UI, and join several
  steps that are harmless one by one. The definition of the reviewer would
  therefore fix what an attack has to achieve and where it may run, never how it
  is done, and would give examples only as a start:

  - an unusual way of writing a path or a header, or two requests that arrive at
    the same time;
  - a text of a program that runs as a script in the page when the user opens
    the program, and reads the token;
  - a text of a program that Claude Code reads in a session and takes for an
    instruction;
  - another user of the machine who prepares the directory of the token file
    before the backend starts.

  The reviewer needs three things:

  - A definition of success, taken from "What the backend checks" and "What the
    token does not protect". The attacker holds no token, and succeeds by
    getting an answer or an effect that needs the token, by learning the token
    or a ticket, or by making the editor or Claude Code act for the attacker.
    The attacker may be a page, another user of the machine, another machine of
    the network or the author of a program that the user opens. Three things
    are no finding: what the holder of the token can do, the ways of losing the
    token that "What the token does not protect" already accepts (such as a
    program of the user that reads the token file), and what the code of a
    module does once the user imports or runs the module.
  - A place where an attack harms nothing: a backend with a port of its own, a
    scratch home directory and runtime directory of the user, and a token drawn
    for the occasion, and never a backend that the user has running. The backend
    listens on a loopback address. Three cases need containers with no network
    outside the machine: a backend that listens on every address, which checks
    no host; an attacker that is another user of the machine; and an attacker on
    another machine, played by a second container. An attack on a session of
    Claude Code spends the account of the user, so it runs only when the user
    asks for it.
  - A test for each attack that succeeds, added with its fix. The reviewer does
    not give the same result twice, so it does not replace the tests and does
    not run in `make check`: it runs on request, above all after a change of
    what the backend checks or of what reaches the page from outside.

## Claude Code, other agents and the documentation

- **Knowing of a session in a terminal of the user.** The web UI knows the
  sessions that it opened, not one started with `debasher_claude` in a terminal.
  If `debasher_claude` left a file in the home directory, the editor could warn
  that Claude Code is already working on the program. The editor could only
  warn, and not refuse: if the session is killed, the file stays although no
  session is open.
- **An "AI prompt" for the rest of the code.** The button is missing in two
  editors, that of the preamble and that of the options defined by hand
  (`manual` mode). The second needs a reference of the functions that the engine
  gives for options.
- **The documentation of the installed version.** The Help menu opens the
  documentation published on the web, which may be of another version and needs
  a connection. Installing it with DeBasher would solve both, but building it
  needs Sphinx, which a package should not require.
- **Other coding agents than Claude Code.** The MCP server already serves any
  agent. The terminal panel and the instructions of the plugin could serve
  another one too. What is written for Claude Code is how it is started, with
  its options and permissions. Each agent needs a launcher of its own. The
  question to settle for each is whether it can be made to ask every time before
  it deletes or stops something.
- **Working on a program described in Python with the MCP server alone.** An
  agent can change such a program today, but the MCP server does not build it,
  and accepts changes that the next build loses (see "A program described in
  Python, from Claude Code"). Working with the MCP server alone needs three
  things:

  - A tool `build_program`, backed by an endpoint of the backend, that runs
    `debasher_build <name>.py` in the home directory and answers with the error
    lines of the build as `debasher_build` writes them. The build runs as a
    process of its own, as `debasher_test` does (see "Running the tests"),
    since the Python description is code of the user, and under the lock of
    the home directory, as a save is. The tool offers no build from the
    topology file: every save already writes the generated script again, and
    the client cannot edit the topology file. A build replaces the artifact,
    so a tab open on the program meets a conflict at its next save (see "The
    digest of the artifact"), which the description of the tool says.
  - The refusal, by the backend, of a change of the topology of a program
    described in Python, whether it comes from the MCP tools or from the
    editor: the tools that add, remove or change processes, options,
    connections, specifications or sequential processes, and the fields of
    `update_process` that the Python description holds. The refusal names the
    Python description and `build_program`. The code of the processes, their
    tasks files and their method files stay editable, since the Python
    description and the topology file name the same files. The editor shows the
    topology of such a program as read only, with a note that says why. Whether
    a home directory holds a Python description is decided by the rule that
    `debasher_build` applies, shared with it rather than written again. This
    is the rule of `debasher_build` the other way round: a program with a
    Python description has its topology changed there and nowhere else, and
    the limit of "A program described in Python, from Claude Code" goes away.
    Removing or renaming `<name>.py` turns the program into one that the editor
    and the tools change as any other.
  - A variant of the `design` skill for a program described in Python: the
    same design of the processes and their connections, then `create_program`
    for the home directory and the name, `write_program_file` for the Python
    description and the process files, `build_program`, and `get_program` to
    check what was built. With a Python description the errors come at the
    build, all at once, rather than at each step as with `connect`, so the
    skill builds often. The reference of the plugin holds what a Python
    description needs of the API of the SDK, generated from the SDK or checked
    against it, so that the two do not drift apart. `implement` and `review`
    stay as they are, since the code of the processes lives in the same files
    whichever way the program was built.
