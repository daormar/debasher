"""debasher_webui, the Bash script that starts the backend, run with a Python
that stands in for the real one."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BASH = shutil.which("bash")
SCRIPT = Path(__file__).resolve().parents[2] / "api" / "debasher_webui.sh"

# Takes the place of the Python that debasher_webui runs: answers the check of
# the dependencies, writes down the arguments and the token that api.serve would
# get, a line each, and starts no backend.
FAKE_PYTHON = r"""
import os, sys
if sys.argv[1] != "-c":
    with open(os.environ["FAKE_OUT"], "w") as f:
        f.write(os.environ.get("DEBASHER_WEBUI_TOKEN", "(none)") + "\n")
        f.write("".join(arg + "\n" for arg in sys.argv[1:]))
"""


@pytest.fixture
def run(tmp_path):
    """A function that runs debasher_webui with some arguments; returns its
    result, the token and the arguments that api.serve would get, or None for
    both when it was not run."""
    python = tmp_path / "python"
    python.write_text(f"#!{sys.executable}\n{FAKE_PYTHON}")
    python.chmod(0o755)
    out = tmp_path / "out"

    def run_webui(*args, token=None):
        env = {**os.environ, "DEBASHER_WEBUI_PYTHON": str(python), "FAKE_OUT": str(out)}
        env.pop("DEBASHER_WEBUI_TOKEN", None)
        if token is not None:
            env["DEBASHER_WEBUI_TOKEN"] = token
        result = subprocess.run([BASH, SCRIPT, *args], env=env, capture_output=True, text=True)
        if not out.exists():
            return result, None, None
        given, *serve_args = out.read_text().splitlines()
        return result, given, serve_args

    return run_webui


def test_the_defaults_are_left_to_the_backend(run):
    # The address to listen on above all: a default here that opened the
    # backend to the network would win over that of api.serve
    _, token, serve_args = run()

    assert serve_args == ["-m", "api.serve"]
    assert token == "(none)"


def test_the_address_and_the_port_reach_the_backend(run):
    _, _, serve_args = run("--host", "0.0.0.0", "--port", "9000")

    assert serve_args == ["-m", "api.serve", "--host", "0.0.0.0", "--port", "9000"]


def test_the_token_goes_in_the_environment_and_not_on_the_command_line(run):
    _, token, serve_args = run("--token", "abc", "--port", "9000", token="other")

    assert token == "abc"
    assert serve_args == ["-m", "api.serve", "--port", "9000"]


def test_a_token_without_its_value_starts_nothing(run):
    result, _, serve_args = run("--port", "9000", "--token")

    assert result.returncode == 1
    assert "argument --token: expected one argument" in result.stderr
    assert serve_args is None


def test_the_help_starts_nothing(run):
    result, _, serve_args = run("--help")

    assert result.returncode == 0
    assert "--token <string>" in result.stdout
    assert serve_args is None
