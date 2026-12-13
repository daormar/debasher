# DeBasher package
# Copyright (C) 2019-2026 Daniel Ortiz-Mart\'inez
#
# This library is free software; you can redistribute it and/or
# modify it under the terms of the GNU Lesser General Public License
# as published by the Free Software Foundation; either version 3
# of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Lesser General Public License for more details.
#
# You should have received a copy of the GNU Lesser General Public License
# along with this program; If not, see <http://www.gnu.org/licenses/>.


# *- bash -*

# debasher_claude starts Claude Code on a DeBasher program saved in its home
# directory, with what DeBasher gives it: the MCP server (debasher_mcp),
# talking to the backend of the web UI at the URL given; the permissions of
# its tools (debasher_mcp --claude-settings); and the plugin of DeBasher, whose
# skills help with the web UI, design a program, write the code of its
# processes and their tests, and review that code. The session starts in the
# home directory, with one of those skills when a mode is given.

########
print_desc()
{
    echo "debasher_claude starts Claude Code on a DeBasher program"
    echo "type \"debasher_claude --help\" to get usage information"
}

########
usage()
{
    echo "debasher_claude            --home-dir <string> [--url <string>]"
    echo "                           [--mode <string>] [--prompt <string>]"
    echo "                           [--theme <string>]"
    echo "                           [--dry-run] [--help] [-- <claude options>]"
    echo ""
    echo "--home-dir <string>        Home directory of the program, where the web"
    echo "                           UI saved it"
    echo "--url <string>             URL of the backend of the web UI (default:"
    echo "                           ${DEFAULT_URL})"
    echo "--mode <string>            Skill that the session starts with: help (the"
    echo "                           web UI and DeBasher), design (the processes and"
    echo "                           their connections), implement (the code of the"
    echo "                           processes and their tests) or review (feedback"
    echo "                           on the code and the tests); without it, the"
    echo "                           session starts with none, and any of them can"
    echo "                           be called later as /debasher:<mode>"
    echo "--prompt <string>          First message of the session, given to the"
    echo "                           skill of the mode when there is one"
    echo "--theme <string>           Color theme of Claude Code for this session"
    echo "                           (light, dark, ...), without changing the one"
    echo "                           of the user's settings"
    echo "--dry-run                  Print the command that starts Claude Code"
    echo "                           instead of running it"
    echo "--help                     Display this help and exit"
    echo ""
    echo "What follows -- is passed to Claude Code as it is. DEBASHER_CLAUDE_CMD"
    echo "names the command of Claude Code (default: claude)."
}

########
read_pars()
{
    home_dir_given=0
    url="${DEFAULT_URL}"
    mode=""
    prompt=""
    theme=""
    dry_run=0
    claude_args=()
    while [ $# -ne 0 ]; do
        case $1 in
            "--help") usage
                      exit 0
                      ;;
            "--home-dir") shift
                          if [ $# -ne 0 ]; then
                              home_dir=$1
                              home_dir_given=1
                          fi
                          ;;
            "--url") shift
                     if [ $# -ne 0 ]; then
                         url=$1
                     fi
                     ;;
            "--mode") shift
                      if [ $# -ne 0 ]; then
                          mode=$1
                      fi
                      ;;
            "--prompt") shift
                        if [ $# -ne 0 ]; then
                            prompt=$1
                        fi
                        ;;
            "--theme") shift
                       if [ $# -ne 0 ]; then
                           theme=$1
                       fi
                       ;;
            "--dry-run") dry_run=1
                         ;;
            "--") shift
                  claude_args=("$@")
                  break
                  ;;
            *) echo "Error: unknown option $1" >&2
               print_desc >&2
               exit 1
               ;;
        esac
        shift
    done
}

########
check_pars()
{
    if [ ${home_dir_given} -eq 0 ]; then
        echo "Error: --home-dir option should be given" >&2
        exit 1
    fi

    if [ ! -d "${home_dir}" ]; then
        echo "Error: ${home_dir} is not a directory" >&2
        exit 1
    fi

    # The tools of the MCP server work on a program saved in its home
    # directory, as the web UI saves it.
    if [ ! -f "${home_dir}/program.yaml" ] && [ ! -f "${home_dir}/.debasher/program.json" ]; then
        echo "Error: no program is saved in ${home_dir}: save it from the web UI, or write it with debasher_build, first" >&2
        exit 1
    fi

    case "${mode}" in
        ""|"help"|"design"|"implement"|"review") ;;
        *) echo "Error: unknown mode ${mode}: it should be help, design, implement or review" >&2
           exit 1
           ;;
    esac

    # The URL and the theme go into JSON strings, which take no control
    # character as it is, and json_string escapes none
    if [[ "${url}" == *[[:cntrl:]]* ]]; then
        echo "Error: the URL holds a control character, such as a line break" >&2
        exit 1
    fi
    if [[ "${theme}" == *[[:cntrl:]]* ]]; then
        echo "Error: the theme holds a control character, such as a line break" >&2
        exit 1
    fi
}

