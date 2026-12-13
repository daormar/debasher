"""
End-to-end tests for api/program_import.py's import_program_from_script,
run against the real engine tools (debasher_doc_mod,
debasher_get_verbatim_func_source) that ship in engine/ -- these are
shell-parsing tools, so a real subprocess round-trip against a real
script on disk is what actually exercises them, rather than a mock.

Each fixture script below reproduces, in miniature, one of the bugs
found while debugging the frontend's "import program" feature against
data/programs/debasher_dynamic_fanout*.sh:

- a process's code must keep every function debasher::_show_proc_
  implem_bash_func bundled alongside it (a same-script helper the
  process calls), not just one of them (see program_import.py's
  _get_verbatim_code / markdown_parsing.split_function_blocks).
- a sibling process's code must NOT be pulled in just because its name
  also happens to be used as a local variable, or appears as a word
  inside a string or an embedded other-language script (see
  engine/debasher_lib_proc_doc.sh's debasher::_collect_func_deps).
"""

import re
import subprocess
import textwrap
from pathlib import Path

import pytest

from api.program_import import import_program_from_script


def _process_boilerplate(name: str, exec_body_lines: list[str]) -> str:
    """A process definition with no options -- the minimum debasher_doc_mod
    needs to document and recover a process's implementation.

    Built by joining plain, already-unindented lines (rather than an
    f-string run through textwrap.dedent) since exec_body_lines is
    itself multi-line content substituted into a template: dedent looks
    at the common leading whitespace of the *final* joined text, and a
    template placeholder's own indentation only ever applies to the
    first line of whatever multi-line value fills it -- silently
    leaving the rest of that value's lines under-indented relative to
    the rest of the template.
    """
    return "\n".join(
        [
            f"{name}_document()",
            "{",
            f'    document_process "{name} process."',
            "}",
            "",
            f"{name}_explain_opts()",
            "{",
            "    :",
            "}",
            "",
            f"{name}_identify_cmdline_opts()",
            "{",
            "    :",
            "}",
            "",
            f"{name}_define_opts()",
            "{",
            "    local cmdline=$1",
            "    local process_spec=$2",
            "    local process_name=$3",
            "    local process_outdir=$4",
            '    local optlist=""',
            "    save_opt_list optlist",
            "}",
            "",
            f"{name}()",
            "{",
            *exec_body_lines,
            "}",
        ]
    )


def _write_script(tmp_path: Path, basename: str, process_defs: str, process_names: list[str]) -> Path:
    add_lines = [
        f'    add_debasher_process "{name}" "cpus=1 mem=32 time=00:01:00"' for name in process_names
    ]
    script = "\n".join(
        [
            f"{basename}_shared_dirs()",
            "{",
            "    :",
            "}",
            "",
            process_defs,
            "",
            f"{basename}_program()",
            "{",
            *add_lines,
            "}",
            "",
        ]
    )
    script_path = tmp_path / f"{basename}.sh"
    script_path.write_text(script)
    return script_path


def _code_function_headers(code: str) -> list[str]:
    return re.findall(r"^([A-Za-z_][A-Za-z0-9_.]*)\s*\(\)", code, re.M)


@pytest.mark.parametrize(
    "specs, message",
    [
        ("cpus=0.5 mem=32 time=00:01:00", "cpus=0.5, which is not a positive whole number"),
        # A list of attempts, which the engine runs under Slurm and the model
        # cannot hold, would otherwise be lost
        ("cpus=1 mem=32,64 time=00:01:00", "mem=32,64, a list of attempts"),
        # A unit, which the engine converts and the model, MB, cannot hold
        ("cpus=1 mem=4G time=00:01:00", "mem=4G, with a unit"),
        # Only mem and time give attempts
        ("cpus=1,2 mem=32 time=00:01:00", "cpus=1,2, which is not a positive whole number"),
    ],
)
def test_import_refuses_cpus_or_mem_that_the_model_cannot_hold(tmp_path, specs, message):
    script = _write_script(tmp_path, "sample_specs", _process_boilerplate("work", ["    :"]), ["work"])
    script.write_text(script.read_text().replace("cpus=1 mem=32 time=00:01:00", specs))

    with pytest.raises(RuntimeError, match=message):
        import_program_from_script(script, str(tmp_path))


