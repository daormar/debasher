"""
The topology file of a program (see "The artifact: the topology file and
the process files" in doc/design_doc_webui.md): `program.yaml`, the part
of the artifact that holds what the program is and how it runs, beside one
file per process with its code.

This module has three parts:

- The model of the file (`Topology` and the models under it), Pydantic as
  the program model is, which refuses an unknown key, and its JSON Schema
  (`get_json_schema`). It is not the program model of `models.py`: it has no
  ids, names processes by name and options by label, and keeps the
  connections on the inputs that read them.
- Reading and writing the text of the file (`parse_topology_text`,
  `format_topology_text`): YAML, with every scalar read as a string, since
  the values of the file are Bash words and names, and with a duplicate
  name or label refused.
- The conversion between the program model and the artifact in both
  directions: `make_artifact` takes the program model apart into the
  topology and the text of every file it names, and `make_program` builds
  the program model from an artifact, with ids derived from the names, so
  that two loads of the same program give the same ids.

Nothing here touches the disk: persistence.py reads and writes the files.
"""

import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Mapping, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, ValidationError

from .layout import compute_layout
from .models import (
    AdditionalMethods,
    AdditionalSpecs,
    AliasOptMapping,
    ComputationalSpecs,
    CondaEnv,
    ExecutionOptions,
    FuncLanguage,
    GroupSource,
    NodeKind,
    OptionsHandler,
    Position,
    ProcessFiles,
    Program,
    ProgramEdge,
    ProgramOption,
    ProgramProcess,
    SeqAdditionalSpecs,
    SeqComputationalSpecs,
    SeqProcess,
)
from .resident_node_code import decompose_heredoc, build_node_heredoc

# The version of the schema that this module writes and the newest it reads.
# Raised when the meaning of a key changes or a key goes; a key added with a
# default does not raise it.
SCHEMA_VERSION = 1

TOPOLOGY_FILENAME = "program.yaml"

# Where the JSON Schema of the file is published, named on the first line
# of every topology file written here, for the editors that validate
# against a schema.
SCHEMA_URL = f"https://debasher.readthedocs.io/en/latest/_static/schema/program-{SCHEMA_VERSION}.json"

# The language of a process file, by its extension: the extensions that
# the engine reads for an external alias.
LANGUAGE_BY_EXTENSION = {
    "sh": "bash",
    "py": "python",
    "pl": "perl",
    "r": "r",
    "R": "r",
    "groovy": "groovy",
}

# The extension of the process file that saving chooses for a process of
# each language.
EXTENSION_BY_LANGUAGE = {
    "bash": "sh",
    "python": "py",
    "perl": "pl",
    "r": "R",
    "groovy": "groovy",
}

# The additional methods, by the name the file gives them, and the field of
# AdditionalMethods that holds the body of each.
METHOD_FIELDS = {
    "reset_outfiles": "resetOutfilesCode",
    "post": "postCode",
    "skip": "skipCode",
    "conda_envs": "condaEnvsCode",
    "docker_imgs": "dockerImgsCode",
}

MethodName = Literal["reset_outfiles", "post", "skip", "conda_envs", "docker_imgs"]

# The extension of a tasks file and of a skip file in each of the languages
# that they may be written in: a Python function file of the engine, or a
# Bash body. Any other method file is a Bash body.
FUNC_EXTENSION_BY_LANGUAGE = {"bash": "sh", "python": "py"}

Language = Literal["bash", "python", "perl", "r", "groovy"]

# The data type of an option as the file spells it: `flag` for an option
# that takes no value, which the program model calls "None".
DataType = Literal["int", "float", "string", "file", "dir", "flag"]

# The namespace of the ids derived from names, shared with the SDK.
_ID_NAMESPACE = uuid.UUID("6f1c2b7e-3a9d-4d0e-9c1f-2b5a8e4d7c10")


def get_element_id(*names: str) -> str:
    """Takes the names that identify an element of the program model (the
    program name, then the process name, then the label; "edge" and the
    two ends for an edge); returns its id, a UUID."""
    # The same names give the same id, so that two loads of the same
    # program agree and nothing reads an id as a name
    return str(uuid.uuid5(_ID_NAMESPACE, "/".join(names)))


class TopologyError(ValueError):
    """A topology file, or the files it names, that cannot be read: not
    YAML, a duplicate name or label, a schema version newer than this
    module reads, a key the schema does not have, a connection or a count
    source that names nothing, or the code of a node that does not fit the
    parts of a node. The message says where."""


# --- the model of the file ---------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class TopologyOption(_Strict):
    type: DataType
    description: str = ""
    value: str = ""
    channel: Literal["none", "value_desc", "fifo", "shared_dir", "process_outdir"] = "none"
    subpath: str = ""
    mirror: bool = False
    fifo_tag: Optional[Literal["external"]] = None
    cmdline: bool = False
    # Absent, a command line option that is not a flag is mandatory and any
    # other option is not.
    mandatory: Optional[bool] = None
    shaping: bool = False
    from_spec: bool = False
    # The label of the count source option of a fanout family.
    count_source: Optional[str] = None
    # What a connected input reads, "<process>.<label>", or a list for a
    # fan-in.
    from_: Optional[str | list[str]] = Field(default=None, alias="from")
    # How the canvas draws the connections of the input: as label edges
    # when "label".
    display: Optional[Literal["line", "label"]] = None


