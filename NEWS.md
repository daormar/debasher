# DeBasher news

## 2.0.0 (2026-12-18)

DeBasher 2.0 adds resident programs, a web interface, a Python SDK, tests
of programs, tools for AI agents, and support for macOS and Windows
(through WSL2), and makes the engine stricter about programs that were
accepted before but did not do what they said. A module written for 1.0
needs changes to run on 2.0: they are listed below, with how to make each
one.

### Incompatible changes

#### Modules

- **Documentation functions renamed.** `process_description` is now
  `document_process`, and `module_description` is now `document_module`.

- **Constants of the engine prefixed.** The constants that a module reads
  carry the `DEBASHER_` prefix: `OPT_NOT_FOUND` is now
  `DEBASHER_OPT_NOT_FOUND`, and `SHUTDOWN_TOKEN` is now
  `DEBASHER_SHUTDOWN_TOKEN`. The old names are not defined anymore, so a
  test such as `[ "${str}" = "${OPT_NOT_FOUND}" ]` compares against an
  empty string and silently takes the wrong branch.

- **Every option a process defines has to be explained.** The
  `<process>_explain_opts` method declares each option of the process,
  with `explain_opt` (or `explain_flag`), and defining an option that it
  does not declare is an error. Every process needs the method, even one
  with no options (`<process>_explain_opts() { :; }`), and
  `add_debasher_process` refuses a process without it. In 1.0,
  `<process>_explain_cmdline_opts` declared only the options given on
  the command line, and options connected to other processes (`-inf`,
  `-outf`, ...) went undeclared. `<process>_explain_cmdline_opts` and
  `explain_cmdline_opt` still work, but are deprecated.

- **Command-line options are declared as such, and required unless said
  otherwise.** `<process>_identify_cmdline_opts` says which of the
  explained options come from the command line: `opt_is_cmdline` for a
  required one, `opt_is_non_mandatory_cmdline` for an optional one.
  `explain_cmdline_req_opt` is gone, since required is now the default.
  A command-line option has to be defined from the command line
  (`define_cmdline_opt`, `define_cmdline_opt_if_given`, ...): defining
  it with `define_opt` from a value computed in the module is an error.
  A default value for an optional option moves to the process itself,
  which checks for `DEBASHER_OPT_NOT_FOUND`.

- **Functions removed from the public interface.** `read_value_from_desc`
  (use `read_opt_value_from_func_args`, which already reads a value
  descriptor) and `read_fifo_line` (read the fifo directly, with
  `IFS= read -r line < "${fifo}"`). The helpers of the engine that
  1.0 exposed without a prefix, such as `get_absolute_path`,
  `file_exists` or `log_err_msg`, are now internal, under the
  `debasher::` namespace, and a module that called them has to use its
  own code instead.

- **Fifos.** A fifo has one reader: a second process reading the same fifo
  is an error, instead of hanging the run. Two tasks of an array defining
  a fifo of the same name is an error too. A program that uses fifos is
  refused on Slurm, since the two ends of a fifo only meet on the same
  machine; use the built-in scheduler.

- **Option names.** An option name is a dash or two followed by a letter
  or an underscore, so a negative number (`-n -5`) is now read as a value.
  A flag and an option given an empty value are told apart: an empty
  value reaches the process as an empty value, not as a flag.

- **Steps in other languages.** `seq_execute` and `seq_execute_slurm`
  run only functions and commands: a variable that holds the code of a
  step in another language (`transformation_b_py`) is not run anymore.
  Give the code in a `<name>_heredoc_py` (or `_r`, `_perl`, `_groovy`)
  function and declare the step in the `_program` method with
  `add_debasher_seq_process <name> "<specs>"`, which turns it into a
  function of that name; the same works for an `alias` or an
  `ext_alias`.

- **Where a step runs.** `seq_execute` runs a step in the shell of the
  task whatever the scheduler of the program; in 1.0, under Slurm, it
  sent every step through `srun`. To keep a step on Slurm, declare it
  with `add_debasher_seq_process <name> "<specs>" "sched=SLURM"`, which
  sends it through `srun` with those specifications under either
  scheduler, or call `seq_execute_slurm`.

- **Cycles of modules.** Modules that load each other, and a module that
  loads itself, are an error that names the cycle, instead of loading
  forever.

- **Modules that would load wrongly are refused.** Two modules with the
  same file name, a module whose last top-level command fails, and a
  program file without a `_program` method stop the tool with an error
  that names the module.

- **The output directory of a process is named after the process.** The
  method `<process>_outdir_basename` is gone, and a process that defines
  it is refused.

- **Names of processes.** A process name cannot end with the suffix of a
  process method (`_post`, `_skip`, `_define_opts`, ...) or of a language
  (`_py`, `_r`, `_perl`, `_groovy`).

- **Process specifications are checked.** An attribute that the engine
  does not know (`thottle=2`), or one written in the wrong group of
  specifications, is an error instead of being ignored.

