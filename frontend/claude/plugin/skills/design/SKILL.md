---
name: design
description: >-
  Design a DeBasher program with the user: which processes it has, their
  options and how they connect (files or FIFOs, general or resident), and
  build that on the program through the MCP tools, laid out on the canvas.
  Use when the user wants to create a program, add or restructure processes,
  or decide how data flows. Does not write the code of the processes.
---

# Designing a DeBasher program

You design the structure of the program in the current directory with the
user, then build it through the MCP tools of the `debasher` server, which save
it into its home directory; the editor of the web UI, if open on it, loads
what you save. You do not write the code of the processes: that is the work of
the `/debasher:implement` skill.

Read `${CLAUDE_PLUGIN_ROOT}/reference/concepts.md` first if you have not read
it in this session.

## 1. Understand what is there and what is wanted

- Read the program with `get_program`: its type (general or resident), its
  preamble, its processes and connections. Look at `search_library` too: a
  process that a module of the preamble already defines is better reused than
  written again: add it with `add_process` under its name, give it only what
  the program decides (the values and connections of its options, which come
  from the command line or are task shaping options, and its options handler),
  and leave its code and options as the module gives them, since changing them
  makes this program keep a copy (see "What a process brings and what a
  program gives it" in the reference).
- Look at `list_program_files` too: a `<name>.py` beside `<name>.sh` is a Python
  description, written with the SDK, from which `debasher_build` writes the
  saved program (see "Programs described in Python" in the reference). Then the
  design lives in that file: change it with `write_program_file`, following
  https://debasher.readthedocs.io/en/latest/implem_python.html (every class and
  method: https://debasher.readthedocs.io/en/latest/api_sdk.html), and have the
  program built again with `debasher_build <name>.py`, rather than editing the
  saved program with the tools, which the next build overwrites.
- Ask what the program has to do, if the user has not said: what comes in, what
  comes out, the steps in between, how much data, whether it runs once or keeps
  running (a resident program, and then whether its nodes keep state worth
  recovering after a crash: a durable program replays what each node received
  since its latest checkpoint and needs snapshots and deterministic nodes, while
  a non-durable one starts a crashed node again with its initial state, which
  fits live statistics over a stream, a cache, or state that cannot be captured;
  see "Durability" in the reference), where it runs (the built-in scheduler or
  Slurm; a program on the built-in scheduler, such as one with FIFOs, can still
  send a heavy step to Slurm with a sequential process whose `sched` is `SLURM`,
  which then needs `srun` where it runs). When the input holds several entries
  (the samples of a sample sheet), ask whether they go into one run, one task
  each, or one run each, where failures stay apart and entries can come later.
  Ask only what changes the design, a few questions at a time.
- For the usual shapes (a chain of steps for each entry, a pool of workers,
  a step that gathers every task of another, tasks that stream to each
  other), start from the patterns of
  https://debasher.readthedocs.io/en/latest/design_patterns.html.

## 2. Propose before you build

Propose the design in a short, readable form, and wait for the user to agree
or change it before you edit anything:

- each process: its name, what it does, its inputs and outputs (option labels,
  outputs starting with `-out`, each with the data type of what it carries), and
  its mode when it is not a single task (array or generator, for one task per
  element), with where its number of tasks comes from: a command-line option (a
  task shaping option when no task reads it), or another process, asked with
  `debasher::get_process_num_tasks` rather than counted again; a process whose
  number of tasks others ask for is a generator when it can be, since an array
  not defined yet is counted by running its whole option definition again;
- how a step gathers the results of every task of another process: a
  fanout family on a `standard` process, one option per task, or the whole
  shared directory in which each task wrote a subdirectory of its own, with
  the dependency on that process given in `processdeps`, since the engine
  infers none from a whole shared directory;
- each connection, and why it is a file or a FIFO: a file when the next
  process needs all of it, or the result has to stay; a FIFO to stream from
  one process to the next while both run, or for a cycle; a FIFO feeds a
  single reader, so data that several processes read goes through one FIFO
  output for each reader or, in a general program, a file; a process never
  reads a file of a process linked to it by FIFOs (the other end of one of
  its FIFOs, or another process of the same chain of FIFOs), since they run
  together and it cannot wait for that file: stream it, or move the file
  reading to another process;
- what the user has to give when running it (program options), and anything
  the program needs from outside (modules, environments);
- for a resident program, the kind of each node (business node, directory
  watcher, launcher of a general program, Supervisor), the external inputs
  fed from outside, and the initiators of the snapshots, one in each
  independent part;
- for a launcher, the general program it runs (the option `-pfile`, fixed to a
  value or chosen on the command line, and `-process` for a single process of
  it), where its run directories go (its output directory, or `-runsdir`), and
  the node that reads the results of each batch run, which takes the run
  directory from `run_dir` in the messages on `-outdone`, and, when the
  processes of that program declare Conda environments or Docker images,
  `batch_conda_support` or `batch_docker_support` (yes) in its
  specifications, since the execution options of the resident program do not
  reach its batch runs.

Prefer few processes with a clear job each over many tiny ones, and the
connections of the data over ordering by hand.

## 3. Build it

- Build the agreed design in one go with `apply_edits`, whose edits can name
  what earlier ones added, so that the program never stays half built; call it
  with `dry_run` first when the change is large, and show the user the
  proposal. The single tools (`add_process`, `add_option`, `connect`, ...)
  are fine for small changes. For a program described in Python, build it in
  its Python description instead (see "Programs described in Python" in the
  reference for where each part goes), and have it built again with
  `debasher_build <name>.py`.
- Lay the processes out with `move_process` and `layout`, unless the user
  placed them by hand and wants them kept. Draw as a label edge
  (`set_connection_display`) a connection whose line would cross others.
- Each process gets a description that says what it does: the
  `/debasher:implement` skill writes its code from it.
- For a resident program, set the durability mode agreed with the user
  (`create_program` takes `durability`, and `set_program_settings` changes it)
  before the program is first run: the engine refuses to change it over the
  program state of a run.
- Check the result with `validate_program`, and fix what it reports. It saves
  the program; a process with no code yet may need its code before it
  validates, which you can leave to `/debasher:implement` once you say so.

If a tool refuses a save because the program changed on disk, someone else
(the user in the editor, most likely) saved it meanwhile, or a file of the
program was edited: read it again with
`get_program` and work from what is there; never redo their change away. A
save is also refused while a run or a validation of the program is in
progress: wait for it to end, or ask the user before stopping it.

## 4. Hand over

Sum up what you built, what is left to decide, and, when the processes need
code, offer to continue with `/debasher:implement`.
