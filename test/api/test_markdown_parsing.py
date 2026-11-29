from api.markdown_parsing import get_function_header_name, split_function_blocks


def test_split_function_blocks_returns_a_single_block_when_there_are_no_helpers():
    code = "generate ()\n{\n    :\n}"

    assert split_function_blocks(code) == [code]


def test_split_function_blocks_splits_a_helper_and_its_caller_apart():
    # Mirrors debasher::_show_proc_implem_bash_func's own output shape:
    # same-script helpers first, the process's own exec function last,
    # each block blank-line separated.
    helper_block = "count_chars ()\n{\n    :\n}"
    exec_block = "count ()\n{\n    count_chars\n}"
    code = f"{helper_block}\n\n{exec_block}"

    assert split_function_blocks(code) == [helper_block, exec_block]


def test_split_function_blocks_returns_no_blocks_for_empty_code():
    assert split_function_blocks("") == []


# The dumps below are as declare -f writes them: "name () " and "{ " with a
# trailing blank, a here-document and a quoted string of several lines kept
# as written, and a blank line added after the terminator of a here-document
_HELPER_DUMP = "helper () \n{ \n    echo h\n}"


def test_split_function_blocks_keeps_a_here_document_with_a_blank_line_inside_whole():
    work = "work () \n{ \n    helper;\n    cat <<'TXT'\nfirst\n\nthird\nTXT\n\n    echo done\n}"

    assert split_function_blocks(f"{_HELPER_DUMP}\n\n{work}") == [_HELPER_DUMP, work]


def test_split_function_blocks_keeps_a_function_whole_across_the_blank_line_after_a_here_document():
    work = "work () \n{ \n    helper;\n    cat <<EOT\na\nEOT\n\n    echo done\n}"

    assert split_function_blocks(f"{_HELPER_DUMP}\n\n{work}") == [_HELPER_DUMP, work]


def test_split_function_blocks_keeps_a_quoted_string_with_a_blank_line_whole():
    work = 'work () \n{ \n    helper;\n    local s="x\n\ny";\n    echo "$s"\n}'

    assert split_function_blocks(f"{_HELPER_DUMP}\n\n{work}") == [_HELPER_DUMP, work]


def test_function_header_name_reads_the_first_lines_function_name():
    assert get_function_header_name("count_chars ()\n{\n    :\n}") == "count_chars"


def test_function_header_name_returns_none_for_empty_source():
    assert get_function_header_name("") is None


def test_parse_proc_info_markdown_reads_the_task_shaping_options_apart():
    from api.markdown_parsing import parse_proc_info_markdown

    info = parse_proc_info_markdown(
        "## worker\n"
        "\n"
        "### Process Options\n"
        "- `-id` <int> id of writer \n"
        "\n"
        "### Task Shaping Options\n"
        "Read only to define the tasks of the process; the process function does not receive them.\n"
        "- `-w` <int> Number of workers. (command-line,mandatory)\n"
    )

    options = {option.label: option for option in info.options}
    assert not options["-id"].taskShaping
    assert options["-w"].taskShaping
    assert options["-w"].commandLine and options["-w"].mandatory
    assert options["-w"].dataType == "int"
    assert options["-w"].description == "Number of workers."


def test_parse_options_takes_a_type_that_the_model_has_not_as_a_string():
    # Only explain_flag gives an option without a type, a flag
    from api.markdown_parsing import parse_options

    [fifo, flag] = parse_options(["- `-from_count` <fifo> input fifo from count", "- `-v` verbose flag"])

    assert fifo.dataType == "string"
    assert fifo.description == "input fifo from count"
    assert flag.dataType == "None"


def test_parse_options_keeps_a_description_of_several_lines_and_the_flags_after_it():
    # The engine prints a newline of the description as it is, inside the
    # item, so the flags come after the line that continues it
    from api.markdown_parsing import parse_options

    [option, other] = parse_options([
        "- `-x` <string> first line",
        "second line (command-line,mandatory)",
        "- `-y` <int> one line",
    ])

    assert option.description == "first line second line"
    assert option.commandLine and option.mandatory
    assert other.label == "-y"
