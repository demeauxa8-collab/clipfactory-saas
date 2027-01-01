"""Several worker processes under one parent: real processes, a small script for the worker."""

import asyncio
import os
import signal
import subprocess
import sys
import time

import pytest

from app import main, side_by_side

WORKER = """
import asyncio, os, signal, sys, time
from app.side_by_side import stop_when_alone

here, slot = os.environ["HERE"], os.environ["WORKER_SLOT"]

def say(what):
    with open(here + "/said", "a") as said:
        said.write(slot + " " + what + "\\n")

async def work():
    stop = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    alone = asyncio.create_task(stop_when_alone(stop))
    say("started")
    if slot == os.environ.get("CRASHES") and not os.path.exists(here + "/crashed"):
        open(here + "/crashed", "w").close()
        os._exit(9)
    await stop.wait()
    time.sleep(0.2)  # what a video being made takes to go back to the queue
    say("stopped")

asyncio.run(work())
"""


@pytest.fixture
def said(tmp_path, monkeypatch):
    script = tmp_path / "worker.py"
    script.write_text(WORKER)
    monkeypatch.setattr(side_by_side, "WORKER", (sys.executable, str(script)))
    monkeypatch.setattr(side_by_side, "START_AGAIN_SECONDS", 0.05)
    monkeypatch.setenv("HERE", str(tmp_path))
    monkeypatch.setenv("PYTHONPATH", os.path.dirname(os.path.dirname(side_by_side.__file__)))

    def lines():
        path = tmp_path / "said"
        return path.read_text().splitlines() if path.exists() else []

    return lines


async def until(condition, seconds=15.0):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.02)


async def test_each_worker_knows_which_one_it_is_and_all_are_waited_for(said):
    stop = asyncio.Event()
    parent = asyncio.create_task(side_by_side.keep_side_by_side(2, stop))
    await until(lambda: sorted(said()) == ["1 started", "2 started"])
    stop.set()
    await asyncio.wait_for(parent, 10)
    assert sorted(said()[2:]) == ["1 stopped", "2 stopped"]


async def test_the_one_that_crashes_starts_again_and_the_other_works_on(said, monkeypatch):
    monkeypatch.setenv("CRASHES", "2")
    stop = asyncio.Event()
    parent = asyncio.create_task(side_by_side.keep_side_by_side(2, stop))
    await until(lambda: said().count("2 started") == 2)
    assert said().count("1 started") == 1 and "1 stopped" not in said()
    stop.set()
    await asyncio.wait_for(parent, 10)
    assert sorted(said()[-2:]) == ["1 stopped", "2 stopped"]


async def test_the_order_to_stop_does_not_wait_for_the_next_start(said, monkeypatch):
    monkeypatch.setenv("CRASHES", "1")
    monkeypatch.setattr(side_by_side, "START_AGAIN_SECONDS", 60.0)
    stop = asyncio.Event()
    parent = asyncio.create_task(side_by_side.keep_side_by_side(1, stop))
    await until(lambda: said() == ["1 started"])
    await asyncio.sleep(0.3)
    stop.set()
    await asyncio.wait_for(parent, 5)
    assert said() == ["1 started"]


async def test_no_worker_outlives_its_parent(said, tmp_path):
    """Killed, the parent hands on nothing. Two workers nobody knows would make videos beside
    the two that launchd starts again."""
    parent = subprocess.Popen([sys.executable, "-c", (
        "import asyncio; from app import side_by_side as s;"
        f"s.WORKER = ({sys.executable!r}, {str(tmp_path / 'worker.py')!r});"
        "asyncio.run(s.keep_side_by_side(2, asyncio.Event()))")])
    try:
        await until(lambda: sorted(said()) == ["1 started", "2 started"])
    finally:
        os.kill(parent.pid, signal.SIGKILL)
        parent.wait()
    await until(lambda: sorted(said()[2:]) == ["1 stopped", "2 stopped"], 5)