- **Dependencies that cannot hold are refused.** `processdeps` with an
  empty element, or with two dependencies on the same process that no run
  satisfies together, is an error. So is any dependency but `after`
  between processes linked by fifos, which run at the same time. Under
  Slurm, a list joined by `?` cannot go with several attempts (several
  values of `mem` or `time`).

#### Command-line tools

- `debasher_exec` exits with 3 when it waits for a run and some process
  does not finish; in 1.0 it exited with 0. `debasher_exec_batch` exits
  with 3 when some run did not complete, and a run that fails no longer
  stops the others.
- A process that runs again because its options changed runs all of its
  tasks, not only those that had not finished.
- `debasher_exec --reexec-outdated-procs` is now `--rerun-outdated-procs`.
- `debasher_doc_mod --show-cmdline-opts` is replaced by `--show-opts`,
  among other `--show-*` options.
- `debasher_exec` and `debasher_launch_process` refuse an output
  directory whose run was made in another place, since its options and
  scripts hold absolute paths into the directory where it was.
- `debasher_status`, `debasher_stop` and `debasher_stats` read the
  processes of a run from its output directory, not from the current
  version of its module. A `-p` naming a process that the program does
  not have is an error, and `debasher_status -p` counts only that process
  for its exit code.
- `debasher_get_sched_out` fails when the file it is asked for does not
  exist, as `debasher_get_stdout` already did.
- The standard output of a process goes to its `.stdout` file only, on
  every scheduler, and no longer also into the scheduler log on Slurm.
- `--builtinsched-cpus` and `--builtinsched-mem` take `-1` for no limit,
  as documented now; `0` made the scheduler abort.

#### Installation

- `debasher_lib` and the other libraries of the engine are installed
  under `<prefix>/lib/debasher/` instead of `<prefix>/bin/` and
  `<prefix>/libexec/`.
- `debasher_fifo_writer_loop` and the branch-and-bound and genetic
  knapsack solvers are no longer installed.
- The configure option `--disable-schedulers` is removed: the scheduler
  is chosen when a program runs (Slurm when `sbatch` is in the `PATH`).
- Reconfiguring the package needs only autoconf and automake, not libtool
  nor autoconf-archive.

### New

- Resident programs: long-running programs of Python nodes that exchange
  data through fifos, with a Supervisor, input logs and snapshots, and
  the tools `debasher_stop_resident`, `debasher_reset_resident`,
  `debasher_snapshot_resident` and `debasher_inspect_resident`. A program
  recovers its state after a crash, or is declared non-durable when it has
  none worth keeping. The class `ProgramLauncher` runs a general program
  for each message that arrives, with either scheduler, and
  `DirectoryWatcher` watches a directory for new files.
- A Python SDK (the package `debasher` and the tool `debasher_build`), to
  describe a program in Python, with example programs under
  `<prefix>/share/debasher/sdk_programs`.
- Tests of programs: `debasher_test` runs the bats tests of the processes
  of a program and the pytest tests of its resident nodes.
- Tools for AI agents: an MCP server (`debasher_mcp`) to edit, run and
  follow programs, `debasher_claude`, which opens Claude Code on a program
  with that server and skills of DeBasher, and prompts for the code of a
  process in the web interface.
- Python files that define the tasks of a process (`tasks_from_file`,
  `num_tasks_from_file`) or decide which ones are skipped
  (`skip_from_file`).
- `get_process_num_tasks`, the number of tasks of another process, and
  directories of its own for each task of a process.
- Variables that tell a process where it runs, such as
  `DEBASHER_PROCESS_MODULE_DIR`, where it finds the scripts that come with
  the program.
- A web interface (`debasher_webui`) to build, import, save and run
  programs on a canvas, with example programs under
  `<prefix>/share/debasher/webui_programs`.
- Mirror taps (`define_fifo_opt --mirror`) and `debasher_get_fifo_mirror`,
  to watch the data flowing through a fifo.
- `debasher_exec --validate`, which checks a program without running it,
  and `--builtinsched-oneshot` for programs made only of fifos.
- `--watch` in `debasher_get_stdout`, `debasher_get_sched_out` and
  `debasher_get_fifo_mirror`.
- `debasher_stop` also stops the `debasher_exec` that schedules a run, so
  that nothing is launched after it.
- Flags (`define_flag`, `explain_flag`), options defined from a shared
  directory (`define_opt_from_shared_dir`) and alias processes that rename
  the options of their target (`alias_opt_map`).
- Sequential processes (`add_debasher_seq_process`): code that a
  process runs as a step with `seq_execute`, in any language or through
  an alias, and that with `sched=SLURM` goes to Slurm through `srun`,
  with resources of its own, even from a program on the built-in
  scheduler.
  `mark_step_done` and `is_step_done` let a process skip the steps that
  an earlier run finished. The web interface edits them in a dialog of
  its own, and keeps them through import and "Add program".
- Tested on Linux, on macOS and on Windows under WSL2 in continuous
  integration, with a Docker image for trying the web interface and a
  recipe for conda-forge.
