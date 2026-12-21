.. _implem_bash:

Writing a Module in Bash
========================

This section explains how to write the module of a program by hand,
which the web interface does for you from a drawing (see the
:ref:`webui` Section) and which the Python SDK writes from a Python
description (see the :ref:`implem_python` Section): read it to write a
module without either, or to read the one that they wrote. There are
four main aspects involved. First, creating and configuring a new module
to store the program and the different processes it executes. Second,
implementing the processes themselves. Third, handling command-line and
process options for the processes. And finally, incorporating the
processes into the program.

More specifically, the implementation of a DeBasher program can be
carried out in a process-wise manner. For each process, we will define a
set of Bash functions governing the process behavior and its
corresponding options. Option definition will implicitly define a
network connecting the inputs and outputs of the different processes.

.. _quickstart_example:

Hello World Example
-------------------

The first module is the "Hello World!" program, the one that the
:ref:`quickstart` builds in the web interface. We define a DeBasher
module called ``debasher_hello_world``, stored in a file with the same
name and Bash extension, ``debasher_hello_world.sh``, with the
following content:

..
  NOTE: indent code block in emacs adding n spaces: C-u n C-x TAB

.. code-block:: bash

    hello_world_document()
    {
        document_process "Prints a hello world message."
    }

    hello_world_explain_opts()
    {
        # -s option
        local description="String to be displayed ('Hello World!' by default)"
        explain_opt "-s" "<string>" "$description"
    }

    hello_world_identify_cmdline_opts()
    {
        opt_is_non_mandatory_cmdline "-s"
    }

    hello_world_define_opts()
    {
        # Initialize variables
        local cmdline=$1
        local process_spec=$2
        local process_name=$3
        local process_outdir=$4
        local optlist=""

        # -s option
        define_cmdline_opt_if_given "${cmdline}" "-s" optlist || return 1

        # Save option list
        save_opt_list optlist
    }

    hello_world()
    {
        # Initialize variables
        local str=$(read_opt_value_from_func_args "-s" "$@")

        if [ "${str}" = "${DEBASHER_OPT_NOT_FOUND}" ]; then
            str="Hello World!"
        fi

        # Show message
        echo "${str}"
    }

    debasher_hello_world_program()
    {
        add_debasher_process "hello_world" "cpus=1 mem=32 time=00:01:00"
    }

**DeBasher works with three main entities: processes, programs and
modules. A program is composed of a set of processes. A module is a file
storing multiple processes and one program**. Processes and modules are
identified by a particular name, and their specific behavior is defined
by means of a set of functions. The program associated with a particular
module is also defined by means of a function.

DeBasher adopts an object-oriented programming (OOP) approach, where
each function implements a specific method. Function names have two
parts, first, the name of the program or module, and second, a suffix
identifying the method. For instance, the function
``hello_world_define_opts`` implements the method ``define_opts`` for the
``hello_world`` process.

In the "Hello World!" example shown above, we have a module named
``debasher_hello_world`` that is stored in the
``debasher_hello_world.sh`` file. The module internally defines a
program that executes the process ``hello_world``.  Below we describe
the functions involved:

* ``hello_world_document``: this function implements the ``document``
  method for ``hello_world``, which provides a short description of
  what the process does via the ``document_process`` API function.

* ``hello_world_explain_opts``: this function implements the
  ``explain_opts`` method for ``hello_world``. Such method defines the
  options that the process receives. In particular,
  ``hello_world`` receives the ``-s`` option, which allows to specify
  the string to be shown. To document the option, the
  ``explain_opt`` API function is used.

* ``hello_world_identify_cmdline_opts``: this function implements the
  ``identify_cmdline_opts`` method for ``hello_world``. This method
  indicates, from the set of process options, which ones should be
  provided by the user when executing the workflow. In this case, the
  user should provide the ``-s`` option via command-line.

* ``hello_world_define_opts``: the ``define_opts`` method allows to
  define the options that will be provided to the ``hello_world``
  process, which will be implemented by the function of the same name
  (see next item below). Those options are not necessarily the same as
  the command-line options. Indeed, the function receives as input the
  command-line options, and will use the ``optlist`` variable to store
  the process options. In summary, the ``hello_world_define_opts``
  function forwards the ``-s`` command-line option, if given, using the
  ``define_cmdline_opt_if_given`` API function; if ``-s`` was not
  provided, the process option is simply left undefined. The
  ``save_opt_list`` function saves the set of options once all of them
  are defined.

* ``hello_world``: this function implements the process itself (in this
  case the function name does not incorporate any
  suffix). ``hello_world`` reads its options using the
  ``read_opt_value_from_func_args`` API function. Here, only the ``-s``
  option should be read and stored into the ``str`` variable; if it was
  not defined, ``str`` defaults to ``"Hello World!"``. Finally, the
  content of the ``str`` variable is printed to the standard output.

* ``debasher_hello_world_program``: the ``program`` method allows to
  define the processes involved in the execution of the program defined
  by the ``debasher_hello_world`` module. In this case, only one
  process is involved, ``hello_world``, which is added to the program by
  means of the ``add_debasher_process`` function.

To know the details of the DeBasher functions mentioned above, please
refer to the :ref:`API` Section.

In order to execute the program, DeBasher incorporates the
``debasher_exec`` tool. Provided that the ``debasher_hello_world.sh``
module file is in the current directory and that ``debasher_exec`` is
included in the ``PATH`` variable, we can execute the following:

::

    $ debasher_exec --pfile debasher_hello_world.sh --outdir out

The previous command executes the ``debasher_hello_world.sh`` using
``out`` as the output directory (see the :ref:`outdstruct` Section for
more details). Since the output of the program is just a string printed
to the standard output by the ``hello_world`` process, we can now use
the ``debasher_get_stdout`` command to visualize such a string. For this
purpose, we should provide the name of the output directory and the name
of the process whose standard output we want to visualize:

::

    $ debasher_get_stdout -d out -p hello_world

The output of the previous command is:

::

    Hello World!

On the other hand, it is also possible to inspect the scheduler
output. The scheduler output includes the error output of a particular
process, and also some scheduling-related information, while its
standard output goes to the file that ``debasher_get_stdout`` shows. The
scheduler output is useful for debugging. To visualize the scheduler
output we can use the following command:

::

    $ debasher_get_sched_out -d out -p hello_world

The output returned by the command is:

.. code-block:: bash

    Process started at 2024-07-30 18:17:06.120
    * Resetting output directory for process...
    Process hello_world successfully executed
    Process finished at 2024-07-30 18:17:06.245

A Program with Two Processes
----------------------------

**HINT**: A wide range of DeBasher program examples can be found in the
``data/programs`` folder after cloning the GitHub repository.

The following sections explain how to implement a simple program with
two processes: ``file_writer`` and ``file_reader``. We will store the
program in the ``debasher_file_example`` module. The ``file_writer``
process takes a string as input and writes it to a file. The
``file_reader`` process takes this file and prints its content to the
standard output.

The whole code of the module will be added to a single file called
``debasher_file_example.sh`` (the ``.sh`` extension is added because the
module will only contain Bash code).

A process graph generated by an execution of the
``debasher_file_example.sh`` program with ``debasher_exec
--gen-proc-graph`` would look as follows:

.. image:: images/file_example_graph.png
  :width: 120
  :align: center

The graph shows the two processes involved in the program (using
rectangles) as well as their input and output options (using ellipses)
and how such options are connected, implicitly defining the program
network.

Although it is not mandatory, it is recommended that the implementation
is made in the same order in which the sections appear.

Module Configuration
--------------------

The first step to implement DeBasher programs is to define the required
modules. In our example, there will only be one module, the
``debasher_file_example`` module, which will be stored in the
``debasher_file_example.sh`` file.

For a particular module, it is possible to define certain methods,
allowing to incorporate specific functionality. One example of this
would be to provide basic documentation about the module. To achieve
this goal, the ``document`` method can be defined:

.. code-block:: bash

    debasher_file_example_document()
    {
        local description="This module implements a simple program \
        with two processes, one writes a string to a file and the \
        other one reads it and prints it to the standard output."
        document_module "${description}"
    }

One important tool to configure a particular module is to load other
modules. For this purpose, the ``load_debasher_module`` function can be
used.

For our example we do not need to load modules or further model
configuration. However, for additional information about the module
configuration API, please read the :ref:`mod-conf` Section.

Process Implementation
----------------------

The process constitutes the basic reusability unit of DeBasher. This
means that a given process can potentially be used in multiple programs,
while other elements such as the program network determined by the
configuration of the process options are program-dependent.

A DeBasher process has a name, and it is implemented by means of a
function with such a name. For instance, if we want to implement the
``file_writer`` process, we would start with the following code:

.. code-block:: bash

    file_writer()
    {
        # Add process code here
    }

Besides its options, a process finds in its environment where it runs:
``DEBASHER_PROCESS_OUTDIR``, its output directory;
``DEBASHER_PROCESS_EXECDIR``, its directory under ``__exec__``;
``DEBASHER_PROCESS_MODULE_DIR``, the directory of its module, where it
finds the scripts that come with the program (see
:ref:`module-files`); and ``DEBASHER_PROCESS_TASK_IDX``, its index when
the process has several tasks.