def test_import_keeps_every_function_a_process_depends_on(tmp_path):
    helper = "\n".join(["helper()", "{", "    :", "}"])
    main_proc = _process_boilerplate("main_proc", ["    helper"])

    script = _write_script(tmp_path, "sample_helper", helper + "\n" + main_proc, ["main_proc"])

    program = import_program_from_script(script, "")

    [process] = program.processes
    # The helper must still be there -- upgrading main_proc's code to
    # its verbatim source must not silently drop it -- and the
    # process's own exec function must be the last one in the blob
    # (see debasher::_show_proc_implem_bash_func), not overwritten by
    # or confused with the helper's.
    assert _code_function_headers(process.code) == ["helper", "main_proc"]


def test_import_keeps_a_bash_process_with_a_here_document_whole(tmp_path):
    # declare -f keeps the blank line inside a here-document and adds one
    # after its terminator, neither of which separates two functions
    helper = "\n".join(["helper()", "{", "    echo helper", "}"])
    work = _process_boilerplate(
        "work",
        ["    helper", "    cat <<'TXT'", "first", "", "third", "TXT", "    echo done"],
    )

    script = _write_script(tmp_path, "sample_heredoc", helper + "\n" + work, ["work"])

    program = import_program_from_script(script, "")

    [process] = program.processes
    assert _code_function_headers(process.code) == ["helper", "work"]
    assert "first\n\nthird\nTXT\n    echo done\n}" in process.code
    subprocess.run(["bash", "-n"], input=process.code, text=True, check=True)


def test_import_keeps_the_connection_of_an_input_of_a_type_that_the_model_has_not(tmp_path):
    # An option explained as "<fifo>" has a value: taken as a flag, its
    # connection would be written as a define_flag
    defs = "\n".join([
        "src_explain_opts() { debasher::explain_opt \"-outf\" \"<fifo>\" \"out\"; }",
        "src_define_opts() { local optlist=\"\"; debasher::define_fifo_opt \"-outf\" \"f\" optlist || return 1; save_opt_list optlist; }",
        "src() { :; }",
        "dst_explain_opts() { debasher::explain_opt \"-inf\" \"<fifo>\" \"in\"; }",
        "dst_define_opts() { local optlist=\"\"; debasher::define_opt_from_proc_out \"-inf\" \"src\" \"-outf\" optlist || return 1; save_opt_list optlist; }",
        "dst() { :; }",
    ])
    script = _write_script(tmp_path, "sample_fifo_type", defs, ["src", "dst"])

    program = import_program_from_script(script, "")

    dst = next(p for p in program.processes if p.name == "dst")
    [inf] = dst.options
    assert inf.dataType == "string"
    assert [(e.targetProcessId, e.targetOptionId) for e in program.edges] == [(dst.id, inf.id)]


def _array_reader_defs(source_process: str) -> str:
    """The functions of src, a standard process with an output -outf, and
    of reader, an array process that reads it task by task, its
    _define_opts with a comment of the author."""
    return "\n".join([
        "src_explain_opts() { debasher::explain_opt \"-outf\" \"<file>\" \"out\"; }",
        "src_define_opts() { local optlist=\"\"; debasher::define_opt \"-outf\" \"${4}/f\" optlist || return 1; save_opt_list optlist; }",
        "src() { :; }",
        "reader_explain_opts() { debasher::explain_opt \"-inf\" \"<file>\" \"in\"; }",
        "reader_define_opts()",
        "{",
        "    # Initialize variables",
        "    local cmdline=$1",
        "    local process_spec=$2",
        "    local process_name=$3",
        "    local process_outdir=$4",
        "",
        "    # A comment of the author",
        "    local array=(a b)",
        "",
        "    local task_idx",
        "    for task_idx in \"${!array[@]}\"; do",
        "        local optlist=\"\"",
        f"        debasher::define_opt_from_proc_task_out \"-inf\" \"{source_process}\" \"${{task_idx}}\" \"-outf\" optlist || return 1",
        "        save_opt_list optlist",
        "    done",
        "}",
        "reader() { :; }",
    ])


