"""The editor for a customer: a video is read, its campaign prepared, its stories edited, then each
one is rendered in its versions and saved, the best one first.

Nothing is bought twice. An attempt that starts again finds its measures and its answers in the
memory of the job (job_memory.py), and the stories already saved stay as they are.
"""

from __future__ import annotations

import math
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path
from typing import Any

import asyncpg

from ...models import JobContext
from ...providers.base import LLMProvider
from ...settings import Settings
from ..clip_render import ClipRejected, DeliveredClip
from ..clip_store import (
    Clip,
    ClipVersion,
    Spans,
    StoredClip,
    insert_clip,
    preview_path,
    saved_spans,
    shown_again,
    store_files,
)
from ..dossier import keep_dossier, known_before
from ..editorial import campaign_brief
from ..ffmpeg import FFmpegError
from ..job_memory import JobMemory
from ..timeline_render import render_timeline_candidate
from ..trial_preview import render_trial_preview
from .campaign import Page, corrected, prepare
from .door import Door
from .episode import doubtful, read_episode, recognised
from .material import Material, named
from .run import Desk, Story, Version, edit
from .voice import heard

EXCERPT_CHARS = 280
AT_ONCE = 6  # questions to the models: more of them are refused as a crowd

Follow = Callable[[str, str], Awaitable[None]]  # (status, step) of the job, for its owner


async def make_clips(
    *,
    pool: asyncpg.Pool,
    ctx: JobContext,
    provider: LLMProvider,
    settings: Settings,
    source_digest: str,
    follow: Follow,
    log_ctx: Any,
) -> tuple[int, list[dict[str, Any]]]:
    """How many clips the video has, and what became of each story."""
    memory = JobMemory.beside(ctx.workdir)
    papers: dict[str, Any] = {}
    report = ctx.editorial_report = {"method": "v4", "papers": papers}

    await follow("analyzing", "edit_watch")
    measure = partial(
        read_episode,
        ctx.source_path,
        ctx.transcript,
        heatmap=ctx.audience_heatmap,
        workdir=memory.folder,
    )
    try:
        m, persons = await measure(seen=ctx.seen)
    except RuntimeError as exc:  # FFmpegError is one
        # What was already measured is kept: the second try goes on from there.
        log_ctx.warning("v4.measured_again", reason=f"{type(exc).__name__}: {exc}"[:300])
        m, persons = await measure()

    door = Door(ctx, memory, provider, settings)
    await follow("analyzing", "edit_research")
    known, by_owner = await known_before(pool, ctx, memory)
    campaign = await prepare(
        m,
        Page.from_info(ctx.page),
        campaign_brief(ctx.campaign),
        door.campaign,
        today=ctx.sent_on,
        known=known,
    )
    campaign = recognised(corrected(campaign, by_owner), persons, m.transcript)
    report["campaign"] = campaign.record()
    await keep_dossier(pool, ctx, campaign)

    def keep(name: str, value: Any) -> None:
        if not name.startswith("timeline/"):  # those go with their clips, in the manifests
            papers[name] = value

    async def enter(part: str) -> None:
        await follow("analyzing", f"edit_{part}")

    m = named(m, campaign.names)
    desk = Desk(
        m,
        door.editor,
        campaign.brief(),
        about=campaign.about(),
        stars=campaign.stars,
        dossier=campaign.dossier(),
        seen=_real_pairs(settings),
        doubtful=doubtful(m.transcript),
        look=ctx.look,
        keep=keep,
        enter=enter,
        at_once=AT_ONCE,
    )
    stories = await edit(desk, stories=ctx.target_clip_count)

    await follow("rendering", "render")
    ready = await saved_spans(pool, ctx.job_id)
    saved, outcomes = len(ready), []
    for story in stories:
        if saved >= ctx.target_clip_count:
            break
        if saved_already(story, ready):
            outcomes.append({"story": story.name, "status": "already_delivered"})
            continue
        outcome = await _deliver(pool, ctx, m, story, saved, source_digest, log_ctx)
        outcomes.append(outcome)
        saved += outcome["status"] == "delivered"
    log_ctx.info("v4.done", clips=saved, stories=len(stories), cost_usd=ctx.analysis_cost_usd)
    return saved, outcomes


