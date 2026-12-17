.. _webui:

DeBasher Web Interface
======================

The web interface lets you build, run and observe a DeBasher program
from a browser, without writing its module by hand. Each process is a
box on a canvas, each connection between an output and an input is an
edge between two boxes, and the web interface translates the drawing
into a DeBasher module, the *generated script*, which it runs with the
same tools described in the previous sections. It knows both types of
program, general and resident (see the :ref:`resident` Section).

This section explains how to start the web interface, how to build a
program with it, and how to run and observe general and resident
programs.

Starting the Web Interface
--------------------------

The web interface is installed with the rest of DeBasher, unless
``configure`` is given ``--disable-frontend``. Building it needs
``npm`` and Node.js 22.12 or newer; ``configure`` looks for ``node``
next to ``npm``, and a different one is given with
``NODE=/path/to/node``.

Its server needs the ``fastapi`` and ``uvicorn`` Python packages, which
``make install`` does not install. They are installed once, in a
virtual environment:

::

    $ python3 -m venv ~/debasher-venv
    $ ~/debasher-venv/bin/pip install -r <prefix>/share/debasher/api/requirements.txt

``debasher_webui`` then starts the server, with that virtual
environment activated (or with ``DEBASHER_WEBUI_PYTHON`` set to the
interpreter of the environment):

::

    $ source ~/debasher-venv/bin/activate
    $ debasher_webui
    $ debasher_webui --host 127.0.0.1 --port 8000

It prints the address of the web interface, which holds the token of
the server::

    http://127.0.0.1:8000/#token=4c69fa31e123e52e6bb11501444379432f7b5a4c22738a57

Open that address once: the browser keeps the token, and takes it out
of the address bar. The server runs in the foreground until it is
stopped, for example with ``Ctrl-C``; stopping it stops no program
that it launched, but ends a session of Claude Code in the editor (see
`A Session in the Editor`_).

The server runs every program as the user who started it, so it obeys
only the requests that carry its token, which it draws anew at every
start. Once the server restarts, an open tab says that the server no
longer knows it: open the new address in that tab, which keeps its
unsaved changes. To keep the same token across restarts, set
``DEBASHER_WEBUI_TOKEN`` before starting the server (or give
``--token``, which other users of the machine can see), on a machine
that you do not share. Keep the token as you would keep a password:
whoever has it can run anything as you. By default the server listens
only on ``127.0.0.1``, the local machine; to reach it from another
machine, forward the port over SSH rather than giving ``--host`` a
public address, since the server speaks plain HTTP.

Where a Program Lives
---------------------

A program built with the web interface uses two directories:

* Its **home directory**, where the web interface saves it. The
  topology file, ``program.yaml``, holds the processes, their options,
  their connections and their specifications, and is readable and
  reviewable as it is (see the :ref:`program-yaml` Section). Its first
  line names the JSON Schema of the file, published with this
  documentation, which an editor with YAML support uses to check and
  complete it (``debasher_build --schema`` prints it).

  Next to it, one file per process holds its code, in its own
  language, and the topology file names it: ``count.sh`` for a Bash
  process ``count``, ``dispatch.py`` for one in Python,
  ``worker_tasks.sh`` for the code that shapes the tasks of an array or
  a generator, ``count_skip.sh`` for an additional method,
  ``worker_tasks.py`` or ``count_skip.py`` for the tasks or the
  ``skip`` method written as a Python function (see
  :ref:`tasks_in_python`), and the whole class file of a node of a
  resident program. The extension of a file says its language. Since
  these names come from the names of the processes, two processes may
  want the same file (an array ``worker`` and a process named
  ``worker_tasks`` both want ``worker_tasks.sh``); "Save" then refuses
  the program, naming the file, until one of them is renamed. It also
  refuses a file of a process outside the home directory, where only
  the script of an external alias may be, or at the path of the
  generated script, of ``program.yaml``, or of a name that DeBasher
  manages (a name that starts with a dot, a ``__dunder__`` directory,
  ``command_line.sh``).
  The "Program files" panel shows and edits these files as any user file,
  and a change to one is a change to the program. The panel also
  manages the other files that the program needs.

  The generated script, ``<name>.sh``, is a DeBasher module like any
  other, which ``debasher_exec`` and the rest of the tools can use
  without the web interface. For a process in a language other than
  Bash, it runs the file of the process as it is, by a path relative to
  its own, so the module and the files of the processes go together.
  A hidden ``.debasher`` subdirectory keeps what the editor needs on
  this machine, such as the output directory, which is why a program
  copied or moved elsewhere, or opened on another machine, has no
  output directory until you set it. A program saved by an older
  version, as ``.debasher/program.json``, opens as it is, and the next
  save writes it in this form.
* Its **output directory**, where the engine writes when the program
  runs (see the :ref:`outdstruct` Section).

The home directory must be neither the output directory nor a directory
inside it, also when a symbolic link leads there: a run would write
among the files of the program, and the output directory could not be
emptied without them. The output directory may lie inside the home directory.
"Save" refuses a program that breaks this rule, and so does everything
in the "Run" menu that saves the program first, such as "Run program"
and "Run tests".

Each directory is chosen in a dialog that browses the file system, or by
typing its path in the field at the top of the dialog; the directory
need not exist yet, since it is created when it is first used. A program
is saved with the "Save" button, and loaded again from its home
directory with "Load program". Nothing is kept in the browser: changes
that have not been saved are lost when the tab is closed, and "Close",
or closing or reloading the tab of the browser, asks first.

