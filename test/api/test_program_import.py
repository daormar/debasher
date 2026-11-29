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
