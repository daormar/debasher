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

######################
# DEBASHER UTILITIES #
######################

########
debasher::debasher_version()
{
    echo "${debasher_pkgname} version: ${debasher_version}" >&2
}

########
debasher::_version_to_number()
{
    local ver=$1

    echo "$ver" | "${AWK}" -F. '{ printf("%03d%03d%03d\n", $1,$2,$3); }'
}

########
# Public: Tells whether a command of the last pipeline failed, which the
# exit status of a pipeline (that of its last command) does not tell. It
# has to be called right after the pipeline, before any other command.
#
# Examples
#
#   sort "${inf}" | uniq > "${outf}" ; debasher::pipe_fail || return 1
#
# Returns 1 if some command of the last pipeline exited with a non-zero
# status, 0 otherwise.
debasher::pipe_fail()
{
    # test if there is at least one command to exit with a non-zero status
    local pipestatus=${PIPESTATUS[*]}
    local pipe_status_elem
    for pipe_status_elem in ${pipestatus}; do
        if test ${pipe_status_elem} -ne 0; then
            return 1;
        fi
    done
    return 0
}

########
# Public: Tells whether a command of the last pipeline failed, which the
# exit status of a pipeline (that of its last command) does not tell. It
# has to be called right after the pipeline, before any other command.
#
# Examples
#
#   sort "${inf}" | uniq > "${outf}" ; pipe_fail || return 1
#
# Returns 1 if some command of the last pipeline exited with a non-zero
# status, 0 otherwise.
pipe_fail() { debasher::pipe_fail "$@"; }

########
debasher::_init_bash_shebang_var()
{
    echo "#!${BASH}"
}

