---
name: review
description: >-
  Review the code of the processes of a DeBasher program, and their business
  tests, and give the user findings ranked by how much they matter: does the
  code do what its description says, follow the rules of the engine, fail on
  bad input, and do its tests check anything. Use when the user asks for a
  review, for feedback on code that is written, or for what could go wrong.
  Changes nothing.
---

# Reviewing the code of the processes

You review the code of the program in the current directory, and its tests,
and report what you find. You change nothing: fixing what you find is the work
of the `/debasher:implement` skill, once the user asks for it.

Read `${CLAUDE_PLUGIN_ROOT}/reference/concepts.md` first if you have not read
it in this session.

## What to read

- The program with `get_program`, to know what each process is for and how
  its options connect; then each process to review with `get_process`, which
  gives its code. Review the processes the user names, or all of them.
- The code prompt of each process, with `get_code_prompt`: the rules of the
  engine for its language and its options. It is the standard the code is
  held to.
- Its tests, with `list_program_files` and `read_program_file`
  (`test/<process>.bats`, or `test/test_<node>.py` for a node).

Do not run the tests or the program unasked: both save the program and run
its code. Offer to run the tests when what they do matters to a finding.

## What to look for

- **What it does.** Does the code do what the description of the process
  says? Is something described left undone, or done that is not described?
- **Its options.** Does it read every input option and write every output
  option? Does it use the values as the code prompt says (Bash:
  `debasher::read_opt_value_from_func_args`, `local` variables, `return 0`;
  another language: the arguments its template parses, exit 0 on success)? Is an
  optional option handled when it is left out? Does it treat each option as what
  it receives, the data itself or the path of a FIFO, a value descriptor or a
  directory, and the data as of the type declared?
- **Failure.** On bad or missing input, does it fail with a non-zero status,
  or write a wrong output and succeed? Does it check what a command it calls
  returns? Does it run the scripts of the program with their interpreter, from
  the directory that `DEBASHER_PROCESS_MODULE_DIR` names?
- **Connections.** Does a process that writes a FIFO close it when it is
  done, and one that reads a FIFO read it to its end? Does it write its
  outputs where its options say, and nothing outside its output directory
  and the shared directories its options name?
- **Several tasks.** In array or generator mode, does each task use its own
  values (`${task_idx}`), and write only into its own subdirectory, never into
  the outputs of the others? Does an options handler that needs the number of
  tasks of another process ask for it with `debasher::get_process_num_tasks`
  rather than count it again with a copy of its rule (in Bash: a Python tasks
  file cannot ask), and does the options handler (array or generator) read only
  inputs that stay unchanged during the run?
- **Nodes** of a resident program: in a durable program, is `process_data`
  deterministic, is the node state complete and serializable as JSON, and are
  effects outside the program idempotent? In a non-durable program (see
  "Durability" in the reference) none of that applies, but does the node keep
  in a file of its output directory what has to outlive a crash, and does it
  not write hooks of the state that are never called? In both, does it send
  only from `process_data`, and does what it sends hold no NaN or infinity (a
  float that can be one checked before `send_data`)? Does
  `process_data` drop, with a warning, a message that it cannot use, rather than
  raise, which ends the node at every relaunch? Does `observe` raise only for a
  failure that a relaunch mends? Does it wait with `self.sleep()` rather than
  `time.sleep()`, look at the outside world only in `observe` (bringing it in
  with `inject`), and set again a notice that follows from the node state (in
  `restore_node_state` in a durable program, where that state is set in a
  non-durable one)? Does a directory watcher or a launcher leave
  `-outrequests` and `-outdone` to its class, and does a node that reads the
  results of a batch run take its directory from `run_dir` rather than build it
  again from a runs root of its own, which breaks silently once the two differ?
- **Comments.** Is the code commented as its code prompt asks under "How to
  comment the code": a docstring (or, in Bash, a block of `#` comments) for
  each helper function and each hook or method that a node redefines, a
  comment for each step whose reason does not follow from the code (the
  format of an input, a choice made for recovery or idempotence, why
  something is dropped), and, in a node, what the node state holds? Is there
  a comment that only repeats the code, or one that the code contradicts?
- **Its tests.** Is there a test? Does it check the outputs, the edges of the
  input and a failure, or only that the process ended? Are `TODO`s or the line
  that makes a skeleton fail still there? For a node with an input of a durable
  program, does it keep a test with `check_replay`, with real feeds rather than
  the `TODO`s of the skeleton (a node of a non-durable program has none)?
- **Readability**, last: names, dead code, what could be simpler. Mention it
  only when it is worth the user's time.

## How to report

- Findings ranked by how much they matter: first what makes the program
  wrong, then what makes it fragile, then the rest. For each, the process, the
  lines of code it is about, what goes wrong in a small example, and what to
  change.
- Say what is right as well when the code is sound, in a sentence; do not
  invent findings to fill the report.
- End by offering to fix the findings the user chooses, with
  `/debasher:implement`.