def saved_already(story: Story, ready: list[Spans]) -> bool:
    """The row of a clip shows one of its versions, and not always the first: the first one that
    could be rendered, then the one its owner prefers."""
    return any(shown_again(_spans(version), ready) for version in story.versions)


def _real_pairs(settings: Settings) -> str:
    path = settings.editor_pairs_file
    return Path(path).read_text(encoding="utf-8") if path else ""


async def _deliver(
    pool: asyncpg.Pool,
    ctx: JobContext,
    m: Material,
    story: Story,
    idx: int,
    source_digest: str,
    log_ctx: Any,
) -> dict[str, Any]:
    """One clip, in as many versions as could be rendered: one that cannot only costs itself."""
    versions: list[ClipVersion] = []
    refused: dict[str, str] = {}
    for n, version in enumerate(story.versions, 1):
        path = str(Path(ctx.workdir) / f"clip_{idx}_{n}.mp4")
        try:
            delivered = await _render(ctx, version, path, source_digest)
        except (ClipRejected, FFmpegError) as exc:
            log_ctx.warning("v4.version_refused", version=version.name, reason=str(exc))
            refused[version.name] = str(exc)
        except Exception as exc:
            log_ctx.exception("v4.version_crashed", version=version.name)
            ctx.crash = exc
            refused[version.name] = f"{type(exc).__name__}: {exc}"
        else:
            stored = await store_files(ctx, f"{idx}-{n}", path, delivered.manifest_path)
            versions.append(_described(m, version, delivered, stored))
    outcome = {"story": story.name, "title": story.idea.title, "refused": refused}
    if not versions:
        return {**outcome, "status": "rejected"}
    score = round(100 / (1 + math.exp(-story.strength)))
    await insert_clip(pool, ctx, Clip(idx, story.idea.title, versions, score_total=score))
    return {**outcome, "status": "delivered", "clip_index": idx, "versions": len(versions)}


async def _render(ctx: JobContext, version: Version, path: str, digest: str) -> DeliveredClip:
    delivered = await render_timeline_candidate(
        timeline=version.timeline,
        source=ctx.source_path,
        out_path=path,
        source_sha256=digest,
        extra_manifest={"editor": version.record()},
    )
    if ctx.on_trial:
        await render_trial_preview(path, preview_path(path))
    return delivered


def _described(
    m: Material, version: Version, delivered: DeliveredClip, stored: StoredClip
) -> ClipVersion:
    seconds, start = delivered.rendered_duration_seconds, _spans(version)[0][0]
    return ClipVersion(
        hook_text=version.titles[0] if version.titles else None,
        rationale=version.asks or None,
        transcript_excerpt=heard(version.cut.voice, version.cut.spelling)[:EXCERPT_CHARS],
        # its passages are far apart in the video: it ends its own length after it starts
        start_seconds=start,
        end_seconds=round(start + seconds, 3),
        segments=_segments(m, version),
        rendered_duration_seconds=round(seconds, 3),
        r2_key=stored.r2_key,
        preview_r2_key=stored.preview_r2_key,
        bytes=stored.bytes,
        opens_on=version.kind,
        other_texts=version.titles[1:],
    )


def _spans(version: Version) -> Spans:
    """Where in the video each piece of the voice was said, in the order of the clip."""
    voice = version.cut.voice
    spans = []
    for n in range(len(voice.pieces)):
        runs = [run for run in voice.runs if run.piece == n]
        spans.append((round(runs[0].start, 3), round(runs[-1].end, 3)))
    return spans


def _segments(m: Material, version: Version) -> list[dict[str, Any]]:
    pieces = version.cut.voice.pieces
    roles = ["setup", *["transition"] * (len(pieces) - 2), "payoff"]
    return [
        {
            "role": role,
            "start": start,
            "end": end,
            "transcript_excerpt": m.said((piece.first, piece.last))[:EXCERPT_CHARS],
        }
        for role, piece, (start, end) in zip(
            roles if len(pieces) > 1 else ["single"], pieces, _spans(version), strict=True
        )
    ]