@pytest.mark.parametrize("source_process", ["src", "elsewhere"])
def test_a_connection_by_task_index_that_cannot_be_written_again_keeps_the_function_verbatim(tmp_path, source_process):
    # A source in "standard" mode, or one outside the program, sends the
    # reader to "manual" mode, which keeps the source of its function as
    # any function kept in that mode does
    script = _write_script(tmp_path, "sample_task_index", _array_reader_defs(source_process), ["src", "reader"])

    program = import_program_from_script(script, "")

    reader = next(p for p in program.processes if p.name == "reader")
    assert reader.optionsHandler.mode == "manual"
    assert "# A comment of the author" in reader.optionsHandler.manualCode


def _array_writer_defs(name: str) -> str:
    """The functions of an array process `name` of two tasks, each with an
    output -outd."""
    return "\n".join([
        f"{name}_explain_opts() {{ debasher::explain_opt \"-outd\" \"<dir>\" \"out\"; }}",
        f"{name}_define_opts()",
        "{",
        "    # Initialize variables",
        "    local cmdline=$1",
        "    local process_spec=$2",
        "    local process_name=$3",
        "    local process_outdir=$4",
        "",
        "    local array=(a b)",
        "",
        "    local task_idx",
        "    for task_idx in \"${!array[@]}\"; do",
        "        local optlist=\"\"",
        "        debasher::define_opt \"-outd\" \"${process_outdir}/${task_idx}\" optlist || return 1",
        "        save_opt_list optlist",
        "    done",
        "}",
        f"{name}() {{ :; }}",
    ])


def test_a_family_counted_by_another_process_keeps_the_function_verbatim(tmp_path):
    # The family reads worker but counts the tasks of other, which the
    # model cannot write again, so its process falls back to "manual"
    # mode, with the source of its function
    agg = "\n".join([
        "agg_explain_opts() { debasher::explain_opt \"-ind-ith\" \"<dir>\" \"in\"; }",
        "agg_define_opts()",
        "{",
        "    # Initialize variables",
        "    local cmdline=$1",
        "    local process_spec=$2",
        "    local process_name=$3",
        "    local process_outdir=$4",
        "    local optlist=\"\"",
        "",
        "    # A comment of the author",
        "    local n_ind",
        "    n_ind=$(debasher::get_process_num_tasks \"other\") || return 1",
        "    for ((i=0; i<n_ind; i++)); do",
        "        debasher::define_opt_from_proc_task_out \"-ind${i}\" \"worker\" \"${i}\" \"-outd\" optlist || return 1",
        "    done",
        "",
        "    save_opt_list optlist",
        "}",
        "agg() { :; }",
    ])
    defs = "\n".join([_array_writer_defs("worker"), _array_writer_defs("other"), agg])
    script = _write_script(tmp_path, "sample_count", defs, ["worker", "other", "agg"])

    program = import_program_from_script(script, "")

    agg_process = next(p for p in program.processes if p.name == "agg")
    assert agg_process.optionsHandler.mode == "manual"
    assert "# A comment of the author" in agg_process.optionsHandler.manualCode


def test_import_takes_save_opt_list_with_the_namespace_of_the_engine(tmp_path):
    defs = "\n".join([
        "work_explain_opts() { debasher::explain_opt \"-x\" \"<int>\" \"x\"; }",
        "work_define_opts() { local optlist=\"\"; debasher::define_opt \"-x\" \"3\" optlist || return 1; debasher::save_opt_list optlist; }",
        "work() { :; }",
    ])
    script = _write_script(tmp_path, "sample_prefix", defs, ["work"])

    [work] = import_program_from_script(script, "").processes

    assert work.optionsHandler.mode == "standard"
    assert [(o.label, o.value) for o in work.options] == [("-x", "3")]