.. _process-naming:

Process Naming and Namespaces
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

A process name must start with a letter or underscore, followed by any
number of letters, digits or underscores. Optionally, it can be
qualified with one or more namespace prefixes separated by dots (e.g.
``namespace.name`` or ``org.namespace.name``), where each dot-separated
part follows the same rule.

A name may not end with the suffix of a process method (``_post``,
``_skip``, ``_define_opts``, ``_slurm_sigterm_handler`` and the others
of `Process Methods`_ below, and ``_outdir_basename``, which DeBasher no
longer takes), since the function ``a_post`` would be the ``post``
method of a process ``a``, nor with that of a language (``_py``, ``_r``,
``_perl``, ``_groovy``, and so ``_heredoc_py`` and the like), and it may
not contain ``__NSSEP__``, which the engine uses internally. DeBasher
and the web interface refuse such a name.

A process, or a sequential process, may not be named as its program
either, nor as the program followed by the suffix of a method of the
module (``_document``, ``_program``, ``_shared_dirs``,
``_program_type``): its function would be a method of the module, so
that in a program ``count`` a process ``count`` would define
``count_document``, the documentation of the module. Saving a program
in the web interface, or writing it with the Python SDK, refuses such a
name; the engine does not see it, since the rule depends on the name of
the module, so avoid it in a module written by hand too.

Two processes, or a process and a sequential process, should not have
names that differ only in case (``count`` and ``COUNT``): the output
directory and the code file of a process are named after it, and a file
system that ignores case, as that of macOS by default, takes the two
names for one. The web interface refuses such names; the engine refuses
only a name taken exactly, so avoid them in a module written by hand
too.

**If you are implementing a module that you plan to share with other
people, it is strongly recommended that you qualify all of its process
names with a namespace of your own** (for instance, the name of your
package or project). DeBasher does not keep any central registry of
namespaces, so uniqueness is not enforced by the tool itself; but
qualifying process names removes the most common source of accidental
clashes between unrelated modules, namely two of them defining a
process under the same short, generic name (such as ``download`` or
``filter``).

See the :doc:`namespace_example` example for a module that reimplements
``hello_world`` under the ``mymodule`` namespace, and
:doc:`namespace_multidot_example` for the same module under the
``org.mymodule`` namespace.