class TopologySpecs(_Strict):
    # The computational and additional specifications of a process, by the
    # names of the engine.
    cpus: Optional[PositiveInt] = None
    mem: Optional[PositiveInt] = None
    time: Optional[str] = None
    processdeps: Optional[str] = None
    force: bool = False
    # The limits of a node of a resident program.
    input_log_max_mb: Optional[float] = None
    out_backlog_max_mb: Optional[float] = None
    out_backlog_fail_mb: Optional[float] = None
    gil_switch_interval_ms: Optional[float] = None
    inbound_queue_max_mb: Optional[float] = None
    startup_timeout_s: Optional[float] = None
    max_concurrent_runs: Optional[int] = None
    batch_sched: Optional[str] = None
    batch_conda_support: Optional[bool] = None
    batch_docker_support: Optional[bool] = None
    heartbeat_timeout_s: Optional[float] = None


class TopologySeqSpecs(_Strict):
    cpus: Optional[PositiveInt] = None
    mem: Optional[PositiveInt] = None
    time: Optional[str] = None
    sched: Optional[Literal["BUILTIN", "SLURM"]] = None


class TopologyGroup(_Strict):
    # A process that "Add program" brought in (see GroupSource).
    program: str
    id: str
    size: int
    # The home directory of that program, which nothing uses: read so that a
    # file that has it still loads, and never written.
    dir: Optional[str] = None


class TopologyPosition(_Strict):
    x: float
    y: float


class TopologyProcess(_Strict):
    description: str = ""
    # The path of the process file, which the editor writes from the code
    # of the process; or the path of a script that the module runs as it
    # is, the external alias of the engine, which the editor shows and does
    # not write; or the name of a process whose code this one runs under
    # its own name. A process with none takes its code from a module that
    # the preamble loads.
    code: Optional[str] = None
    script: Optional[str] = None
    alias: Optional[str] = None
    alias_opt_map: dict[str, str] = {}
    # Only `bash`, for a process file whose extension says no language: the
    # engine runs any other file by its extension (see _get_file_language).
    language: Optional[Language] = None
    # The options handler: absent for the standard mode.
    mode: Optional[Literal["array", "generator", "manual"]] = None
    tasks: Optional[str] = None
    methods: dict[MethodName, str] = {}
    # The Conda environments of the process, name to YAML file, and its
    # Docker images, as data; a process that gives them names no
    # conda_envs or docker_imgs method file.
    conda_envs: dict[str, str] = {}
    docker_imgs: list[str] = []
    specs: TopologySpecs = TopologySpecs()
    group: Optional[TopologyGroup] = None
    # Only in a resident program.
    kind: Optional[NodeKind] = None
    initiator: bool = False
    position: Optional[TopologyPosition] = None
    options: dict[str, TopologyOption] = {}


class TopologySeqProcess(_Strict):
    description: str = ""
    code: Optional[str] = None
    script: Optional[str] = None
    alias: Optional[str] = None
    alias_opt_map: dict[str, str] = {}
    language: Optional[Language] = None
    specs: TopologySeqSpecs = TopologySeqSpecs()
    group: Optional[TopologyGroup] = None


class TopologyExecution(_Strict):
    scheduler: str = "BUILTIN"
    builtin_sched_cpus: str = ""
    builtin_sched_mem: str = ""
    dflt_nodes: str = ""
    dflt_throttle: str = ""
    rerun_outdated_procs: bool = False
    conda_support: bool = False
    docker_support: bool = False
    snapshot_every_secs: str = ""


class Topology(_Strict):
    schema_version: int
    name: str
    type: Optional[Literal["resident"]] = None
    # The durability mode of a resident program (see "The non-durable mode"
    # in doc/design_doc_resident.md); left out for the durable mode, the
    # default, and for a general program.
    durability: Optional[Literal["non-durable"]] = None
    description: str = ""
    preamble: str = ""
    env: dict[str, str] = {}
    shared_dirs: list[str] = []
    execution: TopologyExecution = TopologyExecution()
    program_options: dict[str, str] = {}
    processes: dict[str, TopologyProcess] = {}
    seq_processes: dict[str, TopologySeqProcess] = {}


def get_json_schema() -> dict:
    """Takes nothing; returns the JSON Schema of the topology file, derived
    from its model, as a dict."""
    schema = Topology.model_json_schema(by_alias=True)
    schema["title"] = "DeBasher program"
    schema["description"] = f"The topology file of a DeBasher program, schema version {SCHEMA_VERSION}."
    return schema


# --- reading and writing the file --------------------------------------------


class _StringLoader(yaml.SafeLoader):
    """A loader that reads every plain scalar as a string, since the file
    holds Bash words and names that YAML would otherwise read as numbers
    or booleans (a value `200`, a description `yes`), and that refuses a
    duplicate key, which the standard loader resolves to the last one in
    silence. The typed fields of the model (a count, a flag) are converted
    by the model from the string."""

    def construct_mapping(self, node, deep=False):
        """Takes a mapping node of the file; returns its dict, as the
        standard loader does. Raises TopologyError for a key given twice."""
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise TopologyError(f'{key_node.start_mark.line + 1}: the key "{key}" is given twice')
            seen.add(key)
        return super().construct_mapping(node, deep)


# No implicit resolver: every plain scalar is a string.
_StringLoader.yaml_implicit_resolvers = {}


class _Flow(dict):
    """A mapping written in flow style ({a: 1, b: 2}), for the short ones."""


class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        """Takes a value being written; returns True, so that the file holds
        no YAML anchor or alias, a value written twice written in full."""
        return True


