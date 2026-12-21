# DeBasher for an agent working through the MCP tools

DeBasher builds workflows ("programs") out of processes, functions with named
input and output options; the way options connect defines what runs when. The
web UI shows a program as a canvas (a box per process, an edge per connection)
and saves it into its home directory; the MCP tools of the `debasher` server
read and change that saved program with the same rules as the editor. Every
tool takes the home directory as `home_dir`.

Documentation: https://debasher.readthedocs.io/en/latest/ (the web UI:
https://debasher.readthedocs.io/en/latest/webui.html; how the pieces combine
for the usual shapes of a program, such as a chain of steps for each entry of
an input or a pool of workers:
https://debasher.readthedocs.io/en/latest/design_patterns.html).

## Programs

- **Type.** `general` (the default) or `resident`, chosen when the program is
  created and never changed. A general program works on a batch: each process
  runs once its inputs are ready, and ends. A resident program works on a
  stream: long-lived, stateful Python nodes joined by FIFOs, possibly in
  cycles, always on one machine.
- **Home directory and output directory**, which are kept apart: the home
  directory cannot be the output directory nor lie inside it, also through
  a symbolic link. Whatever saves the program (an edit, `validate_program`,
  `run_program`, `run_tests`) is refused then: change `outputDir` with
  `set_program_settings`. The output directory may be inside the home
  directory. The home directory holds the saved program: the topology file
  `program.yaml` (the processes, their options, their connections and their
  specifications; the tools, the editor and `debasher_build` write it, a
  change made to it by hand is seen by the editor, and its first line names
  the JSON Schema of the file, which `debasher_build --schema` prints), one
  file per process
  with its code, which the topology file names (`count.sh` for a Bash
  process `count`, a function named as the process; `dispatch.py` for one
  in Python, the whole script; `<process>_tasks.sh` for the code of the
  options handler of an array or a generator, or `<process>_tasks.py` for
  a Python tasks file; `<process>_<method>.sh` for an additional method, or
  `<process>_skip.py` for a skip method in Python; the extension of a tasks
  file or a skip file says its language, `.py` Python and any other Bash,
  and the tasks file of a manual process and the other method files are
  always Bash; a whole class file for a node; those are the names
  chosen when a file is first written, `program.yaml` is what says which
  file holds the code of a process, and a renamed process keeps its file),
  the generated script `<name>.sh`, the user files, such as `test/`, and, in
  `.debasher/`, what the editor keeps for this machine. A program saved by
  an older version holds `.debasher/program.json` instead, which the next
  save replaces. A run writes into the output directory (`outputDir`).
  `create_program` starts an empty program in a new home directory,
  `import_module` makes one from an existing DeBasher module (a `.sh`
  file), and `debasher_build`, outside the tools, writes one from a Python
  description, or writes the generated script of a saved program again.
- **The code of a process is a file.** The file that the topology file
  names holds the code of the process, and nothing else does: change it
  with `update_process`, or as a file with `write_program_file` or any
  editor; the editor of the web UI sees the change and loads it, or asks
  the user when the tab holds unsaved changes. The topology itself (the
  options, the connections, the specifications) is changed with the tools,
  which keep the editor in step, or by hand in `program.yaml`, whose keys
  are described one by one in
  https://debasher.readthedocs.io/en/latest/api_program_yaml.html. A save
  refuses, and writes nothing, two different texts at one path (a renamed
  process keeps its file, so a new process given its old name would get the
  same file; so would a Bash process `a_tasks` beside the tasks file of a
  process `a`), a file that the save writes (`code`, `tasks`, `methods`)
  whose path is absolute or leaves the home directory (move the file inside
  and give its relative path; only a `script`, a standalone program that the
  engine runs as it is, may be anywhere), and a file at the path of the
  generated script `<name>.sh`, of `program.yaml`, or of a name that DeBasher
  manages (a name starting with `.`, a `__dunder__` directory,
  `command_line.sh`); the path of a script outside the home directory is not
  checked against those names. For two texts at one path, give the new
  process another name; for any of them, change the path in `program.yaml`
  and move the file with it. A file that two processes share in
  `program.yaml` is changed with
  `write_program_file`, which changes it for both: `update_process` on one
  of them makes the two texts differ, and the save refuses them.
- **The generated script is never edited by hand.** Every save writes it again
  from the saved program, so a change made to it is lost: change the code of a
  process instead. `debasher_build` given the home directory or its
  `program.yaml`, or run in the home directory with no argument, writes it again
  too: that is how a program kept in a repository as its `program.yaml` and
  process files is built, and how the script follows a change made to
  `program.yaml` by hand. A home directory that holds the Python description of
  its program (`<name>.py`, see "Programs described in Python") is refused that
  build, which would ignore the Python description: build it with
  `debasher_build <name>.py`.
- **Programs described in Python.** A home directory that holds `<name>.py`
  beside `<name>.sh` (unless `program.yaml` names that file as the code of a
  process) was written by `debasher_build` from that file, a Python description,
  written with the SDK: the processes, their options and their connections are
  defined there, and the code of each process is in the file the Python
  description names, the same file that the topology file names, so a change to
  the code of a process, or to its tasks file or a method file, with
  `update_process` or as a file, is a change to what both read. The topology is
  another matter: a save, from the tools or the editor, changes `program.yaml`
  and leaves the Python description as it was, and the next
  `debasher_build <name>.py` writes `program.yaml` again from the Python
  description, so a change made with the tools to the options, the connections,
  the specifications, the Conda environments and Docker images given as data
  (`conda_envs=`, `docker_imgs=`), or the mode of a process and the language of
  its tasks file or skip file (which file `array=` or `generator=` of
  `task_options(...)`, or `skip=`, names), is lost then. Change the topology of
  such a program in its Python description, where each process is created with
  what does not change (`Process(...)` with its name, its code and `options=`,
  the options being `opt(label, data_type)` and `flag(label)`), its interface
  gives what comes from outside the program
  (`interface(cmdline=, shaping=, external=)`), its task options give the values
  and connections of its options, its tasks file and the counts of its fanout
  families (`task_options(values=, array=, generator=, count=)`), and `add(...)`
  of the `Program` gives its specifications and, for a node, `initiator=`. The
  Python description may import the files beside it (`import helpers` for a
  `helpers.py` in the home directory), except a file named as a Python module
  that `debasher_build` has already loaded (`debasher`, `api`, `yaml`,
  `pydantic`, `json`, `argparse` and other modules of the standard library),
  which Python takes from those already loaded, in silence: give such a file
  another name. Have it built again with `debasher_build <name>.py` in the home
  directory (no tool runs it; the file is never run with `python` nor given to
  `debasher_exec`), then read it again. How a Python description is written:
  https://debasher.readthedocs.io/en/latest/implem_python.html; every class and
  function of the SDK: https://debasher.readthedocs.io/en/latest/api_sdk.html.