def test_import_takes_the_count_of_a_family_read_without_the_namespace_of_the_engine(tmp_path):
    defs = "\n".join([
        "gen_explain_opts()",
        "{",
        "    debasher::explain_opt \"-w\" \"<int>\" \"workers\"",
        "    debasher::explain_opt \"-outf-ith\" \"<file>\" \"out\"",
        "}",
        "gen_identify_cmdline_opts() { debasher::opt_is_cmdline \"-w\"; }",
        "gen_define_opts()",
        "{",
        "    local cmdline=$1",
        "    local optlist=\"\"",
        "    debasher::define_cmdline_opt \"${cmdline}\" \"-w\" optlist || return 1",
        "    local count_w=$(read_opt_value_from_line \"${cmdline}\" \"-w\")",
        "    for ((i=0; i<count_w; i++)); do",
        "        debasher::define_opt \"-outf${i}\" \"${process_outdir}/f_${i}\" optlist || return 1",
        "    done",
        "    save_opt_list optlist",
        "}",
        "gen() { :; }",
    ])
    script = _write_script(tmp_path, "sample_count_prefix", defs, ["gen"])

    [gen] = import_program_from_script(script, "").processes

    assert gen.optionsHandler.mode == "standard"
    options = {o.label: o for o in gen.options}
    assert options["-outf-ith"].countSourceOptionId == options["-w"].id


def test_import_does_not_pull_in_a_sibling_process_via_a_shadowing_local_variable(tmp_path):
    sibling = _process_boilerplate("count", ["    :"])
    fragment = _process_boilerplate(
        "fragment",
        ["    local i count", "    count=$(( 1 + 1 ))", '    echo "${count}"'],
    )

    script = _write_script(
        tmp_path, "sample_shadow", sibling + "\n" + fragment, ["count", "fragment"]
    )

    program = import_program_from_script(script, "")

    fragment_process = next(p for p in program.processes if p.name == "fragment")
    assert _code_function_headers(fragment_process.code) == ["fragment"]


def test_import_does_not_pull_in_a_sibling_process_named_only_inside_a_string(tmp_path):
    sibling = _process_boilerplate("count", ["    :"])
    count_chars = textwrap.dedent("""\
        count_chars()
        {
            awk '
                {
                    count[$1]++
                }
                END {
                    for (c in count) print c, count[c]
                }
            '
        }""")
    worker = _process_boilerplate("worker", ['    count_chars "$1"'])

    script = _write_script(
        tmp_path,
        "sample_string",
        sibling + "\n" + count_chars + "\n" + worker,
        ["count", "worker"],
    )

    program = import_program_from_script(script, "")

    worker_process = next(p for p in program.processes if p.name == "worker")
    # count_chars is a real dependency (worker calls it); count is not
    # -- the only place its name appears in count_chars's body is as an
    # awk array, inside a single-quoted script.
    assert _code_function_headers(worker_process.code) == ["count_chars", "worker"]


def _array_process(name: str, loop_var: str, declared_local: bool) -> str:
    """An array-mode process whose _define_opts builds a two-element array
    and loops over it with `loop_var`, declared local before the loop or
    not."""
    explain_opts = "\n".join([f"{name}_explain_opts()", "{", '    explain_opt "-id" "<string>" "Element"', "}"])
    define_opts = "\n".join(
        [
            f"{name}_define_opts()",
            "{",
            "    local cmdline=$1",
            "    local process_spec=$2",
            "    local process_name=$3",
            "    local process_outdir=$4",
            "",
            "    array=(a b)",
            "",
            *([f"    local {loop_var}"] if declared_local else []),
            f'    for {loop_var} in "${{!array[@]}}"; do',
            '        local optlist=""',
            f'        define_opt "-id" "${{array[${loop_var}]}}" optlist || return 1',
            "        save_opt_list optlist",
            "    done",
            "}",
        ]
    )
    process = _process_boilerplate(name, ["    :"])
    process = process.replace(f"{name}_explain_opts()\n{{\n    :\n}}", explain_opts)
    default_define_opts = re.search(rf"^{name}_define_opts\(\)\n\{{\n.*?^\}}", process, re.M | re.S).group(0)
    return process.replace(default_define_opts, define_opts)


@pytest.mark.parametrize("declared_local", [True, False])
def test_an_array_loop_over_task_idx_is_imported_as_array_mode(tmp_path, declared_local):
    process_def = _array_process("arrayproc", "task_idx", declared_local)
    script = _write_script(tmp_path, "sample_array", process_def, ["arrayproc"])

    program = import_program_from_script(script, "")

    [process] = program.processes
    assert process.optionsHandler.mode == "array"
    # The declaration of the loop variable belongs to the loop, which
    # script generation writes again, never to the user's code
    assert process.optionsHandler.arrayCode == "array=(a b)"
    assert [option.value for option in process.options] == ["${array[$task_idx]}"]


