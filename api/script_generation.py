import re
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path

from .debasher_constants import (
    DEFAULT_PROCESS_CPUS,
    DEFAULT_PROCESS_MEM,
    DEFAULT_PROCESS_TIME,
    MODULE_DOCUMENT_SUFFIX,
    MODULE_PROGRAM_SUFFIX,
    MODULE_PROGRAM_TYPE_SUFFIX,
    MODULE_SHARED_DIRS_SUFFIX,
    RESERVED_MODULE_METHOD_SUFFIXES,
    PROCESS_METHOD_DOCUMENT_SUFFIX,
    PROCESS_METHOD_EXPLAIN_OPTS_SUFFIX,
    PROCESS_METHOD_EXPLAIN_TASK_SHAPING_OPTS_SUFFIX,
    PROCESS_METHOD_IDENTIFY_CMDLINE_OPTS_SUFFIX,
    PROCESS_METHOD_EXEC_SUFFIX,
    PROCESS_METHOD_RESET_OUTFILES_SUFFIX,
    PROCESS_METHOD_POST_SUFFIX,
    PROCESS_METHOD_SKIP_SUFFIX,
    PROCESS_METHOD_CONDA_ENVS_SUFFIX,
    PROCESS_METHOD_DOCKER_IMGS_SUFFIX,
)
from .doc_mod import parse_all_envvars_markdown, run_doc_mod, run_doc_mod_all_shared_dirs, run_get_proc_info
from .markdown_parsing import get_function_header_name, parse_proc_info_markdown, split_function_blocks
from .bash_text import INDENT, indent_block, quote_func_file_path, quote_text, quote_word
from .models import (
    AdditionalSpecs,
    ComputationalSpecs,
    Program,
    ProgramProcess,
    SeqAdditionalSpecs,
    SeqComputationalSpecs,
    SeqProcess,
)
from .option_handler_generation import (
    add_opts_handler,
    is_fanout_label,
    map_connections_by_option,
    map_readers_by_option,
    normalize_connected_inputs,
    refuse_connected_inputs_with_value_elsewhere,
    refuse_fifos_with_several_readers,
    refuse_inputs_with_several_connections,
)
from .process_names import find_option_label_problem
from .resident_generation import prepare_resident_program_for_generation
from .topology import get_code_file_path, get_method_file_path, write_code_files


SCRIPT_HEADER = "# AUTOMATICALLY GENERATED DEBASHER SCRIPT"

def _fill_default_specs(specs: ComputationalSpecs) -> ComputationalSpecs:
    """Takes the computational specifications of a process; returns a copy
    with the default of each of cpus, mem and time that they do not give."""
    return specs.model_copy(
        update={
            "cpus": DEFAULT_PROCESS_CPUS if specs.cpus is None else specs.cpus,
            "mem": DEFAULT_PROCESS_MEM if specs.mem is None else specs.mem,
            "time": specs.time or DEFAULT_PROCESS_TIME,
        }
    )


def _format_number(value: int | float) -> str:
    """Takes a number; returns it as digits, with a decimal point only when it
    has decimals."""
    # The engine takes no exponent, as that of 1e+06, and a rounded number would
    # be another limit
    if value == int(value):
        return str(int(value))
    return format(Decimal(repr(value)), "f")


def _format_computational_specs(specs: ComputationalSpecs | SeqComputationalSpecs) -> str:
    """Takes the computational specifications of a process or a sequential
    process; returns them as the engine reads them: "name=value" pairs
    separated by spaces, for the specifications that are set."""
    parts = []
    if specs.cpus is not None:
        parts.append(f"cpus={_format_number(specs.cpus)}")
    if specs.mem is not None:
        parts.append(f"mem={_format_number(specs.mem)}")
    if specs.time is not None:
        parts.append(f"time={specs.time}")
    # The specifications that the nodes of a resident program read, under
    # the names of the engine (see "Computational specifications of a
    # resident process" in doc/design_doc_resident.md), none of them set for a general program
    # and none held by the specifications of a sequential process.
    for name in RESIDENT_COMP_SPEC_NAMES:
        value = getattr(specs, name, None)
        if value is None:
            continue
        if isinstance(value, bool):
            # The engine reads yes or no (see debasher::_check_resident_comp_spec_values)
            parts.append(f"{name}={'yes' if value else 'no'}")
        else:
            parts.append(f"{name}={_format_number(value)}" if isinstance(value, (int, float)) else f"{name}={value}")
    return " ".join(parts)


# The computational specifications that only a node of a resident program
# reads, under the names of the engine, which the Python SDK takes by the
# same names.
RESIDENT_COMP_SPEC_NAMES = (
    "input_log_max_mb",
    "out_backlog_max_mb",
    "out_backlog_fail_mb",
    "gil_switch_interval_ms",
    "inbound_queue_max_mb",
    "startup_timeout_s",
    "max_concurrent_runs",
    "batch_sched",
    "batch_conda_support",
    "batch_docker_support",
    "heartbeat_timeout_s",
)


def _format_alias_opt_map(specs: AdditionalSpecs) -> str | None:
    """Takes the additional specifications of a process; returns the value
    of its alias_opt_map attribute ("from:to" pairs separated by commas), or
    None when the specifications map no option."""
    if not specs.aliasOptMap:
        return None
    return ",".join(f"{m.fromLabel}:{m.toLabel}" for m in specs.aliasOptMap)