- **Preamble.** Bash code at the top of the generated script, mostly
  `debasher::load_debasher_module "<module>"` lines, which bring in the
  processes that other modules define: the library (`search_library`,
  `get_library_process`; `add_process` with a library name brings its
  description, options and code, see "What a process brings and what a program
  gives it"). Modules are looked for in the directories of the
  `DEBASHER_MOD_DIR` environment variable, set among the environment variables
  of the program.
  When the preamble cannot be read (a module that is not found, say),
  `search_library`, `get_library_process` and every `add_process` (or
  `addProcess` edit) fail with the reason: fix the preamble or
  `DEBASHER_MOD_DIR` with `set_program_settings` first. The
  modules a program loads have names (file names without `.sh`) different from
  each other and from the name of the program, since the generated script
  `<name>.sh` is loaded as a module too. The preamble also holds a
  `debasher::load_debasher_module "<program>"` line for each program added with
  "Add program" (its processes are shown as `added with program "<program>"`):
  the `debasher::add_debasher_program` of that group needs the module loaded, so
  keep the line while the group is intact.
- **Program fields** (`set_program_settings`, or the `setProgramFields` edit):
  `name`, `description`, `preamble`, `sharedDirs`, `outputDir`,
  `executionOptions` and `programOptions`; the environment variables, such
  as `DEBASHER_MOD_DIR`, are set with the `env_vars` of
  `set_program_settings` or the `setEnvVar` edit. The `name` cannot be the
  name of a process or sequential process of the program, nor that name
  without a final `_document`, `_program`, `_shared_dirs` or
  `_program_type`.
- **Execution options.** `scheduler` is `BUILTIN` (the default, on this machine)
  or `SLURM`, which needs `sbatch` on the machine of the run; `builtinSchedCpus`
  and `builtinSchedMem` bound the built-in scheduler; `dfltThrottle` bounds the
  tasks of an array running at once (not below the number of tasks of a process
  with a FIFO between two of its own tasks, see "FIFOs between processes of
  several tasks"); `condaSupport` and `dockerSupport` enable the environments
  that processes declare, for this program's run only: the batch runs of a
  launcher node take theirs from its `batch_conda_support` and
  `batch_docker_support` (see "Specifications of a node" below);
  `rerunOutdatedProcs` runs again the processes that finished before the last
  change of the generated script (see "Running and following").
- **Program options.** The values of the command-line options for the next
  run, by label; setting them replaces them all. An empty value leaves the
  option out, as not given. A value cannot start with `-` or `--` followed by
  an ASCII letter or `_` (a negative number can): the engine refuses it and
  the run does not start.
- **Shared directories.** Named directories created once before any process
  runs, which processes reach without a connection.
- **Sequential processes** (general programs only): code that a process runs
  itself as a step (`debasher::seq_execute`), never scheduled on its own. Its
  steps run in the shell of the task, whatever the scheduler of the run, unless
  its `sched` is `SLURM`, which sends them through `srun` with its
  `computationalSpecs` (used only then). Call `debasher::seq_execute` from a
  process, and set `sched` to send its steps to Slurm rather than calling
  `debasher::seq_execute_slurm`, which sends a step to Slurm whatever its
  `sched` and refuses one whose `sched` is `BUILTIN`. A program with `sched`
  `SLURM` runs only where `srun` is found, and on the Slurm scheduler the step
  takes its resources from the job of the task that calls it. Needed only for
  special cases (non-Bash steps inside a Bash process, aliases, a heavy step
  sent to Slurm); prefer processes. A task that runs again runs all its steps
  again; to skip those an earlier run finished, the process marks them itself
  with `debasher::mark_step_done <dir> <id>`, tests them with
  `debasher::is_step_done <dir> <id>`, and removes stale ones with
  `debasher::unmark_steps <dir> <id prefix>`; the markers must survive the reset
  of the directory that holds them, with a `reset_outfiles` method. Its name
  follows the rules of a process name and is unique, ignoring case, among
  processes and sequential processes.

## Processes

- **What a process brings and what a program gives it.** A process has a part
  that does not change from one program to another, its code, the
  explanation of the options that it receives, its description, its
  environments and the other methods of its tasks, and a part that each
  program gives it: its interface (which options come from the command line,
  which command line options are task shaping options) and its task options
  (the value or connection of each option, the tasks of an array or a
  generator). In a module written by hand the first part is the function of
  the process, `_explain_opts`, `_document`, `_conda_envs`, `_docker_imgs`,
  `_skip`, `_post` and `_reset_outfiles`, and the second
  `_identify_cmdline_opts`, `_explain_task_shaping_opts` and `_define_opts`
  (or `_generate_opts_size` and `_generate_opts`, and less often
  `_define_opt_deps`). A program that loads a module redefines the second part
  of each process that it uses, as a subclass redefines a method: several
  programs that redefine the same functions are reuse, not duplication to
  factor out. A new option of such a process goes into its code and the
  explanation of its options, in its module, and then each program that
  redefines the second part decides whether to give it to the process. In the
  editor and the tools, `add_process` with a library name brings the first
  part (the description, the options with their labels, data types and
  descriptions, and the code), with the interface of the module as a starting
  point; the program gives the second part: the `commandLine`, `mandatory` and
  `taskShaping` fields of each option, its value and its connections, and the
  options handler. Change a library process in its module, outside this
  program: changing its code or adding an option to it with the tools makes
  this program keep a copy of what the module gives (the generated script
  leaves out the code of the process only while it is the module's).
- **Name.** Letters, digits and `_`, starting with a letter or `_`; may be
  namespaced with dots (`org.ns.name`). It may not end with the suffix of a
  method (`_define_opts`, `_post`, `_skip`, `_reset_outfiles`,
  `_slurm_sigterm_handler`, ...), with `_outdir_basename` (a retired method
  whose suffix stays reserved), or with that of a language (`_py`, `_r`,
  `_perl`, `_groovy`), nor contain `__NSSEP__`. Unique, ignoring case, among
  processes and sequential processes. It may not be the name of the program, nor
  that name followed by the suffix of a module method (`_document`, `_program`,
  `_shared_dirs`, `_program_type`): its function would be a method of the
  module, and the save refuses it. Nor may its file land where another file is:
  `command_line` for a Bash process, the old name of a renamed process (which
  keeps its file), or `<process>_tasks` beside a process with a tasks file.
- **Language.** `bash`, `python`, `perl`, `r` or `groovy`. The extension of
  the process file or the script says it (`.sh` Bash, `.py` Python, `.pl`
  Perl, `.R` or `.r` R, `.groovy` Groovy), since the engine runs a file by its
  extension: a save writes a process whose language changed under a file of
  the new extension, `program.yaml` gives `language` only as `bash`, for a
  Bash process file whose extension says no language, and a load refuses a
  `language` that contradicts the extension, or a script without one (a save
  refuses that script too).
- **Code.** In Bash, the whole function `name() { ... }`, called with the option
  list of its task: read a value with
  `local x=$(debasher::read_opt_value_from_func_args "-label" "$@")`, a flag
  with `debasher::read_flag_from_func_args "-label" "$@"`, use `local` variables
  and `return 0` on success. The functions of the engine also answer to their
  names without the prefix (`read_opt_value_from_func_args`): new code uses the
  `debasher::` form, and existing code that uses the other one is left as it is.
  A script that comes with the program is a user file of the home directory,
  which the function runs with its interpreter, as in
  `python "${DEBASHER_PROCESS_MODULE_DIR}/<script>.py" <arguments> || return 1`,
  never by an absolute path; data that the process reads comes through its
  options. Run a script this way only when the function does something around it
  (activates an environment, chooses the arguments): when the script is the
  whole process, write the process in that language or give the script as
  `externalAlias`. The variable is set for the code of a process, in any
  language, and of a node, and for `postCode`, and not for the options handler
  nor the other methods. A process that `add_process` takes from a library
  module looks for its scripts in the home directory of this program: copy them
  there.
  In another language, a whole program, the process file that `program.yaml`
  names, which the engine runs with its interpreter (`python3 <file>`) and the
  options as command-line arguments; it exits 0 on success and may import a
  module beside it in the home directory. An output option holds the path (file
  or FIFO) to write to; standard output goes to a task file that no other
  process reads. Only a process with no code counts as not written: code is
  kept as it is once saved, so when writing at the marker `ADD YOUR CODE HERE`
  of a template, remove that comment. `get_code_prompt` gives the exact rules
  for a given process: follow it.
- **Options handler mode.** `standard`: one task. `array`: one task per element
  of a Bash array named `array`, which `arrayCode` builds; option values may use
  `${task_idx}`, its index, and `${array[$task_idx]}`, its element. `generator`:
  one task per index below the count that `generatorSizeCode` prints; option
  values may use that index, `${task_idx}`. The code of an array or a generator
  may instead be a Python tasks file (`optionsHandler.language` `python`) that
  defines `tasks(run)`, which returns the elements of the array or the number of
  tasks; the module calls it with `debasher::tasks_from_file` or
  `debasher::num_tasks_from_file`, and its code (`arrayCode`,
  `generatorSizeCode`) is the whole file. `run` holds the command line of the
  run, read with `run.value(label)` or `run.value(label, default)` (`None` or
  the default when not given or without a value), `run.given(label)` for a flag
  and `run.args`, and `run.process` and `run.outdir`; an array returns a list or
  another iterable of strings, numbers or paths, a generator an integer, 0 or
  more. The values of the options of each task stay Bash words (`${task_idx}`,
  `${array[$task_idx]}`). A relative path that the Python code itself opens is
  taken from the directory where `debasher_exec` runs, while one that becomes
  the value of an input of type `file` or `dir` is taken from the home
  directory. The rules, for `skip(task)` too:
  https://debasher.readthedocs.io/en/latest/implem_bash.html#the-tasks-in-python;
  the objects `run` and `task`, member by member:
  https://debasher.readthedocs.io/en/latest/api_sdk.html#python-functions-of-a-process.
  `manual`: the whole option definition written by hand (general programs only),
  always Bash. The code defines the function `<process>_define_opts`, or the
  pair `<process>_generate_opts_size` and `<process>_generate_opts` of an option
  generator; a process with neither stops the preparation of the run. Define an
  option marked `commandLine` with `debasher::define_cmdline_opt`
  (`debasher::define_cmdline_infile_opt` for a file,
  `debasher::define_cmdline_indir_opt` for a directory, the `_if_given` variant
  for one that is not mandatory), never with a value of its own, or the
  preparation of the run stops; for a value derived from it, read it with
  `debasher::get_cmdline_opt` and define another option that is not
  `commandLine`. When both ends of a connection have several tasks, task i reads
  task i.
- **Number of tasks taken from another process.** When a process has as many
  tasks as another one (each task reads the task with the same index), its
  options handler asks for that number with
  `debasher::get_process_num_tasks "<process>"` instead of computing it again
  with the rule of the other process, which two copies could apply differently.
  Any process may ask any other, once per handler, keeping the number in a
  variable. Asking a `generator` is cheap (its size code runs); asking an
  `array` or a `manual` process that is not defined yet runs its whole option
  definition again, in a subshell, so when other processes need the number of
  tasks of a process, make that process a `generator` if it can be one. A chain
  of such questions that comes back to the asking process stops the preparation
  of the run. A Python tasks file cannot ask (`debasher::get_process_num_tasks`
  is Bash): such a handler is written in Bash.
- **The options handler runs more than once.** The size code of a generator (or
  its `tasks(run)`) and the code of an array run while the run is prepared,
  again, in a subshell whose result is thrown away, when another process asks
  for the number of tasks before the process is defined; the option definitions
  of a task of a generator (the Bash words built on `${task_idx}`) run again
  inside the task. A file or directory that either reads (such as one given on
  the command line to count the tasks) has to stay unchanged while the run
  lasts, so that the number of tasks is the same every time.
- **Specifications.** `computationalSpecs` (`cpus` and `mem` in MB, both
  positive whole numbers, and `time`; each one a process leaves unset is 1,
  256 and `01:00:00` respectively, except in a sequential process, which keeps
  only those it gives, and takes a single value of `time`, never a
  comma-separated list, since a step runs only once);
  `additionalSpecs` (general programs only): `force` to rerun in every run,
  `processdeps` to replace the dependencies inferred from the connections
  (`afterok:<process>`, several joined by `,` when all have to hold or by
  `?` when one is enough; the types are `after`, `afterok`, `afternotok`,
  `afterany` and `aftercorr`, the last one task by task between two
  processes of several tasks; it replaces every inferred dependency, so it
  lists every one the process needs. The preparation of the run stops at an
  empty element, at two dependencies on the same process that no run of it
  satisfies together in a list joined by `,` (`afternotok` with `afterok` or
  with `aftercorr`), and at any type but `after` between processes linked by
  FIFOs, in a list joined by `,` or by `?` alike; under Slurm, it also
  stops at a list joined by `?` in a process with more than one attempt,
  that is, with several comma-separated values in `time`), and
  aliases (`alias`, `externalAlias`, `aliasOptMap`), which take the code of
  the process from another one. `aliasOptMap` (`alias_opt_map` in
  `program.yaml`) goes only with one of the other two: with `code`, a
  `program.yaml` that has it does not load, and the tools drop it. The script
  of an `externalAlias` with a relative path is a user file of the home
  directory: change it with `write_program_file`, not `update_process`. No save
  of the program into that directory overwrites it. The target of `alias`
  needs a process function when the alias is added: a Bash process (of the
  program or of a module of the preamble) always has one, but a process in
  another language, or another alias, has one only once it is added, so such a
  target has to come before the alias in the program (every process comes
  before the sequential processes).
- **Additional methods** (general programs only), bodies of optional functions:
  `skipCode` (return 0 to skip a task, 1 to run it, any other status fails it;
  never on a process at either end of a FIFO), `condaEnvsCode`,
  `dockerImgsCode`, `postCode` (runs after the process function, whether it
  succeeded or failed), `resetOutfilesCode` (replaces the default reset of the
  output directory); either of these two that returns a status other than 0
  fails the task. The skip method may instead be a Python skip file
  (`skipLanguage` `python`) that defines `skip(task)`, which returns `True` to
  skip the task and `False` to run it, its code (`skipCode`) the whole file;
  `task.value(label)` reads an option of the task as
  `debasher::read_opt_value_from_func_args` does (the value that a value
  descriptor holds), and anything but `True` or `False`, or an exception, fails
  the task. A Python tasks file or skip file runs with the Python of DeBasher,
  not in the Conda environment or Docker image of the process. Its own
  directory is first on `sys.path`, so it may import the files beside it; give
  them names of their own, since a file named after a module of the standard
  library is either one that `debasher_run_py_func` has already loaded (`os`,
  `re`, ...), and is not the one imported, or hides that module. The Conda
  environments and Docker images may be data instead of bodies: `condaEnvs` (a
  name, or the absolute path of the environment, and a YAML file each) and
  `dockerImgs`, `conda_envs:` (name: file) and `docker_imgs:` (a list) in
  `program.yaml`, or `conda_envs=` and `docker_imgs=` in a Python description,
  from which script generation writes the `debasher::define_conda_env` and
  `debasher::pull_docker_img` calls; a process gives either the data or the
  body, never both, and import turns a body made only of those calls into data.

## Options

- **Label**: `-` or `--` followed by an ASCII letter or `_` (`-1x`, `-` and `--`
  are not labels: the engine refuses them), unique in its process. A label
  starting with `-out` or `--out` is an output; any other is an input. A change
  of label that changes the direction drops the connections of the option.
- **dataType**, the type of the data that the option carries: `int`,
  `float`, `string` (the default), `file`, `dir`, or `None` for a flag
  (always an input, so its label does not start with `-out` or `--out`, on
  channel `none`; it feeds no connection). An input of type `file` or `dir`,
  given on the command line or as a value, has to name an existing regular
  file or directory, and the engine makes its path absolute. A data file that
  comes with the program is the fixed `value` of such an input, as a path
  relative to the home directory (in a `manual` handler,
  `debasher::define_infile_opt "<label>" "<path>" optlist "<process>"`, or
  `debasher::define_indir_opt` for a directory).
- **channel**, how the data gets to the process: `none` (a value or a
  connection; the process receives the data itself), `fifo` (`value` is the name
  of the FIFO), `value_desc` (an output into which the task writes a value),
  `shared_dir` (`value` names a shared directory that the program or a module of
  its preamble declares; any other name stops the preparation of the run),
  `process_outdir` (an output: the output directory of the process,
  `<outputDir>/<process name>`, always named after the process, `value` empty).
  Through a FIFO or a value descriptor the process receives a path, and the data
  type is that of each line of the FIFO, or of the value held (a FIFO of `int`
  carries an integer per line); in Bash,
  `debasher::read_opt_value_from_func_args` on an input that reads a value
  descriptor gives the value, not the path.
- **Fixed data types.** A directory channel (`shared_dir`,
  `process_outdir`) has data type `dir`, and a connected input has the data
  type of the output it reads, and follows it. An edit that names another
  data type for such an option is refused; leave the field out.
- **subpath**: with `shared_dir` or `process_outdir`, a directory of the
  task's own below that directory, a Bash word such as `${task_idx}`, which
  the engine creates; below the output directory it is also emptied before
  each task, so the same code works with one task and with many. A task writes
  only into its own subdirectory. To gather the results of every task, read
  them through a fanout family, one option per task, or read the whole shared
  directory and give the dependency in `processdeps`, since the engine infers
  none from a whole shared directory.
- **Where an input's value comes from**: a connection; a literal `value` (a
  Bash word, such as `10` or `${task_idx}`, which once expanded cannot start
  with `-` or `--` followed by an ASCII letter or `_`, nor hold a newline: the
  engine refuses it and the preparation of the run stops); `commandLine` (from
  the program options: the task receives the value given, made absolute for a
  `file` or a `dir`; for a value derived from one, the options handler of an
  `array` or `manual` process computes it into another option that is not
  `commandLine`); or `fromProcessSpec` (on a `standard` process, never on an
  output: `value` names a specification, `cpus`, `mem`, `time`, ...). The last
  two take no connection.
- `taskShaping`: a mandatory command-line input with a value that only the
  options handler reads (the code that builds the array or counts the tasks),
  to decide the tasks; no task receives it, so the code of the process cannot
  read it, and it cannot be the `countSource` of a fanout family.
- `mandatory`; `mirror` (a FIFO output keeps a copy of the lines that go
  through it, readable without taking data from the reader, for debugging: the
  copy stays empty while no reader opens the FIFO; general programs only);
  `fifoTag: "external"` (a FIFO input of a resident program fed from outside).
- **Fanout family.** On a `standard` process, a label ending in `-ith`
  (`-outf-ith`) stands for `-outf0`, `-outf1`, ..., as many as its count
  source says; it connects only to an array or generator process, one option
  per task. The count source is the command-line option named by
  `countSource`, or, without one (`countSource: ""` takes it away), the
  number of tasks of the process at the other end of its connections (the
  one that an input family reads, the only one that reads an output family),
  an array or a generator: prefer it to gather or feed the tasks of a
  generator, since no option then has to match that number by hand. It works
  for an array too, at the cost of running its option definition again when it
  is not defined yet. Without `countSource`, the task does not receive the
  count, and its code counts the options of the family among its arguments.

## Connections

- From an output to an input (`connect`, `disconnect`); an input takes one
  connection, except an input that `shared_dir` outputs naming the same
  directory feed, whatever their subpaths.
- **A connected input** takes its channel and value from its connection:
  `none`, or `shared_dir` naming the directory of the output when it reads a
  shared directory (always `none` for the input of a fanout family, which
  reads each task of the process at the other end). The channel of the
  output says how the data travels, so in a FIFO connection only the output
  has channel `fifo`. Connecting an input on a channel of its own replaces
  that channel and drops its `fifoTag` and `mirror`, and its `subpath`
  unless it stays on `shared_dir`. An edit that gives a connected input
  another channel or another shared directory is refused: leave `channel`
  and `value` out, or disconnect it first. In a resident program only an
  input on channel `none` takes a connection, and the connection is what
  makes it a business input; an input that the class of its node reads by
  name (`-watchdir`; `-pfile`, `-process`, `-runsdir`) takes none. When its
  last connection goes (`disconnect`, or the removal of the process or the
  option at the other end), the input loses that value, except on
  `shared_dir`, where it keeps the directory it names; a value of its own,
  brackets included, stays as given.
- **A file connection** makes the reader wait until the writer finished
  (`afterok`, or task by task, each task after the task of the same index,
  between two processes in `array` or `generator` mode that both have several
  tasks). Use it for batch steps, results that have to stay, steps that may be
  skipped or run again, and Slurm.
- **A FIFO connection** adds no wait: both processes run at once and the reader
  streams until the writer closes. Use it to stream, to run steps concurrently,
  or for a cycle, which needs at least one FIFO edge. A FIFO has one reader: a
  second connection from the same output is refused (unless one of the two
  readers is in `manual` mode, which the engine checks when it prepares the
  run), so give the process one FIFO output for each reader or, in a general
  program, use a file. Both ends run on the same machine, and not under Slurm.
  Processes linked by FIFOs (the two ends of a FIFO, or two processes of a
  chain of FIFOs, which run together too) depend on each other only with
  `after` or not at all, or the preparation of the run stops: a process never
  reads a file of a process linked to it by FIFOs (that file gives `afterok`),
  so stream it through a FIFO too, or let another process read the file.
- **FIFOs between processes of several tasks.** The FIFOs that the tasks of a
  process declare through one option are read inside the program for every task
  or for none: a reader with fewer tasks than the writer would leave the extra
  writers blocked, so the preparation of the run stops instead. Give the reader
  the number of tasks of the writer with `debasher::get_process_num_tasks`. A
  FIFO between two tasks of the same process (only a `manual` handler makes one;
  a task that reads its own FIFO excepted) needs all its tasks running at once:
  under the built-in scheduler, a `dfltThrottle` smaller than its number of
  tasks stops the preparation of the run. Between two processes nothing is
  checked, and a throttle can hang a run whose tasks wait on each other in a
  circle.
- **How the canvas draws it** (`display` of `connect`, or
  `set_connection_display`): a line, or a label edge, a stub at each end that
  names the other. Use a label edge for a connection whose line would cross
  others; it changes nothing in what runs. The connections into one input
  (several only from outputs of one shared directory) are drawn alike:
  `set_connection_display` sets them all, and a connection into an input
  whose connections are label edges is drawn as a label edge, whatever its
  `display`.

## Resident programs

- **Node kinds** (`nodeKind`, needed by `add_process` unless the node comes from
  the library; a node of the library keeps the node kind of its module, and
  `add_process` refuses a different one): `FBPProcess` (a business node),
  `ProgramLauncher` (runs a general program for each request),
  `DirectoryWatcher` (sends the files that appear in a directory, once per path,
  so its names must not repeat, also in more than the extension with the default
  request), `Supervisor` (at most one, relaunching nodes that are down, added
  bare: no options, no code and the options handler mode `standard`, since
  script generation writes all of it). A new `DirectoryWatcher` comes with
  `-watchdir` (the directory to watch) and the output port `-outrequests`, and a
  new `ProgramLauncher` with `-pfile` (the general program to launch), the input
  `-requests` (any input that a connection feeds takes requests) and the output
  port `-outdone`. `-watchdir`, `-pfile`, `-process` and `-runsdir` are read by
  name and take no connection. `-pfile` and `-watchdir` need a value, or
  `commandLine: true` so that the run gives it; left empty, the node stops at
  its start (see its scheduler output). Either may be a fixed value, absolute or
  relative to the directory of the module that defines the node (this program's,
  for a node of its own). The classes look for `-watchdir`, `-outrequests`,
  `-pfile`, `-process`, `-runsdir` and `-outdone` by name, so do not rename
  them; give their fields as options with the same labels, one option per label.
  These options are the only way to set the directory, the program and the runs
  root: the classes have no attribute for them. A watcher without `-outrequests`
  or a launcher without an input runs but does nothing, and says so in a warning
  notice. `-pfile` (data type `string`, not `file`) is looked for in the
  directory of that module and then in `DEBASHER_MOD_DIR`; `-process` names a
  process of it to launch alone. A launcher puts its run directories in its
  output directory, unless it has the option `-runsdir`, an absolute path. Each
  message on `-outdone` is `{"run", "run_dir", "status", "exit_code"}`, so a
  node that reads the results of a run takes its directory from `run_dir`. A
  request to a launcher is `{"opts": {"-<option>": "<value>"}, "run": "<run
  directory>"}`, both fields optional: `opts` holds options of the general
  program (values as strings, or `true`, not the string `"true"`, for a flag,
  which goes alone; leave a flag that is not given out of `opts`, since `false`
  is refused), never one that `debasher_exec` reads itself (`--outdir`,
  `--sched`, `--wait`, `--debug`, ...), as a name or a value (the scheduler and
  the conda or docker support of the batch runs come from the specifications of
  the launcher, `batch_sched`, `batch_conda_support` and
  `batch_docker_support`), and `run` is a relative path with no part empty or
  starting with a dot. The launcher drops any other request with an error in its
  scheduler output.
- **Durability** (`durability`, set with `set_program_settings`): a resident
  program is `durable` (the default) or `non-durable`. Durable, every node keeps
  an input log and checkpoints: after a crash it is relaunched from its latest
  checkpoint and replays what it received since, so the program needs snapshots
  (a round that every node checkpoints, which also prunes the input logs) and
  the rules of the hooks below. Non-durable, no node keeps either, no round is
  taken, nothing is replayed, and a node that crashes or stops starts again with
  its initial state: for nodes whose state is not worth keeping (live statistics
  over a stream, a cache) or cannot be captured. `process_data` may then use the
  clock, random numbers or reads from outside, the hooks `capture_node_state`
  and `restore_node_state` stay empty, since they are never called, and what has
  to outlive the node goes into a file of its output directory
  (`DEBASHER_PROCESS_OUTDIR`), which the engine keeps and `reset_program_state`
  takes away. A launcher node still launches each request once (its queue is on
  disk); a watcher relaunched brings in again the files still in its directory,
  which the launcher drops. The engine refuses to launch a program in one mode
  over the program state of a run in the other: change the mode only after
  `reset_program_state`, or on a new output directory. The generated script
  declares it as `debasher::program_type "resident" "non-durable"`.
- **Node code** (`nodeCode`, bodies without their `def` line): `preamble`
  (imports, helpers), `classBody` (attributes, `__init__` with the initial
  state, helper methods), `processData` (`process_data(self, port_name,
  packet)`), `captureNodeState`, `restoreNodeState`, `initializeRuntime`, and
  the optional `observe`. An `FBPProcess` defines the first four hooks (in a
  non-durable program `captureNodeState` and `restoreNodeState` stay empty);
  the other kinds inherit them, and a body replaces the inherited one (call
  `super()` to keep it).
- **Rules of the hooks.** Send only from `process_data`, with
  `self.send_data(port, payload)`, as strict JSON (a payload with NaN or an
  infinity raises ValueError, so a float result that can be one is sent as
  `None` or a string). In a durable program, `process_data` is deterministic,
  the node state is complete and serializable as JSON (a node test checks both
  with `check_replay`, which a node of a non-durable program cannot use), and
  `capture_node_state` may return the node's own objects, which the runtime
  copies when a round opens; effects outside the program are idempotent. Read
  options from `self.opts` (labels without the dash), log with
  `self.log` (its lines, and the warnings of the runtime, such as a dropped
  envelope, are in the scheduler output of the node: `get_process_output` with
  `kind: scheduler`), wait with `self.sleep()`. A hook that raises ends the node
  with an error, its traceback in the scheduler output; in a durable program the
  relaunch replays the messages since the checkpoint, so a message on which
  `process_data` raises does so at every relaunch until the Supervisor gives up
  on the node, and in a non-durable one the state of the node is lost: drop,
  with `self.log.warning()`, a message the node cannot use. Raise in `observe`
  only for a failure that a relaunch mends, such as a stalled connection.
- **Methods that a node calls**, on top of `send_data` and `sleep`:
  - `self.inject(payload)`, from `observe`: `observe` looks at the world
    outside (a directory, a queue) on a thread of its own, every
    `OBSERVE_INTERVAL_SECS`, and brings what it sees in as a message that
    `process_data` receives on the port that `OBSERVE_PORT` names;
    `self.observe_now()` makes it look at once.
  - `self.set_notice(text, level="info")` (`level` is `info` or `warning`)
    and `self.clear_notice()`: a message of the node for whoever watches the
    program, such as that its configuration file is missing. A node has at
    most one notice, and a new one replaces it; any hook or thread may set
    it. It is not part of the node state and every start of the node begins
    without one, so a notice that follows from the state is set again in
    `restore_node_state` in a durable program, and where that state is set
    in a non-durable one, whose nodes start with their initial state.
- **Class attributes** tune a node (`OBSERVE_PORT`, `OBSERVE_INTERVAL_SECS`,
  `NOTICE_MAX_CHARS`, ...) and configure the `DirectoryWatcher` (`PATTERN`, ...)
  and the `ProgramLauncher` (`MAX_CONCURRENT_RUNS`, ...). The code prompt of a
  node (`get_code_prompt`) carries the reference of every hook, method and class
  attribute of its class, read from the installed runtime library: look there
  for one that this list does not name.
- **Specifications of a node.** Besides `cpus`, `mem` and `time`, a node takes
  limits in its `computationalSpecs` (`input_log_max_mb`, `out_backlog_max_mb`,
  `out_backlog_fail_mb`, `gil_switch_interval_ms`, `inbound_queue_max_mb`, the
  bound of what a node of a non-durable program has read and not yet processed,
  and `startup_timeout_s`), a
  `ProgramLauncher` also `max_concurrent_runs`, `batch_sched`,
  `batch_conda_support` and `batch_docker_support`, and the `Supervisor` only
  `heartbeat_timeout_s` and `startup_timeout_s`; unset, a limit keeps the
  default of the class. Each limit, when given, is a positive number,
  `max_concurrent_runs` (the batch runs at a time) a positive whole number,
  `batch_sched` `BUILTIN` or `SLURM`, and `batch_conda_support` and
  `batch_docker_support` (whether the batch runs are prepared with conda or
  docker support, so that the environments and images that the processes of
  the general program declare exist) booleans, written yes or no in the
  generated script: the engine refuses another
  value when it loads the program. A node has no additional specifications and
  no additional methods.
- **Rounds and snapshots** (durable programs; a non-durable program has no
  rounds, and `snapshot` refuses it). A snapshot is a round started by an
  initiator (`initiator: true`), which every node checkpoints; a program of
  independent parts needs an initiator in each. After a crash a node resumes
  from its checkpoint and replays its input log. A `send_data` of a message
  larger than `OUT_BACKLOG_FAIL_BYTES` (`out_backlog_fail_mb`) raises
  RuntimeError, live and in a replay, naming its size, its port and the limit,
  which ends the node, at every relaunch, until the Supervisor gives up on it:
  raise `out_backlog_fail_mb` in the `computationalSpecs` of the node or send
  smaller messages. While the node replays, a `send_data` that would take the
  outbound backlog over that limit waits for room instead, with one warning in
  the scheduler output: a node that stays in its startup with that warning has a
  reader that does not read, so look at that reader, at the nodes of a cycle
  that replay at once, or at a self-loop, whose reader starts after its replay.
  The Supervisor wiring (heartbeat channels, initiator ports and the control
  ports of the initiators) is generated, not edited; its labels on a node,
  `-outhb` and `-control`, are reserved: give an option of a node another label.
  Start a round with `snapshot`, never by writing a control port or the manual
  trigger port from a script: they take only `INTERACT` commands: the reader
  drops any other type with a warning in the scheduler output, and the node
  ignores a `CLOSE` written there. A Supervisor that fails (a thread of its own
  died) leaves its traceback in its scheduler output; the nodes go on running
  unsupervised: stop the program and launch it again. A node one of whose
  threads dies (a hook that raised, a reader that read a corrupt line) also ends
  with an error; the Supervisor relaunches it within seconds, and without a
  Supervisor it stays down until `relaunch_node`. A relaunch rewrites the
  scheduler output of the node, so the cause of a crash after which the
  Supervisor relaunched a node is in the scheduler output of the Supervisor:
  "node '<node>' is down (attempt <n>/3), relaunching; the last lines of its
  scheduler output:", followed by its last 20 lines. A node still down after
  `MAX_RELAUNCH_ATTEMPTS` (3) relaunches is given up on: the Supervisor kills it
  if it still runs and stops the rest of the program in order. Its scheduler
  output (`get_process_output`, `kind: scheduler`, on the Supervisor) then says
  "node '<node>' exceeded 3 relaunch attempts, giving up", with the command that
  shows the cause in the scheduler output of that node; if that stop did not end
  within 60 s, every process was killed and it ends with "forcing
  debasher_stop", and what the FIFOs held may be lost. Read those outputs first,
  since a launch rewrites them; fix the node given up on, then launch the
  program again.
- **Running.** Always the built-in scheduler; `run_program` waits for the launch
  and resumes the saved program state (a non-durable program has none to resume:
  every launch starts its nodes afresh). Over program state, `run_program`
  refuses when that state may come from another program: no launch record, the
  program or its program options changed since the last launch from the web UI,
  or a launch since then failed or came from outside the web UI. Call it again
  with `resume_changed_program` only if the program can still read that state,
  otherwise use `reset_program_state`; when the durability mode differs from
  that of the last launch, only the reset works. `stop_program`, while the
  program is `live`, stops it: a durable program in order, every node halting in
  the same round; a non-durable one without a halt, and its next launch starts
  every node afresh. It refuses otherwise; `snapshot`, `inspect_node`,
  `restart_node` and `reset_program_state` act on its state (`inspect_node`
  shows no checkpoint or input log of a non-durable node). `reset_output_dir` is
  refused on a resident program: start afresh with `reset_program_state`, which
  sets the program state aside (or deletes it with `delete`): the checkpoints,
  input logs, halted markers and notices of the nodes, and what each process
  left in its output directory. The batch runs of a launcher node go on after
  `stop_program`, and `reset_program_state` refuses while one runs, naming its
  run directory: follow them with `inspect_node` (`what: runs`) until they end,
  or offer the user to stop each one with `debasher_stop -d <run directory>`.
  `restart_node` and `relaunch_node` act only while the program is `live`: they
  are refused while it is `launching` (wait for `live` with `get_status`) and
  once it is `stopped` (launch it with `run_program`). `restart_node` kills a
  live node, as in a crash, and has it relaunched from its last checkpoint and
  its input log (with its initial state in a non-durable program);
  `relaunch_node` relaunches a node that is down in a live program without a
  Supervisor, in the same way; it rewrites the scheduler output of each task,
  where the cause of its crash is, so read that first (`get_process_output`,
  `kind: scheduler`), as before `restart_node` without a Supervisor. Every node
  runs at once: when the `cpus` or `mem` of all the nodes together exceed
  `builtinSchedCpus` or `builtinSchedMem`, the launch is refused before any node
  starts; raise those limits, leave them empty, or lower the specifications of
  the nodes.
- **Notices of a node.** `get_status` lists the notices of the nodes, and
  `inspect_node` (`summary`) the one of a node. The canvas marks a node that
  has one, an "i" in a blue circle for `info` and an "!" in an amber triangle
  for `warning`, with the text in its tooltip; the mark is dimmed while the
  node does not run. A notice is not part of the node state, but it is part
  of the program state: it stays after the program stops, until the node
  starts again, so a program whose nodes left only a notice is `stopped`,
  not `new`, and `reset_program_state` takes it away.
- **Talking to a live program.** An external input (`fifoTag: "external"`) and a
  business output with no connection are written and read from outside with
  `list_fifos`, `write_fifo` and `read_fifo`, in resident programs only, and not
  for a node of an array or a generator, whose FIFOs differ by task. A script
  that writes into an external input itself writes one line per message,
  `{"type": "DATA", "payload": <value>}`, in one write, as strict JSON in UTF-8
  (no NaN or Infinity): a line that is not UTF-8 or not JSON ends the node with
  an error, unless a HELLO follows it (a Supervisor relaunches the node, without
  that line), and `read_fifo` shows such a line as not an envelope. A line that
  is JSON but not such an envelope (a missing key, an unknown type, a `seq` that
  is not an integer, or a type other than `DATA` and `BARRIER`) is dropped by
  the reader, with a warning, "reader for '<port>' dropped ...", in the
  scheduler output of the node (`get_process_output`, `kind: scheduler`); it
  never reaches `process_data` or the input log, so `inspect_node` (`log`) does
  not show it.

## Business tests

- `test/*.bats` (processes of a general program) and `test/test_*.py` (nodes)
  in the home directory, run by `run_tests`, which saves the program first.
- `add_test` writes a skeleton: in bats, it runs the process with
  `run debasher_process <name>` and checks its status; in pytest, it loads the
  node with `load_node`, feeds it and checks what it sent, and, in a durable
  program, restarts it and, for a node with an input, checks a replay with
  `check_replay(feeds, capture_after)`, which fails unless the node sends the
  same and ends in the same node state with and without a restart after
  `capture_after` feeds (both in one process, so the order of a `set` of
  strings, which changes only between processes, is not seen); a node of a
  non-durable program gets neither test, since the harness refuses `restart`
  and `check_replay` for it. Its `TODO`s are
  to be filled in with real checks, and the line under the comment "remove the
  line below, which makes a skeleton fail" (`false`, or `pytest.fail(...)`)
  removed once they are.
- A sequential process is tested as a process is, in a bats file written with
  `write_program_file` (`add_test` writes skeletons for processes only):
  `run debasher_process <name> <args>` runs its function on its own, with the
  arguments that `debasher::seq_execute` would give it. This is how to test the
  code of a step in another language.
- When the `_program` method fails, every `debasher_process` fails with "the
  _program method of ... failed": the program does not prepare, which
  `validate_program` explains.

## Running and following

- `validate_program` saves the program, then checks everything but launching
  the processes, and the program options.
- `run_program` saves and launches the program in its output directory; a
  general program runs in the background (follow it with `get_status`:
  `in-progress`, `finished`, `unfinished`; a resident one is `new`, `live`,
  `stopped` or `launching`). A run is in progress from the moment
  `debasher_exec` starts preparing it, maybe before any process runs, and the
  statuses of the processes may then still be those of the run before; a
  resident program is `launching` meanwhile, whoever launched it, and turns
  `live` once a node runs. Each `get_status` of a general
  program is one reading: under Slurm, read again before taking `unfinished` for
  the end of the run. `unfinished` also covers a program that has not run yet,
  with no process listed. `stop_program` stops a run in progress, and refuses
  when no run is in progress, as the web UI offers no stop in that case; a
  resident program is stopped only once `live`: while `launching`, wait for
  `live`.
- **While a run or a validation is in progress** in the output directory,
  saving, running, validating, running the tests, resetting the output directory
  and resetting the program state are refused, and so is writing, moving or
  deleting, with the tools for program files, a file that `program.yaml` names
  (other files, such as tests and data, can be changed; do not change a script
  that a process runs, which nothing refuses: the tasks left would run the new
  one): wait for it to end, or stop a run with `stop_program` (a validation
  cannot be stopped).
- **Running a general program again on the same output directory** resumes
  it: it launches what did not finish (for an array, the tasks that did not
  finish) and leaves alone what finished, except a process with `force`, one
  whose options changed, the processes at the two ends of a FIFO whose task
  at one end finished and whose task at the other did not (also two tasks of
  the same array), one at the other end of a FIFO from a process that runs
  again, the owner of a FIFO with an external end once it has finished, and
  one that ran (under `after`, `afterany`, or `afterok` joined by `?`) after
  a process that did not finish; every process that depends on one of them
  runs again too. Such a process runs whole: for an array, every task, also
  those that finished. A change to the code of a process that finished does
  not make it run again, unless `rerunOutdatedProcs` is set, which then runs
  again every process that finished before the generated script was last
  written (every save writes it) or a module that it loads changed. A task
  whose dependencies can no longer hold (`afterok` on a process that failed)
  is cancelled and counts as failed; under the built-in scheduler, so is a
  task that still waits when the run can launch nothing else and nothing
  runs, whose marker says so. To start a general program from scratch, empty
  the output directory with `reset_output_dir` (a resident program uses
  `reset_program_state`).
- `get_process_output` reads what a process left (`stdout`, `scheduler`,
  `options`, `resolved_options`), task by task (`get_process_tasks`) for a
  process of several tasks.
- Editing tools apply their edits whole or not at all; `dry_run` answers with
  what would change and saves nothing. `addProcess` (and `add_process`)
  takes the fields of the process (`description`, `language`, `code`,
  `optionsHandler`, ...) inside `changes`, as `updateProcess` does; only
  `name`, `nodeKind`, `options` and `position` go beside it. A save is
  refused when the program changed on disk since it was read (the user may
  be editing it in the web UI, or a file of the program was edited): read it
  again and work from what is there.
- **The user and the editor.** The tools see the program as saved, never the
  unsaved changes of a tab of the editor: when the user names something that is
  not there, ask them to save it (Save in the toolbar). A tab without unsaved
  changes loads what the tools save on its own; one with unsaved changes shows a
  banner instead, where "Save mine over it" discards what the tools saved.
  Claude Code may run in the terminal panel at the bottom of the editor, which
  the backend of the web UI starts: reloading or closing that tab, "Close" in
  the toolbar, or stopping `debasher_webui` ends the session (the conversation
  is kept, and starting a session from "Claude Code..." in the Help menu, with
  "Continue the last conversation", takes it up), so say so before suggesting
  any of them.