def _represent_text(dumper: yaml.SafeDumper, text: str):
    """Takes the YAML dumper and a text; returns the node that writes it: a
    literal block for a text of several lines, a folded one for a long
    text, else a string that the dumper quotes when YAML would read it as
    something else."""
    # YAML does not fold a line that starts with a blank: read again, the
    # text would have a newline more
    folded = len(text) > 60 and not text[0].isspace()
    if "\n" in text:
        style = "|"
    elif folded:
        style = ">"
    else:
        style = None
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style=style)


def _represent_number(dumper: yaml.SafeDumper, number: float):
    """Takes the YAML dumper and a number; returns the node that writes it,
    without its decimal part when it is whole (`cpus: 1`)."""
    if number == int(number):
        return dumper.represent_scalar("tag:yaml.org,2002:int", str(int(number)))
    return dumper.represent_float(number)


def _represent_flow(dumper: yaml.SafeDumper, data: _Flow):
    """Takes the YAML dumper and a _Flow mapping; returns the node that writes
    it in flow style."""
    return dumper.represent_mapping("tag:yaml.org,2002:map", data, flow_style=True)


_Dumper.add_representer(str, _represent_text)
_Dumper.add_representer(float, _represent_number)
_Dumper.add_representer(_Flow, _represent_flow)


def _format_validation_message(error: ValidationError) -> str:
    """Takes a validation error of the model; returns its problems in one
    line, each as "<dotted location>: <message>", joined with "; "."""
    problems = []
    for item in error.errors():
        where = ".".join(str(part) for part in item["loc"]) or "the file"
        problems.append(f"{where}: {item['msg']}")
    return "; ".join(problems)


def parse_topology_text(text: str) -> Topology:
    """Takes the text of a topology file; returns its topology. Raises
    TopologyError for what cannot be read (see the class)."""
    try:
        data = yaml.load(text, Loader=_StringLoader)
    except yaml.YAMLError as error:
        raise TopologyError(f"not a topology file: {error}") from error
    if not isinstance(data, dict):
        raise TopologyError("not a topology file: it does not hold a mapping")
    # Before the schema, so that a newer file says that it is newer, in place
    # of naming keys that this version does not know
    version = data.get("schema_version")
    try:
        version = int(version)
    except (TypeError, ValueError):
        raise TopologyError("the file names no schema_version, an integer, which a topology file starts with")
    if version > SCHEMA_VERSION:
        raise TopologyError(
            f"the file is written for schema version {version}, and this version of DeBasher reads "
            f"up to {SCHEMA_VERSION}: a newer DeBasher is needed to open it"
        )
    if version < 1:
        raise TopologyError(f"schema version {version} is not a version of the topology file")
    try:
        # The Topology built from the data, its types converted and its
        # defaults filled
        return Topology.model_validate(data)
    except ValidationError as error:
        raise TopologyError(f"the topology file does not fit its schema: {_format_validation_message(error)}") from error


def _prepare_for_dump(data):
    """Takes the data of a topology, as dicts and lists; returns it as the
    dumper writes it, with `position` and `specs` in flow style."""
    if isinstance(data, dict):
        out = {}
        for key, value in data.items():
            value = _prepare_for_dump(value)
            if key in ("position", "specs") and isinstance(value, dict):
                value = _Flow(value)
            out[key] = value
        return out
    if isinstance(data, list):
        return [_prepare_for_dump(item) for item in data]
    return data


def format_topology_text(topology: Topology) -> str:
    """Takes a topology; returns the text of its topology file: its schema
    named on the first line, then the keys that do not hold their default,
    the processes and their options in their order."""
    data = topology.model_dump(by_alias=True, exclude_defaults=True, exclude_none=True)
    data = {"schema_version": topology.schema_version, "name": topology.name} | data
    body = yaml.dump(
        _prepare_for_dump(data), Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=78, default_flow_style=False
    )
    return f"# yaml-language-server: $schema={SCHEMA_URL}\n{body}"


# --- from the program model to the artifact ----------------------------------


@dataclass
class Artifact:
    """The artifact of a program: its topology, and the texts of the files
    that the topology names, by the path it gives them. The files include
    the scripts (external aliases) when the artifact is read or made by the
    SDK, and not when it is made from the program model, since a script is
    the user's file, which the editor names and never writes."""

    topology: Topology
    files: dict[str, str] = field(default_factory=dict)
    # What each file is, by its path, for the errors that name it; only in an
    # artifact made to be written
    owners: dict[str, str] = field(default_factory=dict)

    def add_file(self, path: str, text: str, what: str) -> None:
        """Takes a path, a text and what names the file; adds the text at the
        path, and what names it to the owners. Returns nothing. Raises
        TopologyError when the path already holds another text."""
        # Two files of a program written at one path would leave one of them
        # with the text of the other
        if path in self.files and self.files[path] != text:
            owner = self.owners[path]
            raise TopologyError(
                f"{what} is written at {path}, where {owner[0].lower()}{owner[1:]} already is: rename "
                "one of the processes, or give one of the files another path"
            )
        self.files[path] = text
        self.owners.setdefault(path, what)


def _make_file_text(code: str) -> str:
    """Takes a code; returns the text of the file that holds it, ending with
    one newline ("" for no code)."""
    # The code ends with no newline in the program model
    return code + "\n" if code else ""


