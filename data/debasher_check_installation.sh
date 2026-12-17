# *- bash -*

########
print_checks_failed_message()
{
    local tmpdir=$1

    echo "================================================"
    echo " There were failed checks!"
    echo " See additional information in ${tmpdir}"
    echo " Please report to "${debasher_bugreport}
    echo "================================================"
}

########
# Reports that the check of the program of the module `progname` is
# skipped, and why: something it needs is not available here.
print_skipped_check()
{
    local progname=$1
    local reason=$2

    echo "## Checking ${progname}.sh ... Skipped (${reason})"
    echo ""
}

########
# Whether a process can activate a conda environment here: configure found
# a conda executable, from which conda_activate loads the shell functions
# of conda, whatever this shell has.
conda_is_usable()
{
    test -n "${CONDA_CMD}" && test -f "${CONDA_CMD}" && test -x "${CONDA_CMD}"
}

########
# Counts a check by its status: 0 passed, 1 failed, 2 skipped (the check
# said so), 124 timed out.
count_check_status()
{
    case $1 in
        0) checks_passed=$((checks_passed + 1)) ;;
        1) checks_failed=$((checks_failed + 1)) ;;
        2) checks_skipped=$((checks_skipped + 1)) ;;
        124) checks_timedout=$((checks_timedout + 1)) ;;
    esac
}

########
check_program()
{
    local tmpdir=$1
    local progname=$2
    local outdirname=$3
    local sched=$4
    local bs_cpus=$5
    local bs_mem=$6
    local additional_opts=$7

    check_program_file "${tmpdir}" "${debasher_datadir}/programs/${progname}.sh" "${outdirname}" \
                       "${sched}" "${bs_cpus}" "${bs_mem}" "${additional_opts}"
}

########
# Runs the general program of the module `pfile` to its end, and checks that
# every process finished.
check_program_file()
{
    local tmpdir=$1
    local pfile=$2
    local outdirname=$3
    local sched=$4
    local bs_cpus=$5
    local bs_mem=$6
    local additional_opts=$7
    local outdir="${tmpdir}/${outdirname}"

    echo -n "## Checking $("${BASENAME}" "${pfile}") ... "

    local debasher_exec_out="${tmpdir}/${outdirname}_exec.out"
    "${debasher_bindir}/debasher_exec" --pfile "${pfile}" \
                                       --outdir "${outdir}" \
                                       --sched "${sched}" \
                                       --builtinsched-cpus "${bs_cpus}" \
                                       --builtinsched-mem "${bs_mem}" \
                                       --conda-support \
                                       ${additional_opts} \
                                       --wait > "${debasher_exec_out}" 2>&1
    local ret=$?
    # debasher_exec ends with 3 when a process of the program did not
    # finish, which fails the check as debasher_status does below
    if test $ret -eq 3 ; then
        ret=1
    fi
    if test $ret -eq 0 ; then
        local debasher_status_out="${tmpdir}/${outdirname}_status.out"
        "${TIMEOUT}" -v 10s "${debasher_bindir}/debasher_status" -d "${outdir}" > "${debasher_status_out}" 2>&1
        ret=$?
        # A program that debasher_status finds still in progress (2) or
        # unfinished (3), a process of it having failed, fails the check
        case $ret in
            2|3)
                ret=1
                ;;
        esac
    fi

    case $ret in
        0)
            echo "OK"
            echo ""
            return 0
            ;;
        1)
            echo "Failed"
            echo ""
            return 1
            ;;
        124)
            echo "Timed Out"
            echo ""
            return 124
            ;;
        *)
            echo "Unexepected error (code $ret), see additional information in ${tmpdir}, aborting..."
            echo ""
            exit 1
    esac
}

########
# Runs the resident program of the module `pfile`, whose DirectoryWatcher
# watches a directory of its own given with -watchdir, writes the file
# `file_name` there (under a hidden name first, so that it is complete once
# it appears), and checks that `expected_payload` comes out of the output
# FIFO `output_fifo`; then stops the program in order and checks that every
# process finished.
check_watched_program()
{
    local tmpdir=$1
    local pfile=$2
    local outdirname=$3
    local file_name=$4
    local output_fifo=$5
    local expected_payload=$6
    local outdir="${tmpdir}/${outdirname}"
    local watchdir="${tmpdir}/${outdirname}_watched"
    local status_out="${tmpdir}/${outdirname}_status.out"
    local output_file="${tmpdir}/${outdirname}_output.out"
    local timeout_secs=30
    local ret=0

    echo -n "## Checking $("${BASENAME}" "${pfile}") (resident) ... "

    "${MKDIR}" -p "${watchdir}"
    "${debasher_bindir}/debasher_exec" --pfile "${pfile}" \
                                       --outdir "${outdir}" \
                                       -watchdir "${watchdir}" \
                                       > "${tmpdir}/${outdirname}_exec.out" 2>&1 || ret=1

    if test $ret -eq 0 ; then
        wait_for_every_process "${outdir}" "inprogress" ${timeout_secs} "${status_out}" || ret=124
    fi

    local reader_pid=""
    if test $ret -eq 0 ; then
        local output_path=$("${FIND}" "${outdir}/__fifos__" -name "${output_fifo}")
        "${CAT}" "${output_path}" > "${output_file}" &
        reader_pid=$!

        echo "a line" > "${watchdir}/.${file_name}"
        "${MV}" "${watchdir}/.${file_name}" "${watchdir}/${file_name}"

        ret=124
        local i
        for ((i = 0; i < timeout_secs; i++)); do
            if "${GREP}" -q -F "\"payload\": ${expected_payload}}" "${output_file}" 2>/dev/null; then
                ret=0
                break
            fi
            "${SLEEP}" 1
        done
    fi

    "${debasher_bindir}/debasher_stop_resident" -d "${outdir}" --timeout ${timeout_secs} \
                                                > "${tmpdir}/${outdirname}_stop.out" 2>&1
    if test $? -ne 0 && test $ret -eq 0 ; then
        ret=1
    fi
    if test $ret -eq 0 ; then
        wait_for_every_process "${outdir}" "finished" ${timeout_secs} "${status_out}" || ret=1
    fi

    if test -n "${reader_pid}" ; then
        kill "${reader_pid}" 2>/dev/null
        wait "${reader_pid}" 2>/dev/null
    fi

    case $ret in
        0)
            echo "OK"
            ;;
        124)
            echo "Timed Out"
            ;;
        *)
            echo "Failed"
            ;;
    esac
    echo ""
    return $ret
}