def test_an_array_loop_over_another_variable_is_imported_as_manual_mode(tmp_path):
    process_def = _array_process("arrayproc", "idx", declared_local=False)
    script = _write_script(tmp_path, "sample_idx", process_def, ["arrayproc"])

    program = import_program_from_script(script, "")

    [process] = program.processes
    assert process.optionsHandler.mode == "manual"


# --- What import reads and builds -----------------------------------------


def _write_module(tmp_path: Path, basename: str, text: str) -> Path:
    path = tmp_path / f"{basename}.sh"
    path.write_text(textwrap.dedent(text))
    return path


def _std_defs(name: str, explain: str, define: str) -> str:
    """The functions of a process `name` in standard mode, with the given
    lines of its _explain_opts and of its _define_opts."""
    return "\n".join([
        f"{name}_explain_opts()", "{", f"    {explain}", "}",
        f"{name}_define_opts()", "{",
        "    local cmdline=$1", "    local process_spec=$2", "    local process_name=$3",
        "    local process_outdir=$4", '    local optlist=""',
        *[f"    {line}" for line in define.splitlines()],
        "    save_opt_list optlist", "}",
        f"{name}() {{ :; }}",
    ])


def test_the_code_of_a_bash_process_comes_back_with_its_comments_and_layout(tmp_path):
    body = ["    # A comment of the author", "    echo one", "", "      echo indented"]
    script = _write_script(tmp_path, "sample_layout", _process_boilerplate("work", body), ["work"])

    [work] = import_program_from_script(script, "").processes

    assert work.code == "\n".join(["work()", "{", *body, "}"])


def test_the_debasher_mod_dir_given_to_import_is_kept_in_the_program(tmp_path):
    # The engine loads the module again whenever the program runs, is saved
    # or shows its environment variables
    script = _write_script(tmp_path, "sample_mod_dir", _process_boilerplate("work", ["    :"]), ["work"])

    program = import_program_from_script(script, str(tmp_path))

    assert program.envVars["DEBASHER_MOD_DIR"] == str(tmp_path)


def test_a_module_that_composes_others_comes_back_flattened():
    programs_dir = Path(__file__).resolve().parents[2] / "data" / "programs"

    program = import_program_from_script(programs_dir / "debasher_subprogram_example.sh", str(programs_dir))

    # The processes that its add_debasher_program brings are ordinary
    # processes, of no group
    assert len(program.processes) > 1
    assert all(p.groupSource is None for p in program.processes)


def test_a_value_given_through_a_local_is_recovered(tmp_path):
    defs = _std_defs("work", 'debasher::explain_opt "-outf" "<file>" "out"',
                     'local name="result.txt"\ndebasher::define_opt "-outf" "${process_outdir}/${name}" optlist || return 1')
    [work] = import_program_from_script(_write_script(tmp_path, "sample_local", defs, ["work"]), "").processes

    assert work.optionsHandler.mode == "standard"
    assert [(o.label, o.value) for o in work.options] == [("-outf", "${process_outdir}/result.txt")]


def test_a_value_of_an_array_task_may_use_a_local_of_its_array_code(tmp_path):
    defs = "\n".join([
        'work_explain_opts() { debasher::explain_opt "-outf" "<file>" "out"; }',
        "work_define_opts()", "{",
        "    local cmdline=$1", "    local process_spec=$2", "    local process_name=$3", "    local process_outdir=$4",
        "", '    local suffix="txt"', "    local array=(a b)", "",
        "    local task_idx", '    for task_idx in "${!array[@]}"; do', '        local optlist=""',
        '        debasher::define_opt "-outf" "${process_outdir}/${task_idx}.${suffix}" optlist || return 1',
        "        save_opt_list optlist", "    done", "}",
        "work() { :; }",
    ])
    [work] = import_program_from_script(_write_script(tmp_path, "sample_array_local", defs, ["work"]), "").processes

    assert work.optionsHandler.mode == "array"
    assert 'local suffix="txt"' in work.optionsHandler.arrayCode
    assert work.options[0].value == "${process_outdir}/${task_idx}.txt"