One exception: a process implemented in another language (Python, R,
Perl or Groovy) provides its code through a suffixed variable (legacy,
e.g. ``hello_world_py``) or function (preferred, e.g.
``hello_world_heredoc_py``, a longer, more specific suffix than the
legacy variable's, since it is reserved as a process method name).
Only the function form can be named after a namespaced process, since
a Bash variable name cannot contain a ``.`` (see :doc:`hello_world_py`
versus its legacy, variable-based counterpart
:doc:`hello_world_py_legacy`). The third way is a file of its own that
the module runs as it is, through the ``ext_alias`` additional
specification (see :doc:`hello_world_ext_alias`), which is the form the
web interface and ``debasher_build`` write.

The variable and the function give the interpreter the code as text
(``-c`` of the Python interpreter, ``-e`` of those of R, Perl and
Groovy), not as a file, and code given that way does not know where it
is: it has no path of its own (``__file__`` in Python, ``$0`` in Perl)
to find the files and the data beside it, its errors name no file
(``<string>`` in Python, ``-e`` in Perl), and it cannot be run by hand
without the module. In Python it cannot import a file beside the module
either, since Python then looks first in the directory where
``debasher_exec`` runs, not in that of the module; and the line that a
Python error gives counts the two lines that DeBasher puts before the
code. A file of its own, run through ``ext_alias``, knows its path, so
that a Python file imports the files beside it, and its errors name it.

Each of these languages runs with the interpreter that ``configure``
found (``RSCRIPT``, ``PERL`` and ``GROOVY``; Python is required). A
module with a process whose interpreter is not there, because
``configure`` found none or it can no longer be run, still loads, so
that ``debasher_doc_mod`` documents it and the web interface imports
it, but ``debasher_exec`` refuses to run it, naming the process and the
variable to give to ``configure``.

A DeBasher process can have input and output options, that are provided
to the process as if it was a standard UNIX command.

So, when implementing a process, we should figure out the input and
output options it is going to work with. Such options should be read at
the very beginning of the process implementation. For this purpose, we
use the ``read_opt_value_from_func_args`` API function. This function
takes the name of a particular option and the input parameters of the
process being implemented, and returns the value associated to the
option.

Going back to the ``file_writer`` process, we want it to take a string
as input and write it to a file. As a result, it will receive two
options:

* ``-s <string>``: indicates the string that should be stored in a file.
* ``-outf <string>``: determines the name of the file where the input
  string will be written.

**It is important to stress out that in DeBasher, the name of the output
options should always start with** ``-out`` **or** ``--out`` **.**

Given the two process options mentioned above, we can proceed with the
implementation of the ``file_writer`` process as follows:

.. code-block:: bash

    file_writer()
    {
        # Initialize variables
        local str=$(read_opt_value_from_func_args "-s" "$@")
        local outf=$(read_opt_value_from_func_args "-outf" "$@")

        # Add process code here
    }

From this point, it is trivial to finish the code, since we only need to
write the given string to the output file:

.. code-block:: bash

    file_writer()
    {
        # Initialize variables
        local str=$(read_opt_value_from_func_args "-s" "$@")
        local outf=$(read_opt_value_from_func_args "-outf" "$@")

        # Write string to file
        echo "${str}" > "${outf}"
    }


On the other hand, the ``file_reader`` process should take a file name
as input and write its content to the standard output. Assuming that the
name of the input option is ``-inf``, the implementation of the process
would look as follows:

.. code-block:: bash

    file_reader()
    {
        # Initialize variables
        local inf=$(read_opt_value_from_func_args "-inf" "$@")

        # Read string from file
        cat < "${inf}"
    }


.. _module-files:

Files That Come with a Module
-----------------------------

A program often needs files of its own, such as a script that one of its
processes runs or a table that another one reads. Keep them in the
directory of the module, and never name them by an absolute path, so
that the program still works when its directory is moved or copied to
another machine. What the file is decides how the process uses it:

* **The file is the whole process**: give it as an external alias, with
  the additional specification ``ext_alias=summarize.py`` (see
  :doc:`hello_world_ext_alias`). DeBasher finds the script and runs it
  with the options of the process.

* **The file is a part of the code of the process**, which does
  something before or after it, such as activating a conda environment
  or choosing the arguments: run it from the directory that
  ``DEBASHER_PROCESS_MODULE_DIR`` names:

  .. code-block:: bash

      summarize()
      {
          local inf=$(read_opt_value_from_func_args "-inf" "$@")
          local outf=$(read_opt_value_from_func_args "-outf" "$@")

          conda_activate stats || return 1
          python "${DEBASHER_PROCESS_MODULE_DIR}/summarize.py" "${inf}" "${outf}"
      }

  The process of ``webui_read_lengths``, the program that the
  :doc:`webui_readfish` runs for each file, works this way (it is
  installed under ``<prefix>/share/debasher/webui_programs``).

* **The file is data that the process reads**: give it as the value of
  an option, with ``define_infile_opt`` in the ``define_opts`` method of
  the process (``define_indir_opt`` for a directory). It takes one more
  argument than ``define_opt``, the name of the process:

  .. code-block:: bash

      define_infile_opt "-regions" "regions.bed" optlist "${process_name}" || return 1

* **The file defines the tasks of the process, or decides which ones are
  skipped**: see `The Tasks in Python`_ and the ``skip`` method in
  `Process Methods`_.

Use ``DEBASHER_PROCESS_MODULE_DIR`` for code and not for data: what a
process reads and writes goes in its options, which connect it to the
other processes and are recorded with each run.

In all these cases, a relative path is looked for in the directory of
the module whose ``program`` method adds the process. A module that adds
a process of another module by itself therefore needs the file in its
own directory; one that adds the whole program with
``add_debasher_program`` does not. Two other paths are looked for
elsewhere: one given in the command line is relative to the directory
where ``debasher_exec`` runs, and the ``.yml`` file of a conda
environment is looked for in the directories of ``DEBASHER_YML_DIR``
(see ``conda_envs`` in `Process Methods`_).

The variable is set for the process function and the ``post`` method,
with either scheduler, and for a process run with
``debasher_exec_process``. The methods that run before the process
function (``define_opts``, ``generate_opts``, ``skip``,
``reset_outfiles``) do not have it. On a Slurm cluster, the directory
has to be one that all the machines share.

Process Documentation
----------------------

Just like a module can define a ``document`` method to provide a short
description of itself (see the ``debasher_file_example_document``
function shown in the `Module Configuration`_ Section), a process can
define its own ``document`` method using the ``document_process`` API
function. This is not mandatory, but it is recommended, since it allows
other users of the process to quickly understand what it does without
having to inspect its implementation.

For the ``file_writer`` and ``file_reader`` processes, the ``document``
method would look as follows:

.. code-block:: bash

    file_writer_document()
    {
        document_process "Prints a string to a file."
    }

    file_reader_document()
    {
        document_process "Reads a string from a file."
    }

.. _option_explanation:

Option Explanation
------------------

Once a particular process has been implemented, it is necessary to
ensure that it receives the input and output options it needs. Some of
those options could be generated by other processes, but others may need
to be provided in the command-line.

In this section we explain how process options are documented for a
DeBasher program. From the set of process options, some of them will
need to be provided via command-line. In particular, command-line
options should be provided when executing the program with
``debasher_exec``. If we execute ``debasher_exec`` with the
``--show-cmdline-opts`` flag, a description of the process options that
should be provided through the command-line is displayed. This
description is collaboratively generated by the ``explain_opts`` method
implemented for the different processes.

Below we show the result of executing ``debasher_exec`` with the
``--show-cmdline-opts`` flag for the ``debasher_file_example``
module (only the part of the output related to the command-line options
is shown):

::

    # Command line options for the program...
    CATEGORY: GENERAL
    -s <string> String to be displayed [file_writer]

In this case, the program defines one option, ``-s``, for the
``file_writer`` process. In addition to this, the process is also
provided the path of the output file by means of the ``-outf``
option. It is worthy of note that ``-outf`` is not a command line option
that the user needs to provide. Instead, it is defined internally, based
on the output directory for the process.

In order to specify which options are to be provided through the
command-line, we should use another method: the
``identify_cmdline_opts``. This method should specify, from the set of
process options, which ones are command-line options for the program
being defined.

The resulting ``explain_opts`` and ``identify_cmdline_opts`` methods are
defined as follows:

.. code-block:: bash

    file_writer_explain_opts()
    {
        # -s option
        local description="String to be displayed"
        explain_opt "-s" "<string>" "$description"

        # -outf option
        local description="output file"
        explain_opt "-outf" "<file>" "$description"
    }

    file_writer_identify_cmdline_opts()
    {
        opt_is_cmdline "-s"
    }

**HINT**: every process needs an ``explain_opts`` method, even one with
no options at all, which can be just ``:``. Besides documenting the
options, the method is what tells a process apart from any other
function of a module, and ``add_debasher_process`` refuses a process
without it (the older ``explain_cmdline_opts`` is also accepted).

On the other hand, the ``file_reader`` process will not require any
command line option. However, the process needs the path of an input
file. This path is not provided through the command line, but instead it
will be the output file generated by the ``file_writer`` process. As a
result, we define the corresponding ``explain_opts`` and
``identify_cmdline_opts`` methods for the process as follows:

.. code-block:: bash

    file_reader_explain_opts()
    {
        # -inf option
        local description="input file"
        explain_opt "-inf" "<file>" "$description"
    }

    file_reader_identify_cmdline_opts()
    {
        :
    }

**OBSERVATION**: it should be noted that the only goal of the
``explain_opts`` method is explaining (or documenting) the options of a
particular process. **For a given process, its ``explain_opts`` method
never changes. However, the ``identify_cmdline_opts`` method for a
process may be different from one program to another**.

**IMPORTANT NOTE**: a command-line option takes its value from the
command line and from nowhere else. When the process defines its options
(see below), an option marked with ``opt_is_cmdline`` or
``opt_is_non_mandatory_cmdline`` can only be defined with
``define_cmdline_opt`` or one of its variants
(``define_cmdline_opt_if_given``, ``define_cmdline_infile_opt``,
``define_cmdline_infile_opt_if_given``, ``define_cmdline_indir_opt``,
``define_cmdline_indir_opt_if_given``,
``define_cmdline_flag_if_given``), or not be defined at all when it is
optional and not given. ``debasher_exec`` stops with an error when
the first task of a process (the only one checked) gives a
command-line option another value than the one given on the command
line (or than its absolute path, for a file or a directory), or
defines it when it was not given, and also when
``identify_cmdline_opts`` marks an option that ``explain_opts`` does
not declare. When the tasks of a process need a value derived from a
command-line option, they should receive it through a different
option.

**Task shaping options**: a command-line option may serve only to
decide the tasks of a process: the ``define_opts`` method (or the
``generate_opts_size`` and ``generate_opts`` pair) reads it to know how
many tasks to define and what each one gets, and the process
implementation never receives it. Such an option is not declared in
``explain_opts``, which documents what each task receives, but in a
method of its own, ``explain_task_shaping_opts``, with
``explain_task_shaping_opt``. For instance, the ``worker`` process of
the ``debasher_dynamic_fanout`` module reads the number of workers,
``-w``, to define one task per worker, and each task only receives its
own list of blocks:

.. code-block:: bash

    worker_explain_task_shaping_opts()
    {
        # -w option
        local description="Number of workers."
        explain_task_shaping_opt "-w" "<int>" "$description"
    }

A task shaping option is always a mandatory command-line option, so it
is not marked in ``identify_cmdline_opts``. ``debasher_exec`` stops
with an error when it is not given, before the options of the process
are defined, and also when a task of the process defines it, or when
the process declares it in ``explain_opts`` as well. A mandatory
command-line option of ``explain_opts`` that the first task of its
process does not receive gives a warning that suggests declaring it as
a task shaping option. ``debasher_exec --show-cmdline-opts`` lists a
task shaping option among the other command-line options, marked as
such, and ``debasher_doc_mod`` and ``debasher_exec_process`` show it in
a section of its own.

**IMPORTANT NOTE**: initially, only the command-line options of each
process were documented by means of the ``explain_cmdline_opt``
method. However, such method is now deprecated and replaced by the
``explain_opt`` method described above. The ``explain_opt`` method
documents all process options, no matter if they should be provided
through the command-line or not.

Option Definition/Generation
----------------------------

After implementing the process and documenting its command-line options,
we can proceed to add the code that will specify the particular options
that the process receives. **This step, when completed for all of the
processes, can be seen as defining the program network**.

There are two alternatives to specify the process options, using the
``define_opts`` method, or using the ``generate_opts`` method. The
second one is more suited to those situations where we define a task
array (see the :ref:`Examples` Section). Every process needs one of
them: the engine stops the preparation of a run on a process that has
neither a ``define_opts`` method nor the ``generate_opts_size`` and
``generate_opts`` pair.

Alternative 1: Implement the ``define_opts`` method
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Regarding the ``define_opts`` method, below it is shown a template of
the function that should be completed when defining the options for a
process called ``processname``:

.. code-block:: bash

    processname_define_opts()
    {
        # Initialize variables
        local cmdline=$1
        local process_spec=$2
        local process_name=$3
        local process_outdir=$4
        local optlist=""

        # ADD CODE HERE...

        # Save option list
        save_opt_list optlist
    }

The function receives four input parameters that can be used when
necessary within the function. We store those input parameters into the
following variables:

* ``cmdline``: contains a serialized version of the command-line options
  provided to the program. This variable will be useful to take the
  required command-line options and pass them to the process.
* ``process_spec``: contains the process specification, including for
  instance the amount of memory and number of CPUs assigned to the
  process (the process specification is shown by ``debasher_exec``
  before launching process execution). This information can also be
  relevant when defining the process options.
* ``process_name``: this variable will contain the name of the process.
* ``process_outdir``: this variable stores the full path of the output
  directory for the process.

Using the previous elements, the goal of the function is to create a
string in the ``optlist`` variable that ends up containing the options
that our program needs to receive. For this purpose, DeBasher provides
specific helper functions (See the API's :ref:`proc-opts` Section).

**IMPORTANT_NOTE**: the variable used to store the option list should
always have the ``optlist`` substring as suffix. For instance,
``my_optlist`` would be a correct name for the variable, but
``list_of_options`` would not.

Let us assume that ``processname`` should work with the following
options:

* ``-n``: an integer value taken from the command line.
* ``-i``: this option takes the value of the output option ``-out`` of
  another process called ``previous_process``. This results in a program
  network where ``processname`` and ``previous_process`` are connected.
* ``-outf``: this option will store the name of the output file
  generated by the process. More specifically, we want to store this
  output in a file called ``out.txt`` in the output directory of
  ``processname``.

Taking into account the previous requirements, the implementation of the
``define_opts`` method for ``processname`` would look as follows:

.. code-block:: bash

    processname_define_opts()
    {
        # Initialize variables
        local cmdline=$1
        local process_spec=$2
        local process_name=$3
        local process_outdir=$4
        local optlist=""

        # -n option
        define_cmdline_opt "$cmdline" "-n" optlist || return 1

        # -i option
        define_opt_from_proc_out "-i" "previous_process" "-out" optlist || return 1

        # -outf option
        local filename="${process_outdir}/out.txt"
        define_opt "-outf" "${filename}" optlist || return 1

        # Save option list
        save_opt_list optlist
    }

In the previous code snippet we have used three DeBasher API functions
which will add options to the ``optlist`` variable. At the end of the
function, ``optlist`` is saved by means of the ``save_opt_list`` API
function. The three new functions are:

* ``define_cmdline_opt``: this function copies the ``-n`` option given
  in the command line (the command line is stored in the ``cmdline``
  variable) to the ``optlist`` variable.

* ``define_opt_from_proc_out``: this function takes the value of the
  ``-out`` option of ``previous_process`` and uses it to define the
  ``-i`` option for ``processname``. As a result, the output of
  ``previous_process`` will be connected to the input of
  ``processname``. If the connected process does not exist, or has no
  task with that index or no such output option, the preparation of the
  run stops with an error that names the option, the process and the
  connected process and option; this holds for ``define_opts`` and
  ``generate_opts`` alike.

* ``define_opt``: this function takes as input the name of the option to
  be defined, its value and the name of the option list variable to
  store the result. In the example, it is used to define the option
  ``-outf`` with a value determined by the ``filename`` variable. Every
  ``define_*`` function refuses, with an error that names the option, a
  value that starts with ``-`` or ``--`` followed by an ASCII letter or an
  underscore (it would be read as an option; ``-1`` is a value), and a
  value that holds a newline or ``<_ARG_SEP_>``.

Alternative 2: Implement the ``generate_opts`` method
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

On the other hand, process options can also be specified by means of the
``generate_opts`` method. This is more appropriate if we need to define
a task array, which will be composed of a certain number of tasks
specified in advance. The ``generate_opts`` method must be accompanied
by another one called ``generate_opts_size``. The ``generate_opts_size``
method should return a string representing the number of tasks that
compose the array, and the ``generate_opts`` method will be similar to
the ``define_opts`` one, but will define the options for the
:math:`i`-th task within the array. It may print 0: the process then
has no task, and its ``generate_opts`` is never called.

**NOTE**: task indices start at zero.

Below we show the templates for the ``generate_opts_size`` and
``generate_opts`` methods given a process called ``processname``.

.. code-block:: bash

    processname_generate_opts_size()
    {
        # Initialize variables
        local cmdline=$1
        local process_spec=$2
        local process_name=$3
        local process_outdir=$4

        # ADD CODE HERE...
        # local array_size=...

        echo ${array_size}
    }

    processname_generate_opts()
    {
        # Initialize variables
        local cmdline=$1
        local process_spec=$2
        local process_name=$3
        local process_outdir=$4
        local task_idx=$5
        local optlist=""

        # ADD CODE HERE...

        # Save option list
        save_opt_list optlist
    }

As it can be seen, both methods receive the same input parameters that
were defined for the ``define_opts`` method, with one exception. In
particular, the ``generate_opts`` method also receives the task index,
that in the template is stored in the ``task_idx`` variable.

Let us assume that ``processname`` is an array of 10 tasks and we want
that each task receives an option called ``-id`` defining the index of
the task. The required code would be as follows:

.. code-block:: bash

    processname_generate_opts_size()
    {
        # Initialize variables
        local cmdline=$1
        local process_spec=$2
        local process_name=$3
        local process_outdir=$4

        local array_size=10

        echo ${array_size}
    }

    processname_generate_opts()
    {
        # Initialize variables
        local cmdline=$1
        local process_spec=$2
        local process_name=$3
        local process_outdir=$4
        local task_idx=$5
        local optlist=""

        # -id
        define_opt "-id" "${task_idx}" optlist || return 1

        # Save option list
        save_opt_list optlist
    }

The ``define_*`` functions work the same in ``define_opts`` and in
``generate_opts``: the engine knows the task whose options are being
defined, so a generator declares a FIFO with ``define_fifo_opt`` and a
value descriptor with ``define_value_desc_opt``, as ``define_opts``
does, and each task gets its own. A FIFO has a single reader: the run is
refused when two processes read the same one, so a process defines one
FIFO for each reader. ``define_value_desc_opt`` only
accepts an output option (``-out*`` or ``--out*``), since the task
writes the value. The older
``define_fifo_opt_generator``, which takes the task index as an
argument, still works, and ignores that argument.

``define_fifo_opt`` with ``--mirror`` keeps a copy of what the owner
writes into the FIFO, which ``debasher_get_fifo_mirror`` and "Watch
FIFO" in the web interface show. The copy is a debugging aid: it fills
only while a reader has the FIFO open, and an owner that keeps writing
after its reader has left waits until ``debasher_stop``, so a mirror
does not let a reader stop early (see ``debasher_get_fifo_mirror`` in
:ref:`tools`).

The two alternatives differ in when the options are computed.
``define_opts`` runs once, when the run is prepared, and the engine
keeps the option list of every task until the task runs. A generator
keeps nothing: the engine calls ``generate_opts`` again whenever it
needs the options of a task, inside the task too, so it has to give
the same option list every time for the same command line and task
index. The engine does not check it. If ``generate_opts`` fails when a
task asks for its options, the task fails with an error that names the
process and the task, under the built-in scheduler and under Slurm
alike; it never runs without them. The engine also calls
``generate_opts`` for every task while the run is prepared (and for
``--validate`` and ``--check-proc-opts``): if it fails for a task, or
gives an option two different values, the preparation stops with exit
status 1 and an error that names the option and the process, and no
task runs. An option given twice with the same value counts once, with
``define_opts`` too. A generator that reads a file or
a directory, such as one given on the command line to say how many
tasks there are, relies on it staying unchanged while the run lasts
(while the program runs, in a resident program): do not modify the
files that shape the tasks during a run. A process whose option lists
have to be fixed when the run is prepared uses ``define_opts``
instead.

A process whose tasks match those of another process, one by one, or
whose task reads every task of another process, does not compute that
number of tasks again: ``get_process_num_tasks`` gives it. Any process
can ask for the number of tasks of any other, from the methods that
define its options and inside a task. Once the options of the asked
process are defined, the answer is at hand; before that, while the run
is prepared, the engine computes it each time it is asked for: the
``generate_opts_size`` of a generator, or the whole ``define_opts`` of
a process without one, run again in a subshell, and the result is
thrown away. Ask once per method, keeping the number in a variable,
and write a process whose number of tasks other processes need with a
generator when you can (see :ref:`design_patterns`). A number of tasks
that depends on itself, through processes asking for each other's,
stops the preparation of the run. In the following example the
consumer has as many tasks as the producer, which counts the lines of
a file given with ``-f``:

.. code-block:: bash

    consumer_generate_opts_size()
    {
        get_process_num_tasks "producer"
    }

When the number is read into a variable, a failure, such as a cycle of
processes whose numbers of tasks depend on each other, has to stop the
method that reads it:

.. code-block:: bash

    local n
    n=$(get_process_num_tasks "producer") || return 1

.. _tasks_in_python:

The Tasks in Python
^^^^^^^^^^^^^^^^^^^

The code that decides the tasks of a process can be a Python function
instead of Bash, in a file of its own beside the module. The file
defines ``tasks(run)``, and the method calls it in one line:
``tasks_from_file`` fills the array that ``define_opts`` loops over
with the elements that the function returns, and
``num_tasks_from_file``, as the body of ``generate_opts_size``, prints
the number of tasks that it returns. In the following example, an
array process has one task per sample of a sample sheet given with
``-samples``:

.. code-block:: python

    # worker_tasks.py
    def tasks(run):
        with open(run.value("-samples")) as sheet:
            return [line.split()[0] for line in sheet if line.strip()]

.. code-block:: bash

    worker_define_opts()
    {
        # Initialize variables
        local cmdline=$1
        local process_spec=$2
        local process_name=$3
        local process_outdir=$4

        local array
        tasks_from_file array "worker_tasks.py" "${cmdline}" "${process_name}" "${process_outdir}" || return 1

        local task_idx
        for task_idx in "${!array[@]}"; do
            local optlist=""
            define_opt "-sample" "${array[$task_idx]}" optlist || return 1
            save_opt_list optlist
        done
    }

``run`` gives what the Bash of the method has: the command line of the
run, read with ``run.value(label)`` or ``run.value(label, default)``
(``None`` or the default when the option is not given or has no value),
``run.given(label)`` for a flag and ``run.args`` for all of it, the name
of the process, ``run.process``, and its output directory,
``run.outdir``. For an array, the function returns a list (or any
iterable) of strings, numbers or paths, which become the elements of
``array``; for a generator, an integer, 0 or more. The options of each
task are still defined by the method, in Bash, from
``${array[$task_idx]}`` or ``${task_idx}``. The function runs when the
Bash would run, while the run is prepared, so it sees the command line
of each run and the files present then, and its relative paths are taken
from the directory where ``debasher_exec`` runs. The file itself is
found relative to the module, so that a program and its files move
together, and it may import other files beside it. The function runs
with the Python that DeBasher was installed with, not in the Conda
environment or Docker image of the process, so the packages it imports
have to be installed there (on the nodes, under Slurm, for a ``skip``
function). What the function prints goes to the standard error (of
``debasher_exec`` for ``tasks``, of the task for ``skip``), and an error
in it, with its traceback, stops the preparation of the run for a
``tasks`` function, and fails the task for a ``skip`` function.

An option generator calls the same kind of file from its
``generate_opts_size`` method, with no array name in front:

.. code-block:: bash

    worker_generate_opts_size()
    {
        # Initialize variables
        local cmdline=$1
        local process_spec=$2
        local process_name=$3
        local process_outdir=$4

        num_tasks_from_file "worker_tasks.py" "${cmdline}" "${process_name}" "${process_outdir}"
    }

A Directory of Its Own for Each Task
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

The implementation of a process should not depend on how many tasks it
has: a process written to run once should also work as an array,
without changes. A process with a single task finds its output
directory empty when it starts, since DeBasher empties it, but the
tasks of an array share the output directory of their process, which
is not emptied before each of them. ``define_opt_from_process_outdir``
gives an option the path of the output directory of the process and,
with ``--subdir``, that of a subdirectory of it for the task, which
DeBasher creates before the process runs and empties before each task
runs:

.. code-block:: bash

    define_opt_from_process_outdir "-outd" optlist --subdir "${task_idx}" || return 1

The process function then finds the directory given in ``-outd``
there and empty, with one task or with many, and can write files of
fixed names into it. A ``reset_outfiles`` method, when the process has
one, replaces the emptying. Two tasks may not ask for the same
subdirectory, and no subdirectory may be below another one of the same
process.

A task may still receive its index as an option when the index is data
of its work, such as which part of an input it takes, but not to
choose where it writes or to keep clear of the other tasks: that is
what a subdirectory of its own, or an output option of its own, is
for. To gather what every task wrote, a process reads it through a
fanout family, one option per task, which also makes it wait for every
task (see the ``debasher_shared_subdir_example`` example in
:ref:`Examples`).

An output directory for which some task asks for a subdirectory
belongs to those subdirectories: when the process is prepared to run,
DeBasher removes from it everything that is neither a subdirectory that
a task of the run asks for nor a path that an output option of the run
names (such as a value descriptor), so that the subdirectories of tasks
that the process no longer has go away. A task therefore writes only
into its own subdirectories, or into paths that its output options
name.

Option Definition for ``debasher_file_example``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Going back to our ``debasher_file_example`` module, the ``file_writer``
and ``file_reader`` processes are not going to execute task arrays, so
we will define the ``define_opts`` method for both.

Regarding the ``file_writer`` process, as it was mentioned above, it
will work with following options:

* ``-s``: indicates the string that should be stored in a file.
* ``-outf``: determines the name of the file where the input string will
  be written.

Thus, the definition of the ``-s`` option will require the use of the
``define_cmdline_opt`` API function to get the parameter given in the
command-line, and the definition of the ``-outf`` option will require
the use of the ``define_opt`` API function:

.. code-block:: bash

    file_writer_define_opts()
    {
        # Initialize variables
        local cmdline=$1
        local process_spec=$2
        local process_name=$3
        local process_outdir=$4
        local optlist=""

        # -s option
        define_cmdline_opt "$cmdline" "-s" optlist || return 1

        # Define option for output file
        local filename="${process_outdir}/out.txt"
        define_opt "-outf" "${filename}" optlist || return 1

        # Save option list
        save_opt_list optlist
    }

On the other hand, the ``file_reader`` process will only work with one
option:

* ``-inf``: name of the file whose content will be printed to the
  standard output.

In this case, the definition of the ``-inf`` option for the
``file_reader`` process requires to connect it with the output of the
``file_writer`` process using the ``define_opt_from_proc_out`` API
function:

.. code-block:: bash

    file_reader_define_opts()
    {
        # Initialize variables
        local cmdline=$1
        local process_spec=$2
        local process_name=$3
        local process_outdir=$4
        local optlist=""

        # Define option for input file
        define_opt_from_proc_out "-inf" "file_writer" "-outf" optlist || return 1

        # Save option list
        save_opt_list optlist
    }

**HINT**: it is useful to debug the correctness of option definition by
using the ``--check-proc-opts`` option of ``debasher_exec``. This option
will stop execution after displaying the options received by each
process.

.. code-block:: bash

   $ debasher_exec --pfile debasher_file_example.sh --outdir out -s "Hello World!" --check-proc-opts

The option information part of the output of the previous command will
be:

.. code-block:: bash

    # Checking process options...
    PROCESS: file_writer ; NUM_TASKS: 1 ; OPTIONS: -s Hello\ World\! -outf <path_to_out_dir>/out/file_writer/out.txt
    PROCESS: file_reader ; NUM_TASKS: 1 ; OPTIONS: -inf <path_to_out_dir>/out/file_writer/out.txt

.. _program_definition :

Program Definition
------------------

Once the processes involved in our program have been implemented
including the specification of their optins, we can proceed with the
definition of the program itself.

Defining a program is extremely simple. For this purpose, we only need
to implement the ``program`` method for the ``debasher_file_example``
module. This method will incorporate into the program the processes to
be executed. To add a process to a program we can use the
``add_debasher_process`` function:

.. code-block:: bash

    debasher_file_example_program()
    {
        add_debasher_process "file_writer" "cpus=1 mem=32 time=00:01:00"
        add_debasher_process "file_reader" "cpus=1 mem=32 time=00:01:00"
    }

When adding a process to a program, we can provide information about the
resources that the process requires. In the given example, both the
``file_writer`` and the ``file_reader`` processes will require 1 CPU,
32MBs of RAM a 1 minute for their execution.

When defining a program, it is also possible to add another
programs. This can be achieved by means of the ``add_debasher_program``
API function. The module whose program is added has to be loaded first
with ``load_debasher_module``; ``add_debasher_program`` on a module that
is not loaded, or on one without a ``program`` method, stops the
preparation with an error. An example of this is provided in the
:ref:`Examples` Section.

Further Process, Program and Module Characterization
----------------------------------------------------

The program defined by the ``debasher_file_example`` module only uses
the most basic functionality provided by DeBasher. However, as it was
mentioned above, DeBasher works with three main entities: processes,
programs and modules, and it offers multiple alternatives to fully
characterize them.

Module Methods
^^^^^^^^^^^^^^

Besides the process-level ``document`` method described above, a
DeBasher module can define its own methods, similarly to a process (see
`Process Methods`_ below):

* ``document``: describes the module itself, using ``document_module``
  (see `Module Configuration`_ above).
* ``program``: incorporates processes into the program, using
  ``add_debasher_process`` (see `Program Definition`_ above), and/or
  whole programs defined by other modules, using ``add_debasher_program``
  (see `Reusing Processes and Programs`_ below). A module run with
  ``debasher_exec`` or added with ``add_debasher_program`` must define
  it (named ``<module>_program``); one without it is refused, and the
  error names the missing function.
* ``shared_dirs``: not shown so far, declares one or more directories
  shared by several processes, using ``define_shared_dir``:

  .. code-block:: bash

      debasher_shared_dir_example_shared_dirs()
      {
          define_shared_dir "data"
      }

  A shared directory declared this way is created once, before any
  process in the program executes, and its absolute path can then be
  retrieved from any process's own methods by means of
  ``get_absolute_shdirname`` (e.g. ``get_absolute_shdirname "data"``).
  This lets two processes agree on a common directory without one
  having to pass it to the other as a regular connected option.

  A process can also get the path of a shared directory as an option,
  with ``define_opt_from_shared_dir`` (e.g.
  ``define_opt_from_shared_dir "-datadir" "data" optlist``). A name
  that no module declares as a shared directory stops the preparation
  of the run with an error that names the option. With
  ``--subdir``, the option gets instead a subdirectory of its own, which
  ``debasher_exec`` creates before any process executes. The usual
  subpath is the index of the task, so that the tasks of an array do not
  overwrite each other's files:

  .. code-block:: bash

      define_opt_from_shared_dir "-outd" "data" optlist --subdir "${task_idx}" || return 1

  A shared directory for which some option asks for a subdirectory
  belongs to its subdirectories: each run removes from it everything
  that is not a subdirectory that an option of the run asks for, or a
  directory on the way to one, such as the subdirectories of tasks that
  the program no longer has. A task therefore writes only into its own
  subdirectory, and an output option that holds the whole shared
  directory is refused; reading the whole directory, through an input
  option, is allowed.
* ``program_type``: declares the type of the program, using
  ``program_type``, either ``general`` (the default, when the module
  defines no such method) or ``resident``:

  .. code-block:: bash

      webui_running_sum_program_type()
      {
          program_type "resident"
      }

  A general program is the kind described in this section, whose
  processes run once and end. A resident program is made of long-lived,
  stateful Python processes (see the :ref:`resident` Section). A
  resident program may declare its durability mode as a second
  argument, ``"durable"`` (the default) or ``"non-durable"``
  (``program_type "resident" "non-durable"``, see "Durable and
  Non-Durable Programs" in that Section); a general program takes none.
  Only the type declared by the module given to ``debasher_exec``
  counts: a module loaded by it to reuse its processes or its program
  has its own ``program_type`` method ignored.

Once a module (and/or its processes) defines any of these methods, the
``debasher_doc_mod`` tool can be used to generate Markdown
documentation for it directly from its code, without having to read
through the module's own source file:

.. code-block:: bash

    $ debasher_doc_mod -m debasher_file_example.sh -s file_writer \
        --show-opts --show-opthnd --show-impl --show-specs --show-meths

The ``-m`` option gives the module file, and the optional ``-s`` option
restricts the output to a single process (omit it to document every
process the module defines). Each ``--show-*`` flag adds one more
section to the report: ``--show-opts``/``--show-opthnd``/``--show-impl``
show, respectively, the process options (as documented by
``explain_opts``, followed by the task shaping options, if any), the
option-handler method actually used
(``define_opts``, or the ``generate_opts_size``/``generate_opts``
pair), and the process implementation itself; ``--show-specs`` shows
its computational and additional specifications (see `Process
Specifications`_ below); ``--show-meths`` lists, by name, every method
from `Process Methods`_ below that the process actually defines.
Passing ``--show-meths-with-code`` instead of ``--show-meths`` (or
``--show-vars-with-values`` instead of ``--show-vars``, for a
non-Bash implementation) prints each one's full definition rather than
just its name. Run ``debasher_doc_mod --help`` for the complete list of
flags.

Process Methods
^^^^^^^^^^^^^^^^

Besides the methods already covered above (``document``,
``explain_opts``, ``explain_task_shaping_opts``,
``identify_cmdline_opts``,
``define_opts``/``generate_opts_size``/``generate_opts``, and the
process implementation itself), a process may define a few more
methods to further characterize its behavior. All of them are
optional, and DeBasher falls back to a sensible default whenever one is
missing.

* ``reset_outfiles``: run instead of DeBasher's default output
  directory cleanup, right before the process implementation itself.
  It receives the exact same options as the implementation, so it is
  defined the same way:

  .. code-block:: bash

      array_writer_reset_outfiles()
      {
          # Initialize variables
          local outf=$(read_opt_value_from_func_args "-outf" "$@")

          # Remove output file
          if [ -f "${outf}" ]; then
              rm "${outf}"
          fi
      }

  (taken from the ``array`` example, where ``array_writer`` uses it to
  remove a stale output file from a previous run before recreating it.)

  A ``reset_outfiles`` method that returns a non-zero exit code fails
  the task, under the built-in scheduler and under Slurm alike: the
  scheduler output says that the output directory could not be reset,
  and neither the process nor its ``post`` method runs. End the method
  with a command that succeeds when nothing has to be removed, as the
  ``if`` above does (a bare ``[ -f "${outf}" ] && rm "${outf}"`` would
  return 1 when the file is missing).

* ``post``: run right after the process implementation returns,
  whether it succeeded or failed, e.g. for post-processing or cleanup.
  It does not run when the implementation ends the whole task, by
  calling ``exit`` or by being killed by a signal. It also receives the
  same options as the implementation:

  .. code-block:: bash

      array_reader_post()
      {
          logmsg "Cleaning directory..."

          # Initialize variables
          local outd=$(read_opt_value_from_func_args "-outdir" "$@")

          # Remove auxiliary file
          rm "${outd}"/aux

          logmsg "Cleaning finished"
      }

  (also taken from the ``array`` example, this time from
  ``array_reader``.)

* ``skip``: decides, from the process's own options, whether to skip
  running it entirely for a given execution. **Returning 0 means the
  process is skipped, and returning 1 lets it run normally; any other
  exit code is an error of the method, which fails the task instead of
  running it.** A command that fails inside the method, such as a
  ``grep`` that cannot read its file (exit code 2), therefore fails the
  task: write the decision as an explicit ``return 0`` or
  ``return 1``, as below, when a failure should let it run. A
  skipped process counts as finished: its output directory is left as
  it is, neither the process nor its ``post`` method run, and the
  processes that depend on it run with the outputs it already has. It
  is decided task by task for an array. Like a process that ran, a
  skipped one is not evaluated again by later executions unless it has
  to run again (for instance, because its options changed). A process
  at either end of a FIFO should not be skipped, since the process at
  the other end would wait forever for it to open the FIFO.

  .. code-block:: bash

      value_reader_skip()
      {
          # Initialize variables
          local value=$(read_opt_value_from_func_args "-val-desc" "$@")

          # Skip if the read value is odd
          if ((value % 2 == 1)); then
              return 0
          else
              return 1
          fi
      }

  (see the ``skip`` example for the full module.)

  The decision can also be a Python function, ``skip(task)``, in a file
  beside the module, which returns ``True`` to skip the task and
  ``False`` to run it (anything else, like an error in the function,
  fails the task); ``task`` reads the options of the task as ``run``
  reads the command line (see :ref:`tasks_in_python`), and the value of
  a value descriptor as ``read_opt_value_from_func_args`` does:

  .. code-block:: python

      # value_reader_skip.py
      def skip(task):
          return int(task.value("-val-desc")) % 2 == 1

  .. code-block:: bash

      value_reader_skip()
      {
          skip_from_file "value_reader" "value_reader_skip.py" "$@"
      }

  The same program built in the web interface, with its skip method in
  Python, is shipped as ``webui_skip_py``.

* ``define_opt_deps``: changes the type of the dependency that DeBasher
  infers from one option on the process that produces its value. It
  receives the name of the option and the name of that process, and only
  those: it is called for every task of the process without its task
  index, so its answer can depend on the option and the producer but not
  on the task. It prints the type to use instead, ``none`` to have no
  dependency, or nothing to keep the inferred one, and ends with status
  0 in every case: a status other than 0 stops the run when it is
  prepared, whatever the method printed. A method that ends with a test,
  such as ``[ "$1" = -inf ] && echo after``, ends with 1 for any other
  option; a ``case``, as in the example below, ends with 0. By default,
  an option connected to a file gives ``afterok`` (``aftercorr`` when
  both processes are arrays and the option reads the task with the same
  index), and an option connected to a FIFO gives no dependency, so that
  both ends of a FIFO start together. Between processes linked by FIFOs
  (the two ends of a FIFO, or two processes of a chain of FIFOs, which
  run together too) only ``none`` and ``after`` are allowed, since one
  that waited for the other to end would wait for ever, and
  ``debasher_exec`` refuses any other type there when it prepares the
  run. A process that reads a file and a FIFO of the same producer gets
  ``afterok`` from the file, and so is refused unless its
  ``define_opt_deps`` gives ``after`` (or ``none``) for that file. A
  report that runs once the process it reads from has ended, whether it
  succeeded or failed, gives ``afterany`` for its input:

  .. code-block:: bash

      stream_report_define_opt_deps()
      {
          # Initialize variables
          local opt=$1
          local producer_process=$2

          case ${opt} in
              "-inf")
                  echo "afterany"
                  ;;
              *)
                  echo ""
                  ;;
          esac
      }

  (see the ``define_opt_deps`` example, where a report runs whether the
  process it reads from succeeded or failed, and a FIFO reader is
  launched once its writer has started.)

* ``conda_envs``: declares the Conda environments the process needs,
  using the ``define_conda_env`` function (given an environment name,
  or the absolute path where the environment is created, and a
  ``.yml`` file, looked for in the directories that the
  environment variable ``DEBASHER_YML_DIR`` lists, separated by ``:``,
  else among those installed with DeBasher). When the program runs with
  ``--conda-support``, DeBasher creates the environment if it does not
  exist yet, and the process implementation, which activates it with
  ``conda_activate``, can just assume it already exists. The output of
  conda goes to ``<name>.log`` in the ``.conda`` directory of the output
  directory (or in the one that ``DEBASHER_CONDA_DIR`` names), ``<name>``
  being, for an absolute path, that path with every ``/`` turned into
  ``_``:

  .. code-block:: bash

      conda_example_conda_envs()
      {
          define_conda_env py27 py27.yml
      }

  (see the ``conda`` example.)

* ``docker_imgs``: declares the Docker images the process needs, using
  the ``pull_docker_img`` function. When the program runs with
  ``--docker-support``, DeBasher pulls the image before the process
  executes, and the process runs it with ``"${DOCKER}"``:

  .. code-block:: bash

      docker_example_docker_imgs()
      {
          pull_docker_img "library/hello-world"
      }

  (see the ``docker`` example.)

* ``slurm_sigterm_handler``: runs, under the SLURM scheduler, when the
  job of a task receives ``SIGTERM``, which Slurm sends ten seconds
  before the time limit of the job. Without it, the task prints that it
  received the signal and ends with an error.

Unlike ``reset_outfiles``/``post``/``skip``, the ``conda_envs``,
``docker_imgs`` and ``slurm_sigterm_handler`` methods take no input
parameters, and each of ``conda_envs`` and ``docker_imgs`` is only run
once per process, regardless of how many tasks it executes.

The output directory of a process is always named after the process.
Earlier versions of DeBasher took an ``outdir_basename`` method that
gave it another name; a process that still defines it is refused, with
an error that says so, and the method has to be removed.

Process Specifications
^^^^^^^^^^^^^^^^^^^^^^^

The second and third arguments of ``add_debasher_process`` (see
`Program Definition`_ above), the process's computational and
additional specifications, accept only the attributes listed below,
each in its own part. Any other attribute (a typo such as
``thottle=2``), or one written in the other part (``processdeps`` among
the computational specifications, ``throttle`` among the additional
ones), stops the run when it is prepared, with an error that names the
process and the attribute, since the engine would otherwise ignore it.

Computational specifications (space-separated ``attribute=value``
pairs, second argument):

* ``cpus``, ``mem``, ``time``: number of CPUs, amount of RAM (in MBs)
  and wall-clock time budget assigned to the process. A module written
  by hand gives all three for every process added with
  ``add_debasher_process``, and the engine stops with an error when one
  is missing; the defaults of the web interface, the SDK and
  ``program.yaml`` apply only to a generated module.
* ``nodes``, ``account``, ``partition``: SLURM-specific scheduling
  attributes (number of nodes, billing account, and partition/queue to
  submit to), only meaningful when running under the SLURM scheduler.
* ``throttle``: caps how many tasks of an array/generator process are
  scheduled at the same time (``--dflt-throttle`` of ``debasher_exec``
  gives it to every process whose specifications give none). Under the
  built-in scheduler, an array with a FIFO between two of its own tasks
  needs every task running at once: a throttle below its number of
  tasks stops the run when it is prepared, since a task waiting on that
  FIFO for a task held back would never end. A task that reads a FIFO
  it writes itself is not concerned, and nothing is checked between two
  different arrays.
* ``batch_sched``, ``batch_conda_support`` and ``batch_docker_support``
  (``yes`` or ``no``) and the limits of a node (``input_log_max_mb``,
  ``out_backlog_max_mb``, ``out_backlog_fail_mb``,
  ``gil_switch_interval_ms``, ``heartbeat_timeout_s``,
  ``startup_timeout_s``, ``max_concurrent_runs``, a positive whole
  number): only for the processes of a resident program (see the
  :ref:`resident` Section).

**HINT**: under the SLURM scheduler, ``mem`` and ``time`` may each be
given as a comma-separated list (e.g. ``time=00:01:00,00:02:00``, as
used by the ``array`` example) to give increasingly generous budgets to
successive retry attempts of the same process, instead of a single fixed
one. A process whose ``processdeps`` is a list joined by ``?`` cannot
have more than one attempt: under the SLURM scheduler, the run is
refused when it is prepared unless ``mem`` and ``time`` each have a
single value. The web interface holds a single value of ``mem``, a
number of megabytes: it refuses to import a module that gives a list, or
a value with a unit (see the :ref:`webui` Section).

Additional specifications (``;``-separated ``attribute=value`` pairs,
third argument):

* ``force``: set to ``yes`` to force the process to always rerun, even
  if DeBasher would otherwise consider it already completed. For an
  array, every task runs again, even those that finished in an earlier
  run.
* ``processdeps``: explicit dependencies on other processes (e.g.
  ``afterok:other_process``, ``aftercorr:other_process``, ``none``,
  ...), needed when a dependency is not already implied by an option
  connection. They replace the dependencies DeBasher would infer from
  the options, instead of adding to them. See the
  ``explicit_deps``/``host_workflow_expl_deps`` examples. The types are
  those of Slurm: ``after`` (the other process started), ``afterok``
  (it finished successfully), ``afternotok`` (it failed), ``afterany``
  (it finished either way) and ``aftercorr`` (between two arrays, each
  task waits for the task with the same index of the other process to
  finish successfully). Several dependencies are joined by ``,`` when
  every one has to hold, or by ``?`` when one of them is enough, never
  by both. The run is refused when it is prepared if the list has an
  empty element (``afterok:a,``), or if a list joined by ``,`` holds
  two dependencies on the same process that no run of it satisfies
  together (``afternotok`` with ``afterok`` or ``aftercorr``). Between
  processes linked by FIFOs only ``after`` (or ``none``) is allowed, as
  for an inferred dependency: any other type is refused when the run is
  prepared, in a list joined by ``?`` too. Under the SLURM scheduler, a
  list joined by ``?`` is also refused when the run is prepared if the
  process has more than one attempt (``mem`` or ``time`` given as a
  comma-separated list, see the HINT above). Both
  schedulers run ``aftercorr`` task by task: a task starts as soon as
  its own counterpart has finished, while other tasks of the other
  array still run or after some of them have failed (see the
  ``aftercorr`` example). A task with no counterpart, because one of
  the two processes is not an array or the other array has fewer
  tasks, waits for every task of the other process. A task whose
  dependencies can no longer hold in the run (for instance ``afterok``
  on a process that failed, or ``aftercorr`` on a task that failed) is
  cancelled instead of left waiting: it counts as a failed
  task, so that its process ends and ``afterany`` and ``afternotok`` on
  it hold, and the next run tries it again. Under the built-in scheduler,
  a ``.cancelled`` file in the exec directory of its process
  (``__exec__/<process>``) says which dependency could not hold. The
  built-in scheduler also cancels a task still waiting when the run can
  launch nothing else and nothing runs, with that cause in its
  ``.cancelled`` file, so that its process ends as failed instead of
  left to do.
* ``alias``/``ext_alias``: reuse another process's implementation (one
  already defined in the same module tree, or an external script file,
  respectively) as this process's own, instead of providing one
  directly. See the ``hello_world_alias``/``hello_world_ext_alias``
  examples. A Bash target only has to be defined by a loaded module,
  but the code of a process written in another language (a heredoc) or
  of another alias exists only once that process is added, so an alias
  of one is refused unless its target is added before it in the
  ``program`` method, as a process or as a sequential process.
