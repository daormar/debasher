#!/usr/bin/env bats
#
# Unit tests for the search of a module or a program file
# (engine/debasher_lib_modules.sh): a relative name is looked for in the
# current directory and then in the directories of DEBASHER_MOD_DIR, and
# the tools that take a program file resolve it the same way
# (debasher::_resolve_pfile).

setup() {
    : "${ENGINE_BUILDDIR:?ENGINE_BUILDDIR must point at the built engine/ dir}"
    debasher_pkglibdir="${ENGINE_BUILDDIR}"
    debasher_bindir="/fake/bindir"

    # Tool paths normally supplied by the preamble the Makefile suffix
    # rule prepends (see test/engine/lib_programs.bats), set before
    # sourcing, as the preamble does
    BASENAME="$(command -v basename)"
    DIRNAME="$(command -v dirname)"
    FIND="$(command -v find)"
    SORT="$(command -v sort)"
    GREP="$(command -v grep)"
    SED="$(command -v sed)"
    PYTHON="$(command -v python3)"
    REALPATH="$(command -v realpath)"

    source "${ENGINE_BUILDDIR}/debasher_lib.sh"

    # See test/engine/lib_processes.bats: a bare top-level "declare" in
    # debasher_lib.sh becomes local to setup() unless forced global here
    declare -ga DEBASHER_REJECTED_MOD_CANDIDATES
    declare -ga DEBASHER_PROGRAM_MODULES
    declare -ga DEBASHER_MODULE_LOAD_STACK

    # Canonical paths, as the engine gives a module: BATS_TEST_TMPDIR
    # may go through a symbolic link (on macOS, /var is one)
    mkdir -p "${BATS_TEST_TMPDIR}/cwd" "${BATS_TEST_TMPDIR}/mods"
    cwd_dir="$("${REALPATH}" "${BATS_TEST_TMPDIR}/cwd")"
    mod_dir="$("${REALPATH}" "${BATS_TEST_TMPDIR}/mods")"
    cd "${cwd_dir}"
}

# --- debasher::_search_mod_in_dirs --------------------------------------

@test "a module in the current directory is not shadowed by one in DEBASHER_MOD_DIR" {
    touch "${cwd_dir}/prg.sh" "${mod_dir}/prg.sh"
    DEBASHER_MOD_DIR="${mod_dir}"

    debasher::_search_mod_in_dirs "prg.sh"

    [ "${DEBASHER_RESOLVED_MODNAME}" = "${cwd_dir}/prg.sh" ]
}

@test "a module not in the current directory is found in DEBASHER_MOD_DIR" {
    touch "${mod_dir}/prg.sh"
    DEBASHER_MOD_DIR="/nonexistent:${mod_dir}"

    debasher::_search_mod_in_dirs "prg"

    [ "${DEBASHER_RESOLVED_MODNAME}" = "${mod_dir}/prg.sh" ]
}

# --- debasher::_resolve_pfile -------------------------------------------

@test "debasher::_resolve_pfile finds a program file through DEBASHER_MOD_DIR" {
    touch "${mod_dir}/prg.sh"
    DEBASHER_MOD_DIR="${mod_dir}"

    run debasher::_resolve_pfile "prg.sh"

    [ "${status}" -eq 0 ]
    [ "${output}" = "${mod_dir}/prg.sh" ]
}

@test "debasher::_resolve_pfile makes a relative path in the current directory absolute" {
    mkdir "${cwd_dir}/sub"
    touch "${cwd_dir}/sub/prg.sh"
    DEBASHER_MOD_DIR=""

    run debasher::_resolve_pfile "sub/prg.sh"

    [ "${status}" -eq 0 ]
    [ "${output}" = "${cwd_dir}/sub/prg.sh" ]
}

@test "debasher::_resolve_pfile takes an absolute path as is" {
    touch "${mod_dir}/prg.sh"
    DEBASHER_MOD_DIR=""

    run debasher::_resolve_pfile "${mod_dir}/prg.sh"

    [ "${status}" -eq 0 ]
    [ "${output}" = "${mod_dir}/prg.sh" ]
}

@test "debasher::_resolve_pfile fails on a program file found nowhere" {
    DEBASHER_MOD_DIR="${mod_dir}"

    run debasher::_resolve_pfile "prg.sh"

    [ "${status}" -eq 1 ]
    [[ "${output}" == *"File not found"* ]]
}

