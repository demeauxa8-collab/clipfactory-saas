"""The research process started for real: it survives a Redis outage and stops on SIGTERM."""

from __future__ import annotations

import asyncio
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


@pytest.mark.asyncio
async def test_process_polls_the_database_without_redis_and_stops_cleanly(
    db_pool, tmp_path
):
    name = await db_pool.fetchval("select current_database()")
    admin = urlparse(os.environ["CLIPFACTORY_TEST_DATABASE_URL"])
    log_path = tmp_path / "worker.log"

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
                "YOUTUBE_API_KEY": "fixture",
                "EXA_API_KEY": "fixture",
                "OPENROUTER_API_KEY": "fixture",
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
            await wait_for("niche.redis_unavailable")
            process.send_signal(signal.SIGTERM)
            assert process.wait(timeout=10) == 0, log_path.read_text()
            assert "niche.consumer_stopped" in log_path.read_text()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