def test_the_array_code_keeps_its_comments_whatever_comes_between_the_loop_and_its_do(tmp_path):
    # Bash takes a comment between the line of the loop and its "do"; the
    # code of the author before the loop is still recovered as written
    defs = "\n".join([
        'work_explain_opts() { debasher::explain_opt "-id" "<string>" "id"; }',
        "work_define_opts()", "{",
        "    local cmdline=$1", "    local process_spec=$2", "    local process_name=$3", "    local process_outdir=$4",
        "", "    # the samples of the run", "    local array=(a b)", "",
        '    for task_idx in "${!array[@]}"', "    # one task per sample", "    do",
        '        local optlist=""',
        '        debasher::define_opt "-id" "${array[$task_idx]}" optlist || return 1',
        "        save_opt_list optlist", "    done", "}",
        "work() { :; }",
    ])
    [work] = import_program_from_script(_write_script(tmp_path, "sample_array_do", defs, ["work"]), "").processes

    assert work.optionsHandler.mode == "array"
    assert work.optionsHandler.arrayCode == "# the samples of the run\nlocal array=(a b)"

def _generator_defs(size_body: list[str], generate_opts: bool) -> str:
    lines = [
        'gen_explain_opts() { debasher::explain_opt "-id" "<int>" "id"; }',
        "gen_generate_opts_size()", "{", *size_body, "}",
    ]
    if generate_opts:
        lines += [
            "gen_generate_opts()", "{",
            "    local cmdline=$1", "    local process_spec=$2", "    local process_name=$3",
            "    local process_outdir=$4", "    local task_idx=$5", '    local optlist=""',
            '    debasher::define_opt "-id" "${task_idx}" optlist || return 1',
            "    save_opt_list optlist", "}",
        ]
    return "\n".join([*lines, "gen() { :; }"])


_SIZE_HEADER = ["    local cmdline=$1", "    local process_spec=$2", "    local process_name=$3", "    local process_outdir=$4"]


@pytest.mark.parametrize("size_body, generate_opts, mode, labels", [
    # Both functions in their shape: a generator
    ([*_SIZE_HEADER, "    echo 3"], True, "generator", ["-id"]),
    # The size without its fixed lines: manual
    (["    echo 3"], True, "manual", ["-id"]),
    # The size without _generate_opts: a generator with no options defined
    ([*_SIZE_HEADER, "    echo 3"], False, "generator", ["-id"]),
])
def test_the_mode_of_a_generator_depends_on_the_shape_of_its_functions(tmp_path, size_body, generate_opts, mode, labels):
    script = _write_script(tmp_path, "sample_gen", _generator_defs(size_body, generate_opts), ["gen"])

    [gen] = import_program_from_script(script, "").processes

    assert gen.optionsHandler.mode == mode
    assert [o.label for o in gen.options] == labels


def test_a_process_with_no_option_definition_function_is_standard_with_no_options(tmp_path):
    script = _write_script(tmp_path, "sample_none", "work_explain_opts() { :; }\nwork() { :; }", ["work"])

    [work] = import_program_from_script(script, "").processes

    assert work.optionsHandler.mode == "standard"
    assert work.options == []


def test_a_manual_function_gives_its_connections_and_option_channels(tmp_path):
    # Not in the grammar (an if), so kept as it is, but scanned for what the
    # canvas draws
    defs = "\n".join([
        _std_defs("src", 'debasher::explain_opt "-outf" "<file>" "out"',
                  'debasher::define_opt "-outf" "${process_outdir}/f" optlist || return 1'),
        _std_defs("dst", 'debasher::explain_opt "-inf" "<file>" "in"; debasher::explain_opt "-outp" "<string>" "pipe"',
                  'if true; then\n    debasher::define_opt_from_proc_out "-inf" "src" "-outf" optlist || return 1\nfi\n'
                  'debasher::define_fifo_opt "-outp" "p" optlist || return 1'),
    ])
    program = import_program_from_script(_write_script(tmp_path, "sample_manual", defs, ["src", "dst"]), "")

    dst = next(p for p in program.processes if p.name == "dst")
    assert dst.optionsHandler.mode == "manual"
    assert len(program.edges) == 1
    assert {o.label: o.channel for o in dst.options}["-outp"] == "fifo"


