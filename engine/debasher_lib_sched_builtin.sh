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

##########################################
# SCHEDULER FUNCTIONS RELATED TO BUILTIN #
##########################################

########
# The start time of the process with id $1, with no blanks and in a form
# that depends neither on the locale nor on the time zone of whoever asks,
# so that the one recorded when a task is launched compares with the one
# read later by any tool. Fails when there is no such process, or no ps to
# ask.
debasher::_builtin_sched_pid_start_time()
{
    local pid=$1

    local start
    start=$(LC_ALL=C TZ=UTC0 "${PS}" -o lstart= -p "${pid}" 2> /dev/null) || return 1

    # Squeeze the blanks, the day of the month being padded with one
    local -a words
    read -r -a words <<< "${start}"
    [ ${#words[@]} -gt 0 ] || return 1
    local IFS="_"
    echo "${words[*]}"
}

########
# Warns, on the standard error, when there is no ps to ask: the id of a
# task is then its process id alone, and a process that later gets the
# process id of a task that has ended may be taken for it (see
# debasher::_builtin_sched_launch_id_info).
debasher::_builtin_sched_warn_if_no_ps()
{
    if ! command -v "${PS}" > /dev/null 2>&1; then
        echo "Warning: ps not found: the id of a task is its process id alone, and a process that later gets the process id of a task that has ended may be taken for it; install procps to tell them apart" >&2
    fi
}

########
# The id of a task that the built-in scheduler launched as process $1, as
# its .id file keeps it: "<pid>@<start time>". A process id alone does not
# name the task for good: once the task has ended, the system may give the
# same id to another process, which would then be taken for the task, as
# running and as what to stop. The start time tells them apart. Without ps
# to ask, the id is the process id alone; a process that has already ended
# when its start time is read gets an empty one, and is never taken for a
# running task.
debasher::_builtin_sched_launch_id_info()
{
    local pid=$1

    local start
    if start=$(debasher::_builtin_sched_pid_start_time "${pid}"); then
        echo "${pid}@${start}"
    elif kill -0 "${pid}" > /dev/null 2>&1; then
        echo "${pid}"
    else
        echo "${pid}@"
    fi
}

########
# Tells whether the task of the built-in scheduler that the id $1 names
# (see debasher::_builtin_sched_launch_id_info) still runs, echoing the
# process id to signal when it does. Whoever is about to signal a task asks
# it first, so that a process that later got the id of a task that has
# ended is never signalled: the status of a process (through
# debasher::_builtin_sched_id_exists), the scheduler when it launches a
# task again, debasher_stop, and debasher_stop_resident.
# A task runs while a process with that id exists, can be signalled by this
# user and, when the id has a start time, started at that time. A start
# time that cannot be read now, with no ps to ask, leaves the process id
# alone to decide, as does an id without one.
debasher::_builtin_sched_get_running_task_pid()
{
    local id_info=$1

    local pid=${id_info%%@*}
    kill -0 "${pid}" > /dev/null 2>&1 || return 1

    if [ "${id_info}" != "${pid}" ]; then
        local recorded=${id_info#*@}
        [ -n "${recorded}" ] || return 1
        local current
        if current=$(debasher::_builtin_sched_pid_start_time "${pid}"); then
            [ "${current}" = "${recorded}" ] || return 1
        fi
    fi

    echo "${pid}"
}

########
debasher::_builtin_sched_id_exists()
{
    local id_info=$1

    debasher::_builtin_sched_get_running_task_pid "${id_info}" > /dev/null
}

########
# Stops the tasks of a process that still run, among those that the ids in
# $1 name, and what the others left in their process groups.
# Returns 1, after trying every task, when one could not be stopped.
debasher::_builtin_sched_stop_process()
{
    # Initialize variables
    local ids_info=$1

    local id pid
    local exit_code=0
    for id in ${ids_info}; do
        if pid=$(debasher::_builtin_sched_get_running_task_pid "${id}"); then
            # A task may end between the question and the kill, which then
            # finds nothing to kill: a failure only if the task still runs.
            # Either way, the other tasks are stopped too
            if ! debasher::_stop_pid "${pid}" && debasher::_builtin_sched_get_running_task_pid "${id}" > /dev/null; then
                echo "Error while stopping process with id ${pid}" >&2
                exit_code=1
            fi
        else
            debasher::_builtin_sched_stop_task_leftovers "${id}"
        fi
    done

    return ${exit_code}
}

########
# Ends what is left in the process group of a task of the built-in
# scheduler whose leader, the process that the id $1 names, is gone: the
# background jobs of its process function and its mirror taps, which outlive
# a task that ends without returning from its process function. The
# process group of a task has the process id of its leader (see
# debasher::_stop_pid), and the system gives that number to no new process
# while the group has members, so a group with that number that still has
# members is the group of the task. An id whose process id names a process
# again is left alone: its group had no members when the number was given
# again.
debasher::_builtin_sched_stop_task_leftovers()
{
    local id_info=$1

    local pid=${id_info%%@*}
    kill -0 "${pid}" > /dev/null 2>&1 && return 0
    kill -9 -- "-${pid}" > /dev/null 2>&1 || true
}

########
debasher::_process_is_unfinished_but_runnable_builtin_sched()
{
    # Processes where the following is true are assigned this status:
    #  - process is an array of tasks
    #  - there are no tasks in progress: debasher::_get_process_status asks
    #    this only of a process that it did not find in progress
    #  - at least one task has been launched or cancelled
    #  - at least one task has been neither, and can start execution

    local dirname=$1
    local processname=$2

    # The tasks launched or cancelled, each counted once by its index,
    # from the names of their id files and cancellation markers: a task can
    # have both, when it was launched after an earlier run cancelled it
    local execdir=$(debasher::_get_prg_exec_dir_for_process "${dirname}" "${processname}")
    local -A handled_tasks=()
    local file idx
    for file in "${execdir}/${processname}"_*.${DEBASHER_ARRAY_TASKID_FEXT} \
                "${execdir}/${processname}"_*.${DEBASHER_CANCELLED_TASK_FEXT}; do
        [ -f "${file}" ] || continue
        idx=${file#"${execdir}/${processname}_"}
        handled_tasks[${idx%.*}]=1
    done
    local num_handled_tasks=${#handled_tasks[@]}

    # If no array task was launched or cancelled, process is not array or
    # it is not an unfinished one
    if [ ${num_handled_tasks} -eq 0 ]; then
        return 1
    fi

    # Check that not all array tasks were launched or cancelled, whether or
    # not any of them has finished: an array whose every task was launched
    # or cancelled, and some failed or were cancelled, is not runnable, and
    # the scheduler takes it as failed
    local num_array_tasks=$(debasher::_get_num_array_tasks "${dirname}" "${processname}")
    [ ${num_handled_tasks} -lt ${num_array_tasks} ]
}

########
debasher::_get_elapsed_time_for_process_builtin()
{
    local dirname=$1
    local processname=$2

    # Obtain number of tasks completed
    local num_tasks_completed=$(debasher::_get_num_tasks_completed "${dirname}" ${processname})

    if [ "${num_tasks_completed}" -gt 0 ]; then
        # Get number of array tasks
        local num_tasks=$(debasher::_get_num_array_tasks "${dirname}" "${processname}")
        case $num_tasks in
            0)  echo ${DEBASHER_UNKNOWN_ELAPSED_TIME_FOR_PROCESS}
                ;;
            1)  # Process is not a task array
                log_filename=$(debasher::_get_process_log_filename "${dirname}" ${processname})
                local difft=$(debasher::_get_elapsed_time_from_logfile "${log_filename}")
                echo ${difft}
                ;;
            *)  # Process is a task array
                debasher::_get_elapsed_time_for_array_process "${dirname}" "${processname}" debasher::_get_task_log_filename
                ;;
        esac
    else
        echo ${DEBASHER_UNKNOWN_ELAPSED_TIME_FOR_PROCESS}
    fi
}

########
debasher::_seq_execute_builtin()
{
    local process_to_launch=$1

    # Local, so that the process that runs the step finds its own directory
    # again when the step ends
    local module_dir
    module_dir=$(debasher::_get_module_dir_for_step "${process_to_launch}")
    local -x DEBASHER_PROCESS_MODULE_DIR="${module_dir}"

    # Execute process
    shift
    "${process_to_launch}" "$@" || return 1
}