def _get_default_code_path(program_name: str, process_name: str, language: str) -> str:
    """Takes the program name, the name of a process and its language;
    returns the name of the process file that saving chooses, the process
    name with the extension of the language."""
    # Never the generated script, since script generation refuses a
    # process named as its program
    return f"{process_name}.{EXTENSION_BY_LANGUAGE[language]}"


def get_code_file_path(program_name: str, process) -> str:
    """Takes the program name and a process or a sequential process;
    returns the path of its process file in the artifact: the one it was
    loaded with, normalized, or else the default name (see
    _get_default_code_path)."""
    path = process.files.code
    # The name loaded is kept while its extension says the language of the
    # process, or none for Bash: the engine runs a file by its extension,
    # so a process whose language changed gets the default name
    says = _get_extension_language(path) if path else None
    if path and (says == process.language or (says is None and process.language == "bash")):
        # One spelling for one file, so that two texts at it are seen (see
        # Artifact.add_file)
        return os.path.normpath(path)
    return _get_default_code_path(program_name, process.name, process.language)


def _get_extension_language(path: str) -> str | None:
    """Takes a path; returns the language that its extension says, or None."""
    name = path.rsplit("/", 1)[-1]
    return LANGUAGE_BY_EXTENSION.get(name.rsplit(".", 1)[-1]) if "." in name else None


def _get_func_language(path: str) -> FuncLanguage:
    """Takes the path of a tasks file or a skip file; returns its language,
    Python for `.py` and Bash for any other."""
    return "python" if path.endswith(".py") else "bash"


def _get_func_file_path(path: str, language: str, default_stem: str) -> str:
    """Takes the path a tasks file or a method file was loaded with, its
    language and the stem of its default name; returns its path in the
    artifact: the one it was loaded with, normalized, while its extension
    says its language, or else the default name."""
    if path and _get_func_language(path) == language:
        # One spelling for one file, as in get_code_file_path
        return os.path.normpath(path)
    return f"{default_stem}.{FUNC_EXTENSION_BY_LANGUAGE[language]}"


def get_tasks_language(process) -> str:
    """Takes a process; returns the language of its tasks file: that of its
    options handler in the array and generator modes, Bash in the manual
    mode."""
    handler = process.optionsHandler
    return handler.language if handler.mode in ("array", "generator") else "bash"


def get_tasks_file_path(process) -> str:
    """Takes a process; returns the path of its tasks file in the artifact."""
    return _get_func_file_path(process.files.tasks, get_tasks_language(process), f"{process.name}_tasks")


def get_method_file_path(process, method: str) -> str:
    """Takes a process and the name of one of its additional methods;
    returns the path of its method file in the artifact."""
    language = process.additionalMethods.skipLanguage if method == "skip" else "bash"
    return _get_func_file_path(process.files.methods.get(method, ""), language, f"{process.name}_{method}")


def is_outside_home(path: str) -> bool:
    """Takes the path of a file of the artifact, relative to the home
    directory or absolute; returns True when it is absolute or leaves the
    home directory."""
    normalized = Path(os.path.normpath(path))
    return normalized.is_absolute() or normalized.parts[:1] == ("..",)


def write_code_files(program: Program, directory: str | Path) -> None:
    """Takes a program and a directory; writes there the process files,
    tasks files and method files of its artifact (see make_artifact), at their
    paths, skipping a path that leaves the directory. Returns nothing."""
    for path, text in make_artifact(program).files.items():
        if is_outside_home(path):
            continue
        file_path = Path(directory) / path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(text)


def _build_alias_opt_map_dict(mappings: list[AliasOptMapping]) -> dict[str, str]:
    """Takes the alias option map of the model; returns it as the topology
    file writes it, {from label: to label}."""
    return {mapping.fromLabel: mapping.toLabel for mapping in mappings}


def _build_alias_opt_map_list(mapping: dict[str, str]) -> list[AliasOptMapping]:
    """Takes the alias option map of the topology file, {from label: to
    label}; returns it as the model holds it, one pair per entry."""
    return [AliasOptMapping(fromLabel=from_label, toLabel=to_label) for from_label, to_label in mapping.items()]


def _make_topology_group(group: GroupSource | None) -> TopologyGroup | None:
    """Takes the group source of a process in the model, or None; returns the
    group of the topology file, or None without one."""
    if group is None:
        return None
    return TopologyGroup(program=group.programName, id=group.groupId, size=group.groupSize)


def _make_program_group(group: TopologyGroup | None) -> GroupSource | None:
    """Takes the group of a process in the topology file, or None; returns
    the group source of the model, or None without one."""
    if group is None:
        return None
    return GroupSource(programName=group.program, groupId=group.id, groupSize=group.size)


def _get_language_key(path: str, language: str) -> dict:
    """Takes the path of a process file and the language of its process;
    returns the key `language` of the topology file, {} when the extension
    says the language."""
    # get_code_file_path gives a path whose extension says no language to a
    # Bash process file only
    return {} if _get_extension_language(path) == language else {"language": language}


