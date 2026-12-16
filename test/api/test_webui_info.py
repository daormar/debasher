import pytest

# The router under test imports fastapi, which the system Python used by
# `make check` may not have (see test_fs_browse.py).
pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

from api import serve  # noqa: E402
from api.routers import webui  # noqa: E402
from api.routers.webui import (  # noqa: E402
    CLAUDE_CODE_ENV_VAR,
    CLAUDE_CODE_INSTALL_ENV_VAR,
    CLAUDE_CODE_PREFIX_ENV_VAR,
    get_webui_info,
)
from api.token_auth import HOST_ENV_VAR, PORT_ENV_VAR, TOKEN_ENV_VAR  # noqa: E402


def test_claude_code_is_offered_by_default(monkeypatch):
    monkeypatch.delenv(CLAUDE_CODE_ENV_VAR, raising=False)

    assert get_webui_info().claudeCode is True


def test_claude_code_is_not_offered_when_turned_off(monkeypatch):
    monkeypatch.setenv(CLAUDE_CODE_ENV_VAR, "no")

    assert get_webui_info().claudeCode is False


def test_claude_code_is_offered_for_any_other_value(monkeypatch):
    monkeypatch.setenv(CLAUDE_CODE_ENV_VAR, "yes")

    assert get_webui_info().claudeCode is True


def test_the_command_runs_through_the_prefix_given(monkeypatch):
    monkeypatch.delenv(CLAUDE_CODE_PREFIX_ENV_VAR, raising=False)
    monkeypatch.delenv(CLAUDE_CODE_INSTALL_ENV_VAR, raising=False)
    assert get_webui_info().claudeCodePrefix is None
    assert get_webui_info().claudeCodeInstall is None

    monkeypatch.setenv(CLAUDE_CODE_PREFIX_ENV_VAR, "docker compose exec -it debasher")
    monkeypatch.setenv(CLAUDE_CODE_INSTALL_ENV_VAR, "docker compose exec -it debasher install-claude-code")
    assert get_webui_info().claudeCodePrefix == "docker compose exec -it debasher"
    assert get_webui_info().claudeCodeInstall == "docker compose exec -it debasher install-claude-code"


def test_the_backend_url_is_the_address_listened_on(monkeypatch):
    monkeypatch.setenv(PORT_ENV_VAR, "8000")

    monkeypatch.setenv(HOST_ENV_VAR, "127.0.0.1")
    assert get_webui_info().backendUrl == "http://127.0.0.1:8000"

    monkeypatch.setenv(HOST_ENV_VAR, "0.0.0.0")
    assert get_webui_info().backendUrl == "http://127.0.0.1:8000"

    monkeypatch.setenv(HOST_ENV_VAR, "::1")
    assert get_webui_info().backendUrl == "http://[::1]:8000"


def test_a_backend_started_by_hand_gives_no_url(monkeypatch):
    monkeypatch.delenv(PORT_ENV_VAR, raising=False)

    assert get_webui_info().backendUrl is None


@pytest.fixture
def in_page_offered(monkeypatch, tmp_path):
    """A backend that debasher_webui started, with its token file and
    debasher_claude; returns the path of the token file."""
    monkeypatch.setenv(PORT_ENV_VAR, "8000")
    monkeypatch.setenv(HOST_ENV_VAR, "127.0.0.1")
    monkeypatch.setenv(TOKEN_ENV_VAR, "mine")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    path = serve.get_token_file_path(8000)
    assert serve.prepare_private_dir(path.parent)
    serve.write_token_file(path, "mine", 1, "started")
    monkeypatch.delenv(CLAUDE_CODE_ENV_VAR, raising=False)
    monkeypatch.setattr(webui, "find_bin_tool", lambda name: "/usr/bin/" + name)
    return path


def test_claude_code_runs_in_the_page_by_default(in_page_offered):
    assert get_webui_info().claudeCodeInPage is True


def test_claude_code_turned_off_does_not_run_in_the_page(in_page_offered, monkeypatch):
    monkeypatch.setenv(CLAUDE_CODE_ENV_VAR, "no")

    assert get_webui_info().claudeCodeInPage is False


def test_a_backend_started_by_hand_does_not_run_claude_code_in_the_page(
    in_page_offered, monkeypatch
):
    monkeypatch.delenv(PORT_ENV_VAR)

    assert get_webui_info().claudeCodeInPage is False
    # The command for a terminal of the user's own is still offered
    assert get_webui_info().claudeCode is True


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "0.0.0.0", "::"])
def test_claude_code_runs_in_the_page_of_a_backend_with_a_loopback_address(
    in_page_offered, monkeypatch, host
):
    monkeypatch.setenv(HOST_ENV_VAR, host)

    assert get_webui_info().claudeCodeInPage is True


def test_claude_code_does_not_run_in_the_page_of_a_backend_on_a_network_address_alone(
    in_page_offered, monkeypatch
):
    # The MCP server of the session would send it no token
    monkeypatch.setenv(HOST_ENV_VAR, "192.168.1.5")

    assert get_webui_info().claudeCodeInPage is False
    assert "listens on 192.168.1.5 alone" in webui.find_claude_in_page_refusal()


def test_claude_code_does_not_run_in_the_page_of_a_backend_whose_token_file_is_missing(
    in_page_offered,
):
    in_page_offered.unlink()

    assert get_webui_info().claudeCodeInPage is False
    assert str(in_page_offered) in webui.find_claude_in_page_refusal()


def test_claude_code_does_not_run_in_the_page_of_a_backend_whose_token_file_is_another_s(
    in_page_offered,
):
    # Another backend on the same port of another loopback address
    serve.write_token_file(in_page_offered, "theirs", 2, "started")

    assert get_webui_info().claudeCodeInPage is False


def test_without_debasher_claude_claude_code_does_not_run_in_the_page(
    in_page_offered, monkeypatch
):
    monkeypatch.setattr(webui, "find_bin_tool", lambda name: None)

    assert get_webui_info().claudeCodeInPage is False