def _format_additional_specs(specs: AdditionalSpecs | SeqAdditionalSpecs) -> str:
    """Takes the additional specifications of a process or a sequential
    process; returns them as the engine reads them: "name=value" attributes
    separated by ";", for the specifications that are set."""
    parts = []
    # A sequential process has neither "force" nor "processdeps"
    if getattr(specs, "force", False):
        # The engine only recognizes "force=yes" (see
        # debasher::_extract_force_from_process_spec /
        # _define_forced_rerun_processes in
        # engine/debasher_lib_sched_rerun.sh, which checks
        # `[ ${process_forced} = "yes" ]`), a bare "forced" token would
        # never match.
        parts.append("force=yes")
    processdeps = getattr(specs, "processdeps", None)
    if processdeps:
        parts.append(f"processdeps={processdeps}")
    if specs.alias:
        parts.append(f"alias={specs.alias}")
        # The engine's own attribute key is "alias_opt_map" (see
        # debasher::_add_debasher_alias_process / debasher::add_debasher_process
        # in engine/debasher_lib_programs.sh), only valid alongside
        # "alias" or "ext_alias". "alias" wins when both are somehow
        # set (see debasher::add_debasher_process's own precedence), so
        # it claims the map first.
        alias_opt_map = _format_alias_opt_map(specs)
        if alias_opt_map:
            parts.append(f"alias_opt_map={alias_opt_map}")
    if specs.externalAlias:
        # The engine's own attribute key is "ext_alias" (see
        # debasher::_extract_ext_alias_from_process_spec /
        # debasher::add_debasher_process in engine/debasher_lib_programs.sh);
        # "externalAlias" is only this app's field name for it.
        parts.append(f"ext_alias={specs.externalAlias}")
        if not specs.alias:
            alias_opt_map = _format_alias_opt_map(specs)
            if alias_opt_map:
                parts.append(f"alias_opt_map={alias_opt_map}")
    # Only a sequential process has "sched"
    sched = getattr(specs, "sched", None)
    if sched:
        parts.append(f"sched={sched}")
    # The engine's extract_attr_from_process_additional_specs (unlike
    # its comp-specs counterpart) always splits on ";", with no
    # legacy-space fallback, so joining with anything else here would
    # silently break extraction of every attribute after the first.
    return ";".join(parts)


def _add_preamble(preamble):
    """Takes the preamble of a program; returns the lines of the module that
    hold it, none for an empty preamble."""
    if preamble:
        return [preamble]
    else:
        return []


def _add_document_module_func(name, description):
    """Takes the name of a program and its description; returns the lines
    of the _document method of its module, which does nothing for an empty
    description."""
    lines = [f"{name}{MODULE_DOCUMENT_SUFFIX}()", "{"]
    if description:
        lines.append(f'{INDENT}debasher::document_module "{quote_text(description)}"')
    else:
        lines.append(INDENT + ":")
    lines.append("}")
    return lines


def _add_program_type_func(name, durability):
    """Takes the name of a program and its durability mode; returns the lines
    of the module-level function that makes the module a resident program. A
    general program writes none, since a module without one is general. The
    durability mode goes as the second argument only when it is non-durable."""
    mode = ' "non-durable"' if durability == "non-durable" else ""
    return [f"{name}{MODULE_PROGRAM_TYPE_SUFFIX}()", "{", f'{INDENT}debasher::program_type "resident"{mode}', "}"]


def _add_shared_dirs_func(name, shared_dirs):
    """Takes the name of a program and its shared directories; returns the
    lines of the method of its module that defines each shared directory, a
    method that does nothing when there are none."""
    lines = [f"{name}{MODULE_SHARED_DIRS_SUFFIX}()", "{"]
    if shared_dirs:
        for shared_dir in shared_dirs:
            lines.append(f'{INDENT}debasher::define_shared_dir "{shared_dir}"')
    else:
        lines.append(INDENT + ":")
    lines.append("}")
    return lines


def _add_document_proc_func(process):
    """Takes a process; returns the lines of its _document method, which
    does nothing for a process without a description."""
    lines = [f"{process.name}{PROCESS_METHOD_DOCUMENT_SUFFIX}()", "{"]
    if process.description:
        lines.append(f'{INDENT}debasher::document_process "{quote_text(process.description)}"')
    else:
        lines.append(INDENT + ":")
    lines.append("}")
    return lines


def _list_task_options(process):
    """Takes a process; returns the options that its tasks receive: all but
    its task shaping options."""
    return [option for option in process.options if not option.taskShaping]


def _add_explain_opts_func(process):
    """Takes a process; returns the lines of its _explain_opts, which
    explains each option that a task receives, or does nothing."""
    lines = [f"{process.name}{PROCESS_METHOD_EXPLAIN_OPTS_SUFFIX}()", "{"]
    task_options = _list_task_options(process)
    if task_options:
        for option in task_options:
            if option.dataType == "None":
                lines.append(f'{INDENT}debasher::explain_flag "{option.label}" "{quote_text(option.description)}"')
            else:
                # The data type between angle brackets ("<int>"), as the
                # modules of data/programs write it; the option channel is
                # not said here
                lines.append(f'{INDENT}debasher::explain_opt "{option.label}" "<{option.dataType}>" "{quote_text(option.description)}"')
    else:
        lines.append(INDENT + ":")
    lines.append("}")
    return lines