def _make_code_keys(artifact: Artifact, program_name: str, process) -> dict:
    """Takes the artifact being built, the program name and a process or a
    sequential process; returns the keys that say where its code is
    (`code`, `script` or `alias`), and adds the text of its process file
    to the artifact when the editor writes it. Raises TopologyError for a
    script whose extension says no language, which loading refuses."""
    specs = process.additionalSpecs
    if specs.alias:
        return {"alias": specs.alias, "alias_opt_map": _build_alias_opt_map_dict(specs.aliasOptMap)}
    if specs.externalAlias:
        # The extension of a script says its language, which loading reads;
        # refused here, so that no program is saved that cannot be opened
        _get_file_language(specs.externalAlias, None, f'process "{process.name}"', script=True)
        return {"script": specs.externalAlias, "alias_opt_map": _build_alias_opt_map_dict(specs.aliasOptMap)}
    if getattr(process, "nodeKind", None) == "Supervisor":
        return {}
    if getattr(process, "nodeKind", None):
        text = build_node_heredoc(process)
    else:
        text = process.code
    if not text:
        return {}
    path = get_code_file_path(program_name, process)
    artifact.add_file(path, _make_file_text(text), f'The code of process "{process.name}"')
    return {"code": path, **_get_language_key(path, process.language)}


def _make_topology_specs(specs: ComputationalSpecs, additional: AdditionalSpecs) -> TopologySpecs:
    """Takes the computational and additional specifications of a process;
    returns the specs of the topology file: the computational ones that are
    given, with processdeps and force."""
    return TopologySpecs(
        **specs.model_dump(exclude_none=True),
        processdeps=additional.processdeps,
        force=additional.force,
    )


def _make_topology_option(option: ProgramOption, process: ProgramProcess, sources: list[str], label_edges: bool) -> TopologyOption:
    """Takes an option, its process, the sources it reads
    (`<process>.<label>`) and whether its connections are drawn as label
    edges; returns the option of the topology file, with None in every key
    that holds its default."""
    labels_by_id = {other.id: other.label for other in process.options}
    is_flag = option.dataType == "None"
    default_mandatory = option.commandLine and not is_flag
    return TopologyOption(
        type="flag" if is_flag else option.dataType,
        description=option.description,
        # A connected input holds its connection sentinel, derived again
        # from the connections when the program is loaded; a shared_dir
        # input holds the name of its directory, which its connections only
        # document.
        value="" if sources and option.channel != "shared_dir" else option.value,
        channel=option.channel,
        subpath=option.subpath,
        mirror=option.mirror,
        fifo_tag=option.fifoTag if option.fifoTag == "external" else None,
        cmdline=option.commandLine,
        mandatory=None if option.mandatory == default_mandatory else option.mandatory,
        shaping=option.taskShaping,
        from_spec=option.fromProcessSpec,
        count_source=labels_by_id.get(option.countSourceOptionId) if option.countSourceOptionId else None,
        from_=_write_sources(sources),
        display="label" if label_edges else None,
    )


def _write_sources(sources: list[str]) -> str | list[str] | None:
    """Takes the sources of an option; returns them as the topology file
    writes them: None for none, the source alone for one, the list for
    several."""
    if not sources:
        return None
    return sources[0] if len(sources) == 1 else sources


def _make_topology_process(artifact: Artifact, program: Program, process: ProgramProcess) -> TopologyProcess:
    """Takes the artifact being built, the program and one of its
    processes; returns the process of the topology file, adding its
    process file, tasks file and method files to the artifact. Raises
    TopologyError for two texts at one path (see Artifact.add_file)."""
    # The connections go on the inputs, as the sources they read
    processes_by_id = {other.id: other for other in program.processes}
    sources: dict[str, list[str]] = {}
    label_edges: set[str] = set()
    for edge in program.edges:
        if edge.targetProcessId != process.id:
            continue
        source = processes_by_id[edge.sourceProcessId]
        source_label = next(option.label for option in source.options if option.id == edge.sourceOptionId)
        sources.setdefault(edge.targetOptionId, []).append(f"{source.name}.{source_label}")
        if edge.display == "label":
            label_edges.add(edge.targetOptionId)

    keys = {"description": process.description, **_make_code_keys(artifact, program.name, process)}

    handler = process.optionsHandler
    tasks = None
    if handler.mode != "standard":
        code = {
            "array": handler.arrayCode,
            "generator": handler.generatorSizeCode,
            "manual": handler.manualCode,
        }[handler.mode]
        tasks = get_tasks_file_path(process)
        artifact.add_file(tasks, _make_file_text(code or ""), f'The tasks file of process "{process.name}"')

    methods = {}
    for method, field_name in METHOD_FIELDS.items():
        code = getattr(process.additionalMethods, field_name)
        # A method without a body gets no file
        if code:
            path = get_method_file_path(process, method)
            artifact.add_file(path, _make_file_text(code), f'The {method} method of process "{process.name}"')
            methods[method] = path

    return TopologyProcess(
        **keys,
        mode=None if handler.mode == "standard" else handler.mode,
        tasks=tasks,
        methods=methods,
        conda_envs={env.name: env.file for env in process.additionalMethods.condaEnvs},
        docker_imgs=list(process.additionalMethods.dockerImgs),
        specs=_make_topology_specs(process.computationalSpecs, process.additionalSpecs),
        group=_make_topology_group(process.groupSource),
        kind=process.nodeKind,
        initiator=process.initiator,
        position=TopologyPosition(x=process.position.x, y=process.position.y),
        options={
            option.label: _make_topology_option(option, process, sources.get(option.id, []), option.id in label_edges)
            for option in process.options
        },
    )


def _make_topology_seq_process(artifact: Artifact, program: Program, seq_process: SeqProcess) -> TopologySeqProcess:
    """Takes the artifact being built, the program and one of its
    sequential processes; returns the sequential process of the topology
    file, adding its process file to the artifact."""
    return TopologySeqProcess(
        description=seq_process.description,
        **_make_code_keys(artifact, program.name, seq_process),
        specs=TopologySeqSpecs(
            **seq_process.computationalSpecs.model_dump(exclude_none=True),
            sched=seq_process.additionalSpecs.sched,
        ),
        group=_make_topology_group(seq_process.groupSource),
    )


