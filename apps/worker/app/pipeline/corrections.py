"""A word put right in a clip that is already delivered: the same film, with the right word.

At delivery the rushes of each version are kept for thirty days, in a folder of their own
(`keep_rushes_of`). What an owner asks for waits in `clip_words`, written there by the API. One desk
answers, beside the videos, one film at a time (`keep_correcting`): it renders the timeline the clip
was delivered with, all its words as they were asked, under file names of their own. The row of the
clip changes in one transaction once every file is stored. Until then, or if it fails, the clip is
what it was. No model is asked anything, and no clip is counted.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import shutil
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import asyncpg
import structlog

from ..models import JobContext
from ..settings import get_settings
from ..storage import delete_file, download_file, finish_write, kept_since, upload_file
from .clip_render import ClipRejected, DeliveredClip
from .clip_store import Rushes, StoredClip, discard_files, preview_path, store_files
from .timeline_render import keep_rushes, render_timeline_candidate
from .tracks.lettering import missing
from .trial_preview import render_trial_preview
from .v4 import rules
from .v4.respell import put_right, renamed, respelled, words_of

log = structlog.get_logger()

LOOK_EVERY = 2.0  # seconds: somebody is in front of the page
AFTER_A_FAILURE = 30.0
TRIES, AGAIN_AFTER = 3, 10.0  # the storage may be out for a moment: 10 seconds, then 20
# Seconds. A film takes about half its own length; beside a video, several times that. One that was
# taken before DROPPED_AFTER belongs to a worker that died.
LONGEST, DROPPED_AFTER = 600.0, 900.0
TIDY_EVERY = 3600.0
# The rushes of a video are stored before its clip is written down: no video takes a day to make.
NOBODYS_AFTER = 86400.0

_TAKE_SQL = """
    with next as (
      select clip_id, version from clip_words
       where asked <> made
         and (claimed_at is null or claimed_at < now() - make_interval(secs => $1))
       order by asked_at
         for update skip locked
       limit 1
    )
    update clip_words w set claimed_at = clock_timestamp(), tries = w.tries + 1
      from next join clips c on c.id = next.clip_id
     where (w.clip_id, w.version) = (next.clip_id, next.version)
    returning w.clip_id, w.version, w.user_id, w.job_id, w.words, w.made, w.asked, w.asked_at,
              w.rushes_key, w.manifest_key, w.claimed_at, w.tries, c.idx,
              c.versions -> (w.version - 1) ->> 'preview_r2_key' is not null as marked
"""
_MINE = "clip_id = $1 and version = $2 and claimed_at = $3"
# Taken $5 seconds ago, it is free again when a dropped one would be; at once when that is null.
_LET_GO_SQL = f"""
    update clip_words set claimed_at = clock_timestamp() - make_interval(secs => $5), tries = $4
     where {_MINE}
"""
# Whoever asked again meanwhile may have put right what could not be made: that is tried.
_GIVE_UP_SQL = f"""
    update clip_words
       set asked = case when asked = $4::jsonb then made else asked end,
           failed_at = case when asked = $4::jsonb then now() end,
           claimed_at = null, tries = 0
     where {_MINE}
"""
_MADE_SQL = f"""
    update clip_words
       set made = $4::jsonb, renders = renders + 1, failed_at = null, claimed_at = null, tries = 0,
           replaced = array_append(replaced, $5)
     where {_MINE}
    returning true
"""
# The row of a clip describes the version in use (clip_versions.sql): the first until one is chosen.
_SHOW_SQL = """
    update clips c
       set hook_text = v.hook_text, rationale = v.rationale,
           transcript_excerpt = v.transcript_excerpt, segments = v.segments,
           r2_key = v.r2_key, preview_r2_key = v.preview_r2_key, bytes = v.bytes
      from jsonb_populate_record(null::clips, $2::jsonb) v
     where c.id = $1
