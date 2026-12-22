import asyncio
import os
import sys

import pytest

from app.pipeline.ffmpeg import FFmpegError, _run, time_limit
from app.settings import get_settings


async def test_process_timeout_reaps_the_child(tmp_path):
    pid_path = tmp_path / "pid"
    script = "import os,sys,time;open(sys.argv[1],'w').write(str(os.getpid()));time.sleep(30)"
    with pytest.raises(FFmpegError, match="timed out"):
        await _run([sys.executable, "-c", script, str(pid_path)], timeout_seconds=0.5)
    pid = int(pid_path.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


async def test_cancelling_render_reaps_the_child_and_propagates_cancellation(tmp_path):
    pid_path = tmp_path / "pid"
    script = "import os,sys,time;open(sys.argv[1],'w').write(str(os.getpid()));time.sleep(30)"
    task = asyncio.create_task(_run([sys.executable, "-c", script, str(pid_path)]))
    for _ in range(100):
        if pid_path.exists() and pid_path.read_text():
            break
        await asyncio.sleep(0.01)
    pid = int(pid_path.read_text())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


async def test_short_process_preserves_output_and_exit_status():
    code, out, err = await _run([sys.executable, "-c", "import sys;print('ok');sys.exit(3)"])
    assert (code, out.strip(), err) == (3, "ok", "")


async def test_a_stuck_step_says_which_one_it_was():
    with pytest.raises(FFmpegError, match=r"^shot measurement \(\S+\) timed out after 0\.3s$"):
        await _run(
            [sys.executable, "-c", "import time;time.sleep(30)"],
            timeout_seconds=0.3, what="shot measurement")


async def test_a_command_that_waits_to_be_answered_is_not_left_waiting():
    # It reads until whoever started it has nothing more to say: that is at once.
    code, out, _ = await _run(
        [sys.executable, "-c", "import sys;print(len(sys.stdin.read()))"], timeout_seconds=20)
    assert (code, out.strip()) == (0, "0")


def test_a_small_step_is_given_a_time_of_its_own_size():
    longest = get_settings().subprocess_timeout_seconds
    assert time_limit(2.0, base=60.0, per_second=30.0) == 120.0 < longest
    assert time_limit(-1.0, base=60.0, per_second=30.0) == 60.0
    assert time_limit(36_000.0, base=60.0, per_second=30.0) == longest
