# *- bash -*
# Resident-program reference that observes the outside world, for a real
# debasher_exec run: watch watches the directory that -watchdir names and,
# once a file ending in .bam is complete there, sends launch a request for
# it; launch runs count_lines of debasher_watch_batch.sh, alone, for each
# request, in a run directory of its own, and tells sink when each one ends.
# A Supervisor watches the three and relays a manual trigger to watch.

debasher_watch_ref_shared_dirs()
{
    :
}

debasher_watch_ref_program_type()
{
    debasher::program_type "resident"
}

########
watch_document()
{
    debasher::document_process "Watches a directory and sends a request for each complete .bam file."
}

watch_explain_opts()
{
    debasher::explain_opt "-watchdir" "<string>" "directory to watch"
    debasher::explain_opt "-trigger" "<fifo>" "control fifo from the supervisor"
    debasher::explain_opt "-outrequests" "<fifo>" "output fifo to launch, one request per file"
    debasher::explain_opt "-outhb" "<fifo>" "heartbeat fifo to the supervisor"
}

watch_identify_cmdline_opts()
{
    debasher::opt_is_cmdline "-watchdir"
}

watch_define_opts()
{
    local cmdline=$1
    local optlist=""
    debasher::define_cmdline_opt "$cmdline" "-watchdir" optlist || return 1
    debasher::define_opt_from_proc_out "-trigger" "sup" "-outtrig" optlist || return 1
    debasher::define_fifo_opt "-outrequests" "watch_requests" optlist || return 1
    debasher::define_fifo_opt "-outhb" "watch_hb" optlist || return 1
    debasher::save_opt_list optlist
}

watch_heredoc_py()
{
    cat <<'EOF'
import os

from debasher_runtime_lib import DirectoryWatcher


class Watch(DirectoryWatcher):
    PATTERN = "*.bam"
    HEARTBEAT_INTERVAL_SECS = 0.2
    OBSERVE_INTERVAL_SECS = 0.3

    def request_for(self, path):
        name = os.path.splitext(os.path.basename(path))[0]
        return {"opts": {"-infile": path, "-outf": "lines.txt"}, "run": name}


Watch().run()
EOF
}

########
launch_document()
{
    debasher::document_process "Runs count_lines for each request, and tells sink when each batch run ends."
}

launch_explain_opts()
{
    debasher::explain_opt "-pfile" "<string>" "module of the process to launch, found beside this module"
    debasher::explain_opt "-process" "<string>" "process of that module to launch alone"
    debasher::explain_opt "-requests" "<fifo>" "input fifo from watch"
    debasher::explain_opt "-outdone" "<fifo>" "output fifo to sink, one notice per batch run"
    debasher::explain_opt "-outhb" "<fifo>" "heartbeat fifo to the supervisor"
}

launch_identify_cmdline_opts()
{
    :
}

launch_define_opts()
{
    local optlist=""
    debasher::define_opt "-pfile" "debasher_watch_batch.sh" optlist || return 1
    debasher::define_opt "-process" "count_lines" optlist || return 1
    debasher::define_opt_from_proc_out "-requests" "watch" "-outrequests" optlist || return 1
    debasher::define_fifo_opt "-outdone" "launch_done" optlist || return 1
    debasher::define_fifo_opt "-outhb" "launch_hb" optlist || return 1
    debasher::save_opt_list optlist
}

launch_heredoc_py()
{
    cat <<'EOF'
from debasher_runtime_lib import ProgramLauncher


class Launch(ProgramLauncher):
    HEARTBEAT_INTERVAL_SECS = 0.2
    OBSERVE_INTERVAL_SECS = 0.2


Launch().run()
EOF
}

########
sink_document()
{
    debasher::document_process "Receives the notices of launch; its input log is the trace a test reads."
}

sink_explain_opts()
{
    debasher::explain_opt "-from_launch" "<fifo>" "input fifo from launch"
    debasher::explain_opt "-outhb" "<fifo>" "heartbeat fifo to the supervisor"
}

sink_identify_cmdline_opts()
{
    :
}

sink_define_opts()
{
    local optlist=""
    debasher::define_opt_from_proc_out "-from_launch" "launch" "-outdone" optlist || return 1
    debasher::define_fifo_opt "-outhb" "sink_hb" optlist || return 1
    debasher::save_opt_list optlist
}

sink_heredoc_py()
{
    cat <<'EOF'
from debasher_runtime_lib import FBPProcess


class Sink(FBPProcess):
    HEARTBEAT_INTERVAL_SECS = 0.2

    def process_data(self, port_name, packet):
        pass

    def capture_node_state(self):
        return {}

    def restore_node_state(self, node_state):
        pass

    def initialize_runtime(self):
        pass


Sink().run()
EOF
}

########
sup_document()
{
    debasher::document_process "Supervises watch, launch and sink; relays a manual trigger from outside to watch."
}

sup_explain_opts()
{
    debasher::explain_opt "-hb_watch" "<fifo>" "watch's heartbeat fifo"
    debasher::explain_opt "-hb_launch" "<fifo>" "launch's heartbeat fifo"
    debasher::explain_opt "-hb_sink" "<fifo>" "sink's heartbeat fifo"
    debasher::explain_opt "-outtrig" "<fifo>" "trigger fifo to watch"
    debasher::explain_opt "-manual" "<fifo>" "externally fed manual trigger fifo"
}

sup_identify_cmdline_opts()
{
    :
}

sup_define_opts()
{
    local optlist=""
    debasher::define_opt_from_proc_out "-hb_watch" "watch" "-outhb" optlist || return 1
    debasher::define_opt_from_proc_out "-hb_launch" "launch" "-outhb" optlist || return 1
    debasher::define_opt_from_proc_out "-hb_sink" "sink" "-outhb" optlist || return 1
    debasher::define_fifo_opt "-outtrig" "sup_trig" optlist --control || return 1
    debasher::define_fifo_opt "-manual" "sup_manual" optlist --control || return 1
    debasher::save_opt_list optlist
}

sup_heredoc_py()
{
    cat <<'EOF'
from debasher_runtime_lib import Supervisor


class Sup(Supervisor):
    HEARTBEAT_CHECK_INTERVAL_SECS = 0.5
    HEARTBEAT_TIMEOUT_SECS = 3


Sup().run()
EOF
}

########
debasher_watch_ref_program()
{
    debasher::add_debasher_process "watch" "cpus=1 mem=32 time=00:10:00"
    debasher::add_debasher_process "launch" "cpus=1 mem=32 time=00:10:00"
    debasher::add_debasher_process "sink" "cpus=1 mem=32 time=00:10:00"
    debasher::add_debasher_process "sup" "cpus=1 mem=32 time=00:10:00"
}
