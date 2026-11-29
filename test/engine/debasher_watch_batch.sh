# *- bash -*
# Module with the process that the watcher reference program launches, alone,
# for each file that arrives (see debasher_watch_ref.sh): count_lines writes
# how many lines a file has.

debasher_watch_batch_shared_dirs()
{
    :
}

########
count_lines_document()
{
    debasher::document_process "Writes how many lines a file has."
}

count_lines_explain_opts()
{
    debasher::explain_opt "-infile" "<file>" "file whose lines are counted"
    debasher::explain_opt "-outf" "<file>" "file the count is written to"
}

count_lines_identify_cmdline_opts()
{
    debasher::opt_is_cmdline "-infile"
    debasher::opt_is_cmdline "-outf"
}

count_lines_define_opts()
{
    local cmdline=$1
    local optlist=""
    debasher::define_cmdline_opt "$cmdline" "-infile" optlist || return 1
    debasher::define_cmdline_opt "$cmdline" "-outf" optlist || return 1
    debasher::save_opt_list optlist
}

count_lines()
{
    local infile=$(debasher::read_opt_value_from_func_args "-infile" "$@")
    local outf=$(debasher::read_opt_value_from_func_args "-outf" "$@")
    wc -l < "${infile}" > "${outf}"
}

########
debasher_watch_batch_program()
{
    debasher::add_debasher_process "count_lines" "cpus=1 mem=32 time=00:10:00"
}