"Save" into a directory other than the home directory writes the program
there, which becomes its home directory: the topology file, the files of
the processes, the generated script, and a copy of each script that an
external alias names by a relative path. An external alias with a
``..`` in its path is not copied, and one given by an absolute path
keeps naming the same file. The other files of the old home directory,
such as the business tests in ``test/`` or the files added with the
"Program files" panel, stay there: copy them yourself when the program
needs them, or copy the whole directory and open the copy with "Load
program". While a session of Claude Code is open in the editor, "Save"
refuses another directory: end the session first (see `A Session in the
Editor`_).

Another tab, or an AI agent through ``debasher_mcp`` (see the
:ref:`tools` Section), may save the same program meanwhile, and so may
anyone who edits ``program.yaml`` or the file of a process by hand, or
a ``git pull`` that brings such a change. The editor notices within a
few seconds: with nothing unsaved, it loads the program again on its
own, positions on the canvas included; with unsaved changes, a banner
under the toolbar offers to load it, losing them, or to save yours over
it, losing what was written. Until you choose, saving is refused, so
that nobody's work is overwritten without your knowing. Outside the
web interface, ``debasher_build`` given the home directory (or its
``program.yaml``) writes the module again from what is saved there
(see the :ref:`tools` Section), which is how a program kept in a
repository as its ``program.yaml`` and process files is built; a
directory that also holds the Python description of its program,
``<name>.py``, is built from that file instead.

The Home Screen
---------------

The home screen offers three ways to open a program:

* **Create new program** asks for its name and its type, "General
  program" or "Resident program", and, for a resident program, its
  *durability mode*, "Durable" or "Non-durable" (see the :ref:`resident`
  Section). The type cannot be changed later; the mode can, in "Set
  execution options".
* **Load program** opens a program from its home directory: one saved
  with the web interface or written by ``debasher_build`` (see the
  :ref:`implem_python` Section), or any directory with a
  ``program.yaml``, such as a clone of a repository that keeps one.
* **Import program** opens a DeBasher module written by hand (a
  ``.sh`` file), which the engine loads and describes. The
  ``DEBASHER_MOD_DIR`` field says where to find the modules that it
  loads, one directory per line. The imported program opens in the
  editor, and is saved into a home directory of its own.

Import keeps the processes, their options and connections, their code,
methods and specifications, and the descriptions, but not the layout,
nor the comments of the option definitions, which come back written the
way the web interface writes them. A tasks function or a ``skip`` method
that is only the call of ``tasks_from_file``, ``num_tasks_from_file`` or
``skip_from_file`` on a Python file beside the module comes in as that
Python file, which the next save writes into the home directory (a file
elsewhere leaves the call as the Bash it is); a ``conda_envs`` or
``docker_imgs`` method made only of ``define_conda_env`` or
``pull_docker_img`` calls comes in as the list of its environments or
images, which ``program.yaml`` keeps under ``conda_envs`` (a map from
the name of an environment to its ``.yml`` file) and ``docker_imgs`` (a
list of images). The script of an external alias given by a relative
path is copied into the home directory by the first save only, unless
its path has a ``..``: from then on the program runs that copy, which is
the one to edit, and a change to the original does not reach it. A
module that is maintained by hand is best kept by hand; import is the
way into the web interface for a module written without it. Import
refuses, naming the process, a module whose ``cpus`` or ``mem`` is not a
positive whole number: ``mem`` is a number of megabytes in the web
interface, so a value with a unit such as ``4G``, or a list of values
for the attempts of a process under SLURM, is changed in the module to a
single number before it is imported.

The examples of the ``data/webui_programs`` folder, installed under
``<prefix>/share/debasher/webui_programs``, are programs built with the
web interface, one home directory each, which "Load program" opens.
An installed one is usually not writable, so save it into a home
directory of your own before changing it, and copy there its other
files, such as its tests (see `Where a Program Lives`_).

Building a Program
------------------

The editor shows the canvas, with the "Inspector" on its right, which
edits the selected process, and a toolbar above:

* **Env vars**: the environment of the engine's tools, in particular
  ``DEBASHER_MOD_DIR``, where the modules that the preamble loads are
  looked for. Write one directory per line; they are searched in that
  order, and saved as a colon-separated list, the form in which the
  engine reads the variable.
* **Preamble**: Bash code written at the top of the generated script,
  typically ``debasher::load_debasher_module`` lines for the modules
  whose processes the program uses. "Add program" writes here the
  load of the program it brings in (see `Groups`_).
* **Description**: the description of the program.
* **Shared dirs**: the shared directories that the program declares, one
  per line. Those that the modules loaded by the preamble declare are
  listed below them, read only, and the options can use them too without
  declaring them again. When the engine cannot read those modules, the
  dialog shows the reason instead, such as a module that is not found in
  ``DEBASHER_MOD_DIR``.
* **Sequential processes**: the code that the processes run as steps
  (see `Sequential Processes`_ below). A resident program has none.
* **Add process**: adds a process, by name. The names of the processes
  that the modules of the preamble define are suggested, and choosing
  one brings its options and code in. A name follows the rules of
  :ref:`process-naming`, which the dialog checks, except the one that
  ties it to the name of the program, which "Save" checks. It differs
  from the names of the other processes and sequential processes,
  whatever the case. When the engine cannot read those modules (a module
  that is not found in ``DEBASHER_MOD_DIR``, say), no name is suggested
  and the process is added empty; an AI agent working through
  ``debasher_mcp`` is refused instead, with the reason.