def _refuse_bad_task_shaping_option(process, option) -> None:
    """
    Takes a process and one of its task shaping options; returns nothing.
    Raises ValueError when the engine would not take the option as one: a
    task shaping option is a mandatory command line option with a value,
    which no connection, option channel or process specification can give,
    and which is not a fanout family.
    """
    if not (option.commandLine and option.mandatory):
        raise ValueError(
            f'Task shaping option "{option.label}" on "{process.name}" must be a '
            "mandatory command-line option."
        )
    if option.dataType == "None":
        raise ValueError(f'Task shaping option "{option.label}" on "{process.name}" can\'t be a flag.')
    if option.direction == "output":
        raise ValueError(f'Task shaping option "{option.label}" on "{process.name}" can\'t be an output.')
    if option.channel != "none" or option.fromProcessSpec:
        raise ValueError(
            f'Task shaping option "{option.label}" on "{process.name}" takes its value '
            "from the command line only."
        )
    if process.optionsHandler.mode == "standard" and is_fanout_label(option.label):
        raise ValueError(f'Task shaping option "{option.label}" on "{process.name}" can\'t be a fanout family.')


def _refuse_bad_task_shaping_options(program: Program) -> None:
    """Takes a program; returns nothing. Raises ValueError for a task
    shaping option that the engine would not take as one (see
    _refuse_bad_task_shaping_option)."""
    for process in program.processes:
        for option in process.options:
            if option.taskShaping:
                _refuse_bad_task_shaping_option(process, option)


def _add_explain_task_shaping_opts_func(process):
    """Takes a process; returns the lines of the method that declares its
    task shaping options, none when it has none."""
    shaping_options = [option for option in process.options if option.taskShaping]
    if not shaping_options:
        return []
    lines = [f"{process.name}{PROCESS_METHOD_EXPLAIN_TASK_SHAPING_OPTS_SUFFIX}()", "{"]
    for option in shaping_options:
        lines.append(f'{INDENT}debasher::explain_task_shaping_opt "{option.label}" "<{option.dataType}>" "{quote_text(option.description)}"')
    lines.append("}")
    return lines


def _add_identify_cmdline_opts_func(process):
    """Takes a process; returns the lines of its _identify_cmdline_opts,
    which marks each command line option that a task receives as mandatory
    or not."""
    # A task shaping option is a command line option already, and the
    # engine refuses a mark on it
    lines = [f"{process.name}{PROCESS_METHOD_IDENTIFY_CMDLINE_OPTS_SUFFIX}()", "{"]
    task_options = _list_task_options(process)
    if task_options:
        cmdline_option_found = False
        for option in task_options:
            if option.commandLine:
                if option.mandatory:
                    lines.append(f'{INDENT}debasher::opt_is_cmdline "{option.label}"')
                else:
                    lines.append(f'{INDENT}debasher::opt_is_non_mandatory_cmdline "{option.label}"')
                cmdline_option_found = True
        if not cmdline_option_found:
            lines.append(INDENT + ":")
    else:
        lines.append(INDENT + ":")
    lines.append("}")
    return lines


# A process implemented in anything but bash isn't a bash function at
# all: the engine recognizes it via a function named
# "<processname>_heredoc_<suffix>" (debasher_lib.sh's
# DEBASHER_PROCESS_FUNCNAMES/DEBASHER_HEREDOC_LANGUAGES) that prints the
# raw interpreter source, and auto-generates the actual "<processname>()"
# wrapper around it (debasher::_create_process_func_heredoc), see
# debasher::_is_heredoc_process in engine/debasher_lib_programs.sh. The
# engine also accepts the legacy variable form, "<processname>_<suffix>",
# which import still reads, but a Bash variable name cannot contain the
# "." of a namespaced process ("mymodule.hello_py=..." runs as a command),
# so script generation always writes the function.
_HEREDOC_FUNCNAME_SUFFIXES = {
    "python": "heredoc_py",
    "r": "heredoc_r",
    "perl": "heredoc_perl",
    "groovy": "heredoc_groovy",
}


def _write_code_definition_lines(process_name: str, language: str, code: str) -> list[str]:
    """Takes the name of a process, the language of its code and the code;
    returns the lines that define it in the module: the Bash function as it
    is, or a heredoc function that prints the code in another language."""
    if language == "bash":
        return [code]
    suffix = _HEREDOC_FUNCNAME_SUFFIXES[language]
    return [f"{process_name}_{suffix}()", "{", "    cat <<'EOF'", code, "EOF", "}"]


def _add_exec_func(process):
    """Takes a process; returns the lines that define its code in the
    module, none for a process without code or for an alias or an
    external alias."""
    # An alias/external alias supplies the implementation itself (the
    # engine builds the "<processname>()" wrapper from the "alias"/
    # "ext_alias" additional-spec attribute, see
    # debasher::_add_debasher_alias_process/_add_debasher_ext_alias_process
    # in engine/debasher_lib_programs.sh), so process.code, if any, is
    # never actually used and embedding it would just be dead code.
    if process.additionalSpecs.alias or process.additionalSpecs.externalAlias:
        return []
    if not process.code:
        return []
    return _write_code_definition_lines(process.name, process.language, process.code)