@pytest.fixture
def begin(tmp_path, monkeypatch):
    """The start of a worker, up to its loop: ``begin(loop, slot=2, at_once=2)``."""

    async def nothing():
        return None

    async def start(loop, *, slot=0, at_once=1):
        monkeypatch.delenv("WORKER_SLOT", raising=False)
        if slot:
            monkeypatch.setenv("WORKER_SLOT", str(slot))
        monkeypatch.setenv("WORKER_CONCURRENCY", str(at_once))
        monkeypatch.setenv("WORKER_STATE_DIR", str(tmp_path / "state"))
        monkeypatch.setenv("SELECTION_METHOD", "legacy")
        monkeypatch.setattr(main, "_worker_loop", loop)
        monkeypatch.setattr(main, "init_pool", nothing)
        monkeypatch.setattr(main, "close_pool", nothing)
        main.get_settings.cache_clear()
        try:
            await asyncio.wait_for(main.main(), 5)
        finally:
            main.get_settings.cache_clear()

    return start


@pytest.mark.parametrize(("slot", "folder"), [(0, "."), (1, "."), (2, "worker-2")])
async def test_two_workers_never_share_their_journal(tmp_path, begin, slot, folder):
    """The first one keeps the folder of a worker alone: what was cut there is found again."""
    seen = {}

    async def loop(_stop, journal, *, slot):
        seen.update(folder=journal.directory, slot=slot)

    await begin(loop, slot=slot, at_once=2 if slot else 1)
    assert seen == {"folder": tmp_path / "state" / folder, "slot": slot}


async def test_a_worker_beside_others_stops_when_its_parent_is_gone(begin, monkeypatch):
    async def loop(stop, _journal, *, slot):
        await stop.wait()

    parents = iter([412, 412])
    monkeypatch.setattr(side_by_side.os, "getppid", lambda: next(parents, 1))
    monkeypatch.setattr(side_by_side, "PARENT_CHECK_SECONDS", 0.01)
    await begin(loop, slot=2, at_once=2)
    with pytest.raises(TimeoutError):  # alone, it has no parent to watch: launchd is
        await begin(loop)


@pytest.mark.parametrize(("accounts", "slot", "desks"), [
    ("everyone", 0, 1), ("everyone", 1, 1), ("everyone", 2, 0), ("", 0, 0)])
async def test_one_worker_at_most_corrects_clips_and_only_when_an_account_may(
    begin, monkeypatch, accounts, slot, desks
):
    opened, closed = [], []

    async def desk(_pool, stop):
        opened.append(stop)
        try:
            await stop.wait()
        finally:
            closed.append(stop)

    async def loop(_stop, _journal, *, slot):
        await asyncio.sleep(0)

    monkeypatch.setenv("CORRECTIONS_FOR", accounts)
    monkeypatch.setattr(main, "get_pool", lambda: None)
    monkeypatch.setattr(main, "keep_correcting", desk)
    await begin(loop, slot=slot, at_once=2 if slot else 1)
    assert len(opened) == len(closed) == desks


async def test_the_parent_makes_no_video_itself(begin, monkeypatch):
    asked = []

    async def keep(count, stop):
        asked.append((count, stop.is_set()))

    async def refuse(*_args, **_kwargs):
        raise AssertionError("the parent only watches over the workers")

    monkeypatch.setattr(main, "keep_side_by_side", keep)
    await begin(refuse, at_once=2)
    assert asked == [(2, False)]


def test_a_worker_with_a_living_parent_is_not_alone():
    async def watch():
        stop = asyncio.Event()
        alone = asyncio.create_task(side_by_side.stop_when_alone(stop))
        await asyncio.sleep(0.1)
        alone.cancel()
        return stop.is_set()

    began = time.monotonic()
    assert asyncio.run(watch()) is False
    assert time.monotonic() - began < 2