"""


@dataclass(frozen=True)
class Order:
    """One film to make again."""

    clip_id: Any
    version: int
    user_id: Any
    job_id: Any
    words: list[dict[str, Any]]
    made: dict[int, str]
    asked: dict[int, str]
    asked_at: datetime
    rushes_key: str
    manifest_key: str
    claimed_at: datetime
    tries: int
    idx: int
    marked: bool  # made on the trial: it has a marked copy

    @classmethod
    def read(cls, row: asyncpg.Record) -> Order:
        def edits(name: str) -> dict[int, str]:
            return {int(n): text for n, text in json.loads(row[name]).items()}

        return cls(**{**row, "words": json.loads(row["words"]),
                      "made": edits("made"), "asked": edits("asked")})

    @property
    def mine(self) -> tuple[Any, int, datetime]:
        return self.clip_id, self.version, self.claimed_at


async def keep_rushes_of(
    ctx: JobContext, name: str, delivered: DeliveredClip, timeline: dict[str, Any], log: Any
) -> Rushes | None:
    """Before the files of the clip are stored: its sidecar then says how to make it again. A clip
    whose rushes cannot be kept is delivered all the same, and cannot be corrected."""
    if not get_settings().corrects_for(ctx.user_id):
        return None
    key = ""
    try:
        rushes = await keep_rushes(delivered, timeline=timeline, source=ctx.source_path)
        key = f"rushes/{ctx.user_id}/{ctx.job_id}/{ctx.run_token}/{name}{Path(rushes).suffix}"
        ctx.storage_bytes += await finish_write(asyncio.to_thread(upload_file, rushes, key))
    except Exception as exc:
        log.warning("corrections.rushes_not_kept", version=name, reason=str(exc)[-300:])
        if key:  # half of it may be there, on a disk that is full
            with contextlib.suppress(Exception):
                await asyncio.to_thread(delete_file, key)
        return None
    return Rushes(key, words_of(timeline))


async def keep_correcting(pool: asyncpg.Pool, stop: asyncio.Event) -> None:
    """Until the worker stops. There is one desk: what is taken when it opens was taken by a worker
    that died, and begins again at once. Were there two, only one could publish (_MADE_SQL)."""
    opened, tidied = False, -TIDY_EVERY
    while not stop.is_set():
        wait = LOOK_EVERY
        try:
            if not opened:
                await pool.execute(
                    "update clip_words set claimed_at = null where claimed_at is not null")
                opened = True
            if time.monotonic() - tidied >= TIDY_EVERY:
                tidied = time.monotonic()  # a file that will not go never holds a correction back
                await forget_old_rushes(pool)
            if await correct_next(pool):
                continue
        except Exception as exc:
            log.warning("corrections.desk_failed", error_type=type(exc).__name__)
            wait = AFTER_A_FAILURE
        try:
            await asyncio.wait_for(stop.wait(), wait)
        except TimeoutError:
            pass


async def correct_next(pool: asyncpg.Pool) -> bool:
    """Makes one film again. False when nobody waits."""
    row = await pool.fetchrow(_TAKE_SQL, DROPPED_AFTER)
    if row is None:
        return False
    order = Order.read(row)
    log_ctx = log.bind(clip_id=str(order.clip_id), version=order.version, tries=order.tries)
    if order.tries > TRIES:  # the worker died each time: it may be what kills it
        await _give_up(pool, order)
        log_ctx.error("corrections.given_up", reason="the worker stopped each time")
        return True
    started = time.monotonic()
    try:
        async with asyncio.timeout(LONGEST):
            published = await _correct(pool, order, log_ctx)
    except asyncio.CancelledError:  # this try was not its fault
        await finish_write(pool.execute(_LET_GO_SQL, *order.mine, order.tries - 1, None))
        raise
    except Exception as exc:
        # a timeline that is refused will be refused again
        if isinstance(exc, ClipRejected) or order.tries >= TRIES:
            await _give_up(pool, order)
            log_ctx.error("corrections.given_up", reason=f"{type(exc).__name__}: {exc}"[:300])
        else:
            since = DROPPED_AFTER - AGAIN_AFTER * order.tries
            await pool.execute(_LET_GO_SQL, *order.mine, order.tries, since)
            log_ctx.warning("corrections.again", reason=f"{type(exc).__name__}: {exc}"[:300])
    else:
        log_ctx.info(
            "corrections.done" if published else "corrections.too_late",
            seconds=round(time.monotonic() - started, 1),
            waited=round((order.claimed_at - order.asked_at).total_seconds(), 1),
        )
    return True


async def _give_up(pool: asyncpg.Pool, order: Order) -> None:
    await pool.execute(_GIVE_UP_SQL, *order.mine, json.dumps(order.asked, ensure_ascii=False))


async def _correct(pool: asyncpg.Pool, order: Order, log_ctx: Any) -> bool:
    # One film at a time, by one desk: what a worker that died left there goes first.
    folder = Path(get_settings().worker_tmp_dir) / "corrections"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    ctx = JobContext(
        job_id=str(order.job_id), user_id=str(order.user_id), campaign={}, source_url="",
        target_clip_count=1, workdir=str(folder), run_token=str(uuid4()), on_trial=order.marked,
    )
    name = f"{order.idx}-{order.version}"
    try:
        film = await _render(order, folder, name)
        files = film.output_path, film.manifest_path
        try:
            stored = await finish_write(store_files(ctx, name, *files))
        except BaseException:
            await finish_write(discard_files(ctx, name, log_ctx))
            raise
        # When the answer of the database is lost, the files stay: they may already be the clip.
        published = await finish_write(_publish(pool, order, stored))
        if not published:
            await discard_files(ctx, name, log_ctx)
        return published
    finally:
        shutil.rmtree(folder, ignore_errors=True)


async def _render(order: Order, folder: Path, name: str) -> DeliveredClip:
    if boxes := missing("".join(order.asked.values())):
        raise ClipRejected(f"letters_missing:{boxes}")
    rushes = folder / f"rushes{Path(order.rushes_key).suffix}"
    sidecar = folder / "delivered.json"
    await finish_write(asyncio.to_thread(download_file, order.rushes_key, str(rushes)))
    await finish_write(asyncio.to_thread(download_file, order.manifest_key, str(sidecar)))
    delivered = json.loads(sidecar.read_text(encoding="utf-8"))
    film = await render_timeline_candidate(
        timeline=respelled(delivered["rushes"]["timeline"], order.asked),
        source=str(rushes),
        out_path=str(folder / f"{name}.mp4"),
        source_sha256=delivered["source_sha256"],
        extra_manifest={
            "editor": delivered.get("editor"),
            "correction": {"of": delivered["output_sha256"], "words": order.asked},
        },
    )
    if order.marked:
        await render_trial_preview(film.output_path, preview_path(film.output_path))
    return film


async def _publish(pool: asyncpg.Pool, order: Order, stored: StoredClip) -> bool:
    """False when the clip was deleted meanwhile, or when another worker took the correction."""
    asked = json.dumps(order.asked, ensure_ascii=False)
    async with pool.acquire() as conn, conn.transaction():
        clip = await conn.fetchrow(
            """select title, versions, coalesce(chosen_version, 1) = $2 as in_use,
                      (select posting_rules from jobs where id = clips.job_id) as posting_rules
                 from clips where id = $1 for update""",
            order.clip_id, order.version)
        if clip is None:
            return False
        versions = json.loads(clip["versions"])
        before = versions[order.version - 1]
        if not await conn.fetchval(_MADE_SQL, *order.mine, asked, before["r2_key"]):
            return False
        names = renamed(order.words, order.made, order.asked)
        after = versions[order.version - 1] = _reworded(before, order, names) | {
            "r2_key": stored.r2_key,
            "preview_r2_key": stored.preview_r2_key,
            "bytes": stored.bytes,
            "checks": rules.checks_again(
                before.get("checks") or [], json.loads(clip["posting_rules"] or "[]"),
                _as_read(order, order.made), _as_read(order, order.asked)),
        }
        await conn.execute(
            "update clips set versions = $2::jsonb, title = $3 where id = $1", order.clip_id,
            json.dumps(versions, ensure_ascii=False), put_right(clip["title"] or "", names) or None)
        if clip["in_use"]:
            await conn.execute(_SHOW_SQL, order.clip_id, json.dumps(after, ensure_ascii=False))
    return True


def _as_read(order: Order, edits: Mapping[int, str]) -> rules.Words:
    """Every word of the film, as it was or as it is asked."""
    now = [(word["kind"], edits.get(n, word["text"])) for n, word in enumerate(order.words)]
    return rules.Words(*(" ".join(text for kind, text in now if text and kind in kinds)
                         for kinds in (("said", "added"), ("title",))))


def _reworded(version: dict[str, Any], order: Order, names: Mapping[str, str]) -> dict[str, Any]:
    """The texts around the film say what the film says."""
    def right(text: str | None) -> str | None:
        return text and put_right(text, names)

    top = [n for n, word in enumerate(order.words) if word["kind"] == "title"]
    title = version["hook_text"]
    if any(n in order.asked for n in top):
        title = " ".join(filter(None, (order.asked.get(n, order.words[n]["text"]) for n in top)))
    return version | {
        "hook_text": title or None,
        "rationale": right(version["rationale"]),
        "transcript_excerpt": right(version["transcript_excerpt"]),
        "other_texts": [right(text) for text in version["other_texts"]],
        "segments": [
            segment | {"transcript_excerpt": right(segment["transcript_excerpt"])}
            for segment in version["segments"]
        ],
    }


async def forget_old_rushes(pool: asyncpg.Pool) -> None:
    """After thirty days a clip keeps the film it has. Its rushes go, and the films that a
    correction took the place of. What was asked in time is made first."""
    rows = await pool.fetch(
        """select clip_id, version, rushes_key, replaced from clip_words
            where kept_until < now() and rushes_key is not null and asked = made"""
    )
    for row in rows:
        stems = [film.removesuffix(".mp4") for film in row["replaced"]]
        for key in (row["rushes_key"], *(
                stem + end for stem in stems for end in (".mp4", ".jpg", ".preview.mp4"))):
            await asyncio.to_thread(delete_file, key)
        await pool.execute(
            """update clip_words set rushes_key = null, replaced = '{}'
                where clip_id = $1 and version = $2""", row["clip_id"], row["version"])
    # A closed account, or a video that failed on its last steps, leaves rushes no line speaks of.
    found = await asyncio.to_thread(kept_since, "rushes/", time.time() - NOBODYS_AFTER)
    known = {row["rushes_key"] for row in await pool.fetch(
        "select rushes_key from clip_words where rushes_key = any($1::text[])", found)}
    nobodys = [key for key in found if key not in known]
    for key in nobodys:
        await asyncio.to_thread(delete_file, key)
    if rows or nobodys:
        log.info("corrections.rushes_forgotten", versions=len(rows), nobodys=len(nobodys))