########
# Check that the resident program `pfile` around readfish, webui_readfish,
# launched with its stand-in of readfish and watching a directory, carries a
# note written into the external input of Acquire and the summary of a text
# file of read lengths left in the watched directory to its timeline; then
# stop it in order and check that every process finished.
check_readfish_program()
{
    local tmpdir=$1
    local pfile=$2
    local outdirname=$3
    local outdir="${tmpdir}/${outdirname}"
    local watchdir="${tmpdir}/${outdirname}_watched"
    local status_out="${tmpdir}/${outdirname}_status.out"
    local output_file="${tmpdir}/${outdirname}_output.out"
    local timeout_secs=60
    local ret=0

    echo -n "## Checking $("${BASENAME}" "${pfile}") (resident) ... "

    "${MKDIR}" -p "${watchdir}"
    "${debasher_bindir}/debasher_exec" --pfile "${pfile}" \
                                       --outdir "${outdir}" \
                                       -watchdir "${watchdir}" \
                                       > "${tmpdir}/${outdirname}_exec.out" 2>&1 || ret=1

    if test $ret -eq 0 ; then
        wait_for_every_process "${outdir}" "inprogress" ${timeout_secs} "${status_out}" || ret=124
    fi

    local reader_pid=""
    if test $ret -eq 0 ; then
        local fifos_dir="${outdir}/__fifos__"
        local notes_path=$("${FIND}" "${fifos_dir}" -name "notes")
        local output_path=$("${FIND}" "${fifos_dir}" -name "timeline")
        "${CAT}" "${output_path}" > "${output_file}" &
        reader_pid=$!

        # A note by hand follows the path of the events of readfish, and a
        # file of read lengths the path of the files of the sequencer: one
        # batch run of webui_read_lengths, whose summary Report records
        "${TIMEOUT}" ${timeout_secs}s "${BASH}" -c 'printf "{\"type\": \"DATA\", \"payload\": %s}\n" "$1" > "$2"' \
                _ '{"text":"by hand"}' "${notes_path}" || ret=124
        printf '300\n500\n4000\n8000\n' > "${watchdir}/.first.txt"
        "${MV}" "${watchdir}/.first.txt" "${watchdir}/first.txt"

        if test $ret -eq 0 ; then
            ret=124
            local i
            for ((i = 0; i < timeout_secs; i++)); do
                if "${GREP}" -q -F '"payload": {"kind": "note", "text": "by hand"}}' "${output_file}" 2>/dev/null \
                   && "${GREP}" -q -F '"run": "first", "status": "finished", "exit_code": 0, "file": ' "${output_file}" 2>/dev/null \
                   && "${GREP}" -q -F '"count": 4, "total_bases": 12800, "median": 2250, "n50": 8000, "short_fraction": 0.5}}' "${output_file}" 2>/dev/null; then
                    ret=0
                    break
                fi
                "${SLEEP}" 1
            done
        fi
    fi

    "${debasher_bindir}/debasher_stop_resident" -d "${outdir}" --timeout ${timeout_secs} \
                                                > "${tmpdir}/${outdirname}_stop.out" 2>&1
    if test $? -ne 0 && test $ret -eq 0 ; then
        ret=1
    fi
    if test $ret -eq 0 ; then
        wait_for_every_process "${outdir}" "finished" ${timeout_secs} "${status_out}" || ret=1
    fi

    if test -n "${reader_pid}" ; then
        kill "${reader_pid}" 2>/dev/null
        wait "${reader_pid}" 2>/dev/null
    fi

    case $ret in
        0)
            echo "OK"
            ;;
        124)
            echo "Timed Out"
            ;;
        *)
            echo "Failed"
            ;;
    esac
    echo ""
    return $ret
}