# --- debasher::_get_loaded_module_fname ---------------------------------

@test "debasher::_get_loaded_module_fname gives the file a module was loaded from" {
    DEBASHER_PROGRAM_MODULES=( "${mod_dir}/other.sh" "${mod_dir}/prg.sh" )

    run debasher::_get_loaded_module_fname "prg"

    [ "${status}" -eq 0 ]
    [ "${output}" = "${mod_dir}/prg.sh" ]
}

@test "debasher::_get_loaded_module_fname fails for a module not loaded" {
    DEBASHER_PROGRAM_MODULES=( "${mod_dir}/other.sh" )

    run debasher::_get_loaded_module_fname "prg.sh"

    [ "${status}" -eq 1 ]
}

# --- debasher::_set_opt_value_in_serialized_cmdline ---------------------

@test "debasher::_set_opt_value_in_serialized_cmdline replaces the value of the option only" {
    local cmdline
    cmdline=$(debasher::_serialize_args "debasher_exec" "--pfile" "prg.sh" "--outdir" "out" "-x" "--pfile")

    local result
    result=$(debasher::_set_opt_value_in_serialized_cmdline "${cmdline}" "--pfile" "/abs/prg.sh")

    [ "${result}" = "$(debasher::_serialize_args "debasher_exec" "--pfile" "/abs/prg.sh" "--outdir" "out" "-x" "--pfile")" ]
}

# --- modules saved by the DeBasher UI -----------------------------------

@test "a module saved by the UI into its own directory is found with or without its extension" {
    mkdir -p "${mod_dir}/some_outdir"
    touch "${mod_dir}/some_outdir/prg.sh"
    printf 'schema_version: 1\nname: prg\nprocesses:\n  other:\n    description: x\n' > "${mod_dir}/some_outdir/program.yaml"
    DEBASHER_MOD_DIR="${mod_dir}"

    run debasher::_resolve_pfile "prg"
    [ "${status}" -eq 0 ]
    [ "${output}" = "${mod_dir}/some_outdir/prg.sh" ]

    run debasher::_resolve_pfile "prg.sh"
    [ "${status}" -eq 0 ]
    [ "${output}" = "${mod_dir}/some_outdir/prg.sh" ]
}

@test "the name of a program saved by the UI is read from its topology file, quoted or not, or from older metadata" {
    mkdir -p "${mod_dir}/yaml_dir" "${mod_dir}/quoted_dir" "${mod_dir}/json_dir/.debasher"
    printf 'schema_version: 1\nname: prg\nprocesses:\n  name:\n    description: a process named name\n' > "${mod_dir}/yaml_dir/program.yaml"
    printf 'schema_version: 1\nname: "quoted prg"\n' > "${mod_dir}/quoted_dir/program.yaml"
    echo '{"name": "old"}' > "${mod_dir}/json_dir/.debasher/program.json"

    run debasher::_get_ui_program_name "${mod_dir}/yaml_dir"
    [ "${status}" -eq 0 ]
    [ "${output}" = "prg" ]

    run debasher::_get_ui_program_name "${mod_dir}/quoted_dir"
    [ "${status}" -eq 0 ]
    [ "${output}" = "quoted prg" ]

    run debasher::_get_ui_program_name "${mod_dir}/json_dir"
    [ "${status}" -eq 0 ]
    [ "${output}" = "old" ]

    run debasher::_get_ui_program_name "${mod_dir}"
    [ "${status}" -eq 1 ]
}

@test "a module saved by an older UI, with program metadata, is still found" {
    mkdir -p "${mod_dir}/old_outdir/.debasher"
    touch "${mod_dir}/old_outdir/prg.sh"
    echo '{"name": "prg"}' > "${mod_dir}/old_outdir/.debasher/program.json"
    DEBASHER_MOD_DIR="${mod_dir}"

    run debasher::_resolve_pfile "prg"
    [ "${status}" -eq 0 ]
    [ "${output}" = "${mod_dir}/old_outdir/prg.sh" ]
}