def _make_topology_execution(options: ExecutionOptions) -> TopologyExecution:
    """Takes the execution options of a program; returns them as the
    topology file writes them."""
    return TopologyExecution(
        scheduler=options.scheduler,
        builtin_sched_cpus=options.builtinSchedCpus,
        builtin_sched_mem=options.builtinSchedMem,
        dflt_nodes=options.dfltNodes,
        dflt_throttle=options.dfltThrottle,
        rerun_outdated_procs=options.rerunOutdatedProcs,
        conda_support=options.condaSupport,
        docker_support=options.dockerSupport,
        snapshot_every_secs=options.snapshotEverySecs,
    )


def make_artifact(program: Program) -> Artifact:
    """Takes a program; returns its artifact: the topology, and the text of
    every file it names that the editor writes, by path, with what writes
    each. Raises TopologyError for two texts at one path."""
    # No id and no directory of the editor goes into the topology; a file
    # without a path gets the default name (see _get_default_code_path)
    result = Artifact(topology=Topology(schema_version=SCHEMA_VERSION, name=program.name))
    result.topology = Topology(
        schema_version=SCHEMA_VERSION,
        name=program.name,
        type="resident" if program.programType == "resident" else None,
        durability="non-durable" if program.programType == "resident" and program.durability == "non-durable" else None,
        description=program.description,
        preamble=program.preamble,
        env=dict(program.envVars),
        shared_dirs=list(program.sharedDirs),
        execution=_make_topology_execution(program.executionOptions),
        program_options=dict(program.programOptions),
        processes={process.name: _make_topology_process(result, program, process) for process in program.processes},
        seq_processes={
            seq_process.name: _make_topology_seq_process(result, program, seq_process) for seq_process in program.seqProcesses
        },
    )
    return result


# --- from the artifact to the program model ----------------------------------


_SOURCE_RE = re.compile(r"^(?P<process>.+?)\.(?P<label>-.+)$")


def _read_file(files: Mapping[str, str], path: str, what: str) -> str:
    """Takes the texts of the files of an artifact, a path and what names the
    process for the error; returns the code in the file at the path, its
    text without the newlines that end it. Raises TopologyError when the
    file is missing."""
    if path not in files:
        raise TopologyError(f"{what} names the file {path}, which is missing: put the file back, or name another in the topology file")
    return files[path].rstrip("\n")


def _get_file_language(path: str, language: str | None, what: str, script: bool) -> str:
    """Takes the path of the process file or the script of a process, the
    `language` the topology gives, the name of the process for the error
    and whether it is a script; returns the language of the file. Raises
    TopologyError when the extension and `language` disagree or say
    nothing."""
    # The engine runs a file by its extension, so the extension says the
    # language and `language` may not say another
    name = path.rsplit("/", 1)[-1]
    extension = name.rsplit(".", 1)[-1] if "." in name else ""
    by_extension = LANGUAGE_BY_EXTENSION.get(extension)
    if by_extension is not None:
        if language and language != by_extension:
            raise TopologyError(
                f"{what}: the extension of {path} says {by_extension}, and `language` says {language}; the engine "
                "runs the file by its extension: remove `language`, or rename the file"
            )
        return by_extension
    # The module runs a script as it is, by its extension; a process file
    # without one may only be a Bash function, which the module embeds
    if script:
        raise TopologyError(
            f"{what}: the extension of {path} says no language, and the engine runs a script by its extension: "
            "rename the script with the extension of its language"
        )
    if language != "bash":
        raise TopologyError(
            f"{what}: the extension of {path} says no language; a file of a language other than Bash needs the "
            "extension of its language, and one in Bash `language: bash`"
        )
    return language


def _read_code_fields(files: Mapping[str, str], process_name: str, topology_process, is_node: bool) -> tuple[dict, dict]:
    """Takes the texts of the files of an artifact, the name of a process,
    the process or sequential process of the topology file and whether it
    is a node; returns the fields of the program model that hold its code
    and the additional specifications that say where the code comes from.
    Raises TopologyError for keys that do not go together, a missing file,
    a language that the extension contradicts, or a node file that the
    parts of a node cannot hold."""
    what = f'process "{process_name}"'
    given = [key for key in ("code", "script", "alias") if getattr(topology_process, key)]
    if len(given) > 1:
        raise TopologyError(f"{what} gives {' and '.join(given)}: give one of them")
    # It renames the options of the code of another, so it goes with no code
    # of its own
    if topology_process.alias_opt_map and not (topology_process.alias or topology_process.script):
        raise TopologyError(
            f"{what} gives alias_opt_map without an alias or a script: remove it, or give the alias or the script "
            "whose options it renames"
        )
    if getattr(topology_process, "kind", None) == "Supervisor" and given:
        raise TopologyError(f"{what} is the Supervisor, whose code script generation writes: it takes no {given[0]}")
    fields: dict = {"language": "bash", "code": "", "files": ProcessFiles()}
    specs: dict = {"alias": None, "aliasOptMap": [], "externalAlias": None}
    if topology_process.alias:
        specs |= {"alias": topology_process.alias, "aliasOptMap": _build_alias_opt_map_list(topology_process.alias_opt_map)}
    elif topology_process.script:
        path = topology_process.script
        specs |= {"externalAlias": path, "aliasOptMap": _build_alias_opt_map_list(topology_process.alias_opt_map)}
        # The copy of the script that the editor shows, when it is at hand.
        fields |= {"language": _get_file_language(path, topology_process.language, what, script=True), "code": files.get(path, "").rstrip("\n")}
    elif topology_process.code:
        path = topology_process.code
        fields |= {
            "language": _get_file_language(path, topology_process.language, what, script=False),
            "code": _read_file(files, path, what),
            "files": ProcessFiles(code=path),
        }
    if is_node and fields["code"]:
        decomposed = decompose_heredoc(fields["code"])
        if decomposed.misfits:
            problems = "; ".join(
                f"line {misfit.line}: {misfit.problem}, {misfit.fix}" if misfit.line else f"{misfit.problem}, {misfit.fix}"
                for misfit in decomposed.misfits
            )
            raise TopologyError(f"{what}: the file {topology_process.code} does not fit the parts of a node: {problems}")
        fields |= {"language": "python", "code": "", "nodeCode": decomposed.code}
    return fields, specs