# The DEBASHER_PROCESS_METHODS (engine/debasher_lib.sh) not covered by any
# other _add_*_func: unlike _add_exec_func, the frontend only collects
# each of these as a function *body* (see AdditionalMethodsEditor.tsx),
# so the definition itself is generated here rather than embedded
# verbatim. None of them take a fixed positional-arg header, reset_
# outfiles/post/skip receive the same args as the process's own exec
# function (accessible via "$@", see debasher_lib_sched.sh's
# debasher::_execute_task), while conda_envs/docker_imgs are called
# with no arguments at all.
_ADDITIONAL_METHOD_SUFFIXES = (
    ("resetOutfilesCode", PROCESS_METHOD_RESET_OUTFILES_SUFFIX),
    ("postCode", PROCESS_METHOD_POST_SUFFIX),
    ("skipCode", PROCESS_METHOD_SKIP_SUFFIX),
    ("condaEnvsCode", PROCESS_METHOD_CONDA_ENVS_SUFFIX),
    ("dockerImgsCode", PROCESS_METHOD_DOCKER_IMGS_SUFFIX),
)


def _write_conda_env_lines(envs) -> str:
    """Takes the Conda environments given as data; returns the body of the
    method that declares them."""
    return "\n".join(
        f"debasher::define_conda_env {quote_word(env.name, 'A Conda environment name')} "
        f"{quote_word(env.file, 'A Conda environment file')} || return 1"
        for env in envs
    )


def _write_docker_img_lines(imgs) -> str:
    """Takes the Docker images given as data; returns the body of the method
    that pulls them."""
    return "\n".join(f"debasher::pull_docker_img {quote_word(img, 'A Docker image')} || return 1" for img in imgs)


def _set_body_from_data(process, bodies: dict, field: str, data_field: str, what: str, body: str) -> None:
    """Takes a process, the bodies of its methods by field, the field of a
    method, the field of the same data given as a list, the name of that
    data and the body written from the list; returns nothing, and sets the
    body. Raises ValueError when the method has a body of its own too."""
    if bodies[field]:
        raise ValueError(
            f'Process "{process.name}" gives its {what} both as a list and as the body of the method: '
            f"empty {field} or remove {data_field}."
        )
    bodies[field] = body


def _get_method_bodies(process) -> dict[str, str]:
    """Takes a process; returns the body of each of its additional methods,
    by the field of AdditionalMethods that holds it: as the process gives
    it, but for a skip method in Python, which calls its skip file, and for
    the Conda environments and Docker images given as data, which become
    the calls of the engine that declare them. Raises ValueError for data
    given both as a list and as the body of its method."""
    methods = process.additionalMethods
    bodies = {field: getattr(methods, field) for field, _ in _ADDITIONAL_METHOD_SUFFIXES}
    if methods.skipLanguage == "python" and methods.skipCode:
        path = quote_func_file_path(process, get_method_file_path(process, "skip"))
        bodies["skipCode"] = f'debasher::skip_from_file "{process.name}" {path} "$@"'
    if methods.condaEnvs:
        _set_body_from_data(process, bodies, "condaEnvsCode", "condaEnvs", "Conda environments",
                            _write_conda_env_lines(methods.condaEnvs))
    if methods.dockerImgs:
        _set_body_from_data(process, bodies, "dockerImgsCode", "dockerImgs", "Docker images",
                            _write_docker_img_lines(methods.dockerImgs))
    return bodies


def _add_method_body_func(process_name, suffix, code):
    """Takes the name of a process, the suffix of one of its additional
    methods and its body; returns the lines of the method, or none for a
    method without a body, which the engine does not require."""
    if not code:
        return []
    lines = [f"{process_name}{suffix}()", "{"]
    lines.append(indent_block(code, INDENT))
    lines.append("}")
    return lines


def _add_additional_methods_funcs(process):
    """Takes a process; returns the lines of the function of each of its
    additional methods that has a body, one list per function."""
    bodies = _get_method_bodies(process)
    return [_add_method_body_func(process.name, suffix, bodies[field]) for field, suffix in _ADDITIONAL_METHOD_SUFFIXES]


def _get_intact_group_ids(program):
    """
    Takes a program; returns the set of the groupIds of its groups whose
    members, processes and sequential processes, all still carry their
    groupSource (as many as groupSize).
    """
    # The editor dissolves a group before an edit that touches it; this
    # checks again a program saved against that rule, such as one edited by
    # hand
    group_sizes = {}
    member_counts = {}
    for member in [*program.processes, *program.seqProcesses]:
        group = member.groupSource
        if group is None:
            continue
        group_sizes[group.groupId] = group.groupSize
        member_counts[group.groupId] = member_counts.get(group.groupId, 0) + 1
    return {
        group_id
        for group_id, size in group_sizes.items()
        if member_counts[group_id] == size
    }


def _write_add_member_line(member: ProgramProcess | SeqProcess) -> str:
    """Takes a process or a sequential process; returns the line of the
    _program method that adds it alone, with its computational and its
    additional specifications."""
    if isinstance(member, SeqProcess):
        # A sequential process keeps its own specifications, all optional
        add_function, specs = "debasher::add_debasher_seq_process", member.computationalSpecs
    else:
        # The engine requires cpus, mem and time of a process
        add_function, specs = "debasher::add_debasher_process", _fill_default_specs(member.computationalSpecs)
    comp_specs = _format_computational_specs(specs)
    add_specs = _format_additional_specs(member.additionalSpecs)
    return f'{INDENT}{add_function} "{member.name}" "{comp_specs}" "{add_specs}"'