########
# Runs debasher_test on the program directory `prgdir`, with the options
# `test_opts` if given, which passes when every test passes or the program
# has none. The check is skipped when the tool of a kind of test that the
# program has is given neither by configure nor by DEBASHER_BATS or
# DEBASHER_PYTEST.
check_business_tests()
{
    local tmpdir=$1
    local prgdir=$2
    local test_opts=$3
    local name=$("${BASENAME}" "${prgdir}")

    local tool
    for tool in bats pytest; do
        # The tool that debasher_test would run: the one given in
        # DEBASHER_BATS or DEBASHER_PYTEST, or else the one of configure
        local pattern="*.bats" path="${DEBASHER_BATS:-${BATS}}"
        if [ "${tool}" = "pytest" ]; then
            pattern="test_*.py"
            path="${DEBASHER_PYTEST:-${PYTEST}}"
        fi
        if [ -z "${path}" ] && [ -n "$("${FIND}" "${prgdir}/test" -maxdepth 1 -name "${pattern}" 2> /dev/null)" ]; then
            echo "## Checking the business tests of ${name} ... Skipped (${tool} not found)"
            echo ""
            return 2
        fi
    done

    echo -n "## Checking the business tests of ${name}${test_opts:+ (${test_opts})} ... "
    local test_out="${tmpdir}/${name}_test.out"
    "${debasher_bindir}/debasher_test" ${test_opts} "${prgdir}" > "${test_out}" 2>&1
    case $? in
        0)
            echo "OK"
            echo ""
            return 0
            ;;
        77)
            echo "OK (no tests)"
            echo ""
            return 0
            ;;
        *)
            echo "Failed"
            # The end of the output of the tests, where pytest and bats say
            # which test failed and why, since the file is not at hand where
            # this check runs unattended
            echo "### Last lines of ${test_out}:"
            "${TAIL}" -n 40 "${test_out}"
            echo ""
            return 1
            ;;
    esac
}

########
# Checks that debasher_test refuses the directory `dir`, which is not a
# program directory, with the status of tests that could not be run
check_business_tests_refused()
{
    local tmpdir=$1
    local dir=$2

    echo -n "## Checking that debasher_test refuses a directory that is not a program directory ... "
    "${debasher_bindir}/debasher_test" "${dir}" > "${tmpdir}/debasher_test_refused.out" 2>&1
    if [ $? -eq 2 ]; then
        echo "OK"
        echo ""
        return 0
    else
        echo "Failed"
        echo ""
        return 1
    fi
}

########
# Builds the program described with the Python SDK as `progname`, from its
# installed directory, into ${tmpdir}/${progname}_build, with
# debasher_build; prints the failure when it fails.
build_sdk_program()
{
    local tmpdir=$1
    local progname=$2
    local srcdir="${debasher_datadir}/sdk_programs/python/${progname}"
    local builddir="${tmpdir}/${progname}_build"

    echo -n "## Building ${progname}.py ... "
    if "${debasher_bindir}/debasher_build" "${srcdir}/${progname}.py" -o "${builddir}" \
           > "${tmpdir}/${progname}_build.out" 2>&1; then
        echo "OK"
        echo ""
        return 0
    else
        echo "FAILED"
        echo ""
        "${CAT}" "${tmpdir}/${progname}_build.out"
        echo ""
        return 1
    fi
}

########
# Waits up to `seconds` for debasher_status to report every process of the
# run in `outdir` with the status counted by `field` in its summary
# ("inprogress" or "finished"), keeping its last output in `status_out`.
wait_for_every_process()
{
    local outdir=$1
    local field=$2
    local seconds=$3
    local status_out=$4
    local i summary total count

    for ((i = 0; i < seconds; i++)); do
        "${debasher_bindir}/debasher_status" -d "${outdir}" > "${status_out}" 2>&1
        summary=$("${GREP}" "SUMMARY" "${status_out}")
        total=$("${ECHO}" "${summary}" | "${SED}" 's/.*num_processes= \([0-9]*\).*/\1/')
        count=$("${ECHO}" "${summary}" | "${SED}" "s/.* ${field}= \([0-9]*\).*/\1/")
        if [ -n "${total}" ] && [ "${total}" -gt 0 ] && [ "${count}" = "${total}" ]; then
            return 0
        fi
        "${SLEEP}" 1
    done
    return 1
}

########
# Checks the resident program of the module `pfile`, which does not end on
# its own: launches it, waits until every node is alive, and stops it with
# debasher_stop_resident, after which every node has to be finished. Given an external
# input `input_fifo`, it also writes each of `input_payloads` into it as a
# DATA message, and waits until the output read outside the program
# `output_fifo` carries a DATA message whose payload is `expected_payload`.
check_resident_program()
{
    local tmpdir=$1
    local pfile=$2
    local outdirname=$3
    local input_fifo=$4
    local input_payloads=$5
    local output_fifo=$6
    local expected_payload=$7
    local outdir="${tmpdir}/${outdirname}"
    local status_out="${tmpdir}/${outdirname}_status.out"
    local timeout_secs=30
    local ret=0

    echo -n "## Checking $("${BASENAME}" "${pfile}") (resident) ... "

    # debasher_exec returns once the nodes are launched, which go on
    # running.
    "${debasher_bindir}/debasher_exec" --pfile "${pfile}" \
                                       --outdir "${outdir}" \
                                       > "${tmpdir}/${outdirname}_exec.out" 2>&1 || ret=1

    if test $ret -eq 0 ; then
        wait_for_every_process "${outdir}" "inprogress" ${timeout_secs} "${status_out}" || ret=124
    fi

    local reader_pid=""
    if test $ret -eq 0 && test -n "${input_fifo}" ; then
        local fifos_dir="${outdir}/__fifos__"
        local input_path=$("${FIND}" "${fifos_dir}" -name "${input_fifo}")
        local output_path=$("${FIND}" "${fifos_dir}" -name "${output_fifo}")
        local output_file="${tmpdir}/${outdirname}_output.out"

        # Something outside has to read an output read outside the program,
        # or its node's outbound backlog grows.
        "${CAT}" "${output_path}" > "${output_file}" &
        reader_pid=$!

        # Opening the fifo waits for its node to open its end, so each
        # write is bounded in time.
        local payload
        for payload in ${input_payloads}; do
            "${TIMEOUT}" ${timeout_secs}s "${BASH}" -c 'printf "{\"type\": \"DATA\", \"payload\": %s}\n" "$1" > "$2"' \
                    _ "${payload}" "${input_path}" || { ret=124; break; }
        done

        if test $ret -eq 0 ; then
            ret=124
            local i
            for ((i = 0; i < timeout_secs; i++)); do
                if "${GREP}" -q -F "\"payload\": ${expected_payload}}" "${output_file}" 2>/dev/null; then
                    ret=0
                    break
                fi
                "${SLEEP}" 1
            done
        fi
    fi

    # Stopped in any case, so that nothing is left running: after --timeout,
    # debasher_stop_resident falls back to a hard kill, and fails.
    "${debasher_bindir}/debasher_stop_resident" -d "${outdir}" --timeout ${timeout_secs} \
                                                > "${tmpdir}/${outdirname}_stop.out" 2>&1
    if test $? -ne 0 && test $ret -eq 0 ; then
        ret=1
    fi
    if test $ret -eq 0 ; then
        wait_for_every_process "${outdir}" "finished" ${timeout_secs} "${status_out}" || ret=1
    fi

    # The node closes its end when it stops, which ends the reader; one
    # left waiting is not.
    if test -n "${reader_pid}" ; then
        kill "${reader_pid}" 2>/dev/null
        wait "${reader_pid}" 2>/dev/null
    fi

    case $ret in
        0)
            echo "OK"
            ;;
        124)
            echo "Timed Out"
            ;;
        *)
            echo "Failed"
            ;;
    esac
    echo ""
    return $ret
}

