"""
The rules of the engine for the name of a process
(debasher::_is_valid_processname in engine/debasher_lib_programs.sh) and
for the label of an option (debasher::_optname_is_correct in
engine/debasher_lib_opts.sh), in one place for the doors that check them:
the router of the editor (routers/processes.py), for the name, script
generation, for the label, and the Python SDK, for both, which does not
import the routers since they need FastAPI.
"""

import re

from .debasher_constants import RESERVED_HEREDOC_SUFFIXES, RESERVED_PROCESS_METHOD_SUFFIXES

# Parts of letters, digits and underscores, separated by dots
_PROCESS_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z_0-9]*(\.[a-zA-Z_][a-zA-Z_0-9]*)*$")

# "-" or "--" followed by an ASCII letter or an underscore
# (debasher::_str_is_option in engine/debasher_lib_utils.sh)
_OPTION_LABEL_RE = re.compile(r"^--?[A-Za-z_]")

# The marker with which the engine turns a qualified name into the name of
# a variable
NSSEP_MARKER = "__NSSEP__"


def find_process_name_problem(name: str) -> str | None:
    """
    Takes a process name; returns why the engine would refuse `name` as the
    name of a process, or None when the engine would take it. The reason is
    a clause that follows '"<name>" cannot name a process: ' in a message.
    """
    if not _PROCESS_NAME_RE.match(name):
        return (
            'a name is one or more dot-separated parts ("org.mymodule.name"), each made of letters, '
            "digits and underscores and not starting with a digit."
        )
    # The function of a process "a_post" would be the post method of a
    # process "a"
    for ending in [s for s in RESERVED_PROCESS_METHOD_SUFFIXES if s]:
        if name.endswith(ending):
            return f'it ends in "{ending}", the suffix of a method of a process: choose a name that does not end in it.'
    for ending in [f"_{s}" for s in RESERVED_HEREDOC_SUFFIXES]:
        if name.endswith(ending):
            return (
                f'it ends in "{ending}", the suffix of the code of a process in a language: '
                "choose a name that does not end in it."
            )
    if NSSEP_MARKER in name:
        return f'"{NSSEP_MARKER}" is a marker of the engine: remove it from the name.'
    return None


def find_option_label_problem(label: str) -> str | None:
    """
    Takes an option label; returns why the engine would refuse `label` as
    the label of an option, or None when the engine would take it. The
    reason is a clause that follows a message that names the option.
    """
    # The engine would keep the spaces as part of the label
    if label != label.strip():
        return "a label has no spaces around it."
    if not _OPTION_LABEL_RE.match(label):
        return 'a label is "-" or "--" followed by an ASCII letter or an underscore.'
    return None