def _add_program_function(program):
    """
    Takes a program; returns the lines of the _program method of its
    module, which adds each process and sequential process, or a whole
    intact group with one debasher::add_debasher_program.
    """
    lines = [f"{program.name}{MODULE_PROGRAM_SUFFIX}()", "{"]
    intact_group_ids = _get_intact_group_ids(program)
    emitted_group_ids = set()
    members = [*program.processes, *program.seqProcesses]
    # The processes, then the sequential processes: a member of an intact
    # group, of either kind, is added by the debasher::add_debasher_program of
    # its group, written once, where its first member comes
    for member in members:
        group = member.groupSource
        if group is None or group.groupId not in intact_group_ids:
            lines.append(_write_add_member_line(member))
        elif group.groupId not in emitted_group_ids:
            emitted_group_ids.add(group.groupId)
            lines.append(f'{INDENT}debasher::add_debasher_program "{group.programName}"')
    # Bash takes no function with an empty body
    if not members:
        lines.append(INDENT + ":")
    lines.append("}")
    return lines


def _refuse_bad_option_labels(program: Program) -> None:
    """Takes a program; returns nothing. Raises ValueError for an option
    whose label the engine refuses, which would fail the run when the
    engine defines the options of the process, and for a label that two
    options of a process share."""
    for process in program.processes:
        seen: set[str] = set()
        for option in process.options:
            problem = find_option_label_problem(option.label)
            if problem:
                raise ValueError(f'Option "{option.label}" on "{process.name}": {problem}')
            # The engine merges two options of one label, and the topology
            # file, which keys the options of a process by their labels,
            # would keep only one of them
            if option.label in seen:
                raise ValueError(
                    f'Process "{process.name}" has more than one option labeled "{option.label}": '
                    "relabel or remove one of them."
                )
            seen.add(option.label)


def _refuse_bad_seq_processes(program: Program) -> None:
    """
    Takes a program; returns nothing, and raises ValueError when the
    engine would refuse its sequential processes: any in a resident
    program, and a list of values for the time of one (see
    debasher::_check_seq_process_specs in engine/debasher_lib_programs.sh).
    """
    if not program.seqProcesses:
        return
    if program.programType == "resident":
        raise ValueError("A resident program cannot have sequential processes.")
    for seq_process in program.seqProcesses:
        # The memory is a number in the model, and so never a list
        time = seq_process.computationalSpecs.time
        if time and "," in time:
            raise ValueError(
                f'Sequential process "{seq_process.name}" gives a list of values for its time ({time}), '
                "but a step runs only once: give it a single value."
            )


def _refuse_colliding_names(program: Program) -> None:
    """
    Takes a program; returns nothing, and raises ValueError when two of its
    processes and sequential processes have one name, compared without
    regard to case.
    """
    # The output directory of a process and its code file are named after
    # it, and a file system that ignores case, as that of macOS by default,
    # makes "count" and "COUNT" one
    seen: dict[str, str] = {}
    for member in [*program.processes, *program.seqProcesses]:
        key = member.name.lower()
        if key in seen:
            raise ValueError(
                f'"{member.name}" and "{seen[key]}" name two processes or sequential processes: their names '
                "cannot be the same, whatever the case, since the output directory and the code file of each "
                "are named after it."
            )
        seen[key] = member.name


def _refuse_module_method_names(program: Program) -> None:
    """
    Takes a program; returns nothing. Raises ValueError for a process or a
    sequential process whose function would be a method of the module of
    the program: one named as the program, whose `_document` method would be
    that of the module, or as the program followed by the suffix of a module
    method (`<program>_program`).
    """
    # The rule of the engine for a process name does not see the clash,
    # since the clash depends on the name of the module and not on the
    # process alone
    module_methods = {program.name + suffix: suffix for suffix in RESERVED_MODULE_METHOD_SUFFIXES}
    members = [("Process", p) for p in program.processes] + [("Sequential process", p) for p in program.seqProcesses]
    for kind, member in members:
        if member.name == program.name:
            raise ValueError(
                f'{kind} "{member.name}" has the name of its program, and its method '
                f'"{member.name}{MODULE_DOCUMENT_SUFFIX}" would be that of the module: rename the process or '
                "the program."
            )
        if member.name in module_methods:
            raise ValueError(
                f'{kind} "{member.name}" is named as the method "{module_methods[member.name]}" of the module '
                f'of program "{program.name}": rename the process or the program.'
            )


def defines_bash_function(code: str, name: str) -> bool:
    """Takes Bash code and a function name; returns whether the code defines
    a function of that name, in either form that Bash accepts ("name()" or
    "function name")."""
    # Mirrors definesBashFunction in frontend/src/models/seqProcess.ts
    escaped = re.escape(name)
    pattern = rf"^\s*(function\s+{escaped}(\s*\(\s*\)|\s|$)|{escaped}\s*\(\s*\))"
    return re.search(pattern, code, re.MULTILINE) is not None


def _join_blocks(blocks: list[list[str]]) -> list[str]:
    """Takes the lines of the functions of a module, one list per function,
    an empty one for a function that is not written; returns them as the
    lines of the module, each function followed by two blank lines."""
    lines: list[str] = []
    for block in blocks:
        if block:
            lines.extend([*block, "", ""])
    return lines


def _write_module_head_blocks(program: Program) -> list[list[str]]:
    """Takes a program; returns the head of its module: the header line, the
    preamble and the methods of the module, one list of lines each."""
    blocks = [[SCRIPT_HEADER], _add_preamble(program.preamble)]
    blocks.append(_add_document_module_func(program.name, program.description))
    blocks.append(_add_shared_dirs_func(program.name, program.sharedDirs))
    # Only a resident program says its type
    if program.programType == "resident":
        blocks.append(_add_program_type_func(program.name, program.durability))
    return blocks