* ``alias_opt_map``: only valid alongside ``alias``/``ext_alias``: a
  comma-separated list of ``OLD:NEW`` option-label pairs, renaming this
  process's own option names into the ones the aliased implementation
  expects. See the ``alias_opt_map`` example.

The ``add_debasher_process`` entry in the :ref:`prog-def` Section
describes the function itself. ``sched`` is accepted only by
``add_debasher_seq_process`` (see :ref:`steps`).

Further Information
^^^^^^^^^^^^^^^^^^^^

Instead of incorporating additional detailed explanations here, it can
be more useful to provide a list of examples exploiting different
aspects of the Debasher's functionality. Such examples are described in
the :ref:`Examples` Section.

.. _steps:

Steps and Sequential Processes
------------------------------

The dependency graph of a program is fixed before it runs, but some
processes only know what to run next while they run: a loop that sends
each value it reads to one of two transformations, or a process that
skips its second stage when the first one produced nothing. Such a
process runs its stages itself, as *steps*, from its own
implementation.

Running a step
^^^^^^^^^^^^^^

``seq_execute <function> <args>`` runs a function, or a command, waits
for it to end and returns an error if it fails. The
``debasher_telegram_imperative`` example (see :ref:`Examples`) runs two
functions of another module this way, and skips the second one when the
first produced no words:

.. code-block:: bash

    seq_execute decomposer -f "${file}" -outf "${outd}"/words.txt || return 1
    ...
    seq_execute recomposer -c "${char_lim}" -inf "${outd}"/words.txt -outf "${outd}"/output.txt || return 1

The step runs in the shell of the task, whatever the scheduler of the
program, so a step that calls ``exit`` ends the whole task, as the
implementation of a process would. Under the SLURM scheduler it runs
inside the allocation of the job of the task. A sequential process can
send its steps to SLURM instead, with ``sched=SLURM`` (see
:ref:`seq_processes` below). ``seq_execute_slurm`` sends a step to
SLURM, through ``srun``, whatever the scheduler of the program.

The arguments reach the function as they are given, positional or
options. What the step prints to its standard output goes to that of
``seq_execute``, and so to the ``.stdout`` file of the task unless the
caller captures it; its standard error goes to the log of the task.

**HINT**: the step reads the standard input of the call. Inside a loop
that reads its own standard input, such as ``while read``, give the
step ``/dev/null`` (``seq_execute f "$x" < /dev/null``): a step that
reads its standard input would take the rest of the loop's input, and
a step sent to SLURM takes it whether it reads it or not, since ``srun``
does.

.. _seq_processes:

Sequential processes
^^^^^^^^^^^^^^^^^^^^