def _make_program_option(program_name: str, process_name: str, label: str, option: TopologyOption, labels: set[str]) -> ProgramOption:
    """Takes the program and process names, the label and the option of
    the topology file, and the labels of its process; returns the option of
    the program model, with its id and its direction from the label.
    Raises TopologyError for a count source that is no option of the
    process."""
    is_flag = option.type == "flag"
    mandatory = option.mandatory if option.mandatory is not None else (option.cmdline and not is_flag)
    count_source_id = None
    if option.count_source is not None:
        if option.count_source not in labels:
            raise TopologyError(
                f'process "{process_name}", option {label}: the count source {option.count_source} is no option of the process'
            )
        count_source_id = get_element_id(program_name, process_name, option.count_source)
    return ProgramOption(
        id=get_element_id(program_name, process_name, label),
        label=label,
        direction="output" if label.startswith("-out") or label.startswith("--out") else "input",
        dataType="None" if is_flag else option.type,
        channel=option.channel,
        subpath=option.subpath,
        mirror=option.mirror,
        fifoTag=option.fifo_tag,
        description=option.description,
        value=option.value,
        commandLine=option.cmdline,
        mandatory=mandatory,
        fromProcessSpec=option.from_spec,
        countSourceOptionId=count_source_id,
        taskShaping=option.shaping,
    )


def _parse_source(topology: Topology, source: str, where: str) -> tuple[str, str]:
    """Takes a topology, a source of the `from` of an input and what names
    the input; returns the process and the label that the source names.
    Raises TopologyError for a source that is not `<process>.<label>` or
    that names no process or no option."""
    match = _SOURCE_RE.match(source)
    if not match:
        raise TopologyError(f'{where}: "{source}" is not a source, "<process>.<label>"')
    process_name, label = match.group("process"), match.group("label")
    process = topology.processes.get(process_name)
    if process is None:
        raise TopologyError(f'{where}: reads from "{process_name}", which is no process of the program')
    if label not in process.options:
        raise TopologyError(f'{where}: reads {label} of "{process_name}", which has no such option')
    return process_name, label


def _build_edges_from_inputs(topology: Topology) -> list[ProgramEdge]:
    """Takes a topology; returns the edges of the program model, one per
    source named by the `from` of an input, with their ids from the names.
    Raises TopologyError for a source that _parse_source refuses."""
    edges = []
    for target_name, process in topology.processes.items():
        for target_label, option in process.options.items():
            sources = option.from_
            if sources is None:
                continue
            where = f'process "{target_name}", option {target_label}'
            for source in [sources] if isinstance(sources, str) else sources:
                source_name, source_label = _parse_source(topology, source, where)
                edges.append(
                    ProgramEdge(
                        id=get_element_id(topology.name, "edge", source_name, source_label, target_name, target_label),
                        sourceProcessId=get_element_id(topology.name, source_name),
                        sourceOptionId=get_element_id(topology.name, source_name, source_label),
                        targetProcessId=get_element_id(topology.name, target_name),
                        targetOptionId=get_element_id(topology.name, target_name, target_label),
                        display=option.display or "line",
                    )
                )
    return edges