########
# Waits until the file `path` exists while the process `pid` runs, for
# `secs` seconds at most; returns 0 when the file exists, 1 otherwise.
wait_for_file()
{
    local path=$1
    local pid=$2
    local secs=$3

    local i
    for ((i = 0; i < secs * 10; i++)); do
        test -f "${path}" && return 0
        kill -0 "${pid}" 2> /dev/null || return 1
        "${SLEEP}" 0.1
    done
    test -f "${path}"
}

########
# Speaks to the installed MCP server over its standard input and output as an
# agent does: initializes the session, lists the tools, shows the program and
# changes the description of one of its processes. Takes the command of the
# MCP server, the URL of the backend, the home directory of the program, the
# name of the process, its description as saved and the new description; the
# MCP server finds the token file under the XDG_RUNTIME_DIR of the caller.
# Prints what went wrong and returns non-zero, or returns 0; a server that
# does not answer within a minute fails.
talk_to_mcp_server()
{
    local mcp=$1
    local url=$2
    local home=$3
    local process=$4
    local saved_description=$5
    local description=$6

    "${TIMEOUT}" 60 "${PYTHON}" - "${mcp}" "${url}" "${home}" "${process}" "${saved_description}" "${description}" <<'EOF'
import json, subprocess, sys

mcp, url, home, process, saved_description, description = sys.argv[1:7]
server = subprocess.Popen([mcp, "--url", url], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
next_id = 0

def send(method, params, notification=False):
    global next_id
    message = {"jsonrpc": "2.0", "method": method, "params": params}
    if not notification:
        next_id += 1
        message["id"] = next_id
    server.stdin.write(json.dumps(message) + "\n")
    server.stdin.flush()
    if notification:
        return None
    # The server answers each request on a line of its own
    while True:
        line = server.stdout.readline()
        if not line:
            sys.exit(f"the MCP server ended before it answered {method}")
        answer = json.loads(line)
        if answer.get("id") == next_id:
            if "error" in answer:
                sys.exit(f"{method}: {answer['error']}")
            return answer["result"]

def call(tool, arguments):
    result = send("tools/call", {"name": tool, "arguments": arguments})
    text = "\n".join(part.get("text", "") for part in result.get("content", []))
    if result.get("isError"):
        sys.exit(f"{tool}: {text}")
    return text

try:
    send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "debasher_check_installation", "version": "1"}})
    send("notifications/initialized", {}, notification=True)
    tools = {tool["name"] for tool in send("tools/list", {})["tools"]}
    for tool in ("get_program", "update_process", "run_program"):
        if tool not in tools:
            sys.exit(f"tools/list: no tool {tool}")
    # The description is on the line of the process alone, not in the name
    # of the program or of its home directory
    if saved_description not in call("get_program", {"home_dir": home}):
        sys.exit(f"get_program: the process {process} is not shown")
    call("update_process", {"home_dir": home, "process": process, "changes": {"description": description}})
finally:
    server.stdin.close()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
EOF
}

