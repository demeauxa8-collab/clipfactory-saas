"""No test waits without end: past its time, it fails under its own name, and names the
command it was waiting for."""

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

# The slowest test takes 7 s on a laptop. A hosted runner is several times slower.
TEST_SECONDS = 90


def _children(parent: int) -> list[int]:
    listed = subprocess.run(
        ["ps", "-axo", "ppid=,pid="], capture_output=True, text=True, check=False).stdout
    pairs = [tuple(map(int, line.split())) for line in listed.splitlines()]
    found = [pid for ppid, pid in pairs if ppid == parent]
    return found + [below for pid in found for below in _children(pid)]


def _state(pid: int) -> str:
    """Temporary: what every thread of a stuck command is doing (Linux only)."""
    lines = []
    for task in sorted(Path(f"/proc/{pid}/task").glob("*"), key=lambda path: int(path.name)):
        fields = (task / "stat").read_text().rsplit(")", 1)[1].split()
        try:
            waits = (task / "wchan").read_text() or "-"
        except OSError as exc:
            waits = str(exc)
        lines.append(f"    {task.name} {(task / 'comm').read_text().strip():18} {fields[0]} "
                     f"cpu={int(fields[11]) + int(fields[12])} {waits}")
    return "\n".join(lines)


def _again(argv: list[str]) -> str:
    """Temporary: does the same command hang when it runs alone, and with fewer threads?"""
    told = []
    for name, extra, times in (
        ("same", [], 6), ("one filter thread", ["-filter_complex_threads", "1"], 3),
        ("one decoder thread", ["-threads", "1"], 3),
    ):
        ends = []
        for _ in range(times):
            started = time.monotonic()
            try:
                done = subprocess.run([argv[0], *extra, *argv[1:]], stdin=subprocess.DEVNULL,
                                      capture_output=True, timeout=12, check=False)
                ends.append(f"rc={done.returncode} {time.monotonic() - started:.1f}s")
            except subprocess.TimeoutExpired:
                ends.append("HANGS")
        told.append(f"  {name}: {', '.join(ends)}")
    loud = [arg for arg in argv if arg not in ("-loglevel", "error", "-hide_banner", "-nostats")]
    try:
        subprocess.run([loud[0], "-loglevel", "debug", *loud[1:]], stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=12, check=False)
    except subprocess.TimeoutExpired as exc:
        told.append((exc.stderr or b"").decode("utf-8", "replace")[-6000:])
    return "\n".join(told)


def _waited_for() -> str:
    told = []
    for pid in _children(os.getpid()):
        try:
            argv = Path(f"/proc/{pid}/cmdline").read_text().split("\0")[:-1]
        except OSError:
            continue
        told.append(f"{pid}: {' '.join(argv)}\n{_state(pid)}")
        if gdb := shutil.which("gdb"):
            told.append(subprocess.run(
                ["sudo", "-n", gdb, "-p", str(pid), "-batch", "-ex", "thread apply all bt 12"],
                capture_output=True, text=True, timeout=60, check=False).stdout[-20000:])
        if "ffmpeg" in argv[0]:
            told.append(_again(argv))
    return "\n".join(told)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    if not hasattr(signal, "SIGALRM"):
        return (yield)

    def too_long(*_):
        pytest.fail(
            f"{item.nodeid} was still running after {TEST_SECONDS} s\n{_waited_for()}",
            pytrace=False)

    before = signal.signal(signal.SIGALRM, too_long)
    signal.setitimer(signal.ITIMER_REAL, TEST_SECONDS)
    try:
        return (yield)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