########
debasher::_is_absolute_path()
{
    local file=$1
    case "$file" in
        /*) return 0
            ;;
        *) return 1
           ;;
    esac
}

########
debasher::_get_absolute_path()
{
  local relative_path=$1
  local current_dir="$(pwd)"
  local absolute_path=""

  if [[ "$relative_path" == /* ]]; then
    # If the relative path is already an absolute path
    absolute_path="$relative_path"
  else
    # If the relative path is not absolute, make it absolute
    absolute_path="$current_dir/$relative_path"
  fi

  # Normalize the path to handle any double slashes or dots
  absolute_path=$("${REALPATH}" "$absolute_path")

  echo "$absolute_path"
}

########
debasher::_get_absolute_path_existing()
{
    # IMPORTANT WARNING: This function just returns the given path if it
    # does not correspond with a existing file or directory.
    local file=$1

    # Check if an absolute path was given
    if debasher::_is_absolute_path "$file"; then
        echo "$file"
        return 0
    else
        # Check if path corresponds to a directory
        if [ -d "$file" ]; then
            local oldpwd=$PWD
            cd "$file"
            local result=${PWD}
            cd "$oldpwd"
            echo "$result"
            return 0
        else
            # Path corresponds to a file
            local oldpwd=$PWD
            local basetmp=$("$BASENAME" "$PWD/$file")
            local dirtmp=$("$DIRNAME" "$PWD/$file")
            # Check if directory containing the file exists
            if [ -d "$dirtmp" ]; then
                cd "$dirtmp"
                local result=${PWD}/${basetmp}
                cd "$oldpwd"
                echo "$result"
                return 0
            else
                # Directory containing the file does not exist, so it's
                # not possible to obtain the absolute path
                echo "$file"
                echo "get_absolute_path: absolute path could not be determined!" >&2
                return 1
            fi
        fi
    fi
}

########
debasher::_normalize_dirname()
{
    local dir=$1

    echo $(echo "${dir}/" | "$TR" -s "/")
}

########
debasher::_dirnames_are_equal()
{
    local dir1=$1
    local dir2=$2

    norm_dir1=$(debasher::_normalize_dirname "$dir1")
    norm_dir2=$(debasher::_normalize_dirname "$dir2")

    if [ "${norm_dir1}" = "${norm_dir2}" ]; then
        return 0
    else
        return 1
    fi
}

########
debasher::_expand_tildes()
{
    local str=$1
    str="${str/#\~/$HOME}"
    str="${str// \~/ $HOME}"
    echo "${str}"
}

########
debasher::_replace_str_elem_sep_with_blank()
{
    local sep=$1
    local str=$2
    local str_array
    local result

    IFS="$sep" read -r -a str_array <<< "${str}"

    result=${str_array[@]}

    echo "${result}"
}

########
debasher::_serialize_string_array()
{
    local str_array_name=$1[@]
    local str_array=("${!str_array_name}")
    local array_task_sep=$2
    local max_elems=$3
    local result=""
    local num_elem=0

    local str
    for str in "${str_array[@]}"; do
        # Check if number of elements has been exceeded
        if [ ! -z "${max_elems}" ]; then
            if [ ${num_elem} -ge ${max_elems} ]; then
                if [ ! -z "${result}" ]; then
                    result="${result}${array_task_sep}..."
                    break
                fi
            fi
        fi

        # Add new element
        if [ -z "${result}" ]; then
            result="${str}"
        else
            result="${result}${array_task_sep}${str}"
        fi

        num_elem=$((num_elem + 1))
    done

    echo "$result"
}

########
# Whether a shell function named $1 is defined. Only functions count: a
# command of the same name in the PATH does not, and the PATH is never
# searched, which is slow where it holds slow directories (those of
# Windows, under WSL2).
debasher::_func_exists()
{
    local funcname=$1

    declare -F "${funcname}" > /dev/null
}

########
debasher::_var_exists()
{
    local varname=$1

    if [ -v "${varname}" ]; then
        return 0
    else
        return 1
    fi
}

########
# Public: Writes an error message to the log of the task, that is, to the
# standard error.
#
# $1 - Message.
#
# Examples
#
#   debasher::errmsg "Input file not found"
#
# The function does not return any value
debasher::errmsg()
{
    local msg=$1
    echo "$msg" >&2
}

########
# Public: Writes an error message to the log of the task, that is, to the
# standard error.
#
# $1 - Message.
#
# Examples
#
#   errmsg "Input file not found"
#
# The function does not return any value
errmsg() { debasher::errmsg "$@"; }

########
# Public: Writes a message to the log of the task, that is, to the
# standard error.
#
# $1 - Message.
#
# Examples
#
#   debasher::logmsg "Cleaning directory..."
#
# The function does not return any value
debasher::logmsg()
{
    local msg=$1
    echo "$msg" >&2
}

########
# Public: Writes a message to the log of the task, that is, to the
# standard error.
#
# $1 - Message.
#
# Examples
#
#   logmsg "Cleaning directory..."
#
# The function does not return any value
logmsg() { debasher::logmsg "$@"; }

########
debasher::_log_err_msg()
{
    local msg=$1
    echo "${DEBASHER_LOG_ERR_MSG_START} $msg" >&2
}

########
debasher::_log_warning_msg()
{
    local msg=$1
    echo "${DEBASHER_LOG_WARNING_MSG_START} $msg" >&2
}

########
debasher::_log_warning_rerun()
{
    echo "${DEBASHER_RERUN_PROCESSES_WARNING}" >&2
}

########
# Prints the log files of the scheduler of the run, one per line and
# sorted. Given a task index, prints those of the tasks with that index in
# the array processes (<process>_<idx>.<log ext>) and those of the
# processes that are not arrays (<process>.<log ext>), leaving out the
# tasks with another index; without one, prints them all.
#
# $1 - Task index (optional).
debasher::_get_script_log_filenames()
{
    local task_idx=$1
    local exec_dirname=$(debasher::_get_prg_exec_dir)

    local sched=$(debasher::_get_scheduler)
    case $sched in
        ${DEBASHER_SLURM_SCHEDULER})
            debasher::_get_script_log_filenames_slurm "${exec_dirname}"
            ;;
        ${DEBASHER_BUILTIN_SCHEDULER})
            debasher_builtin_sched::_get_script_log_filenames "${exec_dirname}"
            ;;
    esac | debasher::_filter_script_log_filenames_by_task "${task_idx}" | "${SORT}"
}

########
# Filters a list of log files, one per line, keeping those of the given
# task index and those of the processes that are not arrays; with an
# empty index, keeps them all.
#
# $1 - Task index, or empty.
debasher::_filter_script_log_filenames_by_task()
{
    local task_idx=$1

    if [ -z "${task_idx}" ]; then
        "${CAT}"
    else
        "${AWK}" -v ext="${DEBASHER_SCHED_LOG_FEXT}" -v idx="${task_idx}" '
            {
                n = split($0, parts, "/")
                base = parts[n]
                if (base ~ ("_[0-9]+\\." ext "$")) {
                    if (base ~ ("_" idx "\\." ext "$")) print
                } else {
                    print
                }
            }'
    fi
}

########
debasher::_filter_errors_in_script_log_file()
{
    local prefix=$1
    local filename=$2

    "${GREP}" "${DEBASHER_LOG_ERROR_MSG_START}" "${filename}" | "${AWK}" -v prefix="${prefix}" '{printf"%s%s\n\n",prefix,$0}' ; debasher::pipe_fail || return 1
}

########
debasher::_filter_warnings_in_script_log_file()
{
    local prefix=$1
    local filename=$2

    "${GREP}" "${DEBASHER_LOG_WARNING_MSG_START}" "${filename}" | "${AWK}" -v prefix="${prefix}" '{printf"%s%s\n\n",prefix,$0}' ; debasher::pipe_fail || return 1
}

########
debasher::_create_script_log_file_errwarn_entry()
{
    local errpref=$1
    local warnpref=$2
    local format=$3
    local filename=$4

    case "${format}" in
        "md")
            echo "[${filename}](file://${filename})"
            echo ""
            debasher::_filter_errors_in_script_log_file "${errpref}" "${filename}"
            debasher::_filter_warnings_in_script_log_file "${warnpref}" "${filename}"
            ;;
        *)
            echo "File: ${filename}"
            if ! debasher::_filter_errors_in_script_log_file "${errpref}" "${filename}"; then
                if ! debasher::_filter_warnings_in_script_log_file "${warnpref}" "${filename}"; then
                    echo "NONE"
                fi
            fi
            ;;
    esac
}

########
# Prints the errors and warnings found in the log files of the scheduler
# of the run, one entry per log file, each with the given prefixes for
# errors and warnings and in the given format ("md" or plain). Given a
# task index, covers only the logs of the tasks with that index and those
# of the processes that are not arrays, as
# debasher::_get_script_log_filenames does.
#
# $1 - Prefix of each error.
# $2 - Prefix of each warning.
# $3 - Format ("md" or any other string for plain text).
# $4 - Task index (optional).
debasher::_filter_errwarns_in_script_log_files_pref()
{
    local errpref=$1
    local warnpref=$2
    local format=$3
    local task_idx=$4
    local i=0

    while read filename; do
        if [ ${i} -gt 0 ]; then
            echo ""
        fi

        debasher::_create_script_log_file_errwarn_entry "${errpref}" "${warnpref}" "${format}" "${filename}"

        i=$((i+1))
    done < <(debasher::_get_script_log_filenames "${task_idx}")
}

########
debasher::_filter_errwarns_in_script_log_files()
{
    debasher::_filter_errwarns_in_script_log_files_pref "" "" "md"
}

########
debasher::_replace_tilde_by_homedir()
{
    local file=$1

    if [ "${file:0:1}" = "~" ]; then
        echo "$HOME${file:1}"
    else
        echo "$file"
    fi
}

########
debasher::_file_exists()
{
    local file=$1
    if [ -f "$file" ]; then
        return 0
    else
        return 1
    fi
}

########
debasher::_dir_exists()
{
    local dir=$1
    if [ -d "$dir" ]; then
        return 0
    else
        return 1
    fi
}

########
# True if a path names an existing file (kind "file") or an existing
# directory (kind "dir").
#
# $1 - Path.
# $2 - Kind of path: "file" or "dir".
debasher::_path_of_kind_exists()
{
    local path=$1
    local kind=$2

    case "${kind}" in
        file) debasher::_file_exists "${path}" ;;
        dir) debasher::_dir_exists "${path}" ;;
        *) return 1 ;;
    esac
}

########
# Prints the word that names a kind of path in a message: "file" for
# kind "file", "directory" for kind "dir".
#
# $1 - Kind of path: "file" or "dir".
debasher::_path_kind_noun()
{
    local kind=$1

    if [ "${kind}" = "dir" ]; then
        echo "directory"
    else
        echo "file"
    fi
}

########
debasher::_convert_mem_value_to_mb()
{
    local mem_value=$1

    local len=${#mem_value}
    local len_m_one=$((len - 1))
    local mem_value_suff="${mem_value:${len_m_one}:1}"
    case ${mem_value_suff} in
        "K") local mem_value_wo_suff=${mem_value:0:${len_m_one}}
             expr ${mem_value_wo_suff} / 1024 || return 1
             ;;
        "M") echo ${mem_value:0:${len_m_one}}
             ;;
        "G") local mem_value_wo_suff=${mem_value:0:${len_m_one}}
             expr ${mem_value_wo_suff} \* 1024 || return 1
             ;;
        "T") local mem_value_wo_suff=${mem_value:0:${len_m_one}}
             expr ${mem_value_wo_suff} \* 1024 \* 1024 || return 1
             ;;
        *) echo ${mem_value}
           ;;
    esac
}

########
debasher::_str_is_positive_integer()
{
    local str=$1

    debasher::_str_is_natural_number "${str}" && [ "${str}" -gt 0 ]
}

########
debasher::_str_is_natural_number()
{
    local str=$1

    case $str in
        ''|*[!0-9]*) return 1 ;;
        *) return 0 ;;
    esac
}

########
debasher::_str_is_positive_number()
{
    local str=$1

    # Digits with at most one decimal point, and not zero
    [[ "${str}" =~ ^[0-9]*\.?[0-9]+$ ]] || [[ "${str}" =~ ^[0-9]+\.$ ]] || return 1
    [[ "${str}" =~ [1-9] ]]
}

########
# An option is "-" or "--" followed by an ASCII letter or an underscore,
# so that a value that starts with a dash, such as a negative number, is
# not taken for an option (see debasher::_optname_is_correct). The
# letters are listed one by one: in a UTF-8 locale, the range A-Z of a
# bracket expression may also match letters such as "é", and the Python
# tools of the engine apply the same rule with ASCII letters only.
debasher::_str_is_option()
{
    local str=$1
    local ascii_letters="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"

    [[ "${str}" =~ ^--?[${ascii_letters}_] ]]
}

########
debasher::_str_is_output_option()
{
    local str=$1
    if [ "${str:0:4}" = "-out" ] || [ "${str:0:5}" = "--out" ]; then
        return 0
    else
        return 1
    fi
}

########
debasher::_str_is_proc_out_opt_descriptor()
{
    local str=$1

    if [[ "${str}" == "${DEBASHER_PROC_OUT_OPT_DESCRIPTOR_NAME_PREFIX}"* ]]; then
        return 0
    else
        return 1
    fi
}

########
debasher::_str_is_val_descriptor()
{
    local str=$1

    if debasher::_is_absolute_path "${str}"; then
        local basename=$("${BASENAME}" "${str}")
        if [[ "${basename}" == "${DEBASHER_VALUE_DESCRIPTOR_NAME_PREFIX}"* ]]; then
            return 0
        else
            return 1
        fi
    else
        return 1
    fi
}

########
debasher::_str_trim()
{
    local var="$1"
    # Remove beginning and ending blanks
    var="${var#"${var%%[![:space:]]*}"}"
    var="${var%"${var##*[![:space:]]}"}"
    echo "$var"
}

########
debasher::_get_num_words_in_string()
{
    local str=$1
    echo "${str}" | "${WC}" -w
}

########
debasher::_get_first_n_fields_of_str()
{
    local str=$1
    local n_val=$2

    local result
    for field in ${str}; do
        if [ ${n_val} -eq 0 ]; then
            break
        else
            n_val=$((n_val - 1))
        fi

        if [ "${result}" = "" ]; then
            result="$field"
        else
            result="${result} ${field}"
        fi
    done

    echo $result
}

########
debasher::_get_debasher_exec_path()
{
    echo "${debasher_bindir}/debasher_exec"
}

########
# Finds the process whose method (named by its suffix, such as
# _define_opts) is in the call stack, and writes its name into the
# caller-provided variable. A function of the stack whose name merely
# ends in that suffix, such as a helper called io_define_opts, could be
# taken for a method of a process called io: the innermost function
# that is the method of a registered process is preferred, and the
# innermost match of any kind is used only when none is, as when a
# method is called outside of a program.
debasher::_get_processname_from_caller_nameref()
{
    local caller_method_name=$1
    local -n var_ref=$2

    local first_match=""
    local found=0
    local element
    for element in "${FUNCNAME[@]}"; do
        if [[ "$element" == *"${caller_method_name}" ]]; then
            local candidate=${element%"${caller_method_name}"}
            if [[ -v DEBASHER_PROGRAM_PROCESSES["${candidate}"] ]]; then
                var_ref=${candidate}
                return 0
            fi
            if [ ${found} -eq 0 ]; then
                first_match=${candidate}
                found=1
            fi
        fi
    done

    var_ref=${first_match}
    [ ${found} -eq 1 ]
}

########
debasher::_get_processname_from_caller()
{
    local caller_method_name=$1

    local processname
    debasher::_get_processname_from_caller_nameref "${caller_method_name}" processname || return 1
    echo "${processname}"
}

########
debasher::_get_process_funcname()
{
    local processname=$1
    local method_name=$2

    local process_function="${processname}${method_name}"
    echo ${process_function}
}

########
debasher::_get_process_varname()
{
    local processname=$1
    local var_name=$2

    local process_varname="${processname}${var_name}"
    echo ${process_varname}
}

########
# Succeeds when the process has the given method, printing nothing: the
# way to ask whether a method exists, while debasher::_search_process_func
# gives the name of the function to call.
debasher::_process_method_exists()
{
    local processname=$1
    local method_name=$2

    debasher::_func_exists "$(debasher::_get_process_funcname "${processname}" "${method_name}")"
}

########
# Prints the name of the function of the given method of a process, or
# DEBASHER_FUNCT_NOT_FOUND when the process has no such method, which is
# what the callers compare with. It always succeeds; to ask whether the
# method exists, debasher::_process_method_exists does.
debasher::_search_process_func()
{
    local processname=$1
    local method_name=$2

    local process_function=$(debasher::_get_process_funcname "${processname}" "${method_name}")
    if debasher::_func_exists "${process_function}"; then
        echo "${process_function}"
    else
        echo "${DEBASHER_FUNCT_NOT_FOUND}"
    fi
}

########
# Prints the name of the given variable of a process, or
# DEBASHER_VAR_NOT_FOUND when the process has no such variable, as
# debasher::_search_process_func does for a method.
debasher::_search_process_var()
{
    local processname=$1
    local var_name=$2

    local process_var=$(debasher::_get_process_varname "${processname}" "${var_name}")
    if debasher::_var_exists "${process_var}"; then
        echo "${process_var}"
    else
        echo "${DEBASHER_VAR_NOT_FOUND}"
    fi
}

########
# Looks up the code providing a HEREDOC process implementation, given
# the (distinct) suffixes identifying its language for each form (e.g.
# "_heredoc_py" and "_py"). A function with the func suffix is
# preferred, since it works regardless of whether "processname"
# contains a namespace separator; a variable with the var suffix is
# still accepted for backwards compatibility (a namespaced process
# name cannot be used to build a valid variable name, so this form is
# only usable for unnamespaced process names). Echoes "<name> func" or
# "<name> var" when found.
debasher::_search_heredoc_provider()
{
    local processname=$1
    local func_suffix=$2
    local var_suffix=$3

    local process_function=$(debasher::_get_process_funcname "${processname}" "${func_suffix}")
    if debasher::_func_exists "${process_function}"; then
        echo "${process_function} func"
        return 0
    fi

    local process_var=$(debasher::_get_process_varname "${processname}" "${var_suffix}")
    if debasher::_var_exists "${process_var}"; then
        echo "${process_var} var"
        return 0
    fi

    return 1
}

########
debasher::_search_process_func_nameref()
{
    local processname=$1
    local method_name=$2
    local -n var_ref=$3

    local process_function=$(debasher::_get_process_funcname "${processname}" "${method_name}")
    if debasher::_func_exists "${process_function}"; then
        var_ref="${process_function}"
    else
        var_ref="${DEBASHER_FUNCT_NOT_FOUND}"
    fi
}

########
# Prints funcname's exact original source text (from its header line
# through its own matching closing brace/closing token) byte for byte
# as written in the file that defines it, comments and indentation
# intact. Unlike "declare -f funcname" (used throughout
# debasher_lib_proc_doc.sh's debasher::_show_proc_* family), which
# reprints a reparsed, comment-stripped, re-indented reconstruction of
# the function: bash discards comments in its lexer before it ever
# builds the parsed function object, so no introspection of the
# function itself, declare -f included, can recover them; only the
# original file on disk can.
#
# Requires "shopt -s extdebug" to already be in effect (as callers of
# debasher::_collect_func_deps already arrange) so that "declare -F"
# reports the (file, line) where funcname's definition begins, instead
# of just its name. This is also what correctly finds funcname's real
# defining file even when it lives in a different file than the one the
# caller sourced directly (e.g. a process function pulled in via
# debasher::load_debasher_module).
#
# bash never reports where a function definition *ends*, so this finds
# it by growing a candidate slice of the defining file, one line at a
# time starting right at that start line, and asking a real "bash -n"
# whether the slice is already a complete, syntactically valid script on
# its own. funcname's own outermost compound command stays unbalanced at
# every shorter slice, so the first slice "bash -n" accepts is
# necessarily exactly funcname's own definition. Growing it further
# could go on to *also* validate later (e.g. once it swallows whatever
# follows funcname whole), so this deliberately scans from the shortest
# candidate upward one line at a time rather than bisecting for "the
# first valid slice": the valid/invalid sequence isn't monotonic past
# funcname's own end, so only a linear scan is guaranteed to land on the
# first one. The one shape this can't isolate is two function
# definitions sharing one physical line (since the scan works at line
# granularity, both come back as that whole shared line), but that
# isn't a style this package, or the frontend's own code editor, ever
# produces.
#
# Also includes any "# ..." comment block immediately preceding the
# function (a doc-comment for it, if the author wrote one) by
# walking backward from the start line while lines keep matching that
# shape, stopping at the first one that doesn't.
#
# Prints nothing and returns 1 if funcname isn't a real function,
# extdebug can't place it in a real file on disk (e.g. it was defined
# via eval rather than sourced from a file), or the scan reaches the end
# of the file without ever finding a balanced slice, which "declare
# -f" itself never fails to do for a real function, so this is only a
# defensive fallback for debasher_get_verbatim_func_source's caller to
# fall back to plain "declare -f" on.
debasher::_get_verbatim_func_source()
{
    local funcname=$1

    local func_meta
    func_meta=$(declare -F "${funcname}" 2>/dev/null)
    [ -z "${func_meta}" ] && return 1

    local fname start_line srcfile
    read -r fname start_line srcfile <<<"${func_meta}"
    [ -n "${srcfile}" ] && [ -f "${srcfile}" ] || return 1

    local total_lines
    total_lines=$("${WC}" -l <"${srcfile}")

    local end_line=""
    local n
    for ((n = start_line; n <= total_lines; n++)); do
        if "${SED}" -n "${start_line},${n}p" "${srcfile}" | bash -n 2>/dev/null; then
            end_line=$n
            break
        fi
    done
    [ -z "${end_line}" ] && return 1

    local doc_start=${start_line}
    local prev=$((start_line - 1))
    while [ "${prev}" -ge 1 ]; do
        local prev_line
        prev_line=$("${SED}" -n "${prev}p" "${srcfile}")
        case "${prev_line}" in
            \#*) doc_start=${prev}; prev=$((prev - 1)) ;;
            *) break ;;
        esac
    done

    "${SED}" -n "${doc_start},${end_line}p" "${srcfile}"
}

########
debasher::_copy_func()
{
    local existing_funcname=$1
    local new_funcname=$2

    [[ "$existing_funcname" =~ ^[a-zA-Z_][a-zA-Z0-9_]*$ ]] || return 1
    [[ "$new_funcname" =~ ^[a-zA-Z_][a-zA-Z0-9_]*$ ]] || return 1

    eval "$(echo "${new_funcname}()"; declare -f "${existing_funcname}" | tail -n +2)"
}

########
debasher::_get_module_funcname()
{
    local modname=$1
    local method_name=$2

    local mod_function="${modname}${method_name}"
    echo ${mod_function}
}

########
debasher::_print_array_elems()
{
    local arr_name=$1
    local arr_size=$2

    local i
    for ((i=0; i<$arr_size; i++)); do
        local element="${arr_name}[$i]"
        printf '%s\n' "${!element}"
    done
}

########
debasher::_split_file_in_blocks()
{
    local filename=$1
    local outpref=$2
    local num_lines=$3

    "${AWK}" -v lines_per_block="${num_lines}" -v outpref="${outpref}" 'BEGIN{block_count=0}
             {
              if ((NR-1)  % lines_per_block == 0) {
               output_file = outpref "_" (block_count);
               ++block_count
              }
              print > output_file;
             }' "${filename}"
}

########
debasher::_get_nth_file_line()
{
    local filename=$1
    local n=$2

    "${HEAD}" -n $n "${filename}" | "${TAIL}" -n 1
}

########
debasher::_get_exec_context_fname()
{
    local dirname=$1

    echo "${dirname}/${DEBASHER_EXEC_CONTEXT_BASENAME}"
}

########
# The time in milliseconds since the epoch. From Python, which the engine
# already needs: `date +%s%3N` is a GNU extension (a BSD date prints "%3N"
# as it is), and bash's EPOCHREALTIME needs bash 5, above the 4.3 that
# configure asks for.
debasher::_now_ms()
{
    "${PYTHON}" -c 'import time; print(time.time_ns() // 1000000)'
}

########
# The local date and time to the millisecond, "YYYY-MM-DD HH:MM:SS.mmm": the
# format of the lines that start and finish the log of a process. From
# Python, for the same reason as debasher::_now_ms.
debasher::_now_datetime_ms()
{
    "${PYTHON}" -c 'import datetime; print(datetime.datetime.now().isoformat(sep=" ", timespec="milliseconds"))'
}

########
# The milliseconds from the local date and time $1 to $2, both in the format
# of debasher::_now_datetime_ms. Returns 1, printing nothing, if either one is
# not in that format. The dates are taken as local time, so a change to or
# from daylight saving time between them is accounted for.
debasher::_datetime_diff_ms()
{
    "${PYTHON}" -c '
import datetime, sys
try:
    start, finish = (datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S.%f") for s in sys.argv[1:3])
except ValueError:
    sys.exit(1)
print(round((finish.timestamp() - start.timestamp()) * 1000))
' "$1" "$2"
}