########
# Runs the installed MCP server against a backend started for the check, on
# a copy of webui_hello_world: the MCP server, bundled with everything it
# needs, finds Node.js, reads the token from the token file of the port,
# shows the program and saves an edit, which the topology file then holds.
# Takes the temporary directory of the checks; prints the result and returns
# 0 (passed), 1 (failed) or 2 (skipped: no Node.js, or no Python packages of
# the web UI). The token file names the start of the backend as ps gives it,
# so without ps the check fails.
check_mcp_server()
{
    local tmpdir=$1
    local dir="${tmpdir}/mcp_server"
    local home="${dir}/webui_hello_world"
    local log="${dir}/debasher_webui.log"
    local description="Changed by the MCP server"

    echo -n "## Checking debasher_mcp against debasher_webui ... "
    "${MKDIR}" -p "${dir}/run"
    "${CP}" -r "${debasher_datadir}/webui_programs/webui_hello_world" "${home}"

    # The launcher finds no Node.js, or the bundle does not start
    if ! "${debasher_bindir}/debasher_mcp" --help > "${dir}/debasher_mcp_help.out" 2>&1; then
        if "${GREP}" -q "debasher_mcp needs Node.js" "${dir}/debasher_mcp_help.out"; then
            echo "Skipped (Node.js not found)"
            echo ""
            return 2
        fi
        echo "Failed: debasher_mcp --help failed (see ${dir}/debasher_mcp_help.out)"
        echo ""
        return 1
    fi

    # A free port, which the backend takes right after
    local port
    port=$("${PYTHON}" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')

    # The token file goes under XDG_RUNTIME_DIR, here that of the check, where
    # debasher_mcp looks for it too
    XDG_RUNTIME_DIR="${dir}/run" "${debasher_bindir}/debasher_webui" --port "${port}" > "${log}" 2>&1 &
    local pid=$!
    if ! wait_for_file "${dir}/run/debasher/webui-${port}.token" "${pid}" 30; then
        kill "${pid}" 2> /dev/null
        wait "${pid}" 2> /dev/null
        if "${GREP}" -q "Python packages required by the web interface are not installed" "${log}"; then
            echo "Skipped (the Python packages of the web UI are not installed)"
            echo ""
            return 2
        fi
        echo "Failed: debasher_webui did not start (see ${log})"
        echo ""
        return 1
    fi

    local ret=0
    local out="${dir}/debasher_mcp.out"
    if ! XDG_RUNTIME_DIR="${dir}/run" talk_to_mcp_server "${debasher_bindir}/debasher_mcp" \
         "http://127.0.0.1:${port}" "${home}" "hello_world" "Prints a greeting." "${description}" > "${out}" 2>&1; then
        echo "Failed: $("${TAIL}" -n 1 "${out}")"
        ret=1
    elif ! "${GREP}" -q "${description}" "${home}/program.yaml"; then
        echo "Failed: the edit is not in ${home}/program.yaml"
        ret=1
    else
        echo "OK"
    fi
    kill "${pid}" 2> /dev/null
    wait "${pid}" 2> /dev/null
    echo ""
    return $ret
}

########
# Check the DeBasher package

# Create directory for temporary files
echo "# Creating directory for temporary files..."
echo ""
tmpdir=$(mktemp -d $HOME/debasher_installcheck_XXXXXX)
# trap "rm -rf $tmpdir 2>/dev/null" EXIT
echo "Temporary files will be stored in ${tmpdir}"
echo ""

# Start checks
echo "# Checks using BUILTIN Scheduler"
echo ""
checks_passed=0
checks_timedout=0
checks_failed=0
checks_skipped=0

# Check debasher_hello_world program
progname="debasher_hello_world"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}"
count_check_status $?

# Check debasher_namespace_example program
progname="debasher_namespace_example"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "--gen-proc-graph"
count_check_status $?

# Check debasher_namespace_multidot_example program
progname="debasher_namespace_multidot_example"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "--gen-proc-graph"
count_check_status $?

# Check debasher_hello_world_py program
progname="debasher_hello_world_py"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}"
count_check_status $?

# Check debasher_hello_world_py_legacy program
progname="debasher_hello_world_py_legacy"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}"
count_check_status $?

# Check debasher_hello_world_alias_func program
progname="debasher_hello_world_alias"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}"
count_check_status $?

# Check debasher_hello_world_alias_extern program
progname="debasher_hello_world_ext_alias"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}"
count_check_status $?

# Check debasher_hello_world_alias_opt_map program
progname="debasher_hello_world_alias_opt_map"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}"
count_check_status $?

# Check debasher_cycle program
progname="debasher_cycle"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 10"
count_check_status $?

# Check debasher_value_pass_example program
progname="debasher_value_pass_example"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
if check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-num-a 1 -num-b 2"; then
    ((checks_passed++))
else
    ((checks_failed++))
fi

# Check debasher_skip_example program
progname="debasher_skip_example"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-num-a 1 -num-b 2"
count_check_status $?

# Check debasher_explicit_deps_example program
progname="debasher_explicit_deps_example"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-num-a 1 -num-b 2"
count_check_status $?

# Check debasher_array_example_original program
progname="debasher_array_example_original"
sched="BUILTIN"
bs_cpus=4
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-c 1"
count_check_status $?

# Check debasher_array_example program
progname="debasher_array_example"
sched="BUILTIN"
bs_cpus=4
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-c 1"
count_check_status $?

# Check debasher_file_example program
progname="debasher_file_example"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-s Hello\ World!"
count_check_status $?

# Check debasher_fifo_example program
progname="debasher_fifo_example"
sched="BUILTIN"
bs_cpus=2
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}"
count_check_status $?

# Check debasher_define_opt_deps_example program
progname="debasher_define_opt_deps_example"
sched="BUILTIN"
bs_cpus=3
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}"
count_check_status $?

# Check debasher_generator_example program
progname="debasher_generator_example"
sched="BUILTIN"
bs_cpus=4
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-c 1"
count_check_status $?

# Check debasher_shared_subdir_example program
progname="debasher_shared_subdir_example"
sched="BUILTIN"
bs_cpus=4
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 4"
count_check_status $?

# Check debasher_aftercorr_example program
progname="debasher_aftercorr_example"
sched="BUILTIN"
bs_cpus=4
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 3"
count_check_status $?

# Check debasher_fifo_generator_example program
progname="debasher_fifo_generator_example"
sched="BUILTIN"
bs_cpus=4
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 4"
count_check_status $?

# Check debasher_subprogram_example program
progname="debasher_subprogram_example"
sched="BUILTIN"
bs_cpus=4
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-c 1"
count_check_status $?