########
resolve_claude()
{
    # Takes whether the command is only printed (--dry-run); prints the
    # command of Claude Code. Returns 1 when Claude Code is not found and
    # the command would run.
    local dry_run=$1
    local claude="${DEBASHER_CLAUDE_CMD:-claude}"
    if [ "${dry_run}" -eq 0 ] && ! command -v "${claude}" >/dev/null 2>&1; then
        echo "Error: Claude Code was not found (${claude})" >&2
        echo "Install it (see https://claude.com/claude-code), or point" >&2
        echo "DEBASHER_CLAUDE_CMD at it" >&2
        return 1
    fi
    echo "${claude}"
}

########
json_string()
{
    # A JSON string holding $1: backslashes and double quotes escaped.
    local value=$1
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    printf '"%s"' "${value}"
}

########

DEFAULT_URL="http://127.0.0.1:8000"

read_pars "$@"

check_pars

claude=$(resolve_claude "${dry_run}") || exit 1

home_dir=$(cd "${home_dir}" && pwd)

# The name of the server, which names its tools mcp__debasher__<tool>, has to
# be the one that the permissions name (SERVER_NAME in claudeSettings.ts of
# the MCP server).
mcp_config="{\"mcpServers\":{\"debasher\":{\"command\":$(json_string "${debasher_bindir}/debasher_mcp"),\"args\":[\"--url\",$(json_string "${url}")]}}}"

if ! settings=$("${debasher_bindir}/debasher_mcp" --claude-settings); then
    echo "Error: debasher_mcp could not give the settings of Claude Code" >&2
    exit 1
fi

# A theme given is one more setting of the session, which overrides the
# user's own for this session only. It goes in after the first "{" of the
# JSON that debasher_mcp --claude-settings prints, which JSON.stringify
# writes as an object.
if [ -n "${theme}" ]; then
    rest=${settings#\{}
    case "${rest}" in
        "}"*) separator="" ;;
        *) separator="," ;;
    esac
    settings="{\"theme\":$(json_string "${theme}")${separator}${rest}"
fi

system_prompt="You work on the DeBasher program whose home directory is ${home_dir}, the current directory: give it as home_dir to the tools of the debasher MCP server, which talk to the backend of the web UI at ${url}. The user may have the program open in the editor of the web UI, and you may be running in the terminal panel at the bottom of that editor. Your tools see the program only as saved: when the user names something that you do not find, ask them to save it, or, for a program described in Python, to build it again with debasher_build <name>.py. The editor loads what your tools save on its own, unless its tab holds unsaved changes: then it offers to load your save or to save its own changes over it. Reloading or closing that tab, Close in the toolbar of the editor, or stopping debasher_webui ends a session that runs in the editor (the conversation is kept, and starting a session from Claude Code... in the Help menu with Continue the last conversation takes it up): say so before suggesting any of them."

# Without symbolic links, as Claude Code compares the paths it reads with the
# rule below.
if ! plugin_dir=$(cd "${debasher_pkgdatadir}/claude/plugin" 2>/dev/null && pwd -P); then
    echo "Error: the plugin of DeBasher is missing from ${debasher_pkgdatadir}/claude/plugin" >&2
    exit 1
fi

# The skills read the reference of the plugin, outside the home directory,
# which Claude Code is allowed to read, and only to read, without asking (an
# absolute path is written with a leading "//" in a rule).
command=("${claude}"
         --plugin-dir "${plugin_dir}"
         --allowedTools "Read(/${plugin_dir}/**)"
         --mcp-config "${mcp_config}"
         --settings "${settings}"
         --append-system-prompt "${system_prompt}")

command+=("${claude_args[@]}")

# The first message: the skill of the mode, which takes the prompt as its
# arguments, or else the prompt alone. Claude Code takes a single one, after
# "--", so that an option that takes several values (--allowedTools, ...)
# never takes it as one of them.
first_message="${prompt}"
if [ -n "${mode}" ]; then
    first_message="/debasher:${mode}${prompt:+ ${prompt}}"
fi
if [ -n "${first_message}" ]; then
    command+=(-- "${first_message}")
fi

if [ ${dry_run} -eq 1 ]; then
    echo "cd $(printf '%q' "${home_dir}") && $(printf '%q ' "${command[@]}")"
    exit 0
fi

cd "${home_dir}" || exit 1

exec "${command[@]}"
