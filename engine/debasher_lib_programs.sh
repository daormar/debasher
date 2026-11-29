# DeBasher package
# Copyright (C) 2019-2026 Daniel Ortiz-Mart\'inez
#
# This library is free software; you can redistribute it and/or
# modify it under the terms of the GNU Lesser General Public License
# as published by the Free Software Foundation; either version 3
# of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Lesser General Public License for more details.
#
# You should have received a copy of the GNU Lesser General Public License
# along with this program; If not, see <http://www.gnu.org/licenses/>.

#############################
# PROGRAM-RELATED FUNCTIONS #
#############################

########
# Prints the working directory from which debasher_exec was run, which the
# first line of the command line file gives as "cd" followed by the
# directory quoted as printf %q does (see print_command_line in
# debasher_exec), so that a directory with spaces or other special
# characters is read back as it is.
debasher::_get_orig_workdir()
{
    local command_line_file=$1

    local first_line
    IFS= read -r first_line < "${command_line_file}" || return 1

    local -a words
    eval "words=(${first_line})" || return 1
    if [ "${#words[@]}" -ne 2 ] || [ "${words[0]}" != "cd" ]; then
        echo "Error: the first line of ${command_line_file} is not a cd to the working directory" >&2
        return 1
    fi
    echo "${words[1]}"
}

########
debasher::_get_quoted_cmdline_from_command_line_file()
{
    local command_line_file=$1
    "$TAIL" -1 "${command_line_file}"
}

########
debasher::_get_orig_outdir_from_command_line_file()
{
    # initialize variables
    local command_line_file=$1

    # Extract information from command line file
    local workdir
    workdir=$(debasher::_get_orig_workdir "${command_line_file}") || return 1
    local qcmdline
    qcmdline=$(debasher::_get_quoted_cmdline_from_command_line_file "${command_line_file}") || return 1
    local outdir=$(debasher::_get_opt_value_from_quoted_cmd "$qcmdline" "--outdir")

    # Retrieve original output directory
    if debasher::_is_absolute_path "$outdir"; then
        echo "$outdir"
    else
        echo "${workdir}/${outdir}"
    fi
}

########
debasher::_get_pfile_from_command_line_file()
{
    local command_line_file=$1
    local qcmdline=$(debasher::_get_quoted_cmdline_from_command_line_file "${command_line_file}")
    local pfile=$(debasher::_get_opt_value_from_quoted_cmd "$qcmdline" "--pfile") || return 1
    echo "${pfile}"
}

########
debasher::_get_currdir_from_command_line_file()
{
    local command_line_file=$1

    debasher::_get_orig_workdir "${command_line_file}"
}

########
debasher::_get_sched_from_command_line_file()
{
    local command_line_file=$1
    local qcmdline=$(debasher::_get_quoted_cmdline_from_command_line_file "${command_line_file}")
    local sched
    sched=$(debasher::_get_opt_value_from_quoted_cmd "${qcmdline}" "--sched") || return 1
    echo "${sched}"
}

########
# Adds "--sched <sched>" to a command line serialized with
# debasher::_serialize_args, unless it already carries a --sched option,
# and echoes the result. debasher_exec uses it to save, in the command
# line file of the output directory, the scheduler the program actually
# runs with: the tools that operate on that directory later
# (debasher_status, debasher_stop, ...) learn the scheduler from that
# file, and what they would otherwise work out for themselves (the
# machine's default, which depends on the environment they run in, or a
# scheduler that debasher_exec forced for the program type) can differ
# from it.
#
# $1 - Serialized command line.
# $2 - Scheduler to add if the command line does not give one.
debasher::_add_sched_to_serialized_cmdline()
{
    local serialized_cmdline=$1
    local sched=$2

    debasher::_add_opt_to_serialized_cmdline_unless_given "${serialized_cmdline}" "--sched" "${sched}"
}

########
# Reads the durability mode of the run that the command line file names
# (see debasher::_add_durability_to_serialized_cmdline): "durable" when
# the file carries no --durability option, as the file of a general
# program, or of a run before the option existed, does.
#
# $1 - Command line file.
debasher::_get_durability_from_command_line_file()
{
    local command_line_file=$1
    local qcmdline=$(debasher::_get_quoted_cmdline_from_command_line_file "${command_line_file}")
    local durability
    if durability=$(debasher::_get_opt_value_from_quoted_cmd "${qcmdline}" "--durability"); then
        echo "${durability}"
    else
        echo "${DEBASHER_DURABILITY_DURABLE}"
    fi
}

########
# Adds "--durability <mode>" to a command line serialized with
# debasher::_serialize_args, unless it already carries the option, and
# echoes the result. debasher_exec uses it to save, in the command line
# file of a resident program, the durability mode the program runs with,
# which its module declares: the next debasher_exec on the same output
# directory refuses to change the mode over the state of this run, and
# the tools that operate on the directory read the mode from the file.
#
# $1 - Serialized command line.
# $2 - Durability mode to add if the command line does not give one.
debasher::_add_durability_to_serialized_cmdline()
{
    local serialized_cmdline=$1
    local durability=$2

    debasher::_add_opt_to_serialized_cmdline_unless_given "${serialized_cmdline}" "--durability" "${durability}"
}

########
# Adds an option with a value to a command line serialized with
# debasher::_serialize_args, unless the command line already carries the
# option, and echoes the result.
#
# $1 - Serialized command line.
# $2 - Option name.
# $3 - Option value.
debasher::_add_opt_to_serialized_cmdline_unless_given()
{
    local serialized_cmdline=$1
    local opt=$2
    local value=$3

    # Whole-argument match: the separator on both sides keeps the option
    # from matching inside another argument.
    local wrapped="${DEBASHER_ARG_SEP}${serialized_cmdline}${DEBASHER_ARG_SEP}"
    if [[ "${wrapped}" == *"${DEBASHER_ARG_SEP}${opt}${DEBASHER_ARG_SEP}"* ]]; then
        echo "${serialized_cmdline}"
    else
        echo "${serialized_cmdline}${DEBASHER_ARG_SEP}${opt}${DEBASHER_ARG_SEP}${value}"
    fi
}