@test "a directory of older metadata whose program has another name is not the program of a process named like the module" {
    # The name of a process, not of the program, matches the module
    mkdir -p "${mod_dir}/sub/.debasher"
    touch "${mod_dir}/sub/x.sh"
    echo '{"name": "other", "processes": [{"name": "x"}]}' > "${mod_dir}/sub/.debasher/program.json"

    run debasher::_is_ui_program_dir "${mod_dir}/sub" x
    [ "${status}" -ne 0 ]
    debasher::_is_ui_program_dir "${mod_dir}/sub" other
}

@test "the name of a namespaced program saved by an older UI is compared as text, not as a pattern" {
    mkdir -p "${mod_dir}/ns/.debasher"
    echo '{"name": "orgXns"}' > "${mod_dir}/ns/.debasher/program.json"

    run debasher::_is_ui_program_dir "${mod_dir}/ns" "org.ns"
    [ "${status}" -ne 0 ]
}

# --- debasher::load_debasher_module -------------------------------------

@test "debasher::load_debasher_module loads a module loaded by two others once, after the modules it loads" {
    cat > "${mod_dir}/mod_c.sh" <<'EOM'
echo "loading c" >> "${LOAD_LOG}"
EOM
    cat > "${mod_dir}/mod_b.sh" <<'EOM'
debasher::load_debasher_module mod_c
echo "loading b" >> "${LOAD_LOG}"
EOM
    cat > "${mod_dir}/mod_a.sh" <<'EOM'
debasher::load_debasher_module mod_b
debasher::load_debasher_module mod_c
echo "loading a" >> "${LOAD_LOG}"
EOM
    export LOAD_LOG="${BATS_TEST_TMPDIR}/load.log"
    DEBASHER_MOD_DIR="${mod_dir}"

    debasher::load_debasher_module mod_a 2> /dev/null

    [ "$(cat "${LOAD_LOG}")" = "$(printf 'loading c\nloading b\nloading a')" ]
    [ "${#DEBASHER_PROGRAM_MODULES[@]}" -eq 3 ]
    [ "${DEBASHER_PROGRAM_MODULES[0]}" = "${mod_dir}/mod_c.sh" ]
    [ "${DEBASHER_PROGRAM_MODULES[2]}" = "${mod_dir}/mod_a.sh" ]
}

@test "debasher::load_debasher_module fails, naming the cycle, when two modules load each other" {
    echo "debasher::load_debasher_module mod_b" > "${mod_dir}/mod_a.sh"
    echo "debasher::load_debasher_module mod_a" > "${mod_dir}/mod_b.sh"
    DEBASHER_MOD_DIR="${mod_dir}"

    run timeout 20 bash -c "$(declare -p DEBASHER_MOD_DIR BASENAME DIRNAME FIND SORT GREP SED REALPATH debasher_pkglibdir debasher_bindir); source \"${ENGINE_BUILDDIR}/debasher_lib.sh\"; cd \"${cwd_dir}\"; debasher::load_debasher_module mod_a"
    [ "${status}" -ne 0 ]
    [ "${status}" -ne 124 ]
    [[ "${output}" == *"modules load each other in a cycle (mod_a.sh -> mod_b.sh -> mod_a.sh)"* ]]
}

@test "debasher::load_debasher_module fails when a module loads itself" {
    echo "debasher::load_debasher_module mod_self" > "${mod_dir}/mod_self.sh"
    DEBASHER_MOD_DIR="${mod_dir}"

    run timeout 20 bash -c "$(declare -p DEBASHER_MOD_DIR BASENAME DIRNAME FIND SORT GREP SED REALPATH debasher_pkglibdir debasher_bindir); source \"${ENGINE_BUILDDIR}/debasher_lib.sh\"; cd \"${cwd_dir}\"; debasher::load_debasher_module mod_self"
    [ "${status}" -ne 0 ]
    [ "${status}" -ne 124 ]
    [[ "${output}" == *"(mod_self.sh -> mod_self.sh)"* ]]
}

