---
name: implement
description: >-
  Write the code of the processes of a DeBasher program, and their business
  tests, through the MCP tools: from the code prompt of each process, one
  process at a time, running the tests until they pass; or add tests to code
  that already exists, without changing it. Use when the user wants processes
  filled in, fixed, or tested.
---

# Writing the code of the processes and their tests

You write the code of the processes of the program in the current directory,
and a business test for each, through the MCP tools of the `debasher` server.
The structure of the program (processes, options, connections) is the work of
the `/debasher:design` skill: if it is missing or wrong, say so instead of
reshaping it here.

Read `${CLAUDE_PLUGIN_ROOT}/reference/concepts.md` first if you have not read
it in this session.

## For each process

Work on one process at a time, in the order of the data, and tell the user
which one you start with.

1. **Read what it is.** `get_process` gives the process with its options,
   description and current code, and names the file that holds the code,
   the one `program.yaml` names for it (`list_program_files` lists it).
2. **Ask for the code prompt.** `get_code_prompt` composes, from the program
   as saved, what the code has to follow: the rules of the engine for that
   language, the options and where their values come from, the connections,
   and the form of the answer. Follow it; it is more precise than anything
   here. Use its `part` for the code of an options handler or of an
   additional method when that is what is missing; for a tasks file or a
   skip file in Python it is the prompt of the whole Python file.
3. **Write the code** with `update_process`, which writes it into the process
   file that `program.yaml` names; writing that file with `write_program_file`
   or an editor is the same change. In a program described in Python (a
   `<name>.py` beside `<name>.sh`, see "Programs described in Python" in the
   reference) the Python description names the same file, so the code needs no
   rebuild; only a change of the options, the connections, the specifications,
   the Conda environments and Docker images given as data, or the mode of a
   process and the language of its tasks file or skip file (which file `array=`
   or `generator=` of `task_options(...)`, or `skip=`, names), goes into the
   Python description and needs `debasher_build <name>.py` again. Keep it small
   and readable, and make it fail loudly (a non-zero exit) on bad input rather
   than produce a wrong output. Comment it as the code prompt asks under "How to
   comment the code": what each function, and each hook a node redefines, does
   and why, the reason of each step that the code does not show, and what the
   node state holds, never what the code already says. Read each option as what
   the code prompt says it receives: the data itself, or the path of a FIFO, a
   value descriptor or a directory. In a node, use the methods of the runtime
   library that the code prompt lists rather than writing your own:
   `self.sleep()` for the pace, `inject` from `observe` for what it sees
   outside, and `set_notice` for what whoever watches the program should know (a
   missing configuration file), set again in `restore_node_state` when it
   follows from the node state (in a non-durable program, where that state is
   set, since the node starts with its initial state). In `process_data`, drop a
   message that the node cannot use, with a warning, rather than raise: an
   exception ends the node, and in a durable program the replay raises it again
   at every relaunch, while in a non-durable one the state of the node is lost.
   Raise in `observe` only for a failure that a relaunch mends. In a non-durable
   program (see "Durability" in the reference) leave `capture_node_state` and
   `restore_node_state` empty, since they are never called, and keep what has to
   outlive the node in a file of `DEBASHER_PROCESS_OUTDIR`. A directory watcher
   or a launcher needs little code or none: its class sends on `-outrequests`
   and `-outdone`, so the code never does. A node that reads the results of a
   batch run takes the run directory from `run_dir` in the message on
   `-outdone`, rather than building it again from a runs root of its own.
4. **Write a test.** `add_test` writes the skeleton of a business test into
   `test/` (bats for a process of a general program, pytest for a node). Read
   it with `read_program_file`, fill in its TODOs with a real check of what
   the process does, put any input data it needs under `test/` with
   `write_program_file`, and remove the line that makes the test fail on
   purpose only once the test checks something. See "What a test checks"
   below.
5. **Run the tests** with `run_tests`. When one fails, read the report, fix
   the code or the test, whichever is wrong, and run them again. When every
   process test fails with "the _program method ... failed", the program does
   not prepare: run `validate_program` to see why, and fix that first. Stop
   and ask the user after a few failed rounds instead of going around in
   circles.

