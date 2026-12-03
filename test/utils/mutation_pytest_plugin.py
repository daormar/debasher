"""Plugin of pytest that mutation.py loads to learn which tests execute each
line: it labels what coverage measures with the test that is running."""

import os

import coverage
import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item):
    measuring = coverage.Coverage.current()
    measuring.switch_context(item.nodeid)
    # The Python processes that the test starts take their label from here
    # (see write_coverage_files in mutation.py)
    os.environ["MUTATION_TEST"] = item.nodeid
    yield
    os.environ.pop("MUTATION_TEST", None)
    measuring.switch_context("")