Any function of the program can run as a step. Declaring it as a
*sequential process*, with ``add_debasher_seq_process`` in the
``program`` method, is needed only when its code is not a Bash function
(a heredoc in Python, R, Perl or Groovy), when it borrows the code of
another process or of an external script (``alias``, ``ext_alias``),
when its steps go to SLURM, with resources of their own, or when it is
to be run on its own, or tested, with ``debasher_exec_process``, which
refuses a function that is neither a process nor a sequential
process. The
``debasher_cycle_dyn_sched`` module in ``data/programs`` does it for a
transformation written in Python, which its ``worker`` process runs as
a step on SLURM, although the program, which uses FIFOs, runs on the
built-in scheduler:

.. code-block:: bash

    transformation_b_heredoc_py()
    {
        cat <<'EOF'
    import sys
    value = int(sys.argv[1])
    fname = sys.argv[2]
    with open(fname, 'w') as f:
        f.write(str(value + 2))
    EOF
    }

    worker()
    {
        ...
        seq_execute transformation_b "${value}" "${outd}/transformation_result.txt"
        ...
    }

    debasher_cycle_dyn_sched_program()
    {
        add_debasher_process "master" "cpus=1 mem=32 time=00:10:00"
        add_debasher_process "worker" "cpus=1 mem=32 time=00:10:00"
        add_debasher_seq_process "transformation_b" "cpus=1 mem=32 time=00:01:00" "sched=SLURM"
    }