def _write_process_blocks(
    process, provided_processes, process_modes, connections_by_option, readers_by_option
) -> list[list[str]]:
    """Takes a process, the names of the processes whose code the preamble
    provides, the modes of the processes by name and the maps of
    connections and readers by option; returns the functions of the
    process, one list of lines each. Raises ValueError as its option
    definitions do."""
    return [
        _add_document_proc_func(process),
        _add_explain_opts_func(process),
        _add_explain_task_shaping_opts_func(process),
        _add_identify_cmdline_opts_func(process),
        add_opts_handler(process, process_modes, connections_by_option, readers_by_option),
        # The code that a module of the preamble provides is left out
        [] if process.name in provided_processes else _add_exec_func(process),
        *_add_additional_methods_funcs(process),
    ]


def _write_seq_process_blocks(seq_process, provided_processes) -> list[list[str]]:
    """Takes a sequential process and the names of the processes whose code
    the preamble provides; returns its functions, its description and its
    code, written as those of a process."""
    return [
        _add_document_proc_func(seq_process),
        [] if seq_process.name in provided_processes else _add_exec_func(seq_process),
    ]


def _build_script(
    program: Program,
    provided_processes: frozenset[str] = frozenset(),
) -> str:
    """
    Takes a program and the names of its processes and sequential
    processes whose code a module of the preamble provides, which are left
    out; returns the text of its module, in the order of "Layout of the
    generated module". Raises ValueError for what the module could not
    express.
    """
    # The checks that need every connection, before any line is written
    process_modes = {p.name: p.optionsHandler.mode for p in program.processes}
    refuse_inputs_with_several_connections(program)
    refuse_fifos_with_several_readers(program)
    refuse_connected_inputs_with_value_elsewhere(program)
    program = normalize_connected_inputs(program)
    connections_by_option = map_connections_by_option(program)
    readers_by_option = map_readers_by_option(program)

    blocks = _write_module_head_blocks(program)
    for process in program.processes:
        blocks.extend(_write_process_blocks(
            process, provided_processes, process_modes, connections_by_option, readers_by_option
        ))
    for seq_process in program.seqProcesses:
        blocks.extend(_write_seq_process_blocks(seq_process, provided_processes))
    # The program function ends the module, with no blank line after it
    return "\n".join([*_join_blocks(blocks), *_add_program_function(program)]) + "\n"


def _get_proc_info_code(script_path: Path, process_name: str, debasher_mod_dir: str) -> str:
    """Takes the path of a script, a process name and the DEBASHER_MOD_DIR to
    load modules from; returns the code that debasher_get_proc_info reports
    for that process. Raises RuntimeError when debasher_get_proc_info is
    missing, fails or times out."""
    markdown = run_get_proc_info(script_path, process_name, debasher_mod_dir)
    return parse_proc_info_markdown(markdown).code


def _get_module_provided_code(process_name: str, preamble: str, debasher_mod_dir: str) -> str:
    """
    Takes a process name, a preamble and the DEBASHER_MOD_DIR to load
    modules from; returns the code that debasher_get_proc_info reports for
    that name when only the preamble, with the modules it loads, is
    sourced, or an empty string when nothing there defines it. Raises
    RuntimeError when debasher_get_proc_info is missing, fails or times
    out.
    """
    # The code the process would get from the preamble alone, without
    # embedding its own code in the generated script
    with tempfile.TemporaryDirectory() as tmp_dir:
        preamble_path = Path(tmp_dir) / "preamble.sh"
        preamble_path.write_text(preamble)
        return _get_proc_info_code(preamble_path, process_name, debasher_mod_dir)


def _canonicalize_own_code(process_name: str, language: str, code: str, debasher_mod_dir: str) -> str:
    """
    Takes a process name, the language and code of the process and the
    DEBASHER_MOD_DIR to load modules from; returns the code that
    debasher_get_proc_info reports for that name from a file holding only
    that code, in the same printed form as _get_module_provided_code returns.
    Raises RuntimeError when debasher_get_proc_info is missing, fails or
    times out.
    """
    # The code of a process is typed freely, so it is compared only once
    # debasher_get_proc_info has printed it in its own `declare -f` form.
    # It is wrapped as _add_exec_func embeds it (a heredoc function for a
    # language other than Bash), so that debasher_get_proc_info recognizes
    # it as it would in the generated script
    with tempfile.TemporaryDirectory() as tmp_dir:
        code_path = Path(tmp_dir) / "code.sh"
        code_path.write_text("\n".join(_write_code_definition_lines(process_name, language, code)) + "\n")
        return _get_proc_info_code(code_path, process_name, debasher_mod_dir)


def _add_stub_if_without_code(member):
    """Takes a process or a sequential process; returns it with a Bash
    function that does nothing as its code when it has neither code nor
    an alias, or the member itself otherwise."""
    # An alias takes its code from what it names, so it needs none
    if member.additionalSpecs.alias or member.additionalSpecs.externalAlias or member.code:
        return member
    return member.model_copy(update={"language": "bash", "code": f"{member.name}()\n{{\n    :\n}}"})


def _add_stubs_to_processes_without_code(program: Program) -> Program:
    """
    Takes a program; returns a copy in which every process and sequential
    process with neither code nor an alias has a Bash function that does
    nothing as its code, the program itself left untouched.
    """
    return program.model_copy(update={
        "processes": [_add_stub_if_without_code(process) for process in program.processes],
        "seqProcesses": [_add_stub_if_without_code(seq_process) for seq_process in program.seqProcesses],
    })