def _make_program_process(topology: Topology, files: Mapping[str, str], name: str, process: TopologyProcess) -> ProgramProcess:
    """Takes the topology, the text of the files it names, and the name and
    the process of the topology file; returns the process of the program
    model, its code read from its files. Raises TopologyError for a file
    that is missing or of the wrong language, a mode and a tasks file that
    do not go together, or an environment given both as data and as a
    method file."""
    what = f'process "{name}"'
    fields, specs = _read_code_fields(files, name, process, process.kind is not None and process.kind != "Supervisor")
    if process.kind == "Supervisor":
        fields |= {"language": "python", "code": ""}

    handler = OptionsHandler(mode=process.mode or "standard")
    if process.mode:
        if process.tasks is None:
            raise TopologyError(f"{what} is in {process.mode} mode and names no tasks file")
        code = _read_file(files, process.tasks, what)
        setattr(handler, {"array": "arrayCode", "generator": "generatorSizeCode", "manual": "manualCode"}[process.mode], code)
        handler.language = _get_func_language(process.tasks)
        if process.mode == "manual" and handler.language == "python":
            raise TopologyError(
                f"{what} is in manual mode, whose tasks file is a Bash function, and names the Python file {process.tasks}: "
                "rename the tasks file to .sh, or use the array or generator mode"
            )
        fields["files"].tasks = process.tasks
    elif process.tasks is not None:
        raise TopologyError(f"{what} names a tasks file and no mode")

    methods = AdditionalMethods(
        condaEnvs=[CondaEnv(name=name, file=file) for name, file in process.conda_envs.items()],
        dockerImgs=list(process.docker_imgs),
    )
    for method, path in process.methods.items():
        if method != "skip" and _get_func_language(path) == "python":
            raise TopologyError(f"{what}: the {method} method is a Bash body, and names the Python file {path}")
        setattr(methods, METHOD_FIELDS[method], _read_file(files, path, what))
        fields["files"].methods[method] = path
    if "skip" in process.methods:
        methods.skipLanguage = _get_func_language(process.methods["skip"])
    for method, data_key in (("conda_envs", "conda_envs"), ("docker_imgs", "docker_imgs")):
        if method in process.methods and getattr(process, data_key):
            raise TopologyError(
                f"{what} gives both {data_key} and a {method} method file: remove the {data_key} key or the {method} entry of methods"
            )

    spec_fields = process.specs.model_dump(exclude={"processdeps", "force"})
    labels = set(process.options)
    return ProgramProcess(
        id=get_element_id(topology.name, name),
        name=name,
        description=process.description,
        position=Position(x=process.position.x, y=process.position.y) if process.position else Position(x=0, y=0),
        options=[_make_program_option(topology.name, name, label, option, labels) for label, option in process.options.items()],
        optionsHandler=handler,
        computationalSpecs=ComputationalSpecs(**spec_fields),
        additionalSpecs=AdditionalSpecs(force=process.specs.force, processdeps=process.specs.processdeps, **specs),
        additionalMethods=methods,
        groupSource=_make_program_group(process.group),
        nodeKind=process.kind,
        initiator=process.initiator,
        **fields,
    )


def _make_program_seq_process(topology: Topology, files: Mapping[str, str], name: str, seq_process: TopologySeqProcess) -> SeqProcess:
    """Takes the topology, the text of the files it names, and the name and
    the sequential process of the topology file; returns the sequential
    process of the program model. Raises TopologyError as _read_code_fields
    does."""
    fields, specs = _read_code_fields(files, name, seq_process, False)
    return SeqProcess(
        id=get_element_id(topology.name, name),
        name=name,
        description=seq_process.description,
        computationalSpecs=SeqComputationalSpecs(**seq_process.specs.model_dump(exclude={"sched"})),
        additionalSpecs=SeqAdditionalSpecs(sched=seq_process.specs.sched, **specs),
        groupSource=_make_program_group(seq_process.group),
        **fields,
    )


def _make_program_execution(execution: TopologyExecution) -> ExecutionOptions:
    """Takes the execution options of the topology file; returns them as the
    model holds them."""
    return ExecutionOptions(
        scheduler=execution.scheduler,
        builtinSchedCpus=execution.builtin_sched_cpus,
        builtinSchedMem=execution.builtin_sched_mem,
        dfltNodes=execution.dflt_nodes,
        dfltThrottle=execution.dflt_throttle,
        rerunOutdatedProcs=execution.rerun_outdated_procs,
        condaSupport=execution.conda_support,
        dockerSupport=execution.docker_support,
        snapshotEverySecs=execution.snapshot_every_secs,
    )


def _place(program: Program, unplaced_names: set[str]) -> None:
    """Takes a program and the names of its processes that have no position;
    gives each of them one, as the editor places the processes of an
    imported program. Returns nothing."""
    unplaced = [process for process in program.processes if process.name in unplaced_names]
    if not unplaced:
        return
    names_by_id = {process.id: process.name for process in program.processes}
    positions = compute_layout(
        [process.name for process in program.processes],
        [(names_by_id[edge.sourceProcessId], names_by_id[edge.targetProcessId]) for edge in program.edges],
    )
    for process in unplaced:
        x, y = positions[process.name]
        process.position = Position(x=x, y=y)


def make_program(artifact: Artifact) -> Program:
    """Takes an artifact, whose files include the scripts on disk; returns
    the program model, with the ids from the names (see get_element_id) and
    `homeDir` and `outputDir` empty. Raises TopologyError for what the
    topology gets wrong, a missing process file, tasks file or method file
    among it (a missing script only leaves the editor nothing to show)."""
    topology, files = artifact.topology, artifact.files
    # The directories are persistence's to fill
    program = Program(
        id=get_element_id(topology.name),
        name=topology.name,
        programType="resident" if topology.type == "resident" else "general",
        durability="non-durable" if topology.type == "resident" and topology.durability == "non-durable" else "durable",
        description=topology.description,
        preamble=topology.preamble,
        envVars=dict(topology.env),
        homeDir="",
        outputDir="",
        importDir="",
        executionOptions=_make_program_execution(topology.execution),
        programOptions=dict(topology.program_options),
        sharedDirs=list(topology.shared_dirs),
        processes=[_make_program_process(topology, files, name, process) for name, process in topology.processes.items()],
        seqProcesses=[
            _make_program_seq_process(topology, files, name, seq_process) for name, seq_process in topology.seq_processes.items()
        ],
        edges=_build_edges_from_inputs(topology),
    )
    # A process without a position is placed as an imported one is
    _place(program, {name for name, process in topology.processes.items() if process.position is None})
    return program
