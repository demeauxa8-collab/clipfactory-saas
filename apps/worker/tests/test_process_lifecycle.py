import asyncio
import os
import sys

import pytest

from app.pipeline.ffmpeg import FFmpegError, _run, time_limit, together
from app.settings import get_settings

# Both say who they are, then wait. The deaf one is an FFmpeg that hangs: it does not leave when
# it is asked to.
POLITE = "import os,sys,time;open(sys.argv[1],'w').write(str(os.getpid()));time.sleep(20)"
DEAF = "import signal;signal.signal(signal.SIGTERM, signal.SIG_IGN);" + POLITE


async def started(pid_path) -> int:
    while not (pid_path.exists() and pid_path.read_text()):
        await asyncio.sleep(0.01)
    return int(pid_path.read_text())


def assert_gone(pid: int) -> None:
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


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


@pytest.mark.parametrize("orders", [
    [0.0],                 # the one it obeys stops first, and the others were then told again
    [0.0, 0.3, 0.6],       # told again and again
])
async def test_a_command_that_does_not_obey_is_killed_with_the_others_around(tmp_path, orders):
    files = [tmp_path / "deaf", tmp_path / "polite"]
    task = asyncio.create_task(together(*(
        _run([sys.executable, "-c", script, str(file)])
        for script, file in zip((DEAF, POLITE), files, strict=True))))
    pids = [await started(file) for file in files]
    for wait in orders:
        await asyncio.sleep(wait)
        task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    # Nothing comes back before both are gone: the folder they write in is deleted next.
    for pid in pids:
        assert_gone(pid)


async def test_no_command_outlives_a_loop_that_ends(tmp_path):
    """Every task is told to stop at once then, the one that listens to the command too."""
    task = asyncio.create_task(_run([sys.executable, "-c", DEAF, str(tmp_path / "deaf")]))
    pid = await started(tmp_path / "deaf")
    for other in asyncio.all_tasks() - {asyncio.current_task()}:
        other.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.2)
    assert_gone(pid)


async def test_an_order_to_stop_is_not_lost_while_a_slow_command_is_put_down(tmp_path):
    task = asyncio.create_task(_run(
        [sys.executable, "-c", DEAF, str(tmp_path / "deaf")], timeout_seconds=0.5))
    pid = await started(tmp_path / "deaf")
    await asyncio.sleep(1.0)       # its time is over, and it does not leave
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert_gone(pid)


@pytest.mark.parametrize("broken", [True, False])
@pytest.mark.parametrize("told", [0, 1, 3])
async def test_nothing_comes_back_before_every_job_has_put_its_files_away(broken, told):
    put_away = []

    async def works(number):
        try:
            await asyncio.sleep(60 if broken or told else 0.02)
        finally:
            await asyncio.sleep(0.05 * number)
            put_away.append(number)
        return number

    async def last():
        await asyncio.sleep(0.01)
        if broken:
            raise FFmpegError("the first one")

    task = asyncio.create_task(together(works(1), last(), works(4)))
    await asyncio.sleep(0.03)      # when it is broken, the others are putting their files away
    for _ in range(told):
        task.cancel()
        await asyncio.sleep(0.01)
    if told or broken:
        with pytest.raises(asyncio.CancelledError if told else FFmpegError):
            await task
    else:
        assert await task == [1, None, 4]
    assert put_away == [1, 4]


async def test_every_task_of_a_loop_that_ends_is_told_once():
    put_away = []

    async def works():
        try:
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(0.05)
            put_away.append(True)

    task = asyncio.create_task(together(works(), works()))
    await asyncio.sleep(0.01)
    for other in asyncio.all_tasks() - {asyncio.current_task()}:
        other.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert put_away == [True, True]


async def test_nothing_to_do_together_is_nothing():
    assert await together() == []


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