def test_a_connection_to_a_process_outside_the_program_is_dropped(tmp_path):
    defs = "\n".join([
        _std_defs("away", 'debasher::explain_opt "-outf" "<file>" "out"',
                  'debasher::define_opt "-outf" "${process_outdir}/f" optlist || return 1'),
        _std_defs("dst", 'debasher::explain_opt "-inf" "<file>" "in"',
                  'debasher::define_opt_from_proc_out "-inf" "away" "-outf" optlist || return 1'),
    ])
    program = import_program_from_script(_write_script(tmp_path, "sample_outside", defs, ["dst"]), "")

    assert [p.name for p in program.processes] == ["dst"]
    assert program.edges == []


def test_an_option_that_a_connection_names_and_no_explanation_declares_is_added(tmp_path):
    defs = "\n".join([
        _std_defs("src", 'debasher::explain_opt "-outf" "<file>" "out"',
                  'debasher::define_opt "-outf" "${process_outdir}/f" optlist || return 1'),
        _std_defs("dst", ":", 'debasher::define_opt_from_proc_out "-inf" "src" "-outf" optlist || return 1'),
    ])
    program = import_program_from_script(_write_script(tmp_path, "sample_synth", defs, ["src", "dst"]), "")

    dst = next(p for p in program.processes if p.name == "dst")
    assert [o.label for o in dst.options] == ["-inf"]
    assert [(e.targetProcessId, e.targetOptionId) for e in program.edges] == [(dst.id, dst.options[0].id)]


def _shared_dir_module(tmp_path: Path, writers: list[str], readers: list[str], both: list[str] = (),
                       reference: str = '"data"', preamble: str = "") -> Path:
    """A module whose processes write (an output) or read (an input) the
    shared directory "data", named in define_opt_from_shared_dir as
    `reference`."""
    defs = []
    for name in writers:
        defs.append(_std_defs(name, 'debasher::explain_opt "-out-d" "<dir>" "out"',
                              f'debasher::define_opt_from_shared_dir "-out-d" {reference} optlist || return 1'))
    for name in readers:
        defs.append(_std_defs(name, 'debasher::explain_opt "-in-d" "<dir>" "in"',
                              f'debasher::define_opt_from_shared_dir "-in-d" {reference} optlist || return 1'))
    for name in both:
        defs.append(_std_defs(
            name, 'debasher::explain_opt "-out-d" "<dir>" "out"; debasher::explain_opt "-in-d" "<dir>" "in"',
            f'debasher::define_opt_from_shared_dir "-out-d" {reference} optlist || return 1\n'
            f'debasher::define_opt_from_shared_dir "-in-d" {reference} optlist || return 1'))
    adds = [f'    add_debasher_process "{n}" "cpus=1 mem=32 time=00:01:00"' for n in [*writers, *readers, *both]]
    text = "\n".join([preamble, "shd_shared_dirs()", "{", '    define_shared_dir "data"', "}", *defs,
                      "shd_program()", "{", *adds, "}", ""])
    path = tmp_path / "shd.sh"
    path.write_text(text)
    return path


def test_every_writer_of_a_shared_directory_is_connected_to_every_reader(tmp_path):
    # Two writers and two readers, the smallest case that tells every pair
    # from the first writer alone, the first reader alone or the pairs by
    # position; a process that writes and reads it gets no edge to itself
    program = import_program_from_script(_shared_dir_module(tmp_path, ["w1", "w2"], ["r1", "r2"], ["wr"]), "")

    names = {p.id: p.name for p in program.processes}
    pairs = {(names[e.sourceProcessId], names[e.targetProcessId]) for e in program.edges}
    assert pairs == {(w, r) for w in ("w1", "w2", "wr") for r in ("r1", "r2", "wr") if w != r}