########
# Sets to the given value every occurrence of an option in a command line
# serialized by debasher::_serialize_args, and echoes the result.
#
# $1 - Serialized command line.
# $2 - Option name.
# $3 - Option value.
debasher::_set_opt_value_in_serialized_cmdline()
{
    local serialized_cmdline=$1
    local opt=$2
    local value=$3

    debasher::_deserialize_args "${serialized_cmdline}"
    local args=( "${DEBASHER_DESERIALIZED_ARGS[@]}" )

    local i
    for (( i = 0; i + 1 < ${#args[@]}; i++ )); do
        if [ "${args[i]}" = "${opt}" ]; then
            args[i+1]="${value}"
        fi
    done

    debasher::_serialize_args "${args[@]}"
}

########
# Registers in DEBASHER_PROGRAM_PROCESSES the processes of the run in the
# given output directory, as its final process specification lists them,
# one per line, so that a tool that operates on a run knows its processes
# without loading the module, which may have changed since the run. Fails
# if the output directory holds no process specification.
debasher::_load_processes_from_procspec()
{
    local dirname=$1
    local procspec_file="${dirname}/${DEBASHER_PRG_PREF}.${DEBASHER_PROCSPEC_FEXT}"

    if [ ! -f "${procspec_file}" ]; then
        echo "Error: ${procspec_file} is missing, so the processes of the program are not known" >&2
        return 1
    fi

    local line
    while IFS= read -r line; do
        [ -z "${line}" ] && continue
        DEBASHER_PROGRAM_PROCESSES["${line%% *}"]=${DEBASHER_REGULAR_PROCESS_TYPE}
    done < "${procspec_file}"
}

########
# Sets the scheduler of the run in the given output directory, the one
# that its command line file names (debasher_exec always writes it there),
# so that a tool that operates on a run works with the scheduler that ran
# it, whatever the scheduler of the machine where the tool runs. Fails, with
# an error, when the command line file names none.
debasher::_set_scheduler_of_run()
{
    local dirname=$1
    local command_line_file="${dirname}/${DEBASHER_PRG_COMMAND_LINE_BASENAME}"

    local sched
    sched=$(debasher::_get_sched_from_command_line_file "${command_line_file}") || {
        echo "Error: ${command_line_file} names no scheduler" >&2
        return 1
    }
    debasher::_set_debasher_scheduler "${sched}"
}

########
# Sets the durability mode of the run in the given output directory, the one
# that its command line file records (see
# debasher::_add_durability_to_serialized_cmdline), so that a tool that acts
# on a resident program acts in the mode the program runs with, whatever
# its module declares now.
debasher::_set_durability_of_run()
{
    local dirname=$1
    local command_line_file="${dirname}/${DEBASHER_PRG_COMMAND_LINE_BASENAME}"

    DEBASHER_PROGRAM_DURABILITY=$(debasher::_get_durability_from_command_line_file "${command_line_file}") || return 1
}

########
# Reads the run in the given output directory as the tools that operate on a
# run need it: its processes (see debasher::_load_processes_from_procspec)
# and its scheduler (see debasher::_set_scheduler_of_run). When a process is
# given, fails, with an error, if it is not a process of the run.
debasher::_read_run_for_tool()
{
    local dirname=$1
    local processname=${2:-}

    debasher::_load_processes_from_procspec "${dirname}" || return 1
    if [ -n "${processname}" ]; then
        debasher::_check_run_has_process "${processname}" || return 1
    fi
    debasher::_set_scheduler_of_run "${dirname}"
}

########
# Fails, with an error, if the given process is not a process of the run
# whose processes were registered by debasher::_load_processes_from_procspec
debasher::_check_run_has_process()
{
    local processname=$1

    if [[ ! -v DEBASHER_PROGRAM_PROCESSES["${processname}"] ]]; then
        echo "Error: ${processname} is not a process of the program" >&2
        return 1
    fi
}

########
# Fails, with an error, if the given output directory holds a run that was
# made in another directory, the output directory having been moved or
# copied since: the options of its tasks and the scripts of its processes
# hold absolute paths into the directory where it was, so running or
# relaunching its processes where it is now would use the old paths. An
# output directory with no run yet passes.
debasher::_check_outdir_not_moved()
{
    local absdirname=$1
    local command_line_file="${absdirname}/${DEBASHER_PRG_COMMAND_LINE_BASENAME}"

    [ -f "${command_line_file}" ] || return 0

    # The same directory, whatever the path used to reach it (.., a
    # symbolic link), by device and inode
    local orig_outdir
    orig_outdir=$(debasher::_get_orig_outdir_from_command_line_file "${command_line_file}") || return 1
    if [ ! "${orig_outdir}" -ef "${absdirname}" ]; then
        echo "Error: the program in ${absdirname} was run in ${orig_outdir}, and its processes use paths there; move the output directory back, or run the program in a new output directory" >&2
        return 1
    fi
}

########
debasher::_get_abspfile_from_command_line_file()
{
    # Initialize variables
    local command_line_file=$1

    # Obtain program file and current dir
    local cmdline_pfile
    cmdline_pfile=$(debasher::_get_pfile_from_command_line_file "${command_line_file}") || return 1
    local cmdline_currdir
    cmdline_currdir=$(debasher::_get_currdir_from_command_line_file "${command_line_file}") || return 1

    # Obtain absolute program file name
    local abspfile
    pushd "${cmdline_currdir}" > /dev/null
    abspfile=$(debasher::_get_absolute_path "${cmdline_pfile}")
    popd > /dev/null

    # Check if resulting program file exists
    if [ -f "${abspfile}" ]; then
        echo "${abspfile}"
        return 0
    else
        echo "Error: unable to find program file (${abspfile})" >&2
        return 1
    fi
}

########
debasher::_exec_program_func_for_module()
{
    local pfile=$1

    local program_funcname
    program_funcname=$(debasher::_get_program_funcname "${pfile}")

    if ! debasher::_func_exists "${program_funcname}"; then
        echo "Error: module ${pfile} has no ${program_funcname} method defining its program" >&2
        return 1
    fi

    # Add program file to stack
    DEBASHER_PROGRAM_FUNC_FOR_MODULE_PFILE_STACK+=("${pfile}")

    local status=0
    ${program_funcname} || status=$?

    # Remove program file from stack, whether the method succeeded or not
    unset 'DEBASHER_PROGRAM_FUNC_FOR_MODULE_PFILE_STACK[-1]'

    return "${status}"
}

########
# Public: Sets the type of the program being defined ("general" or
# "resident", see DEBASHER_PROGRAM_TYPE_* in debasher_lib.sh) and, for a
# resident program, its durability mode ("durable", the default, or
# "non-durable", see DEBASHER_DURABILITY_*). Meant to be called from a
# module's `_program_type` method.
#
# $1 - Program type.
# $2 - Durability mode of a resident program (optional).
#
# Examples
#
#    debasher::program_type "resident"
#    debasher::program_type "resident" "non-durable"
debasher::program_type()
{
    local type=$1
    local durability=${2:-}

    if [ "${type}" != "${DEBASHER_PROGRAM_TYPE_GENERAL}" ] && [ "${type}" != "${DEBASHER_PROGRAM_TYPE_RESIDENT}" ]; then
        echo "Error: invalid program type '${type}' (expected '${DEBASHER_PROGRAM_TYPE_GENERAL}' or '${DEBASHER_PROGRAM_TYPE_RESIDENT}'). Aborting execution..." >&2
        exit 1
    fi

    if [ -n "${durability}" ]; then
        # Only a resident program has a durability mode: a general program
        # keeps no state across runs
        if [ "${type}" != "${DEBASHER_PROGRAM_TYPE_RESIDENT}" ]; then
            echo "Error: a durability mode ('${durability}') applies to a '${DEBASHER_PROGRAM_TYPE_RESIDENT}' program only. Aborting execution..." >&2
            exit 1
        fi
        if [ "${durability}" != "${DEBASHER_DURABILITY_DURABLE}" ] && [ "${durability}" != "${DEBASHER_DURABILITY_NON_DURABLE}" ]; then
            echo "Error: invalid durability mode '${durability}' (expected '${DEBASHER_DURABILITY_DURABLE}' or '${DEBASHER_DURABILITY_NON_DURABLE}'). Aborting execution..." >&2
            exit 1
        fi
    fi

    DEBASHER_PROGRAM_TYPE="${type}"
    DEBASHER_PROGRAM_DURABILITY="${durability:-${DEBASHER_DURABILITY_DURABLE}}"
}

########
# Public: Sets the type of the program being defined, from the
# `program_type` method of its module, and the durability mode of a
# resident program.
#
# $1 - Program type: "general" (the default, when the module defines no
#      `program_type` method) or "resident".
# $2 - Durability mode of a resident program: "durable" (the default) or
#      "non-durable" (optional).
#
# Examples
#
#    program_type "resident"
#    program_type "resident" "non-durable"
#
# The function does not return any value. It aborts the execution when
# given any other type or mode, or a mode for a general program.
program_type() { debasher::program_type "$@"; }

########
# Whether the program being defined is a resident program in the
# non-durable mode (see DEBASHER_DURABILITY_* in debasher_lib.sh).
debasher::_is_non_durable_program()
{
    [ "${DEBASHER_PROGRAM_TYPE}" = "${DEBASHER_PROGRAM_TYPE_RESIDENT}" ] && [ "${DEBASHER_PROGRAM_DURABILITY}" = "${DEBASHER_DURABILITY_NON_DURABLE}" ]
}

########
# Resolves and, if defined, invokes the top-level pfile's
# `_program_type` method, leaving DEBASHER_PROGRAM_TYPE at its default
# ("general") when the method is absent. Only ever called for the
# top-level pfile (see initialize_procspec in debasher_exec.sh): a
# composed sub-module's own `_program_type`, if it has one, is never
# resolved and so has no effect.
debasher::_resolve_program_type()
{
    local pfile=$1

    local program_type_funcname
    program_type_funcname=$(debasher::_get_program_type_funcname "${pfile}")

    if debasher::_func_exists "${program_type_funcname}"; then
        ${program_type_funcname} || return 1
    fi
}

########
debasher::_get_prg_exec_dir_given_basedir()
{
    local dirname=$1

    echo "${dirname}/${DEBASHER_EXEC_DIRNAME}"
}

########
debasher::_get_prg_exec_dir()
{
    debasher::_get_prg_exec_dir_given_basedir "${DEBASHER_PROGRAM_OUTDIR}"
}

########
debasher::_get_prg_graphs_dir_given_basedir()
{
    local dirname=$1

    echo "${dirname}/${DEBASHER_GRAPHS_DIRNAME}"
}

########
debasher::_processname_contains_invalid_characters()
{
    local processname="$1"

    # Check characters
    if [[ "$processname" =~ ^[a-zA-Z_][a-zA-Z_0-9]*(\.[a-zA-Z_][a-zA-Z_0-9]*)*$ ]]; then
        return 1
    else
        return 0
    fi
}

########
# Writes into the caller-provided variable the process method suffix
# that the given name ends with, if any, and returns 0 in that case.
debasher::_processname_contains_reserved_suffixes()
{
    local processname="$1"
    local -n suffix_ref=$2

    # Check process methods (this also covers the HEREDOC language
    # suffixes, e.g. "_py", since DEBASHER_PROCESS_METHODS includes
    # them, see debasher_lib.sh), and the methods that the engine no
    # longer takes
    local method
    for method in "${DEBASHER_PROCESS_METHODS[@]}" "${DEBASHER_RETIRED_PROCESS_METHODS[@]}"; do
        # The empty "exec" entry has no suffix: every process name
        # trivially "ends with" it, so it is skipped.
        [ -z "${method}" ] && continue
        if [[ "$processname" == *"$method" ]]; then
            suffix_ref=${method}
            return 0
        fi
    done

    return 1
}

########
debasher::_is_valid_processname()
{
    local processname="$1"

    # Check characters
    if debasher::_processname_contains_invalid_characters "${processname}"; then
        echo "Error: process name ${processname} is not valid: it contains invalid characters. The name should be one or more dot-separated parts, each made of letters, digits or the underscore character and not starting with a digit" >&2
        return 1
    fi

    # Check suffixes
    local reserved_suffix
    if debasher::_processname_contains_reserved_suffixes "${processname}" reserved_suffix; then
        echo "Error: process name ${processname} is not valid: it collides with method '${reserved_suffix}'" >&2
        return 1
    fi

    # Check reserved marker used internally to mangle the namespace
    # separator when building variable names (see
    # debasher::_get_opt_list_name); a process name containing it
    # verbatim could collide with a namespaced process name once
    # mangled.
    if [[ "${processname}" == *"${DEBASHER_PROCESSNAME_NS_SEP_MANGLED}"* ]]; then
        echo "Error: process name ${processname} is not valid: it contains the reserved marker '${DEBASHER_PROCESSNAME_NS_SEP_MANGLED}'" >&2
        return 1
    fi

    return 0
}

########
debasher::_is_heredoc_process()
{
    local processname=$1

    # Search for a suitable function or variable to execute the process
    for i in "${!DEBASHER_PROCESS_VARNAMES[@]}"; do
        local provider=$(debasher::_search_heredoc_provider "${processname}" "${DEBASHER_PROCESS_FUNCNAMES[$i]}" "${DEBASHER_PROCESS_VARNAMES[$i]}")
        if [ -n "${provider}" ]; then
            echo "${provider}"
            return 0
        fi
    done

    return 1
}

########
# Python heredoc processes only: source prepended ahead of the
# heredoc's own text so it can "import debasher_runtime_lib" (and
# anything else installed alongside it, in the Python directory). It
# mirrors the sys.path.append(...) line the ".py:" suffix rule in
# engine/Makefile.am already adds for standalone installed Python
# tools, which a "python -c ..." heredoc invocation would otherwise
# never get. The Python directory of the package is left out: it holds
# the SDK, whose files would become top-level modules of the code of
# the user. Single-quoted Python string literals, deliberately, so
# this can be embedded as-is inside the outer double-quoted "-c"
# argument built by debasher::_create_heredoc_func_body below without
# any quote-escaping gymnastics.
debasher::_python_heredoc_sys_path_prelude()
{
    echo "import sys"$'\n'"sys.path.append('${debasher_pythondir}')"
}

########
debasher::_create_heredoc_func_body()
{
    local processname=$1
    local escaped_interpreter

    # Search for a suitable function or variable to execute the process
    for i in "${!DEBASHER_PROCESS_VARNAMES[@]}"; do
        local provider=$(debasher::_search_heredoc_provider "${processname}" "${DEBASHER_PROCESS_FUNCNAMES[$i]}" "${DEBASHER_PROCESS_VARNAMES[$i]}")
        if [ -n "${provider}" ]; then
            local provider_name=${provider% *}
            local provider_kind=${provider##* }
            printf -v escaped_interpreter '%q' "${DEBASHER_HEREDOC_INTERPRETERS[$i]}"

            # $(...) strips trailing newlines, so debasher::_python_heredoc_sys_path_prelude's
            # own trailing newline (if any) can't be relied on to separate it from the heredoc
            # text that follows: prelude_sep supplies that separator explicitly instead,
            # and stays empty (no stray blank line) for every other heredoc language.
            local prelude="" prelude_sep=""
            if [ "${DEBASHER_HEREDOC_LANGUAGES[$i]}" = "python" ]; then
                prelude=$(debasher::_python_heredoc_sys_path_prelude)
                prelude_sep=$'\n'
            fi

            if [ "${provider_kind}" = "func" ]; then
                echo "${escaped_interpreter} ${DEBASHER_HEREDOC_INTERPRETER_OPTS[$i]} \"${prelude}${prelude_sep}\$(${provider_name})\" ${DEBASHER_HEREDOC_EOP_MARKERS[$i]} \"\$@\""
            else
                echo "${escaped_interpreter} ${DEBASHER_HEREDOC_INTERPRETER_OPTS[$i]} \"${prelude}${prelude_sep}\${${provider_name}}\" ${DEBASHER_HEREDOC_EOP_MARKERS[$i]} \"\$@\""
            fi
            return 0
        fi
    done

    return 1
}

########
# The index in DEBASHER_HEREDOC_LANGUAGES of the language of the heredoc
# code of a process; returns 1 when the process has none.
debasher::_get_heredoc_language_index()
{
    local processname=$1

    local i
    for i in "${!DEBASHER_PROCESS_VARNAMES[@]}"; do
        if [ -n "$(debasher::_search_heredoc_provider "${processname}" "${DEBASHER_PROCESS_FUNCNAMES[$i]}" "${DEBASHER_PROCESS_VARNAMES[$i]}")" ]; then
            echo "${i}"
            return 0
        fi
    done

    return 1
}

########
# Whether `interpreter`, an interpreter that configure found, can be run:
# it is empty when configure found none.
debasher::_interpreter_is_usable()
{
    local interpreter=$1

    [ -n "${interpreter}" ] && command -v "${interpreter}" > /dev/null
}

########
# Defines the function of a process whose language, at index `idx` of
# DEBASHER_HEREDOC_LANGUAGES, needs an interpreter that was not found, as
# a function that fails with an error that says so, and records the
# process in DEBASHER_PROCESS_MISSING_INTERPRETER, so that loading the
# module does not need the interpreter and running the program is
# refused before any task starts.
debasher::_define_process_func_missing_interpreter()
{
    local processname=$1
    local idx=$2

    DEBASHER_PROCESS_MISSING_INTERPRETER["${processname}"]="${idx}"

    local escaped_message
    printf -v escaped_message '%q' "$(debasher::_missing_interpreter_message "${processname}" "${idx}")"
    eval "$processname() { echo ${escaped_message} >&2; return 1; }"
}

########
# The error for a process whose language, at index `idx` of
# DEBASHER_HEREDOC_LANGUAGES, needs an interpreter that was not found.
debasher::_missing_interpreter_message()
{
    local processname=$1
    local idx=$2
    local varname=${DEBASHER_HEREDOC_INTERPRETER_VARNAMES[$idx]}

    echo "Error: process ${processname} needs the interpreter of ${DEBASHER_HEREDOC_LANGUAGE_NAMES[$idx]} (${varname}), which configure did not find or which can no longer be run: install it and configure DeBasher again, giving its path if needed (./configure ${varname}=<path>). Aborting execution..."
}

########
debasher::_create_process_func_heredoc()
{
    local processname=$1

    local idx
    idx=$(debasher::_get_heredoc_language_index "${processname}") || return 1
    if ! debasher::_interpreter_is_usable "${DEBASHER_HEREDOC_INTERPRETERS[$idx]}"; then
        debasher::_define_process_func_missing_interpreter "${processname}" "${idx}"
        return 0
    fi

    local funcbody
    funcbody=$(debasher::_create_heredoc_func_body "${processname}") || return 1
    eval "$processname() { ${funcbody}; }"
}

########
debasher::_add_debasher_heredoc_process()
{
    local processname=$1

    # Heredoc code was provided for process
    debasher::_create_process_func_heredoc "${processname}" || return 1

    DEBASHER_RESOLVED_PROCESS_TYPE="${DEBASHER_HEREDOC_PROCESS_TYPE}"
}

########
debasher::_add_debasher_regular_process()
{
    local processname=$1

    # Check if function for process exists
    if ! debasher::_process_method_exists "${processname}" "${DEBASHER_PROCESS_METHOD_NAME_EXEC}"; then
        echo "Error: process ${processname} has not a function implementing it. Aborting execution..." >&2
        return 1
    fi

    DEBASHER_RESOLVED_PROCESS_TYPE="${DEBASHER_REGULAR_PROCESS_TYPE}"
}

########
# Renames elements of "$@" according to an "OLD:NEW[,OLD:NEW...]" map
# (a process spec's "alias_opt_map" attribute, see
# debasher::_create_process_func_alias) before delegating to an
# alias's implementation function. Lets an alias process declare its
# own option names (in its _explain_opts/_identify_cmdline_opts/
# _define_opts, unrelated to this function) while the process it
# aliases expects different ones. An argument matching no "OLD" is
# passed through unchanged.
#
# $1 - Name of the array variable to store the renamed arguments into.
# $2 - Option rename map ("OLD:NEW[,OLD:NEW...]").
# $3,...,$n - Arguments to rename (typically the alias's own "$@").
debasher::_rename_opt_args()
{
    local -n _debasher_renamed_args=$1
    local alias_opt_map=$2
    shift 2

    _debasher_renamed_args=()
    local arg pair old new replaced
    local IFS=','
    for arg in "$@"; do
        replaced="${arg}"
        for pair in ${alias_opt_map}; do
            old=${pair%%:*}
            new=${pair#*:}
            if [ "${arg}" = "${old}" ]; then
                replaced="${new}"
                break
            fi
        done
        _debasher_renamed_args+=("${replaced}")
    done
}

########
debasher::_create_process_func_alias()
{
    local processname=$1
    local process_alias=$2
    local alias_opt_map=$3

    if [ -z "${alias_opt_map}" ]; then
        eval "$processname() { ${process_alias} \"\$@\"; }"
    else
        eval "$processname() { local _debasher_renamed=(); debasher::_rename_opt_args _debasher_renamed '${alias_opt_map}' \"\$@\"; ${process_alias} \"\${_debasher_renamed[@]}\"; }"
    fi
}

########
# Validates an alias process's "alias_opt_map" attribute: each entry
# must be of the form "OLD:NEW", OLD and NEW must look like option
# names, and no OLD may be mapped more than once.
debasher::_validate_alias_opt_map()
{
    local processname=$1
    local alias_opt_map=$2

    local pair old new
    local -A seen
    local IFS=','
    for pair in ${alias_opt_map}; do
        if [[ "${pair}" != *:* ]]; then
            echo "Error: alias_opt_map entry '${pair}' for process ${processname} is not of the form OLD:NEW. Aborting execution..." >&2
            return 1
        fi

        old=${pair%%:*}
        new=${pair#*:}
        debasher::_optname_is_correct "alias_opt_map (process ${processname})" "${old}" || return 1
        debasher::_optname_is_correct "alias_opt_map (process ${processname})" "${new}" || return 1

        if [ -n "${seen[${old}]+x}" ]; then
            echo "Error: alias_opt_map for process ${processname} maps '${old}' more than once. Aborting execution..." >&2
            return 1
        fi
        seen[${old}]=1
    done
}

########
debasher::_add_debasher_alias_process()
{
    local processname=$1
    local process_alias=$2
    local alias_opt_map=$3

    # Check if alias is a valid process name
    if ! debasher::_is_valid_processname "${process_alias}" 2>/dev/null; then
        echo "Error: alias ${process_alias} for process ${processname} has not a valid name. Aborting execution..." >&2
        return 1
    fi

    # Check if exec function for alias exists
    if ! debasher::_process_method_exists "${process_alias}" "${DEBASHER_PROCESS_METHOD_NAME_EXEC}"; then
        echo "Error: alias ${process_alias} for process ${processname} has not a function implementing it (an alias of a heredoc process or of another alias has to be added after its target). Aborting execution..." >&2
        return 1
    fi

    # Validate alias_opt_map, if given
    if [ -n "${alias_opt_map}" ]; then
        debasher::_validate_alias_opt_map "${processname}" "${alias_opt_map}" || return 1
    fi

    # Create process function
    debasher::_create_process_func_alias "${processname}" "${process_alias}" "${alias_opt_map}"

    # An alias runs the code of its target, and so needs its interpreter
    if [[ -v 'DEBASHER_PROCESS_MISSING_INTERPRETER["${process_alias}"]' ]]; then
        DEBASHER_PROCESS_MISSING_INTERPRETER["${processname}"]="${DEBASHER_PROCESS_MISSING_INTERPRETER[${process_alias}]}"
    fi

    # Store alias information
    DEBASHER_RESOLVED_PROCESS_TYPE="${DEBASHER_ALIAS_PROCESS_TYPE}"
    DEBASHER_PROCESS_ALIAS_TARGETS["${processname}"]="${process_alias}"
}

########
# Index into DEBASHER_HEREDOC_FEXTS matching `extension`, also an
# index into DEBASHER_HEREDOC_LANGUAGES/_INTERPRETERS, since all three
# are synchronized by position. Returns 1 if `extension` isn't one of
# python/r/perl/groovy (bash is handled separately by this function's
# two callers, since it isn't a heredoc language at all).
debasher::_get_heredoc_index_for_extension()
{
    local extension=$1

    local i
    for i in "${!DEBASHER_HEREDOC_FEXTS[@]}"; do
        if [ "${extension}" = "${DEBASHER_HEREDOC_FEXTS[$i]}" ]; then
            echo "${i}"
            return 0
        fi
    done

    return 1
}

########
debasher::_get_interpreter_for_file()
{
    local file=$1
    local bfname=$("${BASENAME}" "${file}")

    # Extract the part after the last dot
    local extension="${bfname##*.}"

    if [ "${extension}" = "${DEBASHER_BASH_FEXT}" ]; then
        echo "${BASH}"
        return 0
    fi

    local idx
    idx=$(debasher::_get_heredoc_index_for_extension "${extension}") || return 1
    echo "${DEBASHER_HEREDOC_INTERPRETERS[$idx]}"
}

########
# Like debasher::_get_interpreter_for_file, but returns the Markdown
# fence language for documenting the file's contents (see
# debasher::_show_proc_implem_delegate in engine/debasher_lib_proc_doc.sh)
# rather than the interpreter to run it with.
debasher::_get_doc_language_for_file()
{
    local file=$1
    local bfname=$("${BASENAME}" "${file}")

    # Extract the part after the last dot
    local extension="${bfname##*.}"

    if [ "${extension}" = "${DEBASHER_BASH_FEXT}" ]; then
        echo "bash"
        return 0
    fi

    local idx
    idx=$(debasher::_get_heredoc_index_for_extension "${extension}") || return 1
    echo "${DEBASHER_HEREDOC_LANGUAGES[$idx]}"
}

########
debasher::_create_process_func_ext_alias()
{
    local processname=$1
    local process_ext_alias=$2
    local alias_opt_map=$3
    local interpreter_for_file=$(debasher::_get_interpreter_for_file "${process_ext_alias}")

    # A file of a language whose interpreter was not found still gives a
    # process, which fails when it runs (an extension of no known language
    # is refused below)
    local bfname=$("${BASENAME}" "${process_ext_alias}")
    local idx
    if [ "${bfname##*.}" != "${DEBASHER_BASH_FEXT}" ] \
           && idx=$(debasher::_get_heredoc_index_for_extension "${bfname##*.}") \
           && ! debasher::_interpreter_is_usable "${interpreter_for_file}"; then
        debasher::_define_process_func_missing_interpreter "${processname}" "${idx}"
        return 0
    fi

    if [ -n "${interpreter_for_file}" ]; then
        local escaped_interpreter
        printf -v escaped_interpreter '%q' "${interpreter_for_file}"
        local escaped_alias
        printf -v escaped_alias '%q' "${process_ext_alias}"
        if [ -z "${alias_opt_map}" ]; then
            eval "$processname() { ${escaped_interpreter} ${escaped_alias} \"\$@\"; }"
        else
            eval "$processname() { local _debasher_renamed=(); debasher::_rename_opt_args _debasher_renamed '${alias_opt_map}' \"\$@\"; ${escaped_interpreter} ${escaped_alias} \"\${_debasher_renamed[@]}\"; }"
        fi
    else
        echo "Error: external alias ${process_ext_alias} for process ${processname} is not valid: no suitable interpreter was found. Aborting execution..." >&2
        return 1
    fi
}

########
# Resolves `value` against `pfile_dir`, verifying the result names an
# existing file and canonicalizing it with realpath. An
# already-absolute `value` is used as the starting point instead of
# resolving it against `pfile_dir`, with a portability warning, but is
# still required to exist and still gets canonicalized the same way.
#
# $1 - Path to resolve (relative or absolute).
# $2 - Directory to resolve a relative `value` against: typically
#      the directory of the .sh that's relying on this resolution
#      (e.g. dirname of DEBASHER_PROGRAM_FUNC_FOR_MODULE_PFILE_STACK's
#      top, or a looked-up DEBASHER_PROCESS_PFILE_DIR entry, depending
#      on whether the caller runs while that stack still holds it).
# $3 - Short description of what this path is, used only in the
#      absolute-path warning (e.g. "external alias for process foo").
# $4 - Kind of path that has to exist: "file" (the default) or "dir".
#
# Echoes the resolved, canonical path and returns 0. Returns 1 and
# echoes nothing if no path of that kind exists, the caller is
# responsible for reporting that failure with a message fitting its own
# context.
debasher::_resolve_path_relative_to_pfile_dir()
{
    local value=$1
    local pfile_dir=$2
    local description=$3
    local kind=${4:-file}
    local resolved="${value}"

    if debasher::_is_absolute_path "${value}"; then
        echo "Warning: ${description} uses an absolute path (${value}). This program is not portable across machines" >&2
    else
        resolved="${pfile_dir}/${value}"
    fi

    debasher::_path_of_kind_exists "${resolved}" "${kind}" || return 1

    "${REALPATH}" "${resolved}"
}

########
debasher::_add_debasher_ext_alias_process()
{
    local processname=$1
    local process_ext_alias=$2
    local alias_opt_map=$3

    # Resolve alias to an external file, relative to the .sh that
    # declares it. DEBASHER_PROCESS_PFILE_DIR[processname] is already
    # populated at this point: debasher::add_debasher_process (which dispatches
    # here) sets it before doing so, from the same
    # DEBASHER_PROGRAM_FUNC_FOR_MODULE_PFILE_STACK entry this would
    # otherwise recompute. So this reads that one recorded value
    # instead of re-deriving it, the same way debasher::define_infile_opt
    # does later, from a point where the stack itself is no longer valid.
    local external_file
    if ! external_file=$(debasher::_resolve_path_relative_to_pfile_dir "${process_ext_alias}" "${DEBASHER_PROCESS_PFILE_DIR[${processname}]}" "external alias for process ${processname}"); then
        echo "Error: external alias ${process_ext_alias} for process ${processname} is not valid: file not found. Aborting execution..." >&2
        return 1
    fi

    # Validate alias_opt_map, if given
    if [ -n "${alias_opt_map}" ]; then
        debasher::_validate_alias_opt_map "${processname}" "${alias_opt_map}" || return 1
    fi

    # Create process function
    debasher::_create_process_func_ext_alias "${processname}" "${external_file}" "${alias_opt_map}" || return 1

    # Store alias information
    DEBASHER_RESOLVED_PROCESS_TYPE="${DEBASHER_EXT_ALIAS_PROCESS_TYPE}"
    DEBASHER_PROCESS_EXT_ALIAS_FILES["${processname}"]="${external_file}"
}

########
debasher::_print_process_entry()
{
    local processname=$1
    local process_computational_specs=$2
    local process_additional_specs=$3

    echo "${processname}" "${process_computational_specs}" "${DEBASHER_BEGIN_OF_ADDITIONAL_PROCSPECS_SEP}" "${process_additional_specs}"
}

########
# Checks the name of a process or of a sequential process, records the
# directory of the module that adds it, and builds its process function
# when it is a heredoc process or an alias, leaving its type in
# DEBASHER_RESOLVED_PROCESS_TYPE. Shared by debasher::add_debasher_process
# and debasher::add_debasher_seq_process, which register the name each
# in its own array.
#
# $1 - Name of the process.
# $2 - Additional specifications of the process.
#
# Returns 1, with an error, if the name is not valid or already taken,
# or if the process function cannot be built.
debasher::_resolve_process()
{
    local processname=$1
    local process_additional_specs=$2

    # Check correctness of process name (the check says why it is not)
    debasher::_is_valid_processname "${processname}" || return 1

    # Check if the name has already been taken by a process or a
    # sequential process
    if [[ -v 'DEBASHER_PROGRAM_PROCESSES["${processname}"]' || -v 'DEBASHER_SEQ_PROCESSES["${processname}"]' ]]; then
        echo "Error: process name ${processname} has already been defined. Aborting execution..." >&2
        return 1
    fi

    # Record which .sh directory added this process, while
    # DEBASHER_PROGRAM_FUNC_FOR_MODULE_PFILE_STACK still holds it (see
    # DEBASHER_PROCESS_PFILE_DIR's own declaration in debasher_lib.sh)
    DEBASHER_PROCESS_PFILE_DIR["${processname}"]=$("${DIRNAME}" "${DEBASHER_PROGRAM_FUNC_FOR_MODULE_PFILE_STACK[-1]}")

    # Treat heredoc code if provided
    if debasher::_is_heredoc_process "${processname}" >/dev/null; then
        debasher::_add_debasher_heredoc_process "${processname}" || return 1
        return 0
    fi

    # alias_opt_map is shared by alias and ext_alias: it is extracted
    # once, and whichever of the two (mutually exclusive) is present
    # gets it
    local process_alias_opt_map=$(debasher::extract_attr_from_process_additional_specs "${process_additional_specs}" "alias_opt_map")
    [ "${process_alias_opt_map}" = "${DEBASHER_ATTR_NOT_FOUND}" ] && process_alias_opt_map=""

    # Treat process alias if provided
    local process_alias=$(debasher::extract_attr_from_process_additional_specs "${process_additional_specs}" "alias")
    if [ "${process_alias}" != "${DEBASHER_ATTR_NOT_FOUND}" ]; then
        debasher::_add_debasher_alias_process "${processname}" "${process_alias}" "${process_alias_opt_map}" || return 1
        return 0
    fi

    # Treat process external alias if provided
    local process_ext_alias=$(debasher::extract_attr_from_process_additional_specs "${process_additional_specs}" "ext_alias")
    if [ "${process_ext_alias}" != "${DEBASHER_ATTR_NOT_FOUND}" ]; then
        debasher::_add_debasher_ext_alias_process "${processname}" "${process_ext_alias}" "${process_alias_opt_map}" || return 1
        return 0
    fi

    # alias_opt_map only makes sense alongside alias or ext_alias
    if [ -n "${process_alias_opt_map}" ]; then
        echo "Error: alias_opt_map given for process ${processname} without an alias or ext_alias attribute. Aborting execution..." >&2
        return 1
    fi

    # No heredoc nor aliases were given
    debasher::_add_debasher_regular_process "${processname}" || return 1
}

########
# Fails, with an error for each, if a process or a sequential process of
# the program needs an interpreter that was not found when DeBasher was
# configured: loading the module defines such a process anyway, so that
# the tools that only read the module work without the interpreter, and
# this check refuses a run before any of its tasks starts.
debasher::_check_process_interpreters()
{
    local processname
    local failed=0
    while IFS= read -r processname; do
        [ -n "${processname}" ] || continue
        debasher::_missing_interpreter_message "${processname}" "${DEBASHER_PROCESS_MISSING_INTERPRETER[${processname}]}" >&2
        failed=1
    done < <(printf '%s\n' "${!DEBASHER_PROCESS_MISSING_INTERPRETER[@]}" | "${SORT}")

    [ "${failed}" -eq 0 ]
}

########
# Fails, with an error, if a process has no method that declares its
# options: _explain_opts, or the older _explain_cmdline_opts.
debasher::_check_process_explains_opts()
{
    local processname=$1

    if [ "$(debasher::_get_explain_opts_funcname "${processname}")" = "${DEBASHER_FUNCT_NOT_FOUND}" ] \
           && [ "$(debasher::_get_explain_cmdline_opts_funcname "${processname}")" = "${DEBASHER_FUNCT_NOT_FOUND}" ]; then
        echo "Error: process ${processname} has no ${processname}${DEBASHER_PROCESS_METHOD_NAME_EXPLAIN_OPTS} method declaring its options. Aborting execution..." >&2
        return 1
    fi
}

########
# Fails, with an error for each, if a process defines a method that the
# engine no longer takes (DEBASHER_RETIRED_PROCESS_METHODS): ignoring it
# would run the module otherwise than its author meant.
debasher::_check_process_has_no_retired_methods()
{
    local processname=$1

    local method
    local failed=0
    for method in "${DEBASHER_RETIRED_PROCESS_METHODS[@]}"; do
        if debasher::_process_method_exists "${processname}" "${method}"; then
            echo "Error: process ${processname} defines ${processname}${method}, which DeBasher does not take: the output directory of a process is always named after the process. Remove the method. Aborting execution..." >&2
            failed=1
        fi
    done

    [ "${failed}" -eq 0 ]
}

########
# Public: Adds a process to a DeBasher program.
#
# $1 - Name of the process to add into the program.
# $2 - Computational specifications.
# $3 - Additional specifications for the process. Besides "force",
#      "processdeps", "alias" and "ext_alias", an "alias" or "ext_alias"
#      process may also carry an "alias_opt_map" attribute
#      ("OLD:NEW[,OLD:NEW...]") to rename its own option names into the
#      ones its aliased implementation expects (e.g.
#      "alias_opt_map=-l-a:-l"), invalid without "alias"/"ext_alias".
#      "sched", which only a sequential process has, is refused.
#
# Examples
#
#    debasher::add_debasher_process "file_writer" "cpus=1 mem=32 time=00:01:00"
#    debasher::add_debasher_process "my_proc" "cpus=1 mem=32 time=00:01:00" "alias=other_proc;alias_opt_map=-l-a:-l"
#
# The function registers the process in a variable used by the DeBasher
# library, and creates a wrapper function when an alias or heredoc code
# is provided. Additionally, the function also registers the initial
# specification for the process.
debasher::add_debasher_process()
{
    # Initialize variables
    local processname=$1
    local process_computational_specs=$2
    local process_additional_specs=$3

    # The scheduler of a process is that of the run: only a sequential
    # process names one of its own
    if [ "$(debasher::extract_attr_from_process_additional_specs "${process_additional_specs}" "sched")" != "${DEBASHER_ATTR_NOT_FOUND}" ]; then
        echo "Error: process ${processname} cannot have the additional specification sched, which only a sequential process has. Aborting execution..." >&2
        exit 1
    fi

    # Check the name and build the process function, aborting execution
    # if necessary
    debasher::_resolve_process "${processname}" "${process_additional_specs}" || exit 1

    # A process declares its options, and the method that does it is
    # also what tells a process apart from any other function of a
    # module, so it is required (a sequential process does not need it)
    debasher::_check_process_explains_opts "${processname}" || exit 1

    # A method that the engine no longer takes is refused, not ignored
    debasher::_check_process_has_no_retired_methods "${processname}" || exit 1

    DEBASHER_PROGRAM_PROCESSES["${processname}"]="${DEBASHER_RESOLVED_PROCESS_TYPE}"

    # Store process entry
    local process_entry=$(debasher::_print_process_entry "${processname}" "${process_computational_specs}" "${process_additional_specs}")
    DEBASHER_INITIAL_PROCESS_SPEC["${processname}"]="${process_entry}"

    # Check process limit
    local num_processes=$(debasher::_get_num_processes)
    if [ "${num_processes}" -gt "${DEBASHER_MAX_NUM_PROCESSES}" ]; then
        echo "Error: Maximum number of processes (${DEBASHER_MAX_NUM_PROCESSES}) exceeded" >&2
        exit 1
    fi
}

########
# Public: Adds a process to a DeBasher program.
#
# $1 - Name of the process to add into the program.
# $2 - Computational specifications.
# $3 - Additional specifications for the process. Besides "force",
#      "processdeps", "alias" and "ext_alias", an "alias" or "ext_alias"
#      process may also carry an "alias_opt_map" attribute
#      ("OLD:NEW[,OLD:NEW...]") to rename its own option names into the
#      ones its aliased implementation expects (e.g.
#      "alias_opt_map=-l-a:-l"), invalid without "alias"/"ext_alias".
#      "sched", which only a sequential process has, is refused.
#
# Examples
#
#    add_debasher_process "file_writer" "cpus=1 mem=32 time=00:01:00"
#    add_debasher_process "my_proc" "cpus=1 mem=32 time=00:01:00" "alias=other_proc;alias_opt_map=-l-a:-l"
#
# The function stores the process specification in
# DEBASHER_INITIAL_PROCESS_SPEC, which debasher_exec later uses to execute
# the program.
# Additionally, the function registers the process in a variable used
# by the DeBasher library, and creates a wrapper function when an
# alias or heredoc code is provided.
add_debasher_process() { debasher::add_debasher_process "$@"; }

########
# Fails, with an error, if the specifications of a sequential process
# carry an attribute that only a scheduled process can use: the
# additional specifications "processdeps" and "force", the computational
# specification "throttle", and a list of attempts in "mem" or "time",
# since a step runs once; or if its "sched" names no scheduler.
debasher::_check_seq_process_specs()
{
    local processname=$1
    local process_computational_specs=$2
    local process_additional_specs=$3

    local attr
    for attr in processdeps force; do
        if [ "$(debasher::extract_attr_from_process_additional_specs "${process_additional_specs}" "${attr}")" != "${DEBASHER_ATTR_NOT_FOUND}" ]; then
            echo "Error: sequential process ${processname} cannot have the additional specification ${attr}. Aborting execution..." >&2
            return 1
        fi
    done

    if [ "$(debasher::extract_attr_from_process_comp_specs "${process_computational_specs}" "throttle")" != "${DEBASHER_ATTR_NOT_FOUND}" ]; then
        echo "Error: sequential process ${processname} cannot have the computational specification throttle. Aborting execution..." >&2
        return 1
    fi

    local value
    for attr in mem time; do
        value=$(debasher::extract_attr_from_process_comp_specs "${process_computational_specs}" "${attr}")
        if [[ "${value}" == *,* ]]; then
            echo "Error: sequential process ${processname} gives a list of values for ${attr} (${value}), but a step runs only once. Aborting execution..." >&2
            return 1
        fi
    done

    value=$(debasher::extract_attr_from_process_additional_specs "${process_additional_specs}" "sched")
    case "${value}" in
        "${DEBASHER_ATTR_NOT_FOUND}"|"${DEBASHER_BUILTIN_SCHEDULER}"|"${DEBASHER_SLURM_SCHEDULER}")
            ;;
        *)
            echo "Error: sequential process ${processname} gives the scheduler ${value} in sched, which is not ${DEBASHER_BUILTIN_SCHEDULER} or ${DEBASHER_SLURM_SCHEDULER}. Aborting execution..." >&2
            return 1
            ;;
    esac
}

########
# Public: Adds a sequential process to a DeBasher program: a function
# that the engine never schedules, and that a task runs as a step with
# debasher::seq_execute or debasher::seq_execute_slurm.
#
# Its name and its process function are checked and built as those of
# a process are, so it can be a heredoc process or an alias, and its
# name cannot be that of a process or of another sequential process.
# Its steps run in the shell of the task, whatever the scheduler of the
# run, unless "sched=SLURM" sends them to Slurm through srun. Every
# computational specification is optional, and is only used when the
# step runs on Slurm, as options of srun. A resident program cannot have
# sequential processes.
#
# $1 - Name of the sequential process.
# $2 - Computational specifications. "throttle" and a list of values in
#      "mem" or "time" are refused.
# $3 - Additional specifications: "alias", "ext_alias" and
#      "alias_opt_map", as for a process, and "sched", the scheduler of
#      its steps ("BUILTIN", the default, or "SLURM"). "processdeps" and
#      "force" are refused.
#
# Examples
#
#    debasher::add_debasher_seq_process "transformation_b" "cpus=1 mem=64 time=00:05:00" "sched=SLURM"
debasher::add_debasher_seq_process()
{
    # Initialize variables
    local processname=$1
    local process_computational_specs=$2
    local process_additional_specs=$3

    # A resident program has no sequential processes: the work of a node
    # is in process_data, which replay runs again, and a step run from it
    # would run again with nothing that ties it to the run before
    if [ "${DEBASHER_PROGRAM_TYPE}" = "${DEBASHER_PROGRAM_TYPE_RESIDENT}" ]; then
        echo "Error: sequential process ${processname} cannot be added to a '${DEBASHER_PROGRAM_TYPE_RESIDENT}' program. Aborting execution..." >&2
        exit 1
    fi

    # Check the specifications and the name, and build the process
    # function, aborting execution if necessary
    debasher::_check_seq_process_specs "${processname}" "${process_computational_specs}" "${process_additional_specs}" || exit 1
    debasher::_resolve_process "${processname}" "${process_additional_specs}" || exit 1
    DEBASHER_SEQ_PROCESSES["${processname}"]="${DEBASHER_RESOLVED_PROCESS_TYPE}"

    # Store its specification, which debasher::seq_execute and
    # debasher::seq_execute_slurm read from the execution context
    DEBASHER_SEQ_PROCESS_SPEC["${processname}"]=$(debasher::_print_process_entry "${processname}" "${process_computational_specs}" "${process_additional_specs}")
}

########
# Public: Adds a sequential process to a DeBasher program: a function
# that the engine never schedules, and that the process function of a
# task runs as a step with seq_execute or seq_execute_slurm.
#
# Its name and its process function are checked and built as those of
# a process are, so its code can be a heredoc in Python, R, Perl or
# Groovy ("<name>_heredoc_py", ...) or an alias, and its name cannot be
# that of a process or of another sequential process. It needs no
# methods besides its process function. Its steps run in the shell of
# the task, whatever the scheduler of the run, unless "sched=SLURM"
# sends them to Slurm through srun. A resident program cannot have
# sequential processes.
#
# $1 - Name of the sequential process.
# $2 - Computational specifications, each optional ("cpus", "mem",
#      "time", "nodes", "account", "partition"), which become options of
#      srun when the step runs on Slurm. "throttle" and a list of values
#      in "mem" or "time" are refused.
# $3 - Additional specifications: "alias", "ext_alias" and
#      "alias_opt_map", as for a process, and "sched", the scheduler of
#      its steps ("BUILTIN", the default, or "SLURM"). "processdeps" and
#      "force" are refused.
#
# Examples
#
#    add_debasher_seq_process "transformation_b" "cpus=1 mem=64 time=00:05:00" "sched=SLURM"
add_debasher_seq_process() { debasher::add_debasher_seq_process "$@"; }

########
debasher::add_debasher_program()
{
    # Initialize variables
    local modname=$1

    # The module must have been loaded already: take the file it was
    # loaded from, since searching for the name again from the current
    # directory, which is not the one it was loaded from, could find a
    # different file
    local pfile
    if ! pfile=$(debasher::_get_loaded_module_fname "${modname}"); then
        echo "Error: debasher::add_debasher_program was given module ${modname}, which is not loaded; load it first with debasher::load_debasher_module. Aborting execution..." >&2
        exit 1
    fi

    # Execute the program function of the module in this shell, so that
    # the processes it adds are registered in the same program; a failure
    # stops the preparation, as one of debasher::add_debasher_process does
    debasher::_exec_program_func_for_module "${pfile}" || exit 1
}

########
# Public: Adds the program defined by another module to the current
# DeBasher program.
#
# $1 - Name of the module whose program is to be incorporated.
#
# Examples
#
#    load_debasher_module "debasher_array_example"
#
#    debasher_subprogram_example_program()
#    {
#        add_debasher_program "debasher_array_example"
#    }
#
# The function executes the ``program`` method of the given module,
# so that all of the processes added by that method become part of the
# program currently being defined. The module must have been previously
# loaded by means of the ``load_debasher_module`` API function; otherwise,
# or when the module has no ``program`` method or the method fails, the
# function aborts the execution.
add_debasher_program() { debasher::add_debasher_program "$@"; }

########
debasher::_get_num_processes()
{
    echo "${#DEBASHER_PROGRAM_PROCESSES[@]}"
}

########
# Prints the name of a sequential process of the program that sends its
# steps to Slurm, with "sched=SLURM", or nothing when there is none.
debasher::_get_slurm_seq_process()
{
    local processname
    for processname in "${!DEBASHER_SEQ_PROCESSES[@]}"; do
        if [ "$(debasher::_extract_sched_from_process_spec "${DEBASHER_SEQ_PROCESS_SPEC[${processname}]}")" = "${DEBASHER_SLURM_SCHEDULER}" ]; then
            echo "${processname}"
            return 0
        fi
    done
}

########
debasher::_program_uses_fifos()
{
    if [ "${#DEBASHER_PROGRAM_FIFOS[@]}" -eq 0 ]; then
        return 1
    else
        return 0
    fi
}

########
debasher::_get_number_of_program_fifos()
{
    echo "${#DEBASHER_PROGRAM_FIFOS[@]}"
}