Show the user the code and the test of each process as you finish it, briefly.
When the user wants an opinion on code that is written rather than changes,
that is the work of the `/debasher:review` skill.

## Testing code that already exists

When the user asks for tests of processes whose code is written, the code is
what is tested, not what is changed:

- Read the process and its code with `get_process`, and the tests it has with
  `list_program_files` and `read_program_file`. `add_test` refuses a file that
  exists: add tests to an existing file by writing it whole with
  `write_program_file`, keeping the tests that are there.
- Test what the description of the process says it does, and what its code
  does with its options; when the two disagree, say so rather than choose.
- When a test fails, find out whether the test or the code is wrong. A wrong
  test is yours to fix. Wrong code is reported to the user, with the failing
  test as the evidence, and changed only if they ask: leave the failing test
  in place meanwhile, and say that it fails.

## What a test checks

A business test runs one process, or sequential process, on its own, outside
any run, so it is the unit test of the process. A test that only checks that
the process ended with status 0 proves little. Aim for:

- **Every output.** Read each file the process writes (or, for a node, each
  port it sends on) and compare it with what is expected, exactly when it can
  be computed.
- **The edges of the input.** Empty input, a single element, values at the
  limits, names with spaces; and an option left out when it is not mandatory.
- **Failures.** Bad input that must make the process fail, with a non-zero
  status (`[ "${status}" -ne 0 ]`), rather than write a wrong output.
- **Several tasks.** For a process in array or generator mode, run it as one
  task would be run, with the option values of that task.
- **Nodes.** Feed a few packets and check what was sent; in a durable program
  keep the restart test and the replay test of the skeleton, and give
  `check_replay` feeds that change the node state, with `capture_after` between
  two of them, so that it checks that `process_data` is deterministic and the
  node state complete. In a non-durable program the skeleton has no restart or
  replay test: `restart` and `check_replay` refuse the node, which replays
  nothing.
- **Its own data.** Inputs written by the test under `${BATS_TEST_TMPDIR}`, or
  small files under `test/`, never files outside the home directory.

A test is finished only when no `TODO` of its skeleton is left, and the line
that makes a skeleton fail on purpose is gone.

## Running the program

Once the processes have code, `validate_program` checks the whole program
without running it. Running it (`run_program`) writes into its output directory
and may take long: offer it, and run it only when the user agrees. Follow a run
with `get_status`, and read what a process left with `get_process_output` when
something fails; on a stopped resident program, `get_status` says whether it
stopped in order or abruptly, and which processes did not finish. When a
resident program with a Supervisor stopped by itself, read the scheduler output
of the Supervisor (`kind: scheduler`): it names the node it gave up on, and
whether the stop was forced. A node that crashed and was relaunched while the
program goes on left the cause in the scheduler output of the Supervisor, not in
its own, which the relaunch rewrote. Without a Supervisor, read the scheduler
output of a node before `relaunch_node`. Read these outputs before launching
again, which rewrites them. When `reset_program_state` is refused because a
batch run of a launcher node still runs, offer to wait for it (`inspect_node`,
`what: runs`) or to stop it with `debasher_stop -d <run directory>`, and reset
once it has ended.

A run of a general program on an output directory that holds an earlier run
resumes it, and does not run again a process that finished, even when its
code changed since: after fixing the code of such a process, say so, and
offer to set `rerunOutdatedProcs` among the execution options or to empty
the output directory (`reset_output_dir`, which deletes everything in it, so
only when the user agrees). An array that stopped partway runs only its
tasks left on the next run; for every task of it to run with the fixed code,
offer to set `force` on it for one run (and unset it after) or to empty the
output directory. For a resident program, emptying the output directory is
refused: to start afresh, offer `reset_program_state` (only when the user
agrees). While a run or a validation is in progress, saving, running,
changing the file of a process with `write_program_file` and resetting the
program state are refused: wait for it to end.

If a tool refuses a save because the program changed on disk, the user (or
another tab) saved it meanwhile, or a file of the program was edited: read
the process again and work from what is there.