# Check debasher_host_workflow program
progname="debasher_host_workflow"
sched="BUILTIN"
bs_cpus=4
bs_mem=1024
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 4"
count_check_status $?

# Check debasher_host_workflow_expl_deps program
progname="debasher_host_workflow_expl_deps"
sched="BUILTIN"
bs_cpus=4
bs_mem=1024
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 4"
count_check_status $?

# Check debasher_host_workflow_force program
progname="debasher_host_workflow_force"
sched="BUILTIN"
bs_cpus=4
bs_mem=1024
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 4"
count_check_status $?

# Check debasher_telegram program
progname="debasher_telegram"
sched="BUILTIN"
bs_cpus=4
bs_mem=128
telegram_data_file="${tmpdir}/telegram_data.txt"
"${debasher_libexecdir}/debasher_gen_telegram_data" -n 100 -l 10 -w 10 > "${telegram_data_file}"
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-c 40 -f $(printf '%q ' "${telegram_data_file}")"
count_check_status $?

# Check debasher_telegram_jobsteps program
progname="debasher_telegram_jobsteps"
sched="BUILTIN"
bs_cpus=4
bs_mem=128
telegram_data_file="${tmpdir}/telegram_data.txt"
"${debasher_libexecdir}/debasher_gen_telegram_data" -n 100 -l 10 -w 10 > "${telegram_data_file}"
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-c 40 -f $(printf '%q ' "${telegram_data_file}")"
count_check_status $?

# Check debasher_telegram_imperative program
progname="debasher_telegram_imperative"
sched="BUILTIN"
bs_cpus=4
bs_mem=128
telegram_data_file="${tmpdir}/telegram_data.txt"
"${debasher_libexecdir}/debasher_gen_telegram_data" -n 100 -l 10 -w 10 > "${telegram_data_file}"
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-c 40 -f $(printf '%q ' "${telegram_data_file}")"
count_check_status $?

# Check debasher_seq_process_example program
progname="debasher_seq_process_example"
sched="BUILTIN"
bs_cpus=1
bs_mem=128
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 20"
count_check_status $?

# Check debasher_telegram_morrison program
progname="debasher_telegram_morrison"
sched="BUILTIN"
bs_cpus=4
bs_mem=128
telegram_data_file="${tmpdir}/telegram_data.txt"
"${debasher_libexecdir}/debasher_gen_telegram_data" -n 100 -l 10 -w 10 > "${telegram_data_file}"
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-c 40 -f $(printf '%q ' "${telegram_data_file}")"
count_check_status $?

# Check debasher_conda_example if conda is available
progname="debasher_conda_example"
if conda_is_usable; then
    sched="BUILTIN"
    bs_cpus=4
    bs_mem=1024
    check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 4"
    count_check_status $?
else
    print_skipped_check "${progname}" "conda not found"
    ((checks_skipped++))
fi

# Check debasher_docker_example if docker is available and its daemon
# answers
progname="debasher_docker_example"
if command -v "${DOCKER}" > /dev/null 2>&1 && "${DOCKER}" info > /dev/null 2>&1; then
    sched="BUILTIN"
    bs_cpus=4
    bs_mem=1024
    check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 4"
    count_check_status $?
else
    print_skipped_check "${progname}" "docker not found or its daemon not running"
    ((checks_skipped++))
fi

# Check debasher_dynamic_fanout
progname="debasher_dynamic_fanout"
sched="BUILTIN"
bs_cpus=4
bs_mem=1024
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-l 200 -c 20 -b 20 -w 5"
count_check_status $?

# Check debasher_dynamic_fanout_fifos
progname="debasher_dynamic_fanout_fifos"
sched="BUILTIN"
bs_cpus=7 # increased number of cpus to be able to allocate all processes
bs_mem=1024
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-l 200 -c 20 -b 20 -w 5"
count_check_status $?

# Check debasher_dynamic_fanout_fifos_gen
progname="debasher_dynamic_fanout_fifos_gen"
sched="BUILTIN"
bs_cpus=7 # increased number of cpus to be able to allocate all processes
bs_mem=1024
check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-l 200 -c 20 -b 20 -w 5"
count_check_status $?

# Checks of the programs built with the web UI
echo "# Checks of the programs built with the web UI"
echo ""

# Check webui_fifo_sum, a general program; the web UI gives each process
# 256 MB by default
progname="webui_fifo_sum"
sched="BUILTIN"
bs_cpus=2
bs_mem=512
check_program_file "${tmpdir}" "${debasher_datadir}/webui_programs/${progname}/${progname}.sh" \
                   "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 10"
count_check_status $?

# Check webui_hello_world, the program of the quickstart of the
# documentation; its only option has a default
progname="webui_hello_world"
sched="BUILTIN"
bs_cpus=1
bs_mem=256
check_program_file "${tmpdir}" "${debasher_datadir}/webui_programs/${progname}/${progname}.sh" \
                   "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" ""
count_check_status $?

# Check webui_hello_world_py, the same program with its process in Python
progname="webui_hello_world_py"
sched="BUILTIN"
bs_cpus=1
bs_mem=256
check_program_file "${tmpdir}" "${debasher_datadir}/webui_programs/${progname}/${progname}.sh" \
                   "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" ""
count_check_status $?

# Check webui_dynamic_fanout_fifos, a general program with a pool of
# workers fed through FIFOs; increased number of cpus to be able to
# allocate all processes
progname="webui_dynamic_fanout_fifos"
sched="BUILTIN"
bs_cpus=7
bs_mem=1024
check_program_file "${tmpdir}" "${debasher_datadir}/webui_programs/${progname}/${progname}.sh" \
                   "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-l 200 -c 20 -b 20 -w 4"