* **Add program**: brings every process of another program saved with
  the web interface into this one (see `Groups`_ below).
* **Save**, **Run** (the menu described in `Running a General Program`_
  below), **Help** and **Close**, which goes back to the home screen.
  The Help menu links to this documentation and to the repository of
  DeBasher, each in a new tab of the browser, so that the program open
  in the editor stays as it is. Its "Claude Code" gives the command that
  starts Claude Code on the program (see the :ref:`tools` Section,
  ``debasher_claude``), to run in a terminal of your own or in a
  terminal at the bottom of the editor, with a new conversation or with
  an earlier one of the program (see `Working with Claude Code`_), and
  its "How to cite DeBasher" gives the reference of the article to cite,
  as text and as BibTeX.

The name of the program, at the left of the toolbar, can be edited in
place. It names the generated script and prefixes the functions of the
module.

Processes and Options
^^^^^^^^^^^^^^^^^^^^^

Selecting a process on the canvas shows it in the Inspector, where its
name, description, options, code and specifications are edited. The
Delete key removes the selected process or connection.

An option is added by its label, ``-`` or ``--`` followed by an
ASCII letter or an underscore, as the engine requires (the editor, the
edits of an agent and a save or a run refuse any other): a label that
starts with ``-out`` or ``--out`` makes an output, and any other an
input. Its editor sets:

* its **data type**, the type of the data that the option carries
  (int, float, string, file or dir, or "None (flag)" for an input that
  takes no value). With a direct value, the process receives the data
  itself, and an input of type file or dir, given on the command line
  or as a value, has to name an existing file or directory, and the
  engine makes its path absolute. Through a FIFO or a value
  descriptor, the process receives a path, and the data type says what
  is there: a FIFO of type int carries an int on each line. A shared
  directory, or the output directory of the process, is always of type
  dir, and a connected input always carries what the output it reads
  carries, so it has its data type; the editor then shows the data
  type instead of offering a choice;
* whether it is a **command line** option, given when the program is
  run (and whether it is mandatory, and whether it is a **task
  shaping** option, see below), or whether its value is taken from an
  attribute of the **process specifications**, such as ``cpus``;
* its **channel**, how its data gets to the process: a direct value; a
  value descriptor, the path of a file where an output writes a value
  for the processes connected to it; a FIFO; a shared directory; or,
  for an output, the output directory of the process. A connected
  input receives its data through the channel of the output it reads,
  so the editor shows "From connection" instead of a choice, and
  connecting an input that is on a channel of its own, such as a
  FIFO, replaces that channel. An input that reads a shared directory
  names the directory of the output, and follows it when the output
  names another, but keeps its own "Subdirectory (optional)", the
  shared subdirectory that it reads (see :doc:`shared_subdir`). An
  input that several outputs feed takes their one directory: when one
  of them comes to name another directory, or leaves the shared
  directory, "Save" refuses the program until all of its connections
  but one are removed;
* its **value**: for a direct value, a Bash word such as ``10`` or
  ``${task_idx}``, written into the generated script as it is; for a
  shared directory, the name of one, chosen from those that the program
  declares with "Shared dirs" and those that the modules loaded by the
  preamble declare. When the engine cannot read those modules, the
  editor shows the reason below the list, which then holds only the
  directories of the program and the one that the option already names.

The **code** of a process is written in Bash, Python, Perl, R or Groovy,
and its other methods (``skip``, ``post``, ``conda_envs``,
``docker_imgs``, and the rest of the process methods described in the
:ref:`implem_bash` Section) are edited with "Configure additional
methods", whose editor of each method has the same "AI prompt" button as
the code editor (except for environments given as data), with the rules
of that method. The editor of ``skip`` has a "Language" choice: Bash, or
a Python function ``skip(task)`` that returns ``True`` to skip the task
(see :ref:`tasks_in_python`). Those of ``conda_envs`` and
``docker_imgs`` take the environments as data by default: a row for each
Conda environment, with its name and its ``.yml`` file, or for each
Docker image, from which the generated script writes the lines that
prepare them when the run has conda or docker support ("Save" waits
until no row has an empty field). "Given as: Bash body" writes the
method by hand instead.

The **specifications** are the computational ones (CPUs, memory and
time) and, for a general program, the additional ones: process
dependencies, ``force``, and an alias or an external alias. CPUs and
memory (in megabytes) are positive whole numbers: saving the
specifications refuses another value, and so do the edits of an agent; a
blank field leaves the default.

A new process starts with a template that reads every option. The "AI
prompt" button of the code editor composes a prompt with what the
program knows of the process (its description, its options and their
connections, how its language is run, and the code so far), together
with what you ask for, to copy into an AI tool of your choice; the code
of the answer is then pasted into the editor like any other code. The
web interface itself sends nothing to any AI service.

Options Handler Modes
^^^^^^^^^^^^^^^^^^^^^

The options handler of a process says how it defines its options, and
so how many tasks it runs:

* **standard**: one task.
* **array**: one task for each element of the array that code written
  with "Configure" builds (a Bash array named ``array``, or the list
  that a Python ``tasks(run)`` returns); the values of the options
  can use its index, ``${task_idx}``, and its element,
  ``${array[$task_idx]}``.