def test_a_shared_directory_named_through_a_variable_is_recovered(tmp_path):
    module = _shared_dir_module(tmp_path, ["w1"], ["r1"], reference='"${DATA_NAME}"', preamble="DATA_NAME=data")

    program = import_program_from_script(module, "")

    assert {(o.label, o.channel, o.value) for p in program.processes for o in p.options} == {
        ("-out-d", "shared_dir", "data"), ("-in-d", "shared_dir", "data")}


def test_the_engine_is_not_asked_for_shared_directories_without_references(tmp_path, monkeypatch):
    # Without a reference the engine is not asked for them
    from api import program_import

    def fail(*args, **kwargs):
        raise AssertionError("the shared directories were asked for")

    monkeypatch.setattr(program_import, "run_doc_mod_all_shared_dirs", fail)
    script = _write_script(tmp_path, "sample_no_shd", _process_boilerplate("work", ["    :"]), ["work"])

    assert import_program_from_script(script, "").name == "sample_no_shd"


def test_the_specifications_that_the_model_does_not_hold_are_dropped(tmp_path):
    defs = _process_boilerplate("work", ["    :"])
    text = _write_script(tmp_path, "sample_specs", defs, ["work"]).read_text().replace(
        "time=00:01:00", "time=00:01:00 throttle=2 nodes=1")
    script = tmp_path / "sample_specs.sh"
    script.write_text(text)

    [work] = import_program_from_script(script, "").processes

    assert (work.computationalSpecs.cpus, work.computationalSpecs.time) == (1, "00:01:00")
    assert "throttle" not in work.computationalSpecs.model_dump()


@pytest.mark.parametrize("reference, value", [
    # A directory that no module declares, which the engine refuses
    ('"nodecl"', "nodecl"),
    # A variable that holds no shared directory when the module is imported
    ('"${NO_SUCH_NAME}"', "${NO_SUCH_NAME}"),
])
def test_a_shared_directory_that_the_engine_does_not_confirm_is_kept_as_written(tmp_path, reference, value):
    # So that script generation writes the same define_opt_from_shared_dir
    # again, which the engine checks and whose subdirectory it creates
    from api.script_generation import generate_script

    program = import_program_from_script(_shared_dir_module(tmp_path, ["w1"], [], reference=reference), "")

    [option] = program.processes[0].options
    assert (option.channel, option.value) == ("shared_dir", value)
    script = generate_script(program, skip_redundant_check=True)
    assert f'debasher::define_opt_from_shared_dir "-out-d" "{value}" optlist' in script



# --- The plain functions that aliases run ---------------------------------

_ALIAS_TARGETS_MODULE = """\
{preamble}
helper()
{{
    # A comment of the author
    echo helping
}}

again_explain_opts()
{{
    :
}}

more_explain_opts()
{{
    :
}}

aliases_program()
{{
    add_debasher_process "again" "cpus=1 mem=32 time=00:01:00" "alias=helper"
    add_debasher_process "more" "cpus=1 mem=32 time=00:01:00" "alias=helper"
}}
"""


def test_a_plain_function_that_aliases_run_goes_into_the_preamble_once(tmp_path):
    # So that the model holds it once, by name, and no alias keeps a copy
    script = tmp_path / "aliases.sh"
    script.write_text(_ALIAS_TARGETS_MODULE.format(preamble="MY_VAR=1"))

    program = import_program_from_script(script, "")

    assert program.preamble.count("helper()") == 1
    assert program.preamble.startswith("MY_VAR=1\n\nhelper()\n{\n    # A comment of the author")
    assert [p.code for p in program.processes] == ["", ""]


def test_a_plain_function_that_a_loaded_module_provides_stays_in_that_module(tmp_path):
    (tmp_path / "libhelp.sh").write_text("helper()\n{\n    echo helping\n}\n")
    script = tmp_path / "aliases.sh"
    text = _ALIAS_TARGETS_MODULE.format(preamble='load_debasher_module "libhelp"')
    # The module loads the function instead of defining it
    script.write_text(text[: text.index("helper()")] + text[text.index("again_explain_opts"):])

    program = import_program_from_script(script, str(tmp_path))

    assert program.preamble == 'load_debasher_module "libhelp"'
    assert [p.code for p in program.processes] == ["", ""]