count_check_status $?

# Check webui_running_sum, a resident program: the running sum of 1, 2 and 3
# is 6
progname="webui_running_sum"
check_resident_program "${tmpdir}" "${debasher_datadir}/webui_programs/${progname}/${progname}.sh" \
                       "${progname}" "numbers" "1 2 3" "sum" "6"
count_check_status $?

# Check webui_batch_greet, the general program that webui_batch_launcher runs
progname="webui_batch_greet"
sched="BUILTIN"
bs_cpus=1
bs_mem=256
check_program_file "${tmpdir}" "${debasher_datadir}/webui_programs/${progname}/${progname}.sh" \
                   "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-text world -secs 0"
count_check_status $?

# Check webui_batch_launcher, a resident program with a launcher node: one
# request runs webui_batch_greet, installed next to it, and Report reports
# the batch run that finished
progname="webui_batch_launcher"
check_resident_program "${tmpdir}" "${debasher_datadir}/webui_programs/${progname}/${progname}.sh" \
                       "${progname}" "requests" '{"opts":{"-text":"world","-secs":"0"},"run":"r1"}' \
                       "report" '{"run": "r1", "status": "finished", "finished": 1, "failed": 0}'
count_check_status $?

# Check webui_stream_stall, a resident program whose node Acquire reads a
# fake stream: a read written by hand on channel 0, which the stream never
# uses, is the first read of its channel that Tally decides on
progname="webui_stream_stall"
check_resident_program "${tmpdir}" "${debasher_datadir}/webui_programs/${progname}/${progname}.sh" \
                       "${progname}" "reads" '{"id":"by-hand","channel":0,"length":300}' \
                       "decisions" '{"id": "by-hand", "decision": "unblock", "channel_reads": 1}'
count_check_status $?

# Check webui_live_stats, a non-durable resident program: a reading written
# by hand is the first one of its source, so its statistics are its own;
# the stop of the program has no halt, which check_resident_program does
# not need to know
progname="webui_live_stats"
check_resident_program "${tmpdir}" "${debasher_datadir}/webui_programs/${progname}/${progname}.sh" \
                       "${progname}" "readings" '{"value":5}' \
                       "stats" '{"source": "hand", "value": 5, "count": 1, "mean": 5.0}'
count_check_status $?

# Check webui_readfish, a resident program around readfish, here its
# stand-in: a note written by hand and the summary of a file of read lengths
# left in the watched directory reach its timeline. Its launcher node runs
# webui_read_lengths with conda support, so conda is needed
progname="webui_readfish"
if conda_is_usable; then
    check_readfish_program "${tmpdir}" "${debasher_datadir}/webui_programs/${progname}/${progname}.sh" "${progname}"
    count_check_status $?
else
    print_skipped_check "${progname}" "conda not found"
    ((checks_skipped++))
fi

# Check webui_conda_example, a general program whose process activates a
# conda environment, which the run creates if it does not exist
progname="webui_conda_example"
if conda_is_usable; then
    sched="BUILTIN"
    bs_cpus=1
    bs_mem=256
    check_program_file "${tmpdir}" "${debasher_datadir}/webui_programs/${progname}/${progname}.sh" \
                       "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" ""
    count_check_status $?
else
    print_skipped_check "${progname}" "conda not found"
    ((checks_skipped++))
fi

# Check webui_watch_tally, a resident program with a DirectoryWatcher: a
# text file that arrives in the watched directory is the first one counted
progname="webui_watch_tally"
check_watched_program "${tmpdir}" "${debasher_datadir}/webui_programs/${progname}/${progname}.sh" \
                      "${progname}" "first.txt" "tally" '{"run": "first", "seen": 1}'
count_check_status $?

# Checks of the business tests of the programs built with the web UI,
# which debasher_test runs on each program as installed
echo "# Checks of the business tests"
echo ""