* **generator**: one task for each index from 0 to the number that
  code written with "Configure" prints; the values of the options can
  use that index, ``${task_idx}``.
* **manual**: the option definition function is written whole, by
  hand (general programs only).

The code of an array or a generator may also be a Python function,
chosen with "Language" in its editor: ``tasks(run)`` returns the
elements of the array, or the number of tasks, from the command line
of the run, ``run.value("-samples")`` (see :ref:`tasks_in_python`). The
values of the options still use ``${array[$task_idx]}`` and
``${task_idx}``. The code of a manual process is always Bash.

The editors of the code of an array and of a generator have the
same "AI prompt" button as the code editor, in Bash or in Python.
Its prompt carries the options of the process with their values,
which show what each task needs, and the code of the process, if
it is written; it lets the AI tool ask what a task is when
nothing says so.

An option of a standard process whose label ends in ``-ith``, such as
``-outf-ith``, is a *fanout family*: it stands for as many numbered
options (``-outf0``, ``-outf1``, ...) as its count source says, and it
connects to an array or generator process, one option for each task.
An input family reads each task of the process at the other end, even
from an output on a shared directory: it does not name that directory,
as a single input would, and takes no subdirectory (a save refuses a
family that holds one).
The count source, chosen in the editor of the option, is a command line
option of the same process, or the number of tasks of the process at
the other end of the connections of the family, an array or a
generator: the family then asks the engine for it (see "Gathering every
task of a process" in the :ref:`design_patterns` Section), and no option
has to be kept equal to the number of tasks by hand. A generator is
cheaper to count, since the engine counts an array not defined yet by
running its whole option definition again; the editor of the option
says so when the family is connected to an array.

A command line option that only decides the tasks of a process, such
as the number of workers that the code of an array reads to build it,
is marked as **task shaping**: the code of the options handler reads
it, and no task receives it, so the process code cannot read it either
(see the task shaping options in the :ref:`implem_bash` Section). A task
shaping option is always mandatory, and its hollow handle is tagged
``shaping``.

Connections
^^^^^^^^^^^

A connection is drawn by dragging from the handle of an output, along
the bottom of a process, to the handle of an input, along the top of
another process or of the same one. The canvas accepts a connection
only when the engine would:

* an input takes a single connection, but for an input on a shared
  directory, which may read several outputs that all name the same
  shared directory; it takes none at all if it is a flag, a command
  line option or an option taken from the process specifications
  (those have a hollow handle, tagged ``cmdline``, ``shaping``,
  ``spec`` or ``flag``), and a flag, which carries no data, feeds no
  input either;
* an output may feed several inputs, but one on a FIFO feeds only one:
  each line of a FIFO reaches a single reader, so give the process one
  FIFO output for each reader or, in a general program, use a file (a
  process in ``manual`` mode is not checked here, but when the program
  runs);
* a connection that is not from a FIFO makes the input wait for the
  output's process to finish, so a cycle made only of such connections
  is refused; a cycle through a FIFO is allowed, since both ends of a
  FIFO run at the same time.

Some rules are checked only when the program runs: a process that
reads both a FIFO and a file of the same process is accepted on the
canvas, but the run is refused unless the ``define_opt_deps`` method of
the reader gives ``after`` for the file, and so is a dependency other
than ``after`` written between processes linked by FIFOs (the two ends
of a FIFO, or two processes of a chain of FIFOs), or a list of process
dependencies with an empty element or with two that cannot both hold
(see ``processdeps`` in the :ref:`implem_bash` Section).

Connections from a FIFO are dashed, and one from a fanout family to
the tasks of an array widens into a wedge. The "Legend" in the corner
of the canvas explains every mark, color and kind of edge.

Groups
^^^^^^

"Add program" brings in every process of another program saved with the
web interface. In a general program they form a *group*, drawn with a
border of its own color and a badge, which the generated script declares
with a single ``debasher::add_debasher_program`` of the other program's
module, so that the other program stays the one place where they are
defined. "Add program" also adds the directory of the other program to
``DEBASHER_MOD_DIR`` and the line ``debasher::load_debasher_module
"<other program>"`` to the preamble, unless a line of the preamble loads
that module already: ``debasher::add_debasher_program`` adds only the
program of a module that is loaded. While the group is intact the line
has to stay; without it, a run stops at preparation with a message that
names the missing load. A resident program takes the processes one by
one, and adds nothing to the preamble. Changing a process of the group,
removing one, or connecting one of its inputs to something new asks
first, and then dissolves the group: its processes are then written into
the generated script one by one, and the load of its module stays in the
preamble, where it does no harm, and can be removed. The same holds for
a sequential process that the group brought in.

Sequential Processes
^^^^^^^^^^^^^^^^^^^^

The sequential processes of a general program (see :ref:`steps`) are not
drawn on the canvas: they have no options and no connections. The
"Sequential processes" dialog of the toolbar lists them, adds, renames
and removes them, and edits the one selected: its name, description, the
scheduler of its steps (not set or BUILTIN, in the shell of the task, or
SLURM, through ``srun``, which the machine of the run then needs; see
:ref:`seq_processes`), computational specifications, alias, and code, in
Bash or in another language. A new one starts with a Bash function of
its name that does nothing. Saving the dialog checks the names (not
blank, not that of a process or of another sequential process, whatever
the case, valid as a process name), that the Bash code of each one
defines a function of its name, which the step runs, and that its time
is a single value, not a list, since a step runs only once. It also
checks that the CPUs and the memory are positive whole numbers and that
each entry of the option map of the alias is a pair ``OLD:NEW``. The
fields of the specifications keep the text as typed until the dialog is
saved, and a blank one leaves the value unset. Saving the program also
refuses a sequential process named as the program or as one of the
methods of its module (see :ref:`process-naming`).

The web interface does not read the code of the processes: renaming or
removing a sequential process does not change the calls to
``seq_execute`` that name it. "Add program" brings the sequential
processes of the other program into the same group as its processes.

Program Files
^^^^^^^^^^^^^

The "Program files" panel, in the corner of the canvas, manages the
files of the home directory: it shows, edits, uploads, renames, moves
and deletes them, and creates directories. A script or a table that the
program needs goes there (:ref:`module-files` explains how a process
uses it). It never shows the files
that belong to the engine or what the web interface keeps in
``.debasher``; the generated script and the topology file
``program.yaml`` are shown read only, since every save writes them
again; and the files of the processes are edited like any other file: a
change saved there is a change to the program, which the editor loads
on its own when nothing is unsaved, and asks about otherwise (see
`Where a Program Lives`_). Only the first 10,000 lines of a longer
file are shown, and it cannot be edited there: use another editor. The
same goes for a file that mixes the line ends of Windows and Linux, and
for one that is not UTF-8, when it is not taken for a binary file.
During a run or a validation, the files of the processes cannot be
changed, moved or deleted, since the tasks still to start could run
other code than those already started; the other files can.
While the panel is open it shows the files that someone else adds, and
a file shown that someone else writes is read again; if it has unsaved
changes, a line above it offers to load the file, losing them, or to
save it over what was written.

Running a General Program
-------------------------

The "Run" menu of the toolbar runs the program and acts on its run:

* **Set output directory**, **Set execution options** (the scheduler,
  Slurm only where ``sbatch`` is found, and the other options of
  ``debasher_exec``) and **Set program options** (the values of the
  command line options).
* **Check program options** and **Validate program** run
  ``debasher_exec --check-proc-opts`` and ``debasher_exec --validate``
  (see the :ref:`exec` Section), and show what they print.
* **Run tests** saves the program and runs its business tests, the files
  ``test/*.bats`` and ``test/test_*.py`` of its home directory, with
  ``debasher_test`` (see the :ref:`tools` Section), and shows whether
  they passed and what they printed. It is not offered while a run is in
  progress. The right-button menu of a process offers **Add test**,
  which asks for the name of a new test file in ``test/`` (it proposes
  one), says what it will write, and, once confirmed, writes a first
  test for that process and opens it in the program files panel: a test
  that runs the process with placeholders for its options, or, for a
  node of a resident program, tests that build the node and feed it a
  packet (or observe for it) and, in a durable program, restart it and
  check with ``check_replay`` that a replay gives the same (a
  non-durable program replays nothing, so its nodes get neither). Every
  place to fill in is marked with a ``TODO`` comment; fill them in, then
  remove the line that makes each new test fail on purpose. A file that
  already exists is opened, never overwritten.
* **Run program** saves the program and launches it with
  ``debasher_exec``. A program that the engine refuses is reported at
  once, with what ``debasher_exec`` printed.
* **Get program status** shows what ``debasher_status`` prints.
* **Stop program**, while a run is in progress, runs ``debasher_stop``;
  the indicator then says that the program was stopped.
* **Reset output directory** deletes everything inside the output
  directory. It deletes nothing, and says so, when the output directory
  does not exist, or when it is or holds your own home directory on the
  machine or the home directory of the program (see `Where a Program
  Lives`_).
* **Talk to FIFOs**, while the program runs, lets you act as the other
  end of its FIFOs that no process reads or writes: what you type is
  written into an input FIFO, and each line written is paired with the
  line read back from an output FIFO. A FIFO of a process that runs as
  several tasks is listed once for each of its tasks that had started
  when the dialog was opened. Each line opens and closes the FIFO, so the
  process at the other end has to open its FIFO again for each line, as
  ``while IFS= read -r line < "${fifo}"`` does: a process that reads its
  input in one loop ends after the first line.

Every five seconds the web interface reads ``debasher_status`` on the
output directory and colors each process by its status: green when it
has finished, yellow while it is in progress, red when it did not
finish, and gray while it waits to run. An indicator in the corner of
the canvas follows the run. The right-button menu of a process shows
what its process left in the output directory: "Show stdout", "Show
scheduler output", "Show options" and "Show inputs and outputs" (where
each file can be opened); "Watch FIFO" shows live what the process
writes into an output FIFO whose option has "Mirror" set (nothing until
a reader opens the FIFO); and "Stop
process", while the program runs, stops every task of that process and
nothing else. For the other actions, on a process that ran as several
tasks, the task is chosen first.

A run belongs to its output directory, not to the browser tab: closing
the tab, leaving the editor or stopping the server stops nothing, and
leaving the editor during a run says where the run goes on. To follow
or stop it again, load the program: its status comes from the output
directory, whoever launched the run, from the web interface or from
the command line. While a run is in progress, the web interface
refuses to save the program, to reset the output directory or to
change it.

Resident Programs in the Web Interface
--------------------------------------

A resident program is built on the same canvas, with the differences
that its type brings (see the :ref:`resident` Section for what a
resident program is).

Nodes
^^^^^

"Add process" asks for the *node kind* of the new process:
``FBPProcess``, a node whose code processes what arrives on its ports;
``ProgramLauncher``, which launches a general program for each request
it receives; ``DirectoryWatcher``, which sends a request for each file
that arrives in a directory; or ``Supervisor``, at most one per program.
The nodes that the modules of the preamble define are suggested, never a
``Supervisor``; choosing one brings its node kind, which cannot be
changed, its options and its code. An AI agent working through
``debasher_mcp`` that gives such a node another node kind is refused.
A mark in the head of each node shows its kind. A new
``DirectoryWatcher`` comes with the options that its class needs:
``-watchdir``, the directory to watch, given on the command line, and
the output port ``-outrequests``. A new ``ProgramLauncher`` comes with
``-pfile``, whose value names the general program to launch, relative to
the directory of this program (set it, or make it a command line
option), an input ``-requests``, for the connection that brings its
requests, and the output port ``-outdone``. The node does not start
without ``-pfile``. The head of a launcher names the general program,
and the head of a watcher the directory it watches, by the base name of
``-pfile`` or ``-watchdir`` (the whole value in the tooltip). When the
option is a command line option, the head uses the value that "Set
program options" gives it. The head warns "no general program" or "no
directory to watch" when nothing gives the option a value. Remove the
other options if the node does not need them.
The classes look for ``-watchdir``, ``-outrequests``, ``-pfile``,
``-process``, ``-runsdir`` and ``-outdone`` by name, so do not rename
them. The inputs among them, ``-watchdir``, ``-pfile``, ``-process``
and ``-runsdir``, give the class a value, not a stream: each is drawn
as a configuration option and takes no connection, and a save refuses a
connection into one, since the class would read the path of a FIFO in
place of the value.

"Edit node code" in the Inspector edits the Python code of a node in
parts: the *node preamble* (imports, helper functions), the *class
body* (class attributes, the constructor with the initial node state,
helper methods), and one body for each hook, ``process_data``,
``capture_node_state``, ``restore_node_state``, ``initialize_runtime``
and ``observe``. The class declaration, named after the process, and
the lines that create the node and run it are written by the web
interface. For a ``ProgramLauncher`` or a ``DirectoryWatcher``, whose
classes already implement every hook, the editor shows the code that
the node inherits, read only, and what mostly needs setting is options
of the process, such as ``-pfile`` for a launcher node.

The "AI prompt" button of the node code editor composes a prompt as
for a process, which also carries what the node uses of its classes,
read from their own documentation (the rules that its hooks have to
keep among them), and the code of every part. It asks for each part
that changes in a block of its own, under the name of the part, so
that each block is pasted into its part.

The "Initiator" checkbox of the Inspector makes a node an initiator,
where snapshots start; a program made of independent parts needs one
initiator in each. The ``Supervisor`` needs no code: only its name, its
description and its computational specifications are edited. The
Inspector also offers, in the computational specifications, the limits
of a node and the other specifications of resident programs (see the
:ref:`resident` Section).

Options and the Supervisor Wiring
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

The options of a node are of four sorts, each drawn in its own way:

* a **business output**, a FIFO that the node writes. With no
  connection, it is read outside the program, and an arrow below its
  handle says so: something outside has to read it.
* a **business input**, connected to a business output.
* an **external input**, a FIFO written from outside the program,
  where the activity of the program comes in, marked with an arrow
  above its handle. It takes no connection.
* a **configuration option**, with a hollow handle, whose value is
  direct (tagged ``fixed``), comes from the command line (``cmdline``)
  or from the specifications (``spec``). An input that the class of the
  node reads by name, such as ``-pfile``, is always one.

The channels between the ``Supervisor`` and the nodes (the heartbeat
channels, and the control ports of the initiators) are the
*Supervisor wiring*. The web interface writes them into the generated
script by itself, and draws them, dotted and read only, only when
"Show Supervisor wiring" is chosen in the right-button menu of the
``Supervisor``. The channels of triggers are drawn with a lightning
bolt: on an initiator, its control port, labeled ``control``; on the
``Supervisor``, its initiator port to that node, named after the node
and tagged ``initiator``.

Running, Stopping and Resuming
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

"Run program" launches a resident program, always with the built-in
scheduler, and launches it again, resuming every node, after it has
been stopped. The indicator of the canvas says whether the program is
*launching*, *live*, *stopped in order* or *stopped abruptly*, and the
"Run" menu changes accordingly. The program is *launching* while a
launch prepares it, whether that launch comes from this tab, another
tab, an AI agent or ``debasher_exec`` in a shell, until one of its
processes is running. **Stop program**, **Kill program** and **Take
snapshot** are offered only while the program is live:

* **Stop program** stops it in order, with
  ``debasher_stop_resident``: in a durable program, an *ordered
  shutdown*, which halts every node in one round first; a non-durable
  program has none, and every node simply ends. It says whether the
  stop ended in order or had to fall back to killing the program.
* **Kill program** kills every process at once, with
  ``debasher_stop`` and without stopping the nodes in order first, for a
  program that is stuck; what its FIFOs held may be lost.
* **Take snapshot** takes a snapshot of every node. "Set execution
  options" also sets a *snapshot period*: with one, every launch from
  the web interface also starts ``debasher_snapshot_resident --every``,
  which a durable resident program needs so that the input logs of its
  nodes do not grow until they stop them. A non-durable program (see the
  :ref:`resident` Section) takes no snapshots, so neither is offered for
  it; its *durability mode* is chosen when the program is created and
  changed in "Set execution options", and a change of mode over the
  state of a run needs "Reset program state" first, which "Run program"
  offers in that case instead of resuming.
* **Reset program state**, while the program is stopped, runs
  ``debasher_reset_resident``, which sets aside the checkpoints, input
  log, halted marker and notice of every node and what its process left
  in its output directory, so that the next launch starts every node
  afresh. It is refused while a run of the program is in progress, even
  one that only validates it ("Validate program"), and while a batch run
  of a launcher node is still in progress ("Show batch runs" lists
  them).
* **Talk to FIFOs**, while the program is live, writes messages into an
  external input and reads, continuously, what a business output that
  no node reads carries. A message is written as JSON, or as text sent
  as a string; in JSON mode, NaN, Infinity and numbers too large for a
  float (such as ``1e999``) are refused with "Not JSON, nothing was
  written", since JSON does not have them. The transcript shows what was
  written and what was read in the order in which it happened, and marks
  a line read that is not an envelope (not JSON, or not UTF-8) as "[not
  an envelope]".

When the output directory holds the state of an earlier run that may
come from another program, "Run program" asks whether to resume the old
state with this program, or to reset the state and start afresh: a node
resumed with code other than the code that produced its state may not
resume correctly. It asks when the program or its program options
changed since its last launch from the web interface, when a launch
since then did not end well or was made outside the web interface
(``debasher_exec`` on the command line), and when the state comes from a
run that the web interface never launched. The program options of the
last launch are read from the ``command_line.sh`` that ``debasher_exec``
saved in the output directory. A change of a description, or of the
positions on the canvas, asks nothing.

The right-button menu of a node offers, besides the entries of a
general program but "Watch FIFO":

* **Show node state**: what ``debasher_inspect_resident`` shows of the
  node, its summary, its checkpoints and its input log (its summary
  alone in a non-durable program, which keeps neither).
* **Show batch runs**, for a launcher node: its batch runs and their
  states, with the log, the status and the directory of each.
* **Restart node**: kills the node, as in a crash, which is then
  relaunched by the ``Supervisor``, or by the web interface when the
  program has none, and resumes from its latest checkpoint and its input
  log (in a non-durable program, starts again with its initial state).
* **Relaunch node**, in a program without a ``Supervisor``: relaunches
  the tasks of the node that are down, which resume from the latest
  checkpoint and the input log (in a non-durable program, start again
  with their initial state).

Both are offered only while the program is live, and are refused
while a launch still prepares it: a node relaunched alone in a
stopped program would run outside any launch, and "Run program"
would refuse to launch the program until that node is stopped.
Launch the program first, or wait until it is live. An AI agent
through ``debasher_mcp`` is refused the same way.

Both rewrite the scheduler output of the node: read it first with "Show
scheduler output" to keep why it went down. With a ``Supervisor``, the
last lines of it are kept in the log of the ``Supervisor``.

A node with a notice (see the :ref:`resident` Section) shows a mark, an
``i`` or a ``!``, whose tooltip gives the text; "Show node state"
gives it too.

Like a run of a general program, a resident program lives in its
output directory, not in the tab: it goes on running when the tab is
closed or the server stops, and loading the program shows it again as
it is.

Working with Claude Code
------------------------

`Claude Code <https://claude.com/claude-code>`_, an AI agent that works
in a terminal, can build, test and run a program of the web interface
with you: it edits the program through ``debasher_mcp`` (see the
:ref:`tools` Section), with the same rules as the editor, and the
editor shows its changes as it saves them. It runs with your own
installation and account of Claude Code; the web interface itself
calls no AI service. You run Claude Code in a terminal of your own, or
in the editor, where the server of the web interface starts it (see
`A Session in the Editor`_). (To have any AI tool write the code of one
process, the "AI prompt" button of the code editors is enough.)

Starting a Session
^^^^^^^^^^^^^^^^^^

1. Save the program: Claude Code works on the program as saved in its
   home directory, and does not see changes that are not saved.
2. Choose **Claude Code...** in the Help menu. It shows a command
   (once "Where" is set to "In a terminal of your own", when the
   dialog also offers a session in the editor, see
   `A Session in the Editor`_) such as::

       debasher_claude --home-dir /home/me/programs/wordcount \
                       --url http://127.0.0.1:8000

   The URL is that of the web interface, which Claude Code talks to;
   change it in the dialog if Claude Code has to reach it at another
   address. The command holds no token: ``debasher_mcp`` reads it by
   itself from the file that ``debasher_webui`` leaves for its port, so
   it works with a ``debasher_webui`` that runs on the same machine and
   listens on it (the default) or on every address
   (``--host 0.0.0.0``), not on one address of the network alone.

   "Conversation" chooses how the session starts: with a new
   conversation, with the last one held on this program (the command
   ends in ``-- --continue``), or with one that Claude Code lists for
   you to pick (``-- --resume``). Claude Code keeps the conversations
   of each program apart, by its home directory.
3. Copy the command and run it in a terminal. Claude Code starts in
   the home directory of the program, with the tools of DeBasher and
   the plugin of DeBasher.

In the session, ask in your own words, in any language. The plugin of
DeBasher has four skills, which Claude Code uses on its own when the
work asks for them, and which you can also call by their command:

* ``/debasher:help``: questions on DeBasher and on the web interface,
  answered from your program and the documentation, changing nothing.
* ``/debasher:design``: the processes of the program, their options
  and their connections. It asks what the program has to do, proposes
  a design and explains it (a file or a FIFO for each connection, and
  why), and builds it, laid out on the canvas, only once you agree.
* ``/debasher:implement``: the code of the processes and their
  business tests, one process at a time, running the tests until they
  pass. It runs the program only when you agree. It also adds tests to
  code that is already written, without changing the code: if a test
  shows that the code is wrong, it tells you, and you decide.
* ``/debasher:review``: feedback on the code of the processes and on
  their tests, ranked by how much it matters (whether the code does
  what its description says, reads and writes its options, fails on bad
  input, and whether its tests check anything), changing nothing. Ask
  ``/debasher:implement`` to fix what you choose.

A Session in the Editor
^^^^^^^^^^^^^^^^^^^^^^^

Where the server can run Claude Code itself, the dialog asks "Where",
under "Conversation": "In this editor", chosen when it opens, or "In a
terminal of your own", and shows only what that way needs. With "In
this editor", **Open in the page** runs the command in a terminal at
the bottom of the editor, with the conversation chosen above; the
server gives Claude Code its own address, so there is no URL to set.
The terminal is light, like the canvas, and Claude Code runs there with
its light theme, whatever theme you use in a terminal of your own.
Claude Code is the same, with the same skills and permissions; what
changes is where it runs:

* The server of the web interface starts it, on the machine where
  ``debasher_webui`` runs and as the user who started it, with the
  installation and the account of Claude Code of that user there.
  Whoever holds the token of the server can therefore use that
  account, as they can already run any command as that user.
* The choice of "Where", and with it the button, is there only when
  the server was started with ``debasher_webui``, finds
  ``debasher_claude``, and can be reached by the tools of Claude Code:
  it listens on the local machine (the default) or on every address
  (``--host 0.0.0.0``), and the file with its token is in place
  (``debasher_webui`` says when it starts if it could not write it).
  Otherwise, the dialog gives the command alone.
* The session lasts as long as the page and the server: reloading or
  closing the tab, closing the program, or stopping the server ends it,
  and the browser or the **Close** of the toolbar asks first. Claude
  Code keeps the conversation: open the session again from the Help
  menu, with "Continue the last conversation", to take it up.
* The session works on the home directory of the program. While it is
  open, even hidden, "Save" refuses to save the program into another
  directory, where Claude Code would not follow it: end the session
  first. A session started in the new directory begins a new
  conversation, since Claude Code keeps them by home directory. A
  session in a terminal of your own is not noticed: end it yourself
  before such a save.
* Drag the upper edge of the terminal to change its height. **Hide**
  folds it into a mini window in the bottom left corner of the canvas,
  next to the zoom buttons, which tells how the session goes and brings
  the terminal back with **Show**; the session goes on meanwhile.
  **End** ends the session and takes the terminal and its mini window
  away; once a session ended on its own, **Close** takes them away.
  While a session runs, the button of the dialog reads **Show it in the
  page** and shows its terminal.
* A program has one session in the editor at a time. If another tab, or
  another browser, has it, the terminal says so and offers **Bring it
  here**, which ends the other session and takes up its conversation
  here; the other tab says that the session was opened in another page,
  and to bring it back there, open the session again from the Help menu
  and choose **Bring it here**. A session that you started in a terminal
  of your own does not count: avoid working on the program from both at
  once.
* If the server does not find Claude Code, the terminal says so: the
  server may have been started before Claude Code was installed, or
  without it in its ``PATH``. Start the server again from a new
  terminal, or give the command of Claude Code in
  ``DEBASHER_CLAUDE_CMD``. In the Docker image, install it once with
  the command that the dialog gives.

An Example
^^^^^^^^^^

A new, empty program ``wordcount`` is saved, and the session started
from its dialog. Asked "I want a program that counts the words of every
text file in an input directory and writes one total for all of them",
Claude Code asks what it needs to know (how many files, whether it runs
once), then proposes a single process, ``count_words``, with the input
directory as a program option, a pattern for the names of the files,
and an output file for the total, and explains why one process is
enough for a few hundred small files. Once you agree, it builds the
process, and the editor shows it on the canvas within a few seconds.
Asked to go on, it writes the Bash code of ``count_words``, writes a
test in ``test/count_words.bats`` with a few files of its own, and
runs the tests until they pass; the test appears in the program files
panel. It then asks for the input directory before validating and
running the program.

Permissions
^^^^^^^^^^^

Claude Code asks before it acts, as DeBasher sets it up:

* tools that only read the program, its runs and its files run without
  asking;
* tools that edit, validate, test or run the program ask until you
  tell Claude Code not to ask again for them;
* tools that delete files or program state, or stop or restart
  something, ask every time;
* Claude Code may not edit by hand what DeBasher keeps in
  ``.debasher``; the generated script ``<name>.sh`` is written again
  by every save, so it changes the code of a process, in its file or
  through the tools, instead of the script.

The Editor and Claude Code Together
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

The editor loads again, on its own, what Claude Code saves, as long as
you have nothing unsaved; processes it moves are moved on the canvas
too. If you have unsaved changes, a banner under the toolbar offers to
load what was saved, losing yours, or to save yours over it, losing
Claude Code's. The program files panel does the same with a file that
it shows. Working by turns, you or Claude Code, avoids the question.

From a terminal of your own, ``debasher_claude`` also takes
``--mode`` (the skill to start with) and ``--prompt`` (the first
message); see the :ref:`tools` Section.
