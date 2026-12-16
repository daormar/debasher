#!/usr/bin/env bats
#
# Unit tests for the functions of engine/debasher_stop.sh, on an output
# directory written by hand whose processes are real ones.

setup() {
    : "${ENGINE_BUILDDIR:?ENGINE_BUILDDIR must point at the built engine/ dir}"
    # The built engine, with the paths of the tools that it uses, loading its
    # parts from the build directory and not from where it is installed
    sed "s|^debasher_pkglibdir=.*|debasher_pkglibdir='${ENGINE_BUILDDIR}'|" "${ENGINE_BUILDDIR}/debasher_lib" > "${BATS_TEST_TMPDIR}/debasher_lib"
    source "${BATS_TEST_TMPDIR}/debasher_lib"
    # The functions of the tool alone, without its first lines, which load
    # the engine, and without the last ones, which run it
    eval "$(sed -n '/^print_desc()/,/^if \[ \$# -eq 0 \]/p' "${ENGINE_BUILDDIR}/debasher_stop" | sed '$d')"

    outdir="${BATS_TEST_TMPDIR}/out"
    mkdir "${outdir}"
    echo "debasher_exec --pfile prog.sh --outdir ${outdir} --sched BUILTIN" > "${outdir}/${DEBASHER_PRG_COMMAND_LINE_BASENAME}"
    # Loaded in a function, the arrays of the engine are local to it
    declare -gA DEBASHER_PROGRAM_PROCESSES=()
    p_given=0
    given_processname=""
    pids=()
}

teardown() {
    local pid
    for pid in "${pids[@]}"; do
        kill -9 -- "-${pid}" 2> /dev/null || true
    done
}

# Launches the process $1 of the run, in a process group of its own, as the
# built-in scheduler does
launch_process() {
    local execdir=$(debasher::_get_prg_exec_dir_for_process "${outdir}" "$1")
    mkdir -p "${execdir}"
    touch "$(debasher::_get_script_filename "${outdir}" "$1")"
    set -m
    sleep 60 > /dev/null 2>&1 3>&- &
    local pid=$!
    set +m
    disown "${pid}"
    pids+=("${pid}")
    debasher::_builtin_sched_launch_id_info "${pid}" > "$(debasher::_get_processid_filename "${outdir}" "$1")"
}

# Launches a run of the processes given
launch_run() {
    printf '%s cpus=1\n' "$@" > "${outdir}/${DEBASHER_PRG_PREF}.${DEBASHER_PROCSPEC_FEXT}"
    local processname
    for processname in "$@"; do
        launch_process "${processname}"
    done
}

# Makes $1 the Supervisor of the run, in its execution context and by what it
# does: while it lives, the stop of any other process ends with a new launch
# of that process
make_supervisor() {
    supervisor_of_run=$1
    echo "declare -A DEBASHER_RESIDENT_PROCESS_ROLES=([$1]=\"supervisor\" )" > "$(debasher::_get_exec_context_fname "${outdir}")"
    eval "stop_process_for_good() $(declare -f debasher::_stop_process | tail -n +2)"
    debasher::_stop_process() {
        stop_process_for_good "$1" || return 1
        if debasher::_process_is_in_progress "${outdir}" "${supervisor_of_run}"; then
            launch_process "${processname}"
        fi
    }
}

# Waits until no process of the run is in progress; fails after two seconds
wait_until_nothing_runs() {
    local i processname alive
    for i in {1..20}; do
        alive=0
        for processname in "${!DEBASHER_PROGRAM_PROCESSES[@]}"; do
            debasher::_process_is_in_progress "${outdir}" "${processname}" && alive=1
        done
        [ ${alive} -eq 0 ] && return 0
        sleep 0.1
    done
    return 1
}

# Waits until the process with the PID $1 is gone; fails after two seconds
wait_until_gone() {
    local i
    for i in {1..20}; do
        kill -0 "$1" 2> /dev/null || return 0
        sleep 0.1
    done
    return 1
}

# Stops a run of three processes whose Supervisor is $1, and checks that none
# of them runs after it
check_nothing_runs_after_a_stop() {
    launch_run node_a node_b node_c
    make_supervisor "$1"

    stop_run "${outdir}"

    wait_until_nothing_runs
}

# Each process in turn is the Supervisor, since the engine goes over the
# processes in an order of its own
@test "debasher_stop leaves no process relaunched, the first process being the Supervisor" {
    check_nothing_runs_after_a_stop node_a
}

@test "debasher_stop leaves no process relaunched, the second process being the Supervisor" {
    check_nothing_runs_after_a_stop node_b
}

@test "debasher_stop leaves no process relaunched, the third process being the Supervisor" {
    check_nothing_runs_after_a_stop node_c
}

@test "debasher_stop of one process leaves it to be relaunched, and the others running" {
    launch_run node_a node_b
    make_supervisor node_b
    p_given=1
    given_processname=node_a

    stop_run "${outdir}"

    debasher::_process_is_in_progress "${outdir}" node_a
    debasher::_process_is_in_progress "${outdir}" node_b
}

@test "debasher_stop stops a run with no Supervisor, with or without an execution context" {
    launch_run node_a node_b
    stop_run "${outdir}"
    wait_until_nothing_runs

    launch_run node_a node_b
    echo "declare -A DEBASHER_RESIDENT_PROCESS_ROLES" > "$(debasher::_get_exec_context_fname "${outdir}")"
    stop_run "${outdir}"
    wait_until_nothing_runs
}

@test "a task that ends just before it is killed is no failure, and the tasks after it are stopped" {
    launch_run gone alive
    local gone_id=$(cat "$(debasher::_get_processid_filename "${outdir}" gone)")
    local alive_id=$(cat "$(debasher::_get_processid_filename "${outdir}" alive)")
    # The kill of the first task finds that it has just ended
    eval "stop_pid_for_good() $(declare -f debasher::_stop_pid | tail -n +2)"
    debasher::_stop_pid() {
        stop_pid_for_good "$1"
        if [ "$1" = "${gone_id%%@*}" ]; then
            wait_until_gone "$1"
            return 1
        fi
    }

    debasher::_builtin_sched_stop_process "${gone_id} ${alive_id}"

    wait_until_gone "${alive_id%%@*}"
}

@test "a task that cannot be killed makes the stop fail, and the tasks after it are stopped" {
    launch_run stuck alive
    local stuck_id=$(cat "$(debasher::_get_processid_filename "${outdir}" stuck)")
    local alive_id=$(cat "$(debasher::_get_processid_filename "${outdir}" alive)")
    eval "stop_pid_for_good() $(declare -f debasher::_stop_pid | tail -n +2)"
    debasher::_stop_pid() {
        [ "$1" != "${stuck_id%%@*}" ] && stop_pid_for_good "$1"
    }

    run debasher::_builtin_sched_stop_process "${stuck_id} ${alive_id}"

    [ "${status}" -eq 1 ]
    [[ "${output}" == *"Error while stopping process with id ${stuck_id%%@*}"* ]]
    wait_until_gone "${alive_id%%@*}"
}
