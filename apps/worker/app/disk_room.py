"""Room on the disk. Without enough of it the videos wait; with DISK_CLEANING_ENABLED, the worker
makes some before that.

It takes a closed list, of what it wrote itself in its own folders and nobody will read again:

    <WORKER_TMP_DIR>/<video>/<attempt>    the source, sound and renders of an attempt
    <WORKER_TMP_DIR>/<video>/memory       what an attempt leaves to the next one
    <KEPT_SOURCES_DIR>/<video>/<attempt>  a source put aside by KEEP_SOURCES

All three normally leave with the video. They stay behind when the worker is killed, or when
somebody wanted to look at them. They go only once the database says that this very video is
delivered, failed or canceled. What it does not know stays, like everything put here by hand.
Delivered clips are never here.
"""

from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import structlog

from .pipeline.retention import kept_sources_root
from .settings import get_settings

log = structlog.get_logger()

# Cleaning starts at twice the room under which videos wait: one long video still fits between.
CLEAN_UNDER = 2
CLEANING_EVERY_SECONDS = 600.0


@dataclass(frozen=True)
class Leftover:
    what: str
    video: str
    folder: Path


def _numbered(parent: Path) -> Iterator[Path]:
    """The folders named by an identifier, as the worker names them, the oldest first."""
    with suppress(FileNotFoundError):
        for folder in sorted(parent.iterdir(), key=lambda path: path.lstat().st_mtime):
            with suppress(ValueError):
                if str(UUID(folder.name)) == folder.name and _is_folder(folder):
                    yield folder


def _is_folder(path: Path) -> bool:
    """A link is not one: what it leads to is somewhere else."""
    return path.is_dir() and not path.is_symlink()


def leftovers(work: Path, kept: Path) -> list[Leftover]:
    """What the list names, in the order it goes: useless files first, kept sources last."""
    attempts = [
        Leftover("attempt", video.name, attempt)
        for video in _numbered(work) for attempt in _numbered(video)
    ]
    memories = [
        Leftover("memory", video.name, video / "memory")
        for video in _numbered(work) if _is_folder(video / "memory")
    ]
    sources = [
        Leftover("kept_source", video.name, attempt)
        for video in _numbered(kept) for attempt in _numbered(video)
    ]
    return attempts + memories + sources


def _remove(folder: Path) -> int:
    """Bytes given back. The folder of the video goes too, once it is empty."""
    weight = sum(item.lstat().st_blocks * 512 for item in folder.rglob("*"))
    shutil.rmtree(folder)
    with suppress(OSError):
        folder.parent.rmdir()
    return weight


class DiskRoom:
    """Asked between two videos: is there room for one more?"""

    def __init__(self, pool) -> None:
        self._pool = pool
        self._next_cleaning = 0.0

    async def is_low(self) -> bool:
        settings = get_settings()
        floor = settings.min_free_disk_gb * settings.worker_concurrency * 1e9
        try:
            free = self._free()
        except OSError as exc:
            log.warning("worker.disk.unreadable", error_type=type(exc).__name__)
            return False
        due = free < CLEAN_UNDER * floor and time.monotonic() >= self._next_cleaning
        if settings.disk_cleaning_enabled and due:
            self._next_cleaning = time.monotonic() + CLEANING_EVERY_SECONDS
            try:
                await self._clean(CLEAN_UNDER * floor)
            except Exception as exc:
                # Without the answer of the database, nothing goes.
                log.warning("worker.disk.not_cleaned", error_type=type(exc).__name__)
            free = self._free()
        return free < floor

    @staticmethod
    def _free() -> int:
        work = Path(get_settings().worker_tmp_dir)
        work.mkdir(parents=True, exist_ok=True)
        return shutil.disk_usage(work).free

    async def _clean(self, wanted: float) -> None:
        settings = get_settings()
        found = await asyncio.to_thread(leftovers, Path(settings.worker_tmp_dir), kept_sources_root(
            worker_tmp_dir=settings.worker_tmp_dir, kept_sources_dir=settings.kept_sources_dir))
        async with self._pool.acquire() as conn:
            over = {str(row["id"]) for row in await conn.fetch(
                """select id from jobs where id = any($1::uuid[])
                      and status in ('completed', 'failed', 'canceled')""",
                sorted({one.video for one in found}))}
        given_back = 0
        for one in found:
            if self._free() >= wanted:
                break
            if one.video not in over:
                continue
            try:
                weight = await asyncio.to_thread(_remove, one.folder)
            except OSError as exc:
                log.warning("worker.disk.kept", what=one.what, job_id=one.video,
                            error_type=type(exc).__name__)
                continue
            given_back += weight
            log.info("worker.disk.removed", what=one.what, job_id=one.video, mb=weight // 10**6)
        log.warning(
            "worker.disk.cleaned", given_back_mb=given_back // 10**6,
            free_gb=round(self._free() / 1e9, 1), wanted_gb=round(wanted / 1e9, 1),
        )