@test "debasher::load_debasher_module loads once a module reached through a link and through the current directory" {
    cat > "${mod_dir}/mod_b.sh" <<'EOM'
echo "loading b" >> "${LOAD_LOG}"
EOM
    cat > "${mod_dir}/mod_a.sh" <<'EOM'
debasher::load_debasher_module mod_b
echo "loading a" >> "${LOAD_LOG}"
EOM
    ln -s "${mod_dir}" "${BATS_TEST_TMPDIR}/link"
    export LOAD_LOG="${BATS_TEST_TMPDIR}/load.log"
    DEBASHER_MOD_DIR="${BATS_TEST_TMPDIR}/link"

    # mod_b is first reached through the link, and then, while mod_a
    # loads, through the current directory, that of mod_a
    debasher::load_debasher_module mod_b 2> /dev/null
    debasher::load_debasher_module mod_a 2> /dev/null

    [ "$(cat "${LOAD_LOG}")" = "$(printf 'loading b\nloading a')" ]
    [ "${DEBASHER_PROGRAM_MODULES[*]}" = "${mod_dir}/mod_b.sh ${mod_dir}/mod_a.sh" ]
}

@test "debasher::load_debasher_module names the cycle of two modules reached through a link" {
    echo "debasher::load_debasher_module mod_b" > "${mod_dir}/mod_a.sh"
    echo "debasher::load_debasher_module mod_a" > "${mod_dir}/mod_b.sh"
    ln -s "${mod_dir}" "${BATS_TEST_TMPDIR}/link"
    DEBASHER_MOD_DIR="${BATS_TEST_TMPDIR}/link"

    run timeout 20 bash -c "$(declare -p DEBASHER_MOD_DIR BASENAME DIRNAME FIND SORT GREP SED REALPATH debasher_pkglibdir debasher_bindir); source \"${ENGINE_BUILDDIR}/debasher_lib.sh\"; cd \"${cwd_dir}\"; debasher::load_debasher_module mod_a"
    [ "${status}" -ne 0 ]
    [ "${status}" -ne 124 ]
    [[ "${output}" == *"modules load each other in a cycle (mod_a.sh -> mod_b.sh -> mod_a.sh)"* ]]
}

@test "debasher::load_debasher_module names a module whose last top-level command fails" {
    printf 'f() { :; }\nfalse\n' > "${mod_dir}/mod_fail.sh"
    DEBASHER_MOD_DIR="${mod_dir}"

    run debasher::load_debasher_module mod_fail
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"loading module mod_fail (${mod_dir}/mod_fail.sh) ended with status 1"* ]]
}

@test "debasher::load_debasher_module refuses a second module with the name of one already loaded" {
    mkdir -p "${mod_dir}/other"
    : > "${mod_dir}/dup.sh"
    : > "${mod_dir}/other/dup.sh"

    debasher::load_debasher_module "${mod_dir}/dup.sh" 2> /dev/null
    run debasher::load_debasher_module "${mod_dir}/other/dup.sh"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"module dup is loaded from ${mod_dir}/other/dup.sh, but a module with the same name is already loaded from ${mod_dir}/dup.sh"* ]]
}

@test "debasher::load_debasher_module refuses a module with the name of one still loading" {
    mkdir -p "${mod_dir}/other"
    echo 'debasher::load_debasher_module other/dup' > "${mod_dir}/dup.sh"
    : > "${mod_dir}/other/dup.sh"

    run debasher::load_debasher_module "${mod_dir}/dup.sh"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"a module with the same name is already loaded from ${mod_dir}/dup.sh"* ]]
}

# --- debasher::_show_module_documentation: the type and the mode -----------

@test "the documentation of a resident module gives its durability mode after its type" {
    declare -g DEBASHER_PROGRAM_TYPE="resident"
    declare -g DEBASHER_PROGRAM_DURABILITY="non-durable"
    run debasher::_show_module_documentation "${cwd_dir}/mymod.sh" 0
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"## Program Type"*'`resident`'*"## Durability"*'`non-durable`'* ]]
}

@test "the documentation of a general module has no durability section" {
    declare -g DEBASHER_PROGRAM_TYPE="general"
    declare -g DEBASHER_PROGRAM_DURABILITY="durable"
    run debasher::_show_module_documentation "${cwd_dir}/mymod.sh" 0
    [ "${status}" -eq 0 ]
    [[ "${output}" == *'`general`'* ]]
    [[ "${output}" != *"Durability"* ]]
}

@test "the description of a module is printed as it was given" {
    # As that of a process: a newline, a run of blanks and a word with a
    # glob character are kept
    cd "${BATS_TEST_TMPDIR}"
    touch a.txt b.txt

    run debasher::document_module "Counts the  lines of *.txt
files"

    [ "$status" -eq 0 ]
    [ "$output" = "Counts the  lines of *.txt
files" ]
}
