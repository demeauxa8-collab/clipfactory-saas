from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app import attempt_journal, main, worker_status
from app.attempt_journal import AttemptJournal


class Pool:
    def __init__(self, row=None, error=None):
        self.connection = SimpleNamespace(fetchrow=AsyncMock(return_value=row, side_effect=error))

    @asynccontextmanager
    async def acquire(self):
        yield self.connection


def test_state_has_only_one_owner(tmp_path):
    with AttemptJournal(str(tmp_path), str(tmp_path)):
        with pytest.raises(RuntimeError, match="Another worker"):
            with AttemptJournal(str(tmp_path), str(tmp_path)):
                pass


@pytest.mark.parametrize("owns_attempt", [True, False])
async def test_crash_recovery_is_fenced_and_runs_once(tmp_path, monkeypatch, owns_attempt):
    job, token, user = map(str, (uuid4(), uuid4(), uuid4()))
    work = tmp_path / "work"
    attempt = work / job / token
    attempt.mkdir(parents=True)
    (attempt / "source.mp4").write_bytes(b"partial")
    other = work / job / str(uuid4())
    other.mkdir()
    end = AsyncMock()
    monkeypatch.setattr(attempt_journal, "restart_or_fail", end)
    with AttemptJournal(str(tmp_path / "state"), str(work)) as journal:
        journal.start(job, token)
    # A fresh process sees the old durable attempt.
    with AttemptJournal(str(tmp_path / "state"), str(work)) as journal:
        pool = Pool({"user_id": user} if owns_attempt else None)
        assert await journal.recover(pool)
        assert not await journal.recover(pool)
        assert not attempt.exists()
        assert other.exists()
        if owns_attempt:
            end.assert_awaited_once()
            assert end.call_args.kwargs["token"] == token
            assert end.call_args.kwargs["code"] == "worker_interrupted"
        else:
            end.assert_not_awaited()


async def test_database_outage_preserves_attempt_and_prevents_overwrite(tmp_path):
    with AttemptJournal(str(tmp_path), str(tmp_path / "work")) as journal:
        job, token = str(uuid4()), str(uuid4())
        journal.start(job, token)
        with pytest.raises(ConnectionError):
            await journal.recover(Pool(error=ConnectionError()))
        assert journal.pending() == {"job_id": job, "token": token}
        with pytest.raises(RuntimeError, match="unresolved"):
            journal.start(str(uuid4()), str(uuid4()))


@pytest.mark.parametrize(
    "content",
    [
        pytest.param('{"job_id":"../../important","token":"invalid"}', id="escape"),
        pytest.param('{"job_id": "8f3c', id="cut"),
        pytest.param("", id="empty"),
        pytest.param("[]", id="not-an-object"),
        pytest.param('{"job_id": null, "token": 12}', id="wrong-types"),
        pytest.param("{}", id="missing-fields"),
    ],
)
async def test_unreadable_attempt_is_set_aside_and_never_blocks_the_worker(tmp_path, content):
    important = tmp_path / "important"
    important.mkdir()
    with AttemptJournal(str(tmp_path / "state"), str(tmp_path / "work" / "jobs")) as journal:
        journal.path.write_text(content)
        pool = Pool()
        assert await journal.recover(pool)
        # It names no attempt that can be trusted: the lease ends whatever it was.
        pool.connection.fetchrow.assert_not_awaited()
        assert important.exists()
        assert not journal.path.exists()
        assert (journal.directory / "attempt.unreadable.json").read_text() == content
        assert not await journal.recover(pool)
        journal.start(str(uuid4()), str(uuid4()))


async def test_queued_database_job_runs_without_redis_delivery(monkeypatch):
    import asyncio

    stop = asyncio.Event()
    job_id = uuid4()
    pool = Pool()
    pool.connection.fetchval = AsyncMock(return_value=job_id)
    journal = SimpleNamespace(recover=AsyncMock(return_value=False))
    client = SimpleNamespace(blpop=AsyncMock(), aclose=AsyncMock())
    monkeypatch.setattr(main, "get_settings", lambda: SimpleNamespace(
        redis_url="redis://local", worker_poll_interval=1))
    monkeypatch.setattr(main, "get_pool", lambda: pool)
    monkeypatch.setattr(main.redis_async, "from_url", lambda *a, **k: client)
    monkeypatch.setattr(main, "end_abandoned_attempts", AsyncMock(return_value=[]))
    monkeypatch.setattr(main, "claim_next_series_job", AsyncMock(return_value=None))
    monkeypatch.setattr(worker_status.DiskRoom, "is_low", AsyncMock(return_value=False))

    async def run(pool_arg, received, stop_arg, journal_arg):
        assert (pool_arg, received, stop_arg, journal_arg) == (pool, str(job_id), stop, journal)
        stop.set()

    monkeypatch.setattr(main, "_run_until_stop", run)
    await main._worker_loop(stop, journal)
    client.blpop.assert_not_awaited()
    client.aclose.assert_awaited_once()