def get_all_envvars(program: Program) -> dict[str, str]:
    """
    Takes a program; returns, by name, every variable newly bound while
    its generated script is sourced, or an empty dict for a program with
    no name or when debasher_doc_mod is missing, fails or times out.
    Raises ValueError or NotImplementedError for a program that
    generate_script refuses.
    """
    if not program.name:
        return {}

    # Deferred import: persistence imports this module, so importing it
    # at module scope here would be circular.
    from .persistence import copy_ext_alias_files

    debasher_mod_dir = program.envVars.get("DEBASHER_MOD_DIR", "")
    # debasher_doc_mod calls debasher::add_debasher_process for every process of
    # the script (see _add_program_function), and that fails the whole run
    # for any process with no exec function (debasher::
    # _add_debasher_regular_process in engine/debasher_lib_programs.sh),
    # not just that process. A program being edited often has a process
    # with no code yet, so each one gets a trivial stub, for this check
    # only and never in the saved script
    stubbed_program = _add_stubs_to_processes_without_code(program)

    with tempfile.TemporaryDirectory() as tmp_dir:
        # The engine resolves a relative ext_alias against the directory
        # of the .sh being loaded, here `tmp_dir`, not the home directory:
        # without its file, debasher_doc_mod would abort with "file not
        # found", and the failure, swallowed below, would hide every
        # variable of the program, not only those of that process
        copy_ext_alias_files(stubbed_program, tmp_dir)
        # The process files that the script refers to, for the same reason
        write_code_files(stubbed_program, tmp_dir)
        # debasher_doc_mod derives the expected "_program" function name
        # from the file's own basename (debasher::_get_program_funcname
        # in engine/debasher_lib_modules.sh), which must match what
        # _add_program_function actually emitted.
        script_path = Path(tmp_dir) / f"{program.name}.sh"
        # The whole generated script, not just the preamble, so that a
        # variable bound by something else is seen too. The check of
        # redundant exec functions is skipped: it costs one or two
        # debasher_get_proc_info runs per process, each time the editor of
        # the variables opens, and only keeps a duplicate out of a script
        # that here is thrown away
        # after one debasher_doc_mod run, where it does not matter which
        # copy of a function Bash keeps
        script_path.write_text(generate_script(stubbed_program, skip_redundant_check=True))
        try:
            markdown = run_doc_mod(script_path, debasher_mod_dir, flags=("--show-all-envvars",))
        except RuntimeError:
            # A failure of the tool is a convenience miss, not an error, as
            # _find_processes_provided_by_preamble treats a failing
            # _get_module_provided_code
            return {}
    return parse_all_envvars_markdown(markdown)


def get_reachable_shared_dirs(program: Program) -> list[str]:
    """
    Takes a program; returns the names of the shared directories it
    reaches, its own and those of every module that its preamble loads, or
    [] for a program with no name. Raises RuntimeError when
    debasher_doc_mod is missing, fails or times out, and ValueError or
    NotImplementedError for a program that generate_script refuses.
    """
    if not program.name:
        return []

    # The modules declare them, and the modules come from the preamble: the
    # processes play no part, and one still being written would only stop the
    # query
    module = program.model_copy(update={"processes": [], "seqProcesses": [], "edges": []})

    with tempfile.TemporaryDirectory() as tmp_dir:
        # debasher_doc_mod takes the name of the program from that of the file
        script_path = Path(tmp_dir) / f"{program.name}.sh"
        script_path.write_text(generate_script(module, skip_redundant_check=True))
        return run_doc_mod_all_shared_dirs(script_path, program.envVars.get("DEBASHER_MOD_DIR", ""))


# How long Bash may take to parse the code of a process.
_BASH_PARSE_TIMEOUT_SECS = 10

# How `declare -f` prints, inside the body of another function, the two ends
# of a function defined there: its header line, and the brace that closes it.
_NESTED_FUNC_HEADER_RE = re.compile(r"^    (?:function )?(?P<name>\S+) \(\) ?$")
_NESTED_FUNC_FOOT_RE = re.compile(r"^    \};?$")


def _run_bash_on(text: str, *options: str) -> str | None:
    """Takes a Bash text and options of Bash; returns what Bash prints with
    the text as its script, or None when it fails or takes too long."""
    try:
        result = subprocess.run(
            ["bash", "--norc", *options], input=text, capture_output=True, text=True, timeout=_BASH_PARSE_TIMEOUT_SECS
        )
    except subprocess.TimeoutExpired:
        return None
    return result.stdout if result.returncode == 0 else None


def _list_functions_if_alone(code: str) -> list[str] | None:
    """Takes Bash code; returns the names of the functions that it defines
    when it holds nothing else but comments and blanks, and None when it
    holds something else or Bash cannot read it. The code is not run."""
    # Valid on its own: a brace too many would close the function below, and
    # what follows it would run
    if _run_bash_on(code, "-n") is None:
        return None
    # Bash parses the code as the body of a function that nobody calls, and
    # prints it without its comments and with one layout
    printed = _run_bash_on(f"__debasher_probe()\n{{\n{code}\n}}\ndeclare -f __debasher_probe\n")
    if printed is None:
        return None

    names = []
    inside = False
    # Without the two lines that open the body and the one that closes it
    for line in printed.splitlines()[2:-1]:
        if inside:
            # Something after the brace ("} && X=1", "} | cat") is more than a
            # function. A line of a heredoc may look like it: None is then only
            # a duplicate that could be spared
            if line.startswith("    }") and not _NESTED_FUNC_FOOT_RE.match(line):
                return None
            inside = not _NESTED_FUNC_FOOT_RE.match(line)
            continue
        header = _NESTED_FUNC_HEADER_RE.match(line)
        if header is None:
            return None
        names.append(header.group("name"))
        inside = True
    return names