``add_debasher_seq_process`` takes the same arguments as
``add_debasher_process``, with these differences:

* Every computational specification is optional. When a step goes to
  SLURM, ``cpus``, ``mem``, ``time``, ``nodes``, ``account`` and
  ``partition`` become options of ``srun``; a step in the shell of the
  task uses none of them. Inside a SLURM job, a step gets its resources
  from the allocation of the job, and one that asks for more than the
  job has fails. ``throttle`` and a list of values in ``mem`` or
  ``time`` are refused, since a step runs once.
* Of the additional specifications, ``alias``, ``ext_alias`` and
  ``alias_opt_map`` mean what they mean for a process; ``processdeps``
  and ``force`` are refused. ``sched``, which only a sequential process
  has, names where ``seq_execute`` runs its steps: ``BUILTIN`` (the
  default) in the shell of the task, whatever the scheduler of the
  program, or ``SLURM`` through ``srun``. ``debasher_exec`` refuses to
  start a program with ``sched=SLURM`` on a machine without ``srun``,
  and ``seq_execute_slurm`` refuses a sequential process with
  ``sched=BUILTIN``.
* A sequential process needs no method besides its implementation (no
  ``explain_opts``, ``define_opts``, ...): DeBasher never schedules it,
  and it has no options, tasks or status of its own.
