"""No test waits without end: past its time it is stopped, and says so at once.

What it was waiting for is written on the terminal itself, not kept for the report at the
end: a hosted job cancelled a minute later still shows it.
"""

import os
import signal
import subprocess
from collections import defaultdict

import pytest

# The slowest test takes 7 s on a laptop. A hosted runner is several times slower.
TEST_SECONDS = 90


def _waited_for() -> str:
    """The commands started by this test that are still running."""
    listed = subprocess.run(
        ["ps", "-axo", "pid=,ppid=,args="], capture_output=True, text=True, check=False).stdout
    below = defaultdict(list)
    for line in listed.splitlines():
        pid, parent, command = [*line.split(None, 2), "", ""][:3]
        below[parent].append((pid, command))
    todo, told = [str(os.getpid())], []
    while todo:
        for pid, command in below.pop(todo.pop(), []):
            todo.append(pid)
            if not command.startswith("ps "):
                told.append(command)
    return "\n".join(told) or "no command: the test itself"


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    if not hasattr(signal, "SIGALRM"):
        return (yield)

    def too_long(*_):
        told = (f"{item.nodeid} was still running after {TEST_SECONDS} s, waiting for:\n"
                f"{_waited_for()}")
        with item.config.pluginmanager.getplugin("capturemanager").global_and_fixture_disabled():
            print(f"\n{told}", flush=True)
        pytest.fail(told, pytrace=False)

    before = signal.signal(signal.SIGALRM, too_long)
    signal.setitimer(signal.ITIMER_REAL, TEST_SECONDS)
    try:
        return (yield)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