def is_provided_by_preamble(name: str, language: str, code: str, preamble: str, debasher_mod_dir: str) -> bool:
    """
    Takes the name, the language and the code of a function, a preamble
    and the DEBASHER_MOD_DIR; returns whether a module that the preamble
    loads, or the preamble itself, already defines identically that
    function and every other one of the code, which holds nothing else. A
    check that fails counts as not provided, so that the caller keeps the
    code: it can only keep a duplicate, never lose code.
    """
    # debasher_get_proc_info, unlike debasher_doc_mod, never runs the "_program"
    # function of the script nor registers anything through
    # debasher::add_debasher_process, so it cannot fail because another process
    # has no code of its own: it looks only at the name it is asked about (see
    # run_get_proc_info)
    try:
        provided = _get_module_provided_code(name, preamble, debasher_mod_dir)
        # Both in the printed form of debasher_get_proc_info, so that the
        # comments and the layout of the code do not count
        if not provided or provided != _canonicalize_own_code(name, language, code, debasher_mod_dir):
            return False
        # The code in another language is compared whole, as a text
        if language != "bash":
            return True

        # What is printed is the function and the helpers that the engine sees
        # it call: not a statement out of every function, nor a helper named in
        # a text, as in a trap
        defined = _list_functions_if_alone(code)
        if defined is None:
            return False
        compared = {get_function_header_name(block) for block in split_function_blocks(provided)}
        return all(
            _get_module_provided_code(helper, preamble, debasher_mod_dir)
            == _canonicalize_own_code(helper, language, code, debasher_mod_dir)
            for helper in defined
            if helper not in compared
        )
    except RuntimeError:
        return False


def _find_processes_provided_by_preamble(program: Program) -> frozenset[str]:
    """
    Takes a program; returns the names of its processes and sequential
    processes whose code a module that the preamble loads already
    defines, identically, so that writing it again would only duplicate
    the same Bash function.
    """
    debasher_mod_dir = program.envVars.get("DEBASHER_MOD_DIR", "")
    provided: set[str] = set()
    # A sequential process has its code written like that of a process, so
    # a loaded module may provide it too
    for process in [*program.processes, *program.seqProcesses]:
        # An alias embeds no code of its own (see _add_exec_func)
        if process.additionalSpecs.alias or process.additionalSpecs.externalAlias or not process.code:
            continue
        if is_provided_by_preamble(process.name, process.language, process.code, program.preamble, debasher_mod_dir):
            provided.add(process.name)
    return frozenset(provided)


def _refers_to_process_file(process) -> bool:
    """Takes a process or a sequential process; returns True when the module
    refers to its process file instead of embedding its code: a process of
    a language other than Bash with code of its own and no alias."""
    return (
        # A Bash function stays embedded: it relies on the library of the engine
        process.language != "bash"
        and bool(process.code)
        and not process.additionalSpecs.alias
        and not process.additionalSpecs.externalAlias
        # So does the code of a node: the launch record compares the generated
        # script, which has to hold it
        and getattr(process, "nodeKind", None) is None
    )


def refer_to_process_files(program: Program) -> Program:
    """Takes a program; returns a copy in which every process and sequential
    process that _refers_to_process_file selects is an external alias of its
    process file."""
    # Only a file knows where it is, so that its code imports the files
    # beside it and names itself in its errors (see "Embedded code and
    # external aliases" in doc/design_doc_webui.md)
    def refer_to_file(process):
        """Takes a process or a sequential process; returns it as an external
        alias of its process file when selected, else unchanged."""
        if not _refers_to_process_file(process):
            return process
        specs = process.additionalSpecs.model_copy(update={"externalAlias": get_code_file_path(program.name, process)})
        return process.model_copy(update={"additionalSpecs": specs})

    return program.model_copy(
        update={
            "processes": [refer_to_file(process) for process in program.processes],
            "seqProcesses": [refer_to_file(process) for process in program.seqProcesses],
        }
    )


def generate_script(program: Program, skip_redundant_check: bool = False) -> str:
    """
    Takes a program and whether to skip the check of code that a module of
    the preamble already provides; returns the contents of its
    <program.name>.sh module. The code of a process that a module of the
    preamble defines identically is left out, unless `skip_redundant_check`
    is set. Raises ValueError for a program
    that the module could not express or that the engine would refuse.
    """
    # Refuse what the engine would not take; each option is checked later,
    # as it is written, since its checks need the modes and the connections
    _refuse_bad_seq_processes(program)
    _refuse_colliding_names(program)
    _refuse_module_method_names(program)
    _refuse_bad_option_labels(program)
    _refuse_bad_task_shaping_options(program)
    if program.programType == "resident":
        # The code of every node is assembled from its parts, never taken
        # from a module that the preamble loads, so there is nothing
        # redundant to leave out.
        return _build_script(prepare_resident_program_for_generation(program))
    # Code in another language runs from its process file
    program = refer_to_process_files(program)
    # Leave out the code that the preamble already provides. An empty
    # preamble loads no module and defines nothing, so it provides no code,
    # and the engine is not asked about each process
    check_provided = not skip_redundant_check and bool(program.preamble.strip())
    provided_processes = _find_processes_provided_by_preamble(program) if check_provided else frozenset()
    return _build_script(program, provided_processes=provided_processes)
