"""The research process started for real: disabled, without Redis, stopped by SIGTERM."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import pytest

WORKER = Path(__file__).resolve().parents[3] / "apps/worker"
CLOSED = "127.0.0.1:9"
KEYS = ("YOUTUBE_API_KEY", "EXA_API_KEY", "OPENROUTER_API_KEY")


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_process_polls_without_redis_or_stays_idle_then_stops(
    db_pool, account, tmp_path, enabled
):
    name = await db_pool.fetchval("select current_database()")
    admin = urlparse(os.environ["CLIPFACTORY_TEST_DATABASE_URL"])
    log_path = tmp_path / "worker.log"
    if not enabled:
        await db_pool.execute(
            """insert into niche_research_runs
                 (campaign_id, niche_key, lang, max_cost_usd, expires_at)
               values ($1, 'podcast', 'fr', 0.2, now() + interval '1 day')""",
            account[1],
        )

    async def wait_for(event: str) -> None:
        deadline = time.monotonic() + 15
        while event not in log_path.read_text():
            assert process.poll() is None, log_path.read_text()
            assert time.monotonic() < deadline, log_path.read_text()
            await asyncio.sleep(0.05)

    with log_path.open("w") as output:
        process = subprocess.Popen(
            [sys.executable, "-m", "app.niche.worker"],
            cwd=WORKER,
            env={
                "PATH": "/usr/bin:/bin",
                "PYTHONUNBUFFERED": "1",
                "DATABASE_URL": urlunparse(admin._replace(path=f"/{name}")),
                "REDIS_URL": f"redis://{CLOSED}/0",
                "OPENAI_API_KEY": "fixture",
                "NICHE_RESEARCH_ENABLED": str(enabled).lower(),
                # A disabled process starts without any provider key.
                **({key: "fixture" for key in KEYS} if enabled else {}),
                "STORAGE_BACKEND": "local",
                "STORAGE_LOCAL_DIR": str(tmp_path),
                # Even an accidental provider attempt stays on a closed local port.
                "OPENROUTER_BASE_URL": f"http://{CLOSED}",
                "NICHE_YOUTUBE_BASE_URL": f"http://{CLOSED}",
                "NICHE_EXA_BASE_URL": f"http://{CLOSED}",
                "NICHE_POLL_SECONDS": "1",
            },
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            await wait_for("niche.consumer_ready")
            if enabled:
                await wait_for("niche.redis_unavailable")
            else:
                await asyncio.sleep(2.5)  # Two polling intervals.
                status = "select status from niche_research_runs"
                assert await db_pool.fetchval(status) == "queued"
            process.send_signal(signal.SIGTERM)
            assert process.wait(timeout=10) == 0, log_path.read_text()
            # Same structured logs as the main worker, one JSON object per line.
            events = [
                json.loads(line)["event"] for line in log_path.read_text().splitlines()
            ]
            assert events[-1] == "niche.consumer_stopped"
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