* Its name cannot be that of a process or of another sequential
  process (see :ref:`process-naming` for names that differ only in
  case).
* A resident program cannot have sequential processes (see
  :ref:`resident`).

**HINT**: a module meant to run on machines without SLURM leaves
``sched=SLURM`` out, and calls ``seq_execute`` rather than
``seq_execute_slurm``: its steps then run anywhere.

The ``debasher_seq_process_example`` example (see :ref:`Examples`)
runs two sequential processes with ``seq_execute``: one in Python, and
one alias of a sequential process in Bash. ``debasher_doc_mod --show-seq-procs``
documents the sequential processes of a module, after its processes.

Recording finished steps
^^^^^^^^^^^^^^^^^^^^^^^^

DeBasher keeps no record of a step: when a task fails halfway through
its steps, the next run runs all of them again. A process that wants to
skip the steps that an earlier run finished records them itself, with
``mark_step_done <dir> <id>``, which creates an empty marker file for
the step, ``is_step_done <dir> <id>``, which tells whether it exists,
and ``unmark_steps <dir> <id prefix>``, which removes the markers whose
ids start with the prefix. The ``debasher_dynamic_fanout_stepdone`` module in
``data/programs`` runs one step per file of its list:

.. code-block:: bash

    local sum
    sum=$(cksum < "$filepath" | awk '{print $1}')
    local stepid="${base}_${sum}"

    if is_step_done "${outd}" "${stepid}"; then
        echo "Step ${stepid} was already completed and marked as done" >&2
    else
        unmark_steps "${outd}" "${base}_" || return 1
        if seq_execute worker_task "$filepath" "$outd/$base" < /dev/null; then
            mark_step_done "${outd}" "${stepid}" || return 1
        else
            exit_code=1
        fi
    fi

Two things are left to the process:

* **The markers have to survive.** A process with a single task has
  its output directory emptied when it starts, and a task its
  subdirectory given with ``define_opt_from_process_outdir --subdir``,
  unless the process has a ``reset_outfiles`` method that keeps them;
  the example defines one that does nothing.
* **A marker has to stop counting when the work changes.** A process
  that runs again because its options or its inputs changed still finds
  the markers of the earlier run. The example puts a checksum of the
  input in the id, so that a changed input has a new id, and removes
  the markers that other inputs left for the same output with
  ``unmark_steps`` before it runs the step, so that an input that comes
  back does not find an old marker for an output that was overwritten
  since.

.. _reusing_processes:

Reusing Processes and Programs
------------------------------

Code reuse is a fundamental element of DeBasher. As it was explained
above, the basic reusability unit is the process. This does not include
the configuration of process options (i.e. the program network), since
it may be highly dependent on the particular program.

The methods of a process fall into two parts. The first describes the
process and does not change from one program to another: the function
that implements it, the explanation of the options that it receives
(``explain_opts``, see the observation in the :ref:`option_explanation`
Section), its documentation (``document``), its environments
(``conda_envs``, ``docker_imgs``) and the other methods of its tasks
(``skip``, ``post``, ``reset_outfiles``). The second wires the process
into a particular program and gives it its shape: which options come
from the command line (``identify_cmdline_opts``), which command line
options decide its tasks (``explain_task_shaping_opts``, for the task
shaping options, which no task receives), how the options of its tasks
are defined (``define_opts``, or ``generate_opts_size`` and
``generate_opts``) and, less often, the dependency type of an option
(``define_opt_deps``). A program that reuses a process redefines the
second part, as a subclass redefines a method, and leaves the first as
it is. A new option of a process is therefore added to its
implementation and to ``explain_opts``, and then each program that
redefines the second part decides whether to give it to the process.
The Python SDK shows the split most directly: a ``Process`` is created
with the first part, and the second is split into its ``interface`` and
its ``task_options``, while a dependency type that ``define_opt_deps``
would change is given as an explicit dependency of ``add``
(``processdeps=``; see the :ref:`sdk_processes` Section).

When implementing a new program, we can use the ``load_debasher_module``
API function to load previously implemented modules. This function will
load all of the functions characterizing the processes participating in
the loaded modules.

**HINT**: when executing the ``load_debasher_module`` API function, the
modules will be loaded from the current directory if they
exist. Otherwise, they are searched in the directories indicated in the
``DEBASHER_MOD_DIR`` environment variable (using the ``:`` symbol as
separator). The program file given to ``debasher_exec`` is looked for in
the same way.

The methods of a module are found by its name, so the modules of a
program must have different names: loading a module whose name is that
of another one already loaded (or still loading) from a different file
stops the tool with an error naming both files. A module also ends with
the status of its last command at the top level, which has to succeed:
a module whose last command fails (for instance a final ``[ ... ] &&
...`` that is false) stops the tool with an error naming the module and
the status.

After loading the required modules, the second part of a process can be
modified just by redefining its methods. A process that
uses files of its own looks for them in the directory of the new module
(see :ref:`module-files`).

For instance, let us assume that we want to create an alternative
version of the ``debasher_file_example`` module discussed above. In the
new version, the ``file_writer`` program no longer reads the input
string from the command line, but it always print the "Hello World!"
string to the output file.

If we create a new module called ``debasher_file_example_alternative``,
we would only need to put the following code in the
``debasher_file_example_alternative.sh`` file:

.. code-block:: bash

    load_debasher_module "debasher_file_example"

    file_writer_identify_cmdline_opts()
    {
        :
    }

    file_writer_define_opts()
    {
        # Initialize variables
        local cmdline=$1
        local process_spec=$2
        local process_name=$3
        local process_outdir=$4
        local optlist=""

        # -s option
        define_opt "-s" "Hello World!" optlist || return 1

        # Define option for output file
        local filename="${process_outdir}/out.txt"
        define_opt "-outf" "${filename}" optlist || return 1

        # Save option list
        save_opt_list optlist
    }

    debasher_file_example_alternative_program()
    {
        add_debasher_process "file_writer" "cpus=1 mem=32 time=00:01:00"
        add_debasher_process "file_reader" "cpus=1 mem=32 time=00:01:00"
    }

As it can be seen, only the option-related code of the ``file_writer``
required modification (the code related to the ``file_reader`` process
remains unchanged). In particular, the ``-s`` option is no longer a
command-line option, which is specified by means of the
``identify_cmdline_opts``. The ``explain_opts`` method is unchanged,
since the ``file_writer`` process still receives the ``-s`` option, but
it is no longer provided by the user through the command-line.

Another way to reuse code would be to add whole programs when defining
the ``program`` method. For this purpose, we could use the
``add_debasher_program`` API function, as it was explained in the
:ref:`program_definition` Section.

.. _Examples:

Examples
--------

Below we show a list of DeBasher program examples exploring the
functionality offered by the tool, in the same order in which they are
checked by the ``debasher_check_installation`` script. The examples can
also be found in the ``data/programs`` folder after cloning the GitHub
repository.

.. toctree::

   namespace_example

   namespace_multidot_example

   hello_world_py

   hello_world_py_legacy

   hello_world_alias

   hello_world_ext_alias

   alias_opt_map

   cycle

   value_pass

   skip

   explicit_deps

   array_original

   array

   fwriter_freader

   fifo

   define_opt_deps

   generator

   fifo_generator

   shared_subdir

   aftercorr

   subprogram

   host_workflow

   host_workflow_expl_deps

   host_workflow_force

   telegram

   telegram_jobsteps

   telegram_imperative

   seq_process_example

   telegram_morrison

   conda

   docker

   dynamic_fanout

   dynamic_fanout_fifos

   dynamic_fanout_fifos_gen
