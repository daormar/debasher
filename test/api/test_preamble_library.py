import pytest

# The router imports fastapi, which the system Python used by `make check`
# may lack.
pytest.importorskip("fastapi")

from fastapi import HTTPException  # noqa: E402

from api.routers.processes import (  # noqa: E402
    GetNodeInfoRequest,
    GetProcessInfoRequest,
    SuggestNodesRequest,
    SuggestProcessNamesRequest,
    get_node_info,
    get_process_info,
    suggest_nodes,
    suggest_process_names,
)

# A preamble that loads a module that does not exist: the tools of the
# engine that source it fail.
UNREADABLE = "debasher::load_debasher_module no_such_module_of_the_test\n"


def test_an_empty_preamble_defines_nothing():
    assert suggest_process_names(SuggestProcessNamesRequest(preamble="", envVars={})).names == []
    assert suggest_nodes(SuggestNodesRequest(preamble="", envVars={})).nodes == []


# Answering "nothing defined" would let a client add an empty process where
# the user meant the one of a module
@pytest.mark.parametrize("route, request_", [
    (suggest_process_names, SuggestProcessNamesRequest(preamble=UNREADABLE, envVars={})),
    (get_process_info, GetProcessInfoRequest(preamble=UNREADABLE, envVars={}, name="count")),
    (suggest_nodes, SuggestNodesRequest(preamble=UNREADABLE, envVars={})),
    (get_node_info, GetNodeInfoRequest(preamble=UNREADABLE, envVars={}, name="Tally")),
])
def test_a_preamble_that_cannot_be_read_is_refused_with_why(route, request_):
    with pytest.raises(HTTPException) as refusal:
        route(request_)
    assert refusal.value.status_code == 422
    assert refusal.value.detail.startswith("The preamble cannot be read: ")
    assert "no_such_module_of_the_test" in refusal.value.detail