for prgdir in "${debasher_datadir}"/webui_programs/*/; do
    check_business_tests "${tmpdir}" "${prgdir%/}"
    count_check_status $?
done

# A program directory need not have the name of its program: the copy of
# webui_batch_greet under another name is still found through its
# metadata
renamed_prgdir="${tmpdir}/greet_under_another_name"
"${CP}" -r "${debasher_datadir}/webui_programs/webui_batch_greet" "${renamed_prgdir}"
check_business_tests "${tmpdir}" "${renamed_prgdir}"
count_check_status $?

# The test runner prepares the conda environments of a program before its
# tests when asked to, as a run does
if conda_is_usable; then
    check_business_tests "${tmpdir}" "${debasher_datadir}/webui_programs/webui_conda_example" "--conda-support"
    count_check_status $?
else
    echo "## Checking the business tests of webui_conda_example (--conda-support) ... Skipped (conda not found)"
    echo ""
    count_check_status 2
fi

if check_business_tests_refused "${tmpdir}" "${tmpdir}"; then
    ((checks_passed++))
else
    ((checks_failed++))
fi

# Checks of the programs described with the Python SDK: each example is
# built from its installed directory into a directory of its own with
# debasher_build, and the program built is run as the others are. The
# SDK needs the dependencies of the web UI in the Python that
# debasher_build runs with (pydantic 2); without them the checks are
# skipped, as those of conda are without conda.
echo "# Checks of the programs described with the Python SDK"
echo ""

if ! "${debasher_bindir}/debasher_build" --help > /dev/null 2>&1; then
    for progname in sdk_hello_world_py sdk_dynamic_fanout_fifos sdk_running_sum sdk_skip_py sdk_conda_envs; do
        print_skipped_check "${progname}" "debasher_build needs a Python with pydantic 2: activate its virtual environment, or set DEBASHER_WEBUI_PYTHON"
        ((checks_skipped++))
    done
else
    # The hello world of the quickstart, with its process in Python
    progname="sdk_hello_world_py"
    if build_sdk_program "${tmpdir}" "${progname}"; then
        check_program_file "${tmpdir}" "${tmpdir}/${progname}_build/${progname}.sh" \
                           "${progname}_builtin" "BUILTIN" 1 256 ""
        count_check_status $?
    else
        ((checks_failed++))
    fi

    # The dynamic fanout: an array of workers fed through FIFOs by a
    # dispatcher run as a script
    progname="sdk_dynamic_fanout_fifos"
    if build_sdk_program "${tmpdir}" "${progname}"; then
        check_program_file "${tmpdir}" "${tmpdir}/${progname}_build/${progname}.sh" \
                           "${progname}_builtin" "BUILTIN" 7 1024 "-l 200 -c 20 -b 20 -w 4"
        count_check_status $?
    else
        ((checks_failed++))
    fi

    # The running sum, a resident program: the running sum of 1, 2 and 3
    # is 6
    progname="sdk_running_sum"
    if build_sdk_program "${tmpdir}" "${progname}"; then
        check_resident_program "${tmpdir}" "${tmpdir}/${progname}_build/${progname}.sh" \
                               "${progname}" "numbers" "1 2 3" "sum" "6"
        count_check_status $?
    else
        ((checks_failed++))
    fi

    # The skip rule in Python: the sum of 1 and 2 is odd, so value_reader
    # is skipped, finished without having written its output
    progname="sdk_skip_py"
    if build_sdk_program "${tmpdir}" "${progname}"; then
        check_program_file "${tmpdir}" "${tmpdir}/${progname}_build/${progname}.sh" \
                           "${progname}_builtin" "BUILTIN" 1 256 "-num-a 1 -num-b 2"
        ret=$?
        if [ ${ret} -eq 0 ] && [ -e "${tmpdir}/${progname}_builtin/value_reader/value_reader.out" ]; then
            echo "value_reader was run instead of skipped"
            echo ""
            ret=1
        fi
        case ${ret} in
            0)
                ((checks_passed++))
                ;;
            1)
                ((checks_failed++))
                ;;
            124)
                ((checks_timedout++))
                ;;
        esac
    else
        ((checks_failed++))
    fi

    # The Conda environment given as data, which the run creates if it does
    # not exist
    progname="sdk_conda_envs"
    if conda_is_usable; then
        if build_sdk_program "${tmpdir}" "${progname}"; then
            check_program_file "${tmpdir}" "${tmpdir}/${progname}_build/${progname}.sh" \
                               "${progname}_builtin" "BUILTIN" 1 256 ""
            count_check_status $?
        else
            ((checks_failed++))
        fi
    else
        print_skipped_check "${progname}" "conda not found"
        ((checks_skipped++))
    fi
fi

# Check execution using SLURM if available: SBATCH is the name of the tool,
# looked for in the PATH when the program runs, as the engine does
if command -v "${SBATCH}" > /dev/null 2>&1; then
    echo "# Checks using SLURM Scheduler"
    echo ""

    # Check debasher_dynamic_fanout
    progname="debasher_dynamic_fanout"
    sched="SLURM"
    bs_cpus=1   # Not used with SLURM scheduler
    bs_mem=1024 # Not used with SLURM scheduler
    check_program "${tmpdir}" "${progname}" "${progname}_slurm" "${sched}" "${bs_cpus}" "${bs_mem}" "-l 200 -c 20 -b 20 -w 5"
    count_check_status $?

    # Check debasher_seq_process_example, whose steps, declared with no
    # scheduler of their own, run in the shell of the task inside its job
    progname="debasher_seq_process_example"
    sched="SLURM"
    bs_cpus=1   # Not used with SLURM scheduler
    bs_mem=1024 # Not used with SLURM scheduler
    check_program "${tmpdir}" "${progname}" "${progname}_slurm" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 20"
    count_check_status $?

    # Check debasher_cycle_dyn_sched, a program with fifos that runs on
    # the built-in scheduler and sends the steps of its sequential process
    # with sched=SLURM to Slurm through srun, with its computational
    # specifications as options of srun
    progname="debasher_cycle_dyn_sched"
    sched="BUILTIN"
    bs_cpus=2
    bs_mem=128
    check_program "${tmpdir}" "${progname}" "${progname}_builtin" "${sched}" "${bs_cpus}" "${bs_mem}" "-n 10 -value 0 -threshold 3"
    count_check_status $?
fi

# The MCP server as installed, against a backend started for the check
echo "# Check of the MCP server"
echo ""
check_mcp_server "${tmpdir}"
count_check_status $?

# Summary
echo "# Summary"
echo ""
echo "Total Checks: $((checks_passed + checks_timedout + checks_failed)) ; Passed: ${checks_passed} ; Timed Out: ${checks_timedout} ; Failed: ${checks_failed} ; Skipped: ${checks_skipped}"
echo ""

# A check that failed or timed out fails the script, and so make
# installcheck
if test $checks_failed -gt 0 || test $checks_timedout -gt 0 ; then
    print_checks_failed_message "${tmpdir}"
    echo ""
    exit 1
else
    # Remove directory for temporaries
    echo "# Remove directory used to store temporary files..."
    rm -rf $tmpdir
    echo ""
fi
