"""Story-first pipeline runner.

Routing:
  duration < STORY_PIPELINE_THRESHOLD_SECONDS  →  simple pipeline
  duration ≥ STORY_PIPELINE_THRESHOLD_SECONDS  →  story-first pipeline

Both paths produce the same output shape: a list of MontageCandidate, each with
one or more segments. The render and persistence stages don't care which path
ran.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import math
import os
import socket
import time
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

import asyncpg
import httpx
import structlog

from .. import analytics
from ..models import (
    ArcSegmentSpec,
    ArcType,
    AudienceHeatmap,
    JobContext,
    MontageCandidate,
    MontageSegment,
    StoryArc,
    VisionResult,
    is_long_video,
)
from ..providers import (
    AnthropicProvider,
    LLMProvider,
    OpenRouterProvider,
    ProviderError,
)
from ..settings import get_settings
from ..storage import upload_file
from . import montage_planner
from .analyze import (
    MAX_SIMPLE_SEGMENT_SECONDS,
    MIN_SIMPLE_SEGMENT_SECONDS,
    select_simple_segments,
)
from .boundaries import (
    MAX_CLIP_SECONDS,
    MAX_SEGMENT_SECONDS,
    MIN_CLIP_SECONDS,
    MIN_SEGMENT_SECONDS,
    AnchorReport,
    anchor_arcs_to_transcript,
    filter_arcs_by_duration,
    snap_arc_segments,
)
from .boundary_repair import (
    EditorialRejection,
    next_clean_ending,
    repair_candidate,
    shorten_last_segment,
    total_seconds,
    word_bounds,
)
from .clip_judge import judge_clip, prepare_judge_input
from .clip_render import (
    ClipRejected,
    file_sha256,
    prepare_candidate_edit,
    render_prepared_candidate,
)
from .editorial import (
    EditorialCandidate,
    call_audit,
    call_selection,
    campaign_brief,
    candidate_fields,
    parse_audit,
    parse_selection,
    round_feedback,
    word_overlap,
)
from .ffmpeg import (
    FFmpegError,
    detect_black_open_for_segments,
    fetch_audience_heatmap,
    fetch_source_language,
    probe_duration_seconds,
    probe_media,
    yt_dlp_download,
)
from .job_artifacts import checkpoint_job
from .job_state import (
    JobStateError,
    billable_minutes,
    claim_job,
    confirm_reservation,
    fail_job,
    reserve_credits,
)
from .model_trace import TracedProvider, initialize_trace
from .onset import HOLE_GAP_SECONDS, decide_leads, pause_after_word, speech_continues_after
from .phrases import build_phrases, phrase_lines, phrase_stats, punctuation_marks
from .retention import finalize_attempt_files, kept_sources_root
from .score import (
    HOOK_OPENING_WINDOW_SECONDS,
    joint_compatibility,
    preselect_arcs_for_vision,
    rank_and_pick,
    score_arc,
)
from .story_arcs import select_story_arcs
from .transcribe import (
    transcribe,
    transcript_to_timestamped_lines,
    words_in_window,
)
from .verify import verify_arcs
from .video_map import build_video_map
from .vision import deep_vision_for_arc

log = structlog.get_logger()

ALLOWED_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "youtu.be",
    "m.youtube.com",
    "vimeo.com",
}

# Deep vision happens on this many top arcs only (cost control).
TOP_ARCS_FOR_DEEP_VISION = 5


# =============================================================
# Domain failure
# =============================================================


class PipelineFailure(RuntimeError):
    def __init__(self, code: str, step: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.step = step
        self.message = message


# =============================================================
# Helpers
# =============================================================


_REDIRECT_MAX_HOPS = 4
_REDIRECT_TIMEOUT = 5.0


def _host_in_whitelist(hostname: str | None) -> bool:
    return bool(hostname) and hostname.lower() in ALLOWED_HOSTS


def _host_resolves_to_private_ip(hostname: str) -> bool:
    """Defence against DNS rebinding / private IP injection. Resolves every A/AAAA
    record and rejects RFC1918, link-local, loopback, and cloud metadata ranges."""
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        # If resolution fails, let yt-dlp surface the real network error later.
        return False
    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr.split("%", 1)[0])  # strip scope id (IPv6)
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast:
            return True
        # AWS metadata 169.254.169.254, GCP metadata 169.254.169.254, OCI 169.254.169.254
        if str(ip) == "169.254.169.254":
            return True
    return False


async def _validate_url(url: str) -> None:
    try:
        parsed = urlparse(url)
    except Exception as exc:
        raise PipelineFailure("invalid_url", "validate_url", "URL parse failed") from exc
    if parsed.scheme not in {"http", "https"}:
        raise PipelineFailure("invalid_url", "validate_url", "URL must be http or https")
    if not _host_in_whitelist(parsed.hostname):
        raise PipelineFailure("invalid_url", "validate_url", "URL host not allowed in V1")
    if _host_resolves_to_private_ip(parsed.hostname or ""):
        raise PipelineFailure("invalid_url", "validate_url", "URL host resolves to a non-public IP")

    # Follow redirects manually, verifying each hop's host stays in the whitelist.
    # This blocks open-redirect-based SSRF (attacker submits youtu.be/X that 302s
    # to http://169.254.169.254/...).
    current_url = url
    try:
        async with httpx.AsyncClient(
            follow_redirects=False,
            timeout=_REDIRECT_TIMEOUT,
            headers={"User-Agent": "ClipFactoryURLCheck/1.0"},
        ) as client:
            for _ in range(_REDIRECT_MAX_HOPS):
                try:
                    resp = await client.head(current_url)
                except httpx.HTTPError:
                    # Some hosts (YouTube notably) reject HEAD — fall back to GET
                    # with a 1-byte range so we don't pull the body.
                    resp = await client.get(current_url, headers={"Range": "bytes=0-0"})
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        break
                    next_url = httpx.URL(current_url).join(location)
                    if next_url.scheme not in ("http", "https"):
                        raise PipelineFailure(
                            "invalid_url",
                            "validate_url",
                            "Redirect target uses a non-HTTP scheme",
                        )
                    if not _host_in_whitelist(next_url.host):
                        raise PipelineFailure(
                            "invalid_url",
                            "validate_url",
                            f"Redirect target host '{next_url.host}' is not in the whitelist",
                        )
                    if _host_resolves_to_private_ip(next_url.host):
                        raise PipelineFailure(
                            "invalid_url",
                            "validate_url",
                            "Redirect target resolves to a non-public IP",
                        )
                    current_url = str(next_url)
                    continue
                break
            else:
                raise PipelineFailure(
                    "invalid_url",
                    "validate_url",
                    f"Too many redirects (>{_REDIRECT_MAX_HOPS})",
                )
    except PipelineFailure:
        raise
    except httpx.HTTPError as exc:
        log.warning("validate_url.precheck_failed", url=url, err=str(exc))
        # Let yt-dlp handle the actual download error — we don't fail just because
        # the HEAD probe is flaky.


async def _set_status(
    conn: asyncpg.Connection,
    job_id: str,
    status: str,
    *,
    token: str,
    current_step: str | None = None,
) -> None:
    updated = await conn.fetchval(
        """
        update jobs
           set status = $1,
               current_step = coalesce($3, current_step),
               started_at = case when started_at is null then now() else started_at end,
               updated_at = now()
         where id = $2 and worker_id = $4
           and status in ('downloading', 'transcribing', 'analyzing', 'rendering')
        returning id
        """,
        status,
        job_id,
        current_step,
        token,
    )
    if updated is None:
        raise JobStateError("job_ownership_lost", "The active attempt was replaced or terminated.")


async def _mark_failed(
    pool: asyncpg.Pool,
    *,
    job_id: str,
    user_id: str,
    token: str,
    code: str,
    step: str,
    message: str,
) -> None:
    async with pool.acquire() as conn:
        await fail_job(
            conn, job_id=job_id, user_id=user_id, token=token, code=code, step=step, message=message
        )


async def _advisory_clip_verdict(
    clip_path: str, *, log_ctx, ctx: JobContext | None = None,
) -> dict | None:
    """Optional native-video judge (CLIP_JUDGE_ENABLED), in observation mode.

    None when disabled. When enabled, always a record: the verdict with
    ``status="ok"``, or ``status="failed"`` and the error type — a failed
    judge is logged and recorded, and the clip is delivered either way.
    """
    settings = get_settings()
    if not settings.clip_judge_enabled:
        return None
    record: dict = {"mode": "observation_only", "model": settings.clip_judge_model}
    if not settings.openrouter_api_key:
        log_ctx.warning("pipeline.clip_judge_failed", error_type="missing_openrouter_key")
        return {**record, "status": "failed", "error_type": "missing_openrouter_key"}
    proxy = str(Path(clip_path).with_suffix(".judge-input.mp4"))
    try:
        judge_input, input_media = await prepare_judge_input(
            clip_path, max_video_mb=settings.clip_judge_max_video_mb, proxy_path=proxy
        )
        verdict = await judge_clip(
            judge_input,
            provider=(TracedProvider(OpenRouterProvider(), ctx, "judge", "clip_judge")
                      if ctx is not None else OpenRouterProvider()),
            model=settings.clip_judge_model,
            max_video_mb=settings.clip_judge_max_video_mb,
        )
    except Exception as exc:
        log_ctx.warning("pipeline.clip_judge_failed", error_type=type(exc).__name__)
        return {**record, "status": "failed", "error_type": type(exc).__name__}
    finally:
        Path(proxy).unlink(missing_ok=True)
    log_ctx.info(
        "pipeline.clip_judge",
        publishable=verdict.publishable,
        hook_0_3s=verdict.hook_0_3s,
        cut_mid_sentence=verdict.cut_mid_sentence,
        framing_ok=verdict.framing_ok,
        caption_overlap=verdict.caption_overlap,
        input_media=input_media,
    )
    return {**record, **verdict.as_dict(), "status": "ok", "input_media": input_media}


def _amend_manifest(manifest_path: str, fields: dict) -> None:
    """Add post-render evidence (the judge) to the clip sidecar before upload."""
    path = Path(manifest_path)
    manifest = json.loads(path.read_text())
    for key in fields:
        if key in manifest:
            raise RuntimeError(f"manifest already has {key!r}")
    manifest.update(fields)
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


async def _log_source_media(path: str, *, log_ctx) -> None:
    """Record what was actually downloaded (resolution drives crop sharpness).

    Diagnostic only: a probe failure here is logged, and the mandatory duration
    probe right after it fails the job with its own error.
    """
    try:
        probe = await probe_media(path)
        size = os.path.getsize(path)
    except (FFmpegError, OSError) as exc:
        log_ctx.warning("pipeline.source_media_unreadable", error_type=type(exc).__name__)
        return
    log_ctx.info(
        "pipeline.source_media",
        width=probe.width,
        height=probe.height,
        fps=round(probe.video_fps, 3) if probe.video_fps else None,
        megabytes=round(size / 1_000_000, 1),
        duration_seconds=round(probe.duration_seconds, 1),
    )


def _provider_pair() -> tuple[LLMProvider, LLMProvider | None]:
    settings = get_settings()
    primary: LLMProvider = (
        OpenRouterProvider() if settings.openrouter_api_key else AnthropicProvider()
    )
    fallback: LLMProvider | None = None
    if settings.enable_fallback and settings.anthropic_api_key and primary.name != "anthropic":
        fallback = AnthropicProvider()
    return primary, fallback


async def _call_with_fallback(
    primary: LLMProvider,
    fallback: LLMProvider | None,
    primary_model: str,
    fallback_model: str,
    coroutine_factory,
    *,
    label: str,
    ctx: JobContext | None = None,
    stage: str = "text",
) -> tuple[LLMProvider, object]:
    """Run `coroutine_factory(provider, model)`, fall back on ProviderError.

    Returns (provider_used, result). `coroutine_factory` is called with the
    provider and the model name so the caller can produce the right awaitable.
    """
    try:
        traced = TracedProvider(primary, ctx, stage, label) if ctx is not None else primary
        result = await coroutine_factory(traced, primary_model)
        return primary, result
    except ProviderError as exc:
        log.warning("provider.primary_failed", step=label, kind=exc.kind, err=str(exc))
        if fallback is None:
            raise
    try:
        traced = (TracedProvider(fallback, ctx, stage, label, fallback=True)
                  if ctx is not None else fallback)
        result = await coroutine_factory(traced, fallback_model)
        log.info("provider.fallback_used", step=label)
        return fallback, result
    except ProviderError as exc:
        log.error("provider.fallback_failed", step=label, kind=exc.kind, err=str(exc))
        raise


def _segments_to_jsonb(candidate: MontageCandidate, *, clip_fields: dict | None = None) -> str:
    """Per-segment rows, each carrying the arc-level reasons (and clip-level
    evidence such as the judge verdict) so any reader of the list gets them
    without a positional convention. Stored in clips.segments: no migration."""
    arc = candidate.arc
    shared = {
        "link_reason": arc.link_reason if arc is not None else None,
        "campaign_fit_reason": arc.campaign_fit_reason if arc is not None else None,
        **(clip_fields or {}),
    }
    return json.dumps(
        [
            {
                "role": s.role,
                "start": round(s.start, 3),
                "end": round(s.end, 3),
                "transcript_excerpt": s.transcript_excerpt,
                "why": s.why,
                **shared,
            }
            for s in candidate.segments
        ],
        ensure_ascii=False,
    )


def _edited_span_seconds(candidate: MontageCandidate) -> tuple[float, float]:
    """(start_seconds, end_seconds) for the clips row.

    duration_seconds is a generated column (end - start). For a montage the
    old (first start, last end) pair made it the distance between two distant
    moments (1,226 s for a 23 s + 1,233 s montage). The end is therefore the
    start plus the summed segment durations, so duration_seconds is the edited
    length; the real source windows stay in clips.segments. A single segment
    is unchanged: start + its duration is its own source end.
    """
    start = candidate.segments[0].start
    total = sum(segment.end - segment.start for segment in candidate.segments)
    return round(start, 3), round(start + total, 3)


# --- Render-time decisions from deep vision --------------------------------

# Montage-v2: framing, captions and the black-open guard are decided PER SEGMENT
# from each segment's own deep vision, so a multi-segment clip can freely mix
# face-crop and fit-blur windows and dip-to-white the joints that jump scenes.
_BLACK_GUARD_WINDOW_SECONDS = 1.5
_BLACK_GUARD_PREROLL_SECONDS = 0.12
_EXCERPT_MAX_CHARS = 280


def _visions_by_idx(cand: MontageCandidate) -> dict[int, VisionResult | None]:
    """Deep vision keyed by segment index. Vision may be missing or out of order,
    so a dict (like the scorer uses) is safer than positional indexing."""
    return {sv.segment_idx: sv.vision for sv in cand.vision_per_segment}


def _face_time_ratio(ctx: JobContext, start: float, end: float) -> float | None:
    """Fraction of [start, end] covered by video-map events that are NOT screen
    recordings (decor "desktop"). None when the map has no overlap to judge."""
    if ctx.video_map is None or not ctx.video_map.events or end <= start:
        return None
    covered = 0.0
    non_desktop = 0.0
    for evt in ctx.video_map.events:
        overlap = min(end, evt.end) - max(start, evt.start)
        if overlap <= 0:
            continue
        covered += overlap
        if evt.decor != "desktop":
            non_desktop += overlap
    if covered <= 0:
        return None
    return non_desktop / covered


def _framing_for_candidate(
    ctx: JobContext,
    cand: MontageCandidate,
    *,
    candidate_idx: int,
    log_ctx,
) -> list[tuple[str, float]]:
    """Pick the vertical framing PER SEGMENT from each segment's own deep vision,
    backed by the cheap video map when the deep vision is screen-flagged or
    missing. Returns one ('face_crop', center_x) / ('fit_blur', 0.5) per segment.

    Talking heads read best face-cropped edge-to-edge; screen-dominant segments
    keep the fit+blur letterbox so dashboards stay readable. A brief screen
    insert must not flip a mostly-face segment to fit_blur, so a screen-flagged
    vision is overruled when the map says the window is mostly non-desktop.
    `x or 0.5` would swallow a legitimate 0.0 (face hard-left), so the centre
    is taken with an explicit None-check.
    """
    visions = _visions_by_idx(cand)
    source_captioned = _source_captioned_segments(cand)
    framings: list[tuple[str, float]] = []
    for seg_idx, seg in enumerate(cand.segments):
        vision = visions.get(seg_idx)
        ratio = _face_time_ratio(ctx, seg.start, seg.end)
        mode, center = "fit_blur", 0.5
        if source_captioned[seg_idx]:
            # The source's own captions only stay whole in the fit+blur frame:
            # a 9:16 crop keeps ~31% of the width and slices them into
            # fragments that no second caption layer can make readable.
            pass
        elif vision is not None and vision.person_visible:
            face = vision.face_center_x if vision.face_center_x is not None else 0.5
            if vision.decor != "desktop screen" and "unreadable slide" not in vision.problems:
                mode, center = "face_crop", face
            elif ratio is not None and ratio >= 0.6:
                mode, center = "face_crop", face
        elif ratio is not None and ratio >= 0.75:
            # Deep vision missing/unparsed but the map is confident it's a person.
            mode, center = "face_crop", 0.5
        framings.append((mode, center))
        log_ctx.info(
            "pipeline.framing",
            candidate_idx=candidate_idx,
            seg_idx=seg_idx,
            mode=mode,
            center_x=center,
            source_captions=source_captioned[seg_idx],
        )
    return framings


def _source_captioned_segments(cand: MontageCandidate) -> list[bool]:
    """Per segment: does deep vision see captions already burned into the source?

    Rule: such a segment keeps the source's captions — framed fit+blur so they
    stay whole — and gets none of ours, because a second layer over (or next
    to) an existing one is the illegible double caption this avoids. Vision
    gives a boolean, not a position, so moving our captions elsewhere could
    still collide; one complete caption track beats two partial ones. Missing
    vision means "not seen": our captions as usual.
    """
    visions = _visions_by_idx(cand)
    return [
        bool(visions.get(seg_idx) is not None and visions[seg_idx].burned_captions)
        for seg_idx in range(len(cand.segments))
    ]


def _transitions_for_candidate(
    cand: MontageCandidate,
    *,
    candidate_idx: int,
    log_ctx,
) -> list[str]:
    """One transition per joint (``len(segments) - 1``): a natural hard 'cut' when
    the two adjacent segments look continuous (same decor + person visibility),
    else a 'white_dip' so the deliberate scene jump reads as intentional. A
    missing vision on either side is treated as a scene change (white_dip)."""
    visions = _visions_by_idx(cand)
    transitions = [
        "cut"
        if joint_compatibility(visions.get(i), visions.get(i + 1)) == "continuous"
        else "white_dip"
        for i in range(len(cand.segments) - 1)
    ]
    if transitions:
        log_ctx.info(
            "pipeline.transitions",
            candidate_idx=candidate_idx,
            transitions=transitions,
        )
    return transitions


def _spoken_opening_text(ctx: JobContext, arc: StoryArc) -> str | None:
    """What the viewer ACTUALLY hears in the clip's first seconds, read off the
    timestamped transcript.

    The hook used to be scored on `opening_words`, a field the selection model
    writes itself — it could promise a punchy attack and still hand us a window
    that opens on "en fait…". This is the ground truth the scorer needs; None
    when we have no transcript to check against (the scorer then falls back on
    the declared field).
    """
    if ctx.transcript is None or not arc.segments:
        return None
    first = arc.segments[0]
    end = min(first.end, first.start + HOOK_OPENING_WINDOW_SECONDS)
    words = words_in_window(ctx.transcript, first.start, end)
    return " ".join(w.word for w in words).strip() or None


def _log_anchor_report(report: AnchorReport, *, label: str) -> None:
    """Report what anchoring corrected, and what it could not.

    ``segments_unmatched`` is the interesting alarm: it means the model quoted
    words we cannot find anywhere near the start it declared, i.e. the window is
    unverifiable rather than merely shifted.
    """
    log.info(
        f"pipeline.anchor_arcs{label}",
        arcs=report.arcs_seen,
        segments=report.segments_seen,
        anchored=report.segments_anchored,
        unmatched=report.segments_unmatched,
        max_drift_seconds=report.max_drift_seconds,
        mean_drift_seconds=round(report.mean_drift_seconds, 3),
        ends_anchored=report.segment_ends_anchored,
        ends_unmatched=report.segment_ends_unmatched,
        missing_explicit_anchors=report.segments_missing_explicit_anchors,
        anchor_conflicts=report.arcs_dropped_anchor_conflicts,
        payoffs_extended=report.payoffs_extended,
        payoffs_out_of_reach=report.payoffs_out_of_reach,
        payoffs_unmatched=report.payoffs_unmatched,
        unresolved_drops=report.arcs_dropped_unresolved,
    )
    if report.segments_unmatched:
        log.warning(
            f"pipeline.anchor_arcs_unmatched{label}",
            unmatched=report.segments_unmatched,
            segments=report.segments_seen,
        )


def _rebuild_excerpts(ctx: JobContext, cand: MontageCandidate) -> None:
    """Rewrite each segment excerpt (and the candidate excerpt) from the words
    actually inside the final window, so the DB describes what we render, not the
    LLM's promise. Runs AFTER snapping and the black-open guard. Mutates in place.
    """
    if ctx.transcript is None:
        return
    parts: list[str] = []
    for seg in cand.segments:
        words = words_in_window(ctx.transcript, seg.start, seg.end)
        text = " ".join(w.word for w in words).strip()
        seg.transcript_excerpt = text
        if text:
            parts.append(text)
    # Distant segments are joined with an explicit ellipsis so the excerpt reads
    # as a montage of moments, not one continuous quote. A single-segment clip
    # has one part, so no ellipsis is added.
    cand.transcript_excerpt = (" ... ".join(parts).strip()[:_EXCERPT_MAX_CHARS]) or None


async def _guard_black_open(
    *,
    ctx: JobContext,
    cand: MontageCandidate,
    candidate_idx: int,
    log_ctx,
    guarded: set[int] | None = None,
) -> bool:
    """Kill clips whose segments open on a black frame (the judges measured one
    opening on 0.833 s of black). For EVERY segment, detect black over its first
    1.5 s; if it covers that segment's very start, advance the start past the
    black and re-align to the next spoken word (minus a small pre-roll). Mutates
    each affected segment in place. Detection is batched up front so mutating one
    segment never shifts another segment's window.
    """
    if ctx.transcript is None or not ctx.source_path or not cand.segments:
        return False
    seg_tuples = [(s.start, s.end) for s in cand.segments]
    per_segment_intervals = await detect_black_open_for_segments(
        ctx.source_path, seg_tuples, window_seconds=_BLACK_GUARD_WINDOW_SECONDS
    )
    for seg_idx, (seg, intervals) in enumerate(
        zip(cand.segments, per_segment_intervals, strict=True)
    ):
        # Offsets are RELATIVE to this segment's start; only an interval that
        # covers its very start means the segment opens on black.
        opening = next(((bs, be) for bs, be in intervals if bs <= 0.05 and be > bs), None)
        if opening is None:
            continue
        black_end = seg.start + opening[1]
        if any(
            w.end > seg.start and w.start < black_end and w.word.strip()
            for w in ctx.transcript.words
        ):
            # Moving past black may also remove the spoken hook or a negation.
            # Reject the candidate instead of silently changing its meaning.
            log_ctx.warning(
                "pipeline.black_open_contains_speech", candidate_idx=candidate_idx, seg_idx=seg_idx
            )
            return False
        new_start = black_end
        for w in ctx.transcript.words:
            if w.start >= black_end:
                new_start = max(black_end, w.start - _BLACK_GUARD_PREROLL_SECONDS)
                break
        # Never collapse the window or push the start past the end.
        if new_start <= seg.start + 0.02 or new_start >= seg.end - 1.0:
            return False
        old_start = seg.start
        seg.start = new_start
        if guarded is not None:
            guarded.add(seg_idx)
        log_ctx.info(
            "pipeline.black_open_fixed",
            candidate_idx=candidate_idx,
            seg_idx=seg_idx,
            old_start=round(old_start, 3),
            new_start=round(new_start, 3),
            black_seconds=round(opening[1] - opening[0], 3),
        )
    return True


# =============================================================
# Main entry
# =============================================================


async def run_job(pool: asyncpg.Pool, job_id: str, *, attempt_journal=None) -> None:
    settings = get_settings()
    log_ctx = log.bind(job_id=job_id)
    log_ctx.info("pipeline.start")

    token = str(uuid4())
    if attempt_journal is not None:
        # Persist before the DB claim: a kill between claim and reservation is recoverable.
        attempt_journal.start(job_id, token)

    # Atomically own this delivery before clearing files, billing or doing work.
    async with pool.acquire() as conn:
        job_row = await claim_job(conn, job_id, token=token)
    if job_row is None:
        log_ctx.info("pipeline.delivery_skipped", reason="not_queued")
        return
    user_id = str(job_row["user_id"])
    token = job_row["worker_id"]
    workdir = os.path.join(settings.worker_tmp_dir, job_id, token)
    ctx = JobContext(
        job_id=job_id,
        user_id=user_id,
        campaign={},
        source_url=job_row["source_url"],
        target_clip_count=int(job_row["target_clip_count"]),
        workdir=workdir,
        run_token=token,
        model_trace=initialize_trace(settings),
    )

    try:
        Path(workdir).mkdir(parents=True, exist_ok=True)
        async with pool.acquire() as conn:
            plan = await conn.fetchrow(
                """select p.max_video_minutes, p.max_clips_per_video
                   from subscriptions s join plan_definitions p on p.code = s.plan_code
                   where s.user_id = $1 and s.status in ('trialing', 'active')
                   order by s.current_period_end desc nulls last, s.created_at desc limit 1""",
                user_id,
            )
            if plan is None:
                raise PipelineFailure("no_active_subscription", "check_plan", "No active plan.")
            if ctx.target_clip_count > int(plan["max_clips_per_video"]):
                raise PipelineFailure(
                    "clip_count_exceeded", "check_plan", "Clip count exceeds plan."
                )
            max_minutes = int(plan["max_video_minutes"])
            if job_row["campaign_id"]:
                campaign = await conn.fetchrow(
                    """select name, audience, niche, tone, goal, avoid_topics, example_hooks
                       from campaigns where id = $1 and user_id = $2""",
                    job_row["campaign_id"],
                    user_id,
                )
                if campaign is None:
                    raise PipelineFailure(
                        "campaign_not_found", "check_campaign", "No owned campaign."
                    )
                ctx.campaign = dict(campaign)
            await conn.execute("delete from clips where job_id = $1", job_id)
        primary, fallback = _provider_pair()
        ctx.primary_provider = primary.name
        analytics.fire_and_forget(
            analytics.track(
                pool,
                event_name="job_started",
                user_id=user_id,
                properties={
                    "job_id": job_id,
                    "target_clip_count": ctx.target_clip_count,
                    "primary_provider": ctx.primary_provider,
                },
            )
        )
        # Step 1 — validate
        async with pool.acquire() as conn:
            await _set_status(
                conn, job_id, token=token, status="downloading", current_step="validate_url"
            )
        await _validate_url(ctx.source_url)

        # Step 2 — download
        async with pool.acquire() as conn:
            await _set_status(
                conn, job_id, token=token, status="downloading", current_step="download"
            )
        try:
            ctx.source_path = await yt_dlp_download(ctx.source_url, workdir)
        except FFmpegError as exc:
            category = getattr(exc, "category", "unknown")
            log_ctx.warning(
                "pipeline.download_failed",
                category=category,
                stderr_tail=getattr(exc, "stderr_tail", "")[-2000:],
            )
            # error_code stays "download_failed" (the web maps it); the closed
            # category leads the message so an operator can act on it at once.
            message = str(exc)
            if not message.startswith("["):
                message = f"[{category}] {message}"
            raise PipelineFailure("download_failed", "download", message[:500]) from exc
        await _log_source_media(ctx.source_path, log_ctx=log_ctx)

        # Step 2b — audience heatmap (bonus, never blocking)
        ctx.audience_heatmap = AudienceHeatmap.from_points(
            await fetch_audience_heatmap(ctx.source_url, workdir)
        )
        if ctx.audience_heatmap is not None:
            log_ctx.info(
                "pipeline.audience_heatmap",
                points=len(ctx.audience_heatmap.points),
                peaks=[
                    {"start": round(p.start, 1), "value": round(p.value, 3)}
                    for p in ctx.audience_heatmap.peaks(3)
                ],
            )
        else:
            log_ctx.info("pipeline.audience_heatmap_absent")

        # Step 2c — spoken language hint for the ASR (bonus, never blocking)
        ctx.source_language = await fetch_source_language(ctx.source_url, workdir)
        log_ctx.info("pipeline.source_language", language=ctx.source_language)

        # Step 3 — probe
        async with pool.acquire() as conn:
            await _set_status(conn, job_id, token=token, status="downloading", current_step="probe")
        try:
            dur = await probe_duration_seconds(ctx.source_path)
        except FFmpegError as exc:
            raise PipelineFailure("probe_failed", "probe", str(exc)) from exc

        # Reserve measured duration atomically before any paid analysis.
        minutes = billable_minutes(dur, max_minutes)
        ctx.duration_seconds = math.ceil(dur)
        async with pool.acquire() as conn:
            await reserve_credits(
                conn, job_id=job_id, user_id=user_id, token=token, minutes=minutes
            )

        # Storage retains delivered clips and manifests only. The workdir
        # (including the downloaded source) is removed in the finally block
        # below; a remote copy of the source is made only when it is kept.
        if settings.storage_backend != "local" and settings.keep_sources:
            try:
                ctx.source_r2_key = f"sources/{user_id}/{job_id}/{token}.mp4"
                ctx.storage_bytes += await asyncio.to_thread(
                    upload_file, ctx.source_path, ctx.source_r2_key
                )
            except Exception as exc:
                log_ctx.warning("pipeline.source_upload_failed", err=str(exc))
                ctx.source_r2_key = None

        async with pool.acquire() as conn:
            await conn.execute(
                """update jobs set source_r2_key = $1, duration_seconds = $2
                   where id = $3 and worker_id = $4 and status = 'downloading'""",
                ctx.source_r2_key,
                ctx.duration_seconds,
                job_id,
                token,
            )

        # Step 7 — transcribe
        async with pool.acquire() as conn:
            await _set_status(
                conn, job_id, token=token, status="transcribing", current_step="transcribe"
            )
        ctx.transcript = await transcribe(
            ctx.source_path, trace_ctx=ctx, language=ctx.source_language
        )
        ctx.transcription_cost_cents = (
            0 if ctx.transcript.asr_backend == "mlx_whisper"
            else round(minutes * settings.cost_transcribe_cents_per_min)
        )
        source_digest = await asyncio.to_thread(file_sha256, ctx.source_path)
        await checkpoint_job(
            ctx,
            "transcript",
            {"source_sha256": source_digest, "transcript": asdict(ctx.transcript)},
        )

        # Step 8-16 — select moments, then render + captions + upload + save.
        render_start = time.monotonic()
        planned = None
        mode = settings.selection_method
        run_method = {"editorial": _run_editorial, "montage": _run_montage}.get(mode)
        if run_method is not None:
            planned = await run_method(
                pool=pool, ctx=ctx, primary=primary, fallback=fallback,
                source_duration=dur, source_digest=source_digest, log_ctx=log_ctx,
            )
        if planned is not None:
            clips_saved, render_outcomes = planned
        else:
            # Step 8-12 — select arcs (story or simple)
            async with pool.acquire() as conn:
                await _set_status(
                    conn, job_id, token=token, status="analyzing", current_step="select_arcs"
                )
            story_mode = is_long_video(
                ctx.duration_seconds, settings.story_pipeline_threshold_seconds
            )
            mode = "story" if story_mode else "simple"
            if story_mode:
                arcs = await _run_story_path(
                    ctx=ctx, primary=primary, fallback=fallback, pool=pool
                )
            else:
                arcs = await _run_simple_path(
                    ctx=ctx, primary=primary, fallback=fallback, pool=pool
                )

            if not arcs:
                raise PipelineFailure(
                    "no_clips_selected", "select_arcs", "No usable arc passed verification."
                )

            # Step 13-14 — deep vision on top arcs (cap)
            async with pool.acquire() as conn:
                await _set_status(
                    conn, job_id, token=token, status="analyzing", current_step="deep_vision"
                )
            # Diversity BEFORE the cap: deep vision is the expensive call, so it is
            # never spent on an arc that is a rerun of a better one. Ranking also
            # weighs the campaign fit, not retention alone.
            top_for_vision, preselect_dropped = preselect_arcs_for_vision(
                arcs, TOP_ARCS_FOR_DEEP_VISION
            )
            for record in preselect_dropped:
                log_ctx.info("pipeline.vision_preselect_drop", **record)
            log_ctx.info(
                "pipeline.vision_preselect",
                arcs=len(arcs),
                kept=len(top_for_vision),
                dropped=len(preselect_dropped),
                cap=TOP_ARCS_FOR_DEEP_VISION,
            )
            candidates: list[MontageCandidate] = []
            for idx, arc in enumerate(top_for_vision):
                try:
                    _, (per_seg, frames, tokens) = await _call_with_fallback(
                        primary,
                        fallback,
                        settings.primary_vision_deep_model,
                        settings.fallback_vision_model,
                        lambda p, m, arc=arc, idx=idx: deep_vision_for_arc(
                            provider=p,
                            model=m,
                            source_path=ctx.source_path or "",
                            arc=arc,
                            workdir=workdir,
                            arc_idx=idx,
                        ),
                        label="deep_vision",
                        ctx=ctx, stage="vision_deep",
                    )
                except ProviderError:
                    per_seg, frames, tokens = [], 0, 0
                ctx.vision_frames_count += frames
                ctx.analysis_tokens += tokens
                ctx.deep_vision_cost_cents += round(
                    frames * settings.cost_vision_deep_cents_per_frame
                )
                candidate = score_arc(
                    arc=arc,
                    per_segment_vision=per_seg,
                    campaign=ctx.campaign,
                    opening_text=_spoken_opening_text(ctx, arc),
                    audience_heatmap=ctx.audience_heatmap,
                )
                candidate.vision_per_segment = per_seg
                candidates.append(candidate)

            # Pick top N
            # Keep the bounded, diverse reserve. A rejected first render must not
            # prevent an already-scored valid candidate from filling the batch.
            ctx.montage_candidates = rank_and_pick(candidates, len(candidates))
            await checkpoint_job(
                ctx,
                "selection",
                {
                    "source_sha256": source_digest,
                    "candidates": [asdict(candidate) for candidate in ctx.montage_candidates],
                    "video_map": json.loads(_video_map_json(ctx)) if ctx.video_map else None,
                },
            )
            multi_count = sum(1 for c in ctx.montage_candidates if len(c.segments) > 1)
            log_ctx.info(
                "pipeline.montage_mix",
                multi=multi_count,
                single=len(ctx.montage_candidates) - multi_count,
                total=len(ctx.montage_candidates),
            )

            # What the real audience says about what the model picked. Logged per
            # retained clip so the two can be compared run after run — the model
            # proposes, the people who already watched this video arbitrate.
            if ctx.audience_heatmap is not None:
                for rank, cand in enumerate(ctx.montage_candidates):
                    log_ctx.info(
                        "pipeline.audience_pick",
                        rank=rank,
                        title=(cand.title or "")[:80],
                        audience_percentile=cand.score_breakdown.get("audience"),
                        score_total=cand.score_total,
                        window=[[round(s.start, 1), round(s.end, 1)] for s in cand.segments],
                    )

            # Step 15-16 — render + captions + upload + save
            async with pool.acquire() as conn:
                await _set_status(
                    conn, job_id, token=token, status="rendering", current_step="render"
                )

            clips_saved = 0
            render_outcomes = []
            for candidate_idx, cand in enumerate(ctx.montage_candidates):
                if clips_saved >= ctx.target_clip_count:
                    break
                outcome = await _render_and_save(
                    pool=pool, ctx=ctx, cand=cand, candidate_idx=candidate_idx,
                    clip_idx=clips_saved, source_duration=dur, source_digest=source_digest,
                    log_ctx=log_ctx,
                )
                render_outcomes.append(outcome)
                if outcome["status"] == "delivered":
                    clips_saved += 1

        ctx.render_seconds = int(time.monotonic() - render_start)
        await checkpoint_job(
            ctx,
            "render_outcomes",
            {
                "source_sha256": source_digest,
                "requested_clips": ctx.target_clip_count,
                "delivered_clips": clips_saved,
                "outcomes": render_outcomes,
            },
        )
        if clips_saved == 0:
            raise PipelineFailure(
                "render_qc_failed",
                "render_qc",
                "No rendered clip passed quality control.",
            )

        # Step 17 — finalize
        async with pool.acquire() as conn:
            async with conn.transaction():
                final_debit = await confirm_reservation(
                    conn,
                    job_id=job_id,
                    user_id=user_id,
                    minutes=minutes,
                    token=token,
                )
                total_cost_cents = (
                    (ctx.transcription_cost_cents or 0)
                    + (ctx.video_map_cost_cents or 0)
                    + (ctx.deep_vision_cost_cents or 0)
                    + round((ctx.analysis_tokens / 1000.0) * settings.cost_text_cents_per_1k_tokens)
                )
                await conn.execute(
                    """
                    update jobs
                       set status = 'completed',
                           current_step = 'completed',
                           credits_charged = $1,
                           transcription_cost_cents = $2,
                           video_map_cost_cents = $3,
                           deep_vision_cost_cents = $4,
                           analysis_tokens = $5,
                           vision_frames_count = $6,
                           render_seconds = $7,
                           storage_bytes = $8,
                           total_cost_estimate_cents = $9,
                           primary_provider = $10,
                           fallback_used = $11,
                           video_map = $12::jsonb,
                           finished_at = now(),
                           updated_at = now()
                     where id = $13 and worker_id = $14 and status = 'rendering'
                    """,
                    int(final_debit),
                    int(ctx.transcription_cost_cents or 0),
                    int(ctx.video_map_cost_cents or 0),
                    int(ctx.deep_vision_cost_cents or 0),
                    int(ctx.analysis_tokens or 0),
                    int(ctx.vision_frames_count or 0),
                    int(ctx.render_seconds or 0),
                    int(ctx.storage_bytes or 0),
                    int(total_cost_cents),
                    ctx.primary_provider,
                    ctx.fallback_used,
                    _video_map_json(ctx),
                    job_id,
                    token,
                )
        log_ctx.info(
            "pipeline.completed",
            clips=clips_saved,
            mode=mode,
            cost_cents=int(total_cost_cents),
        )
        analytics.fire_and_forget(
            analytics.track(
                pool,
                event_name="job_completed",
                user_id=user_id,
                properties={
                    "job_id": job_id,
                    "clips": int(clips_saved),
                    "mode": mode,
                    "duration_seconds": ctx.duration_seconds,
                    "cost_cents": int(total_cost_cents),
                    "credits_charged": int(final_debit),
                    "fallback_used": bool(ctx.fallback_used),
                    "primary_provider": ctx.primary_provider,
                },
            )
        )

    except asyncio.CancelledError:
        await asyncio.shield(
            _mark_failed(
                pool,
                job_id=job_id,
                user_id=user_id,
                token=token,
                code="worker_interrupted",
                step="interrupted",
                message="Worker attempt was canceled.",
            )
        )
        raise
    except (PipelineFailure, JobStateError) as exc:
        log_ctx.error("pipeline.failed", step=exc.step, code=exc.code, err=exc.message)
        await _mark_failed(
            pool,
            job_id=job_id,
            user_id=user_id,
            code=exc.code,
            step=exc.step,
            message=exc.message,
            token=token,
        )
        analytics.fire_and_forget(
            analytics.track(
                pool,
                event_name="job_failed",
                user_id=user_id,
                properties={"job_id": job_id, "code": exc.code, "step": exc.step},
            )
        )
    except Exception as exc:
        log_ctx.exception("pipeline.crashed", err=str(exc))
        await _mark_failed(
            pool,
            job_id=job_id,
            user_id=user_id,
            code="internal_error",
            step="unknown",
            message=str(exc)[:500],
            token=token,
        )
        analytics.fire_and_forget(
            analytics.track(
                pool,
                event_name="job_failed",
                user_id=user_id,
                properties={"job_id": job_id, "code": "internal_error", "step": "unknown"},
            )
        )
    finally:
        await checkpoint_job(ctx, "model_trace", {})
        # Terminal state reached (delivered, failed or canceled): drop the
        # working files, the downloaded source included, unless KEEP_SOURCES.
        finalize_attempt_files(
            workdir,
            job_id=job_id,
            token=token,
            keep_sources=settings.keep_sources,
            kept_root=kept_sources_root(
                worker_tmp_dir=settings.worker_tmp_dir,
                kept_sources_dir=settings.kept_sources_dir,
            ),
        )


async def _render_and_save(
    *,
    pool: asyncpg.Pool,
    ctx: JobContext,
    cand: MontageCandidate,
    candidate_idx: int,
    clip_idx: int,
    source_duration: float,
    source_digest: str,
    log_ctx,
    extra_manifest: dict | None = None,
    clip_fields: dict | None = None,
    expected_bounds: list[tuple[int, int]] | None = None,
    hook_overlay: str | None = None,
    joints: list[str] | None = None,
    min_segment_seconds: float = MIN_SEGMENT_SECONDS,
) -> dict:
    """Render one candidate and, if it passes every gate, save it as clip
    ``clip_idx``. Returns the render outcome ("delivered" or "rejected").

    Shared by every selection method: framing, leads, joints, captions, render,
    QC, judge and persistence are the same for all.
    ``expected_bounds`` (editorial, montage) are the inclusive word ranges the
    compiled edit must keep exactly; any drift rejects the candidate.
    ``hook_overlay``, ``joints`` and ``min_segment_seconds`` (montage) burn a
    written hook, fix the joint of every cut and allow short beats.
    """
    workdir = ctx.workdir
    out_clip = os.path.join(workdir, f"clip_{candidate_idx}.mp4")
    try:
        guarded: set[int] = set()
        if not await _guard_black_open(
            ctx=ctx, cand=cand, candidate_idx=candidate_idx, log_ctx=log_ctx,
            guarded=guarded,
        ):
            raise ClipRejected("unsafe_black_opening")
        framings = _framing_for_candidate(
            ctx, cand, candidate_idx=candidate_idx, log_ctx=log_ctx
        )
        transitions = joints if joints is not None else _transitions_for_candidate(
            cand, candidate_idx=candidate_idx, log_ctx=log_ctx
        )
        leads = await decide_leads(
            source=ctx.source_path or "",
            transcript=ctx.transcript,
            segments=cand.segments,
            guarded_segments=frozenset(guarded),
            workdir=workdir,
        )
        for seg_idx, lead in enumerate(leads):
            log_ctx.info(
                "pipeline.lead", candidate_idx=candidate_idx, seg_idx=seg_idx,
                **asdict(lead),
            )
        prepared = prepare_candidate_edit(
            cand,
            ctx.transcript,
            source_duration_seconds=source_duration,
            framings=framings,
            leads=leads,
            transitions=transitions,
            source_captioned=_source_captioned_segments(cand),
            min_segment_seconds=min_segment_seconds,
        )
        if expected_bounds is not None and [
            (shot.from_word_id, shot.to_word_id) for shot in prepared.edl.shots
        ] != expected_bounds:
            raise ClipRejected("editorial_bounds_mismatch")
        delivered = await render_prepared_candidate(
            prepared=prepared,
            source=ctx.source_path or "",
            transcript=ctx.transcript,
            out_path=out_clip,
            source_sha256=source_digest,
            extra_manifest={"leads": [asdict(lead) for lead in leads], **(extra_manifest or {})},
            hook_text=hook_overlay,
            hook_seconds=montage_planner.HOOK_SECONDS,
        )
    except (ClipRejected, FFmpegError) as exc:
        log_ctx.warning(
            "pipeline.candidate_rejected", candidate_idx=candidate_idx, reason=str(exc)
        )
        return {
            "candidate_index": candidate_idx,
            "status": "rejected",
            "reason": str(exc),
            "title": cand.title,
        }
    rendered_dur = delivered.rendered_duration_seconds
    verdict = await _advisory_clip_verdict(out_clip, log_ctx=log_ctx, ctx=ctx)
    if verdict is not None:
        ctx.analysis_tokens += int(verdict.get("tokens_in", 0)) + int(
            verdict.get("tokens_out", 0)
        )
    # Observation only: recorded with the clip, never a delivery gate.
    _amend_manifest(
        delivered.manifest_path,
        {"clip_judge": verdict if verdict is not None else {"status": "disabled"}},
    )

    clip_key = f"clips/{ctx.user_id}/{ctx.job_id}/{ctx.run_token}/{clip_idx}.mp4"
    bytes_uploaded = await asyncio.to_thread(upload_file, out_clip, clip_key)
    manifest_key = clip_key.removesuffix(".mp4") + ".manifest.json"
    ctx.storage_bytes += await asyncio.to_thread(
        upload_file, delivered.manifest_path, manifest_key, "application/json"
    )
    ctx.storage_bytes += bytes_uploaded

    start_seconds, end_seconds = _edited_span_seconds(cand)
    fields = {**(clip_fields or {})}
    if verdict is not None:
        fields["judge"] = verdict

    async with pool.acquire() as conn:
        saved = await conn.fetchval(
            """
            insert into clips
              (job_id, user_id, idx, title, hook_text, rationale,
               visual_summary, transcript_excerpt,
               start_seconds, end_seconds, score_total, score_breakdown,
               segments, rendered_duration_seconds,
               r2_key, bytes, width, height)
            select
               $1, $2, $3, $4, $5, $6,
               $7, $8,
               $9, $10, $11, $12::jsonb,
               $13::jsonb, $14,
               $15, $16, 1080, 1920
            from jobs where id = $1 and worker_id = $17 and status = 'rendering'
            returning id
            """,
            ctx.job_id,
            ctx.user_id,
            clip_idx,
            cand.title,
            cand.hook,
            cand.rationale,
            cand.visual_summary,
            cand.transcript_excerpt,
            start_seconds,
            end_seconds,
            cand.score_total,
            json.dumps(cand.score_breakdown),
            _segments_to_jsonb(cand, clip_fields=fields or None),
            round(rendered_dur, 3),
            clip_key,
            bytes_uploaded,
            ctx.run_token,
        )
        if saved is None:
            raise JobStateError("job_ownership_lost", "Cannot publish a replaced attempt.")
    return {
        "candidate_index": candidate_idx,
        "status": "delivered",
        "clip_index": clip_idx,
        "manifest_key": manifest_key,
        "duration_seconds": rendered_dur,
        "judge": verdict,
    }


# =============================================================
# Editorial selection (SELECTION_METHOD=editorial, method B1)
# =============================================================

EDITORIAL_MAX_SELECTION_ROUNDS = 3  # one selection + at most two re-selections
EDITORIAL_CANDIDATES_PER_ROUND = 8  # SELECT_SYSTEM asks for 8 in round 1
EDITORIAL_MAX_RENDERS_PER_CLIP = 3  # renders tried per requested clip
EDITORIAL_MAX_OVERLAP = 0.20  # method B: a candidate sharing more words repeats a kept clip
EDITORIAL_MIN_TERMINAL_SHARE = 0.20  # below this the transcript is unpunctuated


def _editorial_segments(
    transcript, bounds: list[tuple[int, int]], *, end_pause_ms: int | None = None
) -> list[MontageSegment]:
    """Windows on the ASR word clock: a small pre-roll (the lead rules refine
    it), a post-roll of min(250 ms, half the gap), never into a neighbour.
    With a measured pause after the final word, the cut moves 60 ms into it
    (still capped at 250 ms and before the next word)."""
    words = transcript.words
    segments = []
    for index, (first, last) in enumerate(bounds):
        previous_end = words[first - 1].end if first > 0 else 0.0
        next_start = words[last + 1].start if last + 1 < len(words) else words[last].end + 0.5
        gap = next_start - words[last].end
        pre = max(0.0, min(0.12, words[first].start - previous_end))
        post = max(0.0, min(0.25, 0.5 * gap))
        if end_pause_ms is not None and index == len(bounds) - 1:
            post = max(post, min(0.25, (end_pause_ms + 60) / 1000, max(0.0, gap)))
        role = "single" if len(bounds) == 1 else (
            "setup" if index == 0 else "payoff" if index == len(bounds) - 1 else "transition"
        )
        segments.append(MontageSegment(
            role=role,
            start=round(words[first].start - pre, 3),
            end=round(words[last].end + post, 3),
            transcript_excerpt=" ".join(w.word for w in words[first:last + 1]),
        ))
    return segments


def _editorial_excerpt(transcript, bounds: list[tuple[int, int]]) -> str:
    return " … ".join(
        " ".join(w.word for w in transcript.words[a:b + 1]) for a, b in bounds
    )


def _editorial_record(candidate) -> dict:
    """What is kept with each clip (segments jsonb and manifest)."""
    return {
        "method": "editorial_v1",
        "round": candidate.round,
        "candidate_id": candidate.candidate_id,
        "phrase_spans": [list(span) for span in candidate.spans],
        "proposed_phrase_spans": [list(span) for span in candidate.raw_spans],
        "repairs": candidate.repairs,
        "audit": candidate.audit,
        "editorial_score": candidate.editorial_score,
        "opening_complete": candidate.opening_complete,
        "payoff_complete": candidate.payoff_complete,
    }


async def _speech_after_a_cut(
    ctx: JobContext, bounds: list[tuple[int, int]], *, log_ctx
) -> int | None:
    """The first segment whose cut is followed by speech the ASR missed."""
    words = ctx.transcript.words
    for index, (_first, last) in enumerate(bounds):
        if last + 1 >= len(words):
            continue
        if words[last + 1].start - words[last].end <= HOLE_GAP_SECONDS:
            continue
        speaking, detail = await speech_continues_after(
            ctx.source_path or "", last_word_start=words[last].start,
            last_word_end=words[last].end, workdir=ctx.workdir,
        )
        log_ctx.info("editorial.transcript_hole", segment=index, speaking=speaking,
                     detail=detail)
        if speaking:
            return index
    return None


async def _guard_transcript_holes(ctx: JobContext, candidate, phrases, *, log_ctx):
    """Shorten (last segment) or reject a candidate whose cut is followed by
    speech the ASR did not transcribe. Returns the candidate or raises."""
    for _attempt in range(2):
        hole = await _speech_after_a_cut(ctx, candidate.bounds, log_ctx=log_ctx)
        if hole is None:
            return candidate
        if hole != len(candidate.bounds) - 1:
            raise EditorialRejection("untranscribed_speech_after_segment")
        shorter = shorten_last_segment(candidate.spans, phrases, ctx.transcript)
        if shorter is None:
            raise EditorialRejection("untranscribed_speech_after_end")
        candidate.repairs.append({
            "action": "shortened_before_transcript_hole", "segment": hole,
            "before": list(candidate.spans[-1]), "after": list(shorter[-1]),
            "reason": "untranscribed_speech_after_end",
        })
        candidate.spans = shorter
        candidate.bounds = word_bounds(shorter, phrases)
        candidate.duration_seconds = total_seconds(shorter, phrases)
        candidate.excerpt = _editorial_excerpt(ctx.transcript, candidate.bounds)
    raise EditorialRejection("untranscribed_speech_after_end")


async def _settle_end_on_a_pause(ctx: JobContext, candidate, phrases, *, log_ctx):
    """Prefer an ending the speaker lets breathe.

    If the final sentence end runs straight into more speech (no >= 100 ms
    pause, measured on the audio), try the next one or two clean terminal
    phrases, within 58 s and without crossing a turn-sized pause; keep the
    original end when none has a pause. Recorded as a repair either way.
    """
    words = ctx.transcript.words
    original = list(candidate.spans)
    spans = list(original)
    for step in range(3):
        last_word = words[phrases[spans[-1][1]].to_word]
        pause_ms, detail = await pause_after_word(
            ctx.source_path or "", word_start=last_word.start, word_end=last_word.end,
            workdir=ctx.workdir,
        )
        if detail.startswith("audio_unreadable"):
            log_ctx.warning("editorial.end_pause_unreadable", detail=detail)
            return candidate
        if pause_ms is not None:
            if step:
                candidate.repairs.append({
                    "action": "extended_to_a_pause", "segment": len(spans) - 1,
                    "before": list(original[-1]), "after": list(spans[-1]),
                    "reason": "speech_goes_on_after_end",
                })
                candidate.spans = spans
                candidate.bounds = word_bounds(spans, phrases)
                candidate.duration_seconds = total_seconds(spans, phrases)
                candidate.excerpt = _editorial_excerpt(ctx.transcript, candidate.bounds)
            candidate.end_pause_ms = pause_ms
            log_ctx.info("editorial.end_pause", steps=step, pause_ms=pause_ms)
            return candidate
        extended = next_clean_ending(spans, phrases, ctx.transcript)
        if extended is None:
            break
        spans = extended
    candidate.repairs.append({
        "action": "kept_without_pause", "segment": len(original) - 1,
        "before": list(original[-1]), "after": list(original[-1]),
        "reason": "no_pause_within_two_sentences",
    })
    log_ctx.info("editorial.end_pause", steps=None, pause_ms=None)
    return candidate


async def _editorial_montage_candidate(
    ctx: JobContext, candidate, *, primary, fallback, arc_idx: int,
    arc_type: ArcType = "continuous",
) -> MontageCandidate:
    """Turn an editorial candidate or a storyboard into the shared render
    contract, with deep vision for framing and joints (the same per-segment
    vision as legacy)."""
    settings = get_settings()
    hook = " ".join((candidate.hook or "").split()) or None
    segments = _editorial_segments(
        ctx.transcript, candidate.bounds, end_pause_ms=candidate.end_pause_ms
    )
    arc = StoryArc(
        title=candidate.title or "Clip",
        arc_type=arc_type,
        segments=[
            ArcSegmentSpec(s.role, s.start, s.end, s.transcript_excerpt) for s in segments
        ],
        viral_reason=candidate.rationale,
        estimated_retention=candidate.audit_score,
        continuity_risk="low",
        suggested_hook=hook,
        opening_words=" ".join(
            w.word for w in ctx.transcript.words[candidate.bounds[0][0]:candidate.bounds[0][0] + 8]
        ),
    )
    try:
        _, (per_seg, frames, tokens) = await _call_with_fallback(
            primary, fallback, settings.primary_vision_deep_model,
            settings.fallback_vision_model,
            lambda p, m: deep_vision_for_arc(
                provider=p, model=m, source_path=ctx.source_path or "", arc=arc,
                workdir=ctx.workdir, arc_idx=arc_idx,
            ),
            label="deep_vision", ctx=ctx, stage="vision_deep",
        )
    except ProviderError:
        per_seg, frames, tokens = [], 0, 0
    ctx.vision_frames_count += frames
    ctx.analysis_tokens += tokens
    ctx.deep_vision_cost_cents += round(frames * settings.cost_vision_deep_cents_per_frame)
    hook_score = candidate.audit.get("hook_score")
    return MontageCandidate(
        title=candidate.title or None,
        hook=hook,
        segments=segments,
        rationale=candidate.rationale or None,
        score_total=candidate.audit_score,
        score_breakdown={
            "editorial_audit": candidate.audit_score,
            **({"hook": hook_score * 25} if type(hook_score) is int else {}),
        },
        transcript_excerpt=candidate.excerpt,
        arc_type=arc_type,
        arc=arc,
        vision_per_segment=per_seg,
    )


def _editorial_round_failed(report: dict, round_no: int, stage: str, exc, *, log_ctx) -> bool:
    """A failed re-selection round ends the rounds and keeps what was delivered
    (True); a failed first round has nothing to keep (False: the job fails)."""
    log_ctx.warning("editorial.round_failed", round=round_no, stage=stage,
                    kind=getattr(exc, "kind", type(exc).__name__))
    report["rounds"].append({"round": round_no, "failed": f"{stage}:{getattr(exc, 'kind', '')}"})
    return round_no > 1


async def _run_editorial(
    *,
    pool: asyncpg.Pool,
    ctx: JobContext,
    primary: LLMProvider,
    fallback: LLMProvider | None,
    source_duration: float,
    source_digest: str,
    log_ctx,
) -> tuple[int, list[dict]] | None:
    """Select, audit, render and save clips with the editorial method.

    Returns (clips_saved, render_outcomes), or None when the transcript has too
    little terminal punctuation for phrase IDs to mean anything (the caller
    then runs the legacy selection and the report says so).
    """
    settings = get_settings()
    transcript = ctx.transcript
    marks = punctuation_marks(transcript)
    phrases = build_phrases(transcript, marks)
    stats = phrase_stats(phrases, marks, len(transcript.words))
    report: dict = {"method": "editorial_v1", "phrases": asdict(stats), "rounds": []}
    ctx.editorial_report = report
    log_ctx.info("editorial.phrases", **asdict(stats),
                 terminal_share=round(stats.terminal_share, 3))
    if not stats.terminal_phrases or stats.terminal_share < EDITORIAL_MIN_TERMINAL_SHARE:
        log_ctx.warning("editorial.unpunctuated_transcript",
                        terminal_share=round(stats.terminal_share, 3))
        report["fallback"] = "legacy:unpunctuated_transcript"
        return None
    brief = campaign_brief(ctx.campaign)
    lines = phrase_lines(phrases)
    language = transcript.language or ctx.source_language
    kept: list[EditorialCandidate] = []
    rejections: list[dict] = []
    outcomes: list[dict] = []
    clips_saved = renders = 0
    max_renders = ctx.target_clip_count * EDITORIAL_MAX_RENDERS_PER_CLIP

    for round_no in range(1, EDITORIAL_MAX_SELECTION_ROUNDS + 1):
        async with pool.acquire() as conn:
            await _set_status(conn, ctx.job_id, token=ctx.run_token, status="analyzing",
                              current_step="editorial_select")
        missing = ctx.target_clip_count - clips_saved
        feedback = "" if round_no == 1 else round_feedback(
            kept=kept, rejections=rejections,
            wanted=min(EDITORIAL_CANDIDATES_PER_ROUND, max(2, 2 * missing)),
        )
        try:
            used, selection = await _call_with_fallback(
                primary, fallback, settings.primary_text_model, settings.fallback_text_model,
                lambda p, m, feedback=feedback: call_selection(
                    p, m, brief=brief, feedback=feedback, phrase_lines=lines,
                    language=language,
                ),
                label="editorial_select", ctx=ctx, stage="text",
            )
        except ProviderError as exc:
            if not _editorial_round_failed(report, round_no, "select", exc, log_ctx=log_ctx):
                raise PipelineFailure(
                    "editorial_selection_failed", "editorial_select", f"{exc.kind}: {exc}"[:300]
                ) from exc
            break
        if used.name != primary.name:
            ctx.fallback_used = True
        ctx.analysis_tokens += selection.tokens_total
        raw_candidates = parse_selection(selection.payload)
        round_report = {"round": round_no, "proposed": len(raw_candidates), "invalid": {},
                        "repaired": 0, "approved": 0, "rendered": 0, "delivered": 0,
                        "skipped": {}, "render_rejected": {}}
        if not raw_candidates and round_no > 1:
            # The selector says nothing else is as strong: another round
            # would only pay for the same answer.
            report["rounds"].append(round_report)
            log_ctx.info("editorial.round", **round_report)
            break
        candidates: list[EditorialCandidate] = []
        for cid, raw in enumerate(raw_candidates):
            raw_segments = raw.get("segments")
            try:
                repaired = repair_candidate(raw_segments, phrases, transcript)
            except EditorialRejection as exc:
                round_report["invalid"][exc.reason] = round_report["invalid"].get(exc.reason, 0) + 1
                rejections.append({"title": str(raw.get("title") or "")[:80],
                                   "segments": raw_segments if isinstance(raw_segments, list)
                                   else None, "reason": exc.reason})
                continue
            bounds = word_bounds(repaired.spans, phrases)
            candidate = EditorialCandidate(
                round=round_no, candidate_id=cid, **candidate_fields(raw),
                raw_spans=[(s["from_phrase"], s["to_phrase"]) for s in raw_segments],
                spans=repaired.spans, bounds=bounds,
                duration_seconds=total_seconds(repaired.spans, phrases),
                excerpt=_editorial_excerpt(transcript, bounds),
                repairs=[asdict(note) for note in repaired.notes],
            )
            round_report["repaired"] += bool(repaired.notes)
            candidates.append(candidate)
        if candidates:
            async with pool.acquire() as conn:
                await _set_status(conn, ctx.job_id, token=ctx.run_token, status="analyzing",
                                  current_step="editorial_audit")
            try:
                used, audit = await _call_with_fallback(
                    primary, fallback, settings.primary_text_model, settings.fallback_text_model,
                    lambda p, m, candidates=candidates: call_audit(
                        p, m, brief=brief, candidates=candidates
                    ),
                    label="editorial_audit", ctx=ctx, stage="text",
                )
            except ProviderError as exc:
                if not _editorial_round_failed(report, round_no, "audit", exc, log_ctx=log_ctx):
                    raise PipelineFailure(
                        "editorial_audit_failed", "editorial_audit", f"{exc.kind}: {exc}"[:300]
                    ) from exc
                break
            ctx.analysis_tokens += audit.tokens_total
            reviews = parse_audit(audit.payload, [c.candidate_id for c in candidates])
            for candidate in candidates:
                candidate.audit = reviews[candidate.candidate_id]
        ranked = sorted(candidates, key=lambda c: (c.approved, c.audit_score), reverse=True)
        round_report["approved"] = sum(c.approved for c in ranked)

        async with pool.acquire() as conn:
            await _set_status(conn, ctx.job_id, token=ctx.run_token, status="rendering",
                              current_step="render")
        for candidate in ranked:
            if clips_saved >= ctx.target_clip_count or renders >= max_renders:
                break
            skip = None
            if not candidate.approved:
                skip = "audit_rejected"
            elif any(word_overlap(candidate.bounds, k.bounds) > EDITORIAL_MAX_OVERLAP
                     for k in kept):
                skip = "repeats_a_kept_clip"
            if skip is None:
                try:
                    candidate = await _guard_transcript_holes(
                        ctx, candidate, phrases, log_ctx=log_ctx
                    )
                except EditorialRejection as exc:
                    skip = exc.reason
            if skip is None:
                candidate = await _settle_end_on_a_pause(ctx, candidate, phrases, log_ctx=log_ctx)
                if any(word_overlap(candidate.bounds, k.bounds) > EDITORIAL_MAX_OVERLAP
                       for k in kept):
                    skip = "repeats_a_kept_clip"
            if skip is not None:
                round_report["skipped"][skip] = round_report["skipped"].get(skip, 0) + 1
                rejections.append({
                    "title": candidate.title[:80],
                    "segments": [{"from_phrase": a, "to_phrase": b} for a, b in candidate.spans],
                    "reason": skip, "audit_reasons": candidate.audit.get("reasons", []),
                })
                continue
            renders += 1
            round_report["rendered"] += 1
            montage = await _editorial_montage_candidate(
                ctx, candidate, primary=primary, fallback=fallback, arc_idx=renders,
            )
            record = _editorial_record(candidate)
            outcome = await _render_and_save(
                pool=pool, ctx=ctx, cand=montage, candidate_idx=renders - 1,
                clip_idx=clips_saved, source_duration=source_duration,
                source_digest=source_digest, log_ctx=log_ctx,
                extra_manifest={"editorial": record}, clip_fields={"editorial": record},
                expected_bounds=candidate.bounds,
            )
            outcome["editorial"] = {"round": round_no, "candidate_id": candidate.candidate_id}
            outcomes.append(outcome)
            if outcome["status"] == "delivered":
                clips_saved += 1
                round_report["delivered"] += 1
                kept.append(candidate)
            else:
                reason = outcome["reason"].split(":", 1)[0]
                round_report["render_rejected"][reason] = (
                    round_report["render_rejected"].get(reason, 0) + 1
                )
                rejections.append({
                    "title": candidate.title[:80],
                    "segments": [{"from_phrase": a, "to_phrase": b} for a, b in candidate.spans],
                    "reason": f"render:{reason}",
                })
        report["rounds"].append(round_report)
        log_ctx.info("editorial.round", **round_report)
        if clips_saved >= ctx.target_clip_count or renders >= max_renders:
            break
    if clips_saved:
        # A round that failed after setting "analyzing" must not leave the job
        # there: the final update only completes a job in the render state
        # (found by the failed-round test: the job stayed "analyzing").
        async with pool.acquire() as conn:
            await _set_status(conn, ctx.job_id, token=ctx.run_token, status="rendering",
                              current_step="render")
    report.update(clips=clips_saved, renders=renders, rejections=rejections[-60:])
    await checkpoint_job(ctx, "editorial", {"source_sha256": source_digest, "report": report})
    return clips_saved, outcomes


# =============================================================
# Montage selection (SELECTION_METHOD=montage)
# =============================================================

MONTAGE_MAX_ROUNDS = 2
MONTAGE_SPARE_STORYBOARDS = 3  # planned beyond the clips asked for, then ranked
MONTAGE_MAX_STORYBOARDS = 10
MONTAGE_MAX_RENDERS_PER_CLIP = 2
# Two montages may share a setup line; more than this and they are one clip.
MONTAGE_MAX_OVERLAP = 0.35
# Compiled windows can lose a few frames to the lead rules, never a word.
MONTAGE_MIN_WINDOW_SECONDS = 1.0


def _montage_record(board: montage_planner.Storyboard) -> dict:
    """What is kept with each clip (segments jsonb and manifest)."""
    return {
        "method": montage_planner.METHOD,
        "round": board.round,
        "pattern": board.pattern,
        "beats": [
            {"role": role, "from": montage_planner.unit_label(first),
             "to": montage_planner.unit_label(last)}
            for role, (first, last) in zip(board.roles, board.spans, strict=True)
        ],
        "hook": board.hook,
        "hook_variants": board.hooks,
        "repairs": board.repairs,
        "audit": board.audit,
    }


async def _run_montage(
    *,
    pool: asyncpg.Pool,
    ctx: JobContext,
    primary: LLMProvider,
    fallback: LLMProvider | None,
    source_duration: float,
    source_digest: str,
    log_ctx,
) -> tuple[int, list[dict]] | None:
    """Plan, judge, render and save montages (pipeline/montage_planner.py).

    Returns (clips_saved, render_outcomes), or None when the transcript is too
    short to assemble anything (the caller then runs the legacy selection and
    the report says so). The report is checkpointed under "editorial", the
    selection funnel's stage, with its own ``method``.
    """
    settings = get_settings()
    transcript = ctx.transcript
    units = montage_planner.build_units(transcript)
    report: dict = {"method": montage_planner.METHOD, "units": len(units), "rounds": []}
    ctx.editorial_report = report
    log_ctx.info("montage.units", units=len(units), words=len(transcript.words))
    if len(units) < montage_planner.MIN_UNITS:
        report["fallback"] = "legacy:too_few_units"
        return None
    brief = campaign_brief(ctx.campaign)
    language = transcript.language or ctx.source_language
    planner_model = settings.montage_planner_model or settings.primary_text_model
    judge_model = settings.montage_judge_model or settings.primary_text_model
    kept: list[montage_planner.Storyboard] = []
    rejected: list[dict] = []
    outcomes: list[dict] = []
    clips_saved = renders = 0
    max_renders = ctx.target_clip_count * MONTAGE_MAX_RENDERS_PER_CLIP

    def reject(title: str, reason: str) -> None:
        round_report["rejected"][reason] = round_report["rejected"].get(reason, 0) + 1
        rejected.append({"title": title[:80], "reason": reason})

    for round_no in range(1, MONTAGE_MAX_ROUNDS + 1):
        round_report: dict = {"round": round_no, "proposed": 0, "rejected": {},
                              "rendered": 0, "delivered": 0}
        wanted = min(MONTAGE_MAX_STORYBOARDS,
                     ctx.target_clip_count - clips_saved + MONTAGE_SPARE_STORYBOARDS)
        feedback = montage_planner.round_feedback(kept, rejected) if round_no > 1 else ""
        async with pool.acquire() as conn:
            await _set_status(conn, ctx.job_id, token=ctx.run_token, status="analyzing",
                              current_step="montage_plan")
        try:
            used, plan = await _call_with_fallback(
                primary, fallback, planner_model, settings.fallback_text_model,
                lambda p, m, wanted=wanted, feedback=feedback: montage_planner.call_planner(
                    p, m, brief=brief, wanted=wanted, feedback=feedback, units=units,
                    language=language,
                ),
                label="montage_plan", ctx=ctx, stage="text",
            )
        except ProviderError as exc:
            if not _editorial_round_failed(report, round_no, "plan", exc, log_ctx=log_ctx):
                raise PipelineFailure(
                    "montage_plan_failed", "montage_plan", f"{exc.kind}: {exc}"[:300]
                ) from exc
            break
        ctx.fallback_used = ctx.fallback_used or used.name != primary.name
        ctx.analysis_tokens += plan.tokens_total
        proposals = montage_planner.parse_storyboards(plan.payload)
        round_report["proposed"] = len(proposals)
        if not proposals and round_no > 1:
            # Nothing left as strong as what is kept: do not pay to ask again.
            report["rounds"].append(round_report)
            log_ctx.info("montage.round", **round_report)
            break
        boards: list[montage_planner.Storyboard] = []
        for raw in proposals:
            try:
                boards.append(montage_planner.validate_storyboard(
                    raw, units, round_no=round_no, candidate_id=len(boards)
                ))
            except montage_planner.StoryboardRejection as exc:
                reject(str(raw.get("title") or ""), exc.reason)
        if boards:
            async with pool.acquire() as conn:
                await _set_status(conn, ctx.job_id, token=ctx.run_token, status="analyzing",
                                  current_step="montage_judge")
            try:
                used, verdicts = await _call_with_fallback(
                    primary, fallback, judge_model, settings.fallback_text_model,
                    lambda p, m, boards=boards: montage_planner.call_judge(
                        p, m, brief=brief, boards=boards, units=units
                    ),
                    label="montage_judge", ctx=ctx, stage="text",
                )
            except ProviderError as exc:
                if not _editorial_round_failed(report, round_no, "judge", exc, log_ctx=log_ctx):
                    raise PipelineFailure(
                        "montage_judge_failed", "montage_judge", f"{exc.kind}: {exc}"[:300]
                    ) from exc
                break
            ctx.analysis_tokens += verdicts.tokens_total
            reviews = montage_planner.parse_reviews(
                verdicts.payload, [b.candidate_id for b in boards]
            )
            for board in boards:
                montage_planner.apply_review(board, reviews[board.candidate_id])
        async with pool.acquire() as conn:
            await _set_status(conn, ctx.job_id, token=ctx.run_token, status="rendering",
                              current_step="render")
        for board in sorted(boards, key=lambda b: (b.approved, b.audit_score), reverse=True):
            if clips_saved >= ctx.target_clip_count or renders >= max_renders:
                break
            if not board.approved:
                reject(board.title, "meaning_changed" if not board.audit["keeps_meaning"]
                       else "not_standalone")
                continue
            if any(word_overlap(board.bounds, k.bounds) > MONTAGE_MAX_OVERLAP for k in kept):
                reject(board.title, "repeats_a_kept_clip")
                continue
            if await _speech_after_a_cut(ctx, board.bounds, log_ctx=log_ctx) is not None:
                reject(board.title, "untranscribed_speech_after_a_cut")
                continue
            last = transcript.words[board.bounds[-1][1]]
            board.end_pause_ms, _ = await pause_after_word(
                ctx.source_path or "", word_start=last.start, word_end=last.end,
                workdir=ctx.workdir,
            )
            renders += 1
            round_report["rendered"] += 1
            candidate = await _editorial_montage_candidate(
                ctx, board, primary=primary, fallback=fallback, arc_idx=renders,
                arc_type="montage",
            )
            record = _montage_record(board)
            outcome = await _render_and_save(
                pool=pool, ctx=ctx, cand=candidate, candidate_idx=renders - 1,
                clip_idx=clips_saved, source_duration=source_duration,
                source_digest=source_digest, log_ctx=log_ctx,
                extra_manifest={"montage": record}, clip_fields={"montage": record},
                expected_bounds=board.bounds, hook_overlay=board.hook,
                # Beats of one story: a plain cut keeps the pace; a white dip
                # between every sentence would read as a slideshow.
                joints=["cut"] * (len(board.bounds) - 1),
                min_segment_seconds=MONTAGE_MIN_WINDOW_SECONDS,
            )
            outcome["montage"] = {"round": round_no, "pattern": board.pattern}
            outcomes.append(outcome)
            if outcome["status"] == "delivered":
                clips_saved += 1
                round_report["delivered"] += 1
                kept.append(board)
            else:
                reject(board.title, f"render:{outcome['reason'].split(':', 1)[0]}")
        report["rounds"].append(round_report)
        log_ctx.info("montage.round", **round_report)
        if clips_saved >= ctx.target_clip_count or renders >= max_renders:
            break
    if clips_saved:
        # As for the editorial rounds: a round that failed after setting
        # "analyzing" must not keep the final update from completing the job.
        async with pool.acquire() as conn:
            await _set_status(conn, ctx.job_id, token=ctx.run_token, status="rendering",
                              current_step="render")
    report.update(clips=clips_saved, renders=renders, rejections=rejected[-60:])
    await checkpoint_job(ctx, "editorial", {"source_sha256": source_digest, "report": report})
    return clips_saved, outcomes


# =============================================================
# Path implementations
# =============================================================


async def _run_story_path(
    *,
    ctx: JobContext,
    primary: LLMProvider,
    fallback: LLMProvider | None,
    pool: asyncpg.Pool,
) -> list[StoryArc]:
    settings = get_settings()
    assert ctx.transcript is not None and ctx.source_path is not None

    # 8. Video map
    async with pool.acquire() as conn:
        await _set_status(
            conn, ctx.job_id, token=ctx.run_token, status="analyzing", current_step="video_map"
        )
    used_provider, (video_map, frames_used, tokens) = await _call_with_fallback(
        primary,
        fallback,
        settings.vision_cheap_model,
        settings.fallback_vision_model,
        lambda p, m: build_video_map(
            provider=p,
            model=m,
            source_path=ctx.source_path or "",
            duration_seconds=ctx.duration_seconds or 0,
            transcript=ctx.transcript,
            workdir=os.path.join(ctx.workdir, "map_frames"),
        ),
        label="video_map",
        ctx=ctx, stage="vision_cheap",
    )
    ctx.video_map = video_map
    ctx.vision_frames_count += frames_used
    ctx.analysis_tokens += tokens
    ctx.video_map_cost_cents += round(frames_used * settings.cost_vision_cheap_cents_per_frame)
    if used_provider.name != primary.name:
        ctx.fallback_used = True

    # 9. Story arcs (text)
    async with pool.acquire() as conn:
        await _set_status(
            conn, ctx.job_id, token=ctx.run_token, status="analyzing", current_step="story_arcs"
        )
    lines = transcript_to_timestamped_lines(ctx.transcript)
    used_provider, (arcs, tokens2) = await _call_with_fallback(
        primary,
        fallback,
        settings.primary_text_model,
        settings.fallback_text_model,
        # duration + language are what make the prompt say "WRITTEN IN french"
        # instead of "(unknown …)" — the mechanism that got the titles back into
        # French. ctx has both; not passing them wasted it.
        lambda p, m: select_story_arcs(
            provider=p,
            model=m,
            transcript_lines=lines,
            video_map=video_map,
            campaign=ctx.campaign,
            target_clip_count=ctx.target_clip_count,
            duration_seconds=ctx.duration_seconds,
            language=ctx.transcript.language if ctx.transcript else None,
            # Enables the repair pass: an arc under the floor gets its end pushed
            # to the next sentence end instead of being dropped.
            transcript=ctx.transcript,
        ),
        label="story_arcs",
        ctx=ctx, stage="text",
    )
    ctx.analysis_tokens += tokens2
    if used_provider.name != primary.name:
        ctx.fallback_used = True

    # 9b. Anchor the declared windows on the words the model actually quoted.
    # Must run BEFORE verify: the verifier only asks whether the excerpt appears
    # somewhere in a padded window, so a window drifting several seconds off the
    # quoted line still scores 1.0 and goes to render as-is.
    async with pool.acquire() as conn:
        await _set_status(
            conn, ctx.job_id, token=ctx.run_token, status="analyzing", current_step="anchor_arcs"
        )
    arcs, anchor_report = anchor_arcs_to_transcript(arcs, ctx.transcript, strict=True)
    _log_anchor_report(anchor_report, label="")

    # 10. Verify (anti-hallucination)
    async with pool.acquire() as conn:
        await _set_status(
            conn, ctx.job_id, token=ctx.run_token, status="analyzing", current_step="verify_arcs"
        )
    kept, dropped = verify_arcs(ctx.transcript, arcs)
    log.info("pipeline.verify", kept=len(kept), dropped=dropped)
    async with pool.acquire() as conn:
        await _set_status(
            conn, ctx.job_id, token=ctx.run_token, status="analyzing", current_step="snap_segments"
        )
    snapped, snap_report = snap_arc_segments(
        kept,
        ctx.transcript.words,
        sentences=ctx.transcript.sentences,
        safe_padding=True,
        min_duration_seconds=MIN_SEGMENT_SECONDS,
        max_duration_seconds=MAX_SEGMENT_SECONDS,
    )
    log.info(
        "pipeline.snap_segments",
        arcs=snap_report.arcs_seen,
        segments=snap_report.segments_seen,
        changed=snap_report.segments_changed,
        failed=snap_report.segments_failed,
    )
    if snap_report.segments_failed:
        log.warning(
            "pipeline.snap_segments_failed",
            failed=snap_report.segments_failed,
            segments=snap_report.segments_seen,
            reasons=snap_report.failure_reasons,
        )
    final, duration_report = filter_arcs_by_duration(
        snapped,
        min_segment_seconds=MIN_SEGMENT_SECONDS,
        max_segment_seconds=MAX_SEGMENT_SECONDS,
        min_clip_seconds=MIN_CLIP_SECONDS,
        max_clip_seconds=MAX_CLIP_SECONDS,
    )
    log.info(
        "pipeline.final_duration_guard",
        seen=duration_report.arcs_seen,
        kept=duration_report.arcs_kept,
        dropped_segment=duration_report.arcs_dropped_segment_duration,
        dropped_clip=duration_report.arcs_dropped_clip_duration,
    )
    ctx.story_arcs = final
    return final


async def _run_simple_path(
    *,
    ctx: JobContext,
    primary: LLMProvider,
    fallback: LLMProvider | None,
    pool: asyncpg.Pool,
) -> list[StoryArc]:
    settings = get_settings()
    assert ctx.transcript is not None
    lines = transcript_to_timestamped_lines(ctx.transcript)
    used_provider, (arcs, tokens) = await _call_with_fallback(
        primary,
        fallback,
        settings.primary_text_model,
        settings.fallback_text_model,
        lambda p, m: select_simple_segments(
            provider=p,
            model=m,
            transcript_lines=lines,
            campaign=ctx.campaign,
            target_clip_count=ctx.target_clip_count,
        ),
        label="simple_segments",
        ctx=ctx, stage="text",
    )
    ctx.analysis_tokens += tokens
    if used_provider.name != primary.name:
        ctx.fallback_used = True

    # Anchor then verify (same path as story). Single-segment arcs carry a
    # transcript_excerpt too, so they drift the same way and are re-cut the same
    # way; they have no payoff_line, so the landing pass is simply a no-op.
    arcs, anchor_report = anchor_arcs_to_transcript(
        arcs,
        ctx.transcript,
        min_segment_seconds=MIN_SIMPLE_SEGMENT_SECONDS,
        max_segment_seconds=MAX_SIMPLE_SEGMENT_SECONDS,
        strict=True,
    )
    _log_anchor_report(anchor_report, label="_simple")

    kept, dropped = verify_arcs(ctx.transcript, arcs)
    log.info("pipeline.verify_simple", kept=len(kept), dropped=dropped)
    async with pool.acquire() as conn:
        await _set_status(
            conn, ctx.job_id, token=ctx.run_token, status="analyzing", current_step="snap_segments"
        )
    snapped, snap_report = snap_arc_segments(
        kept,
        ctx.transcript.words,
        sentences=ctx.transcript.sentences,
        safe_padding=True,
        min_duration_seconds=MIN_SIMPLE_SEGMENT_SECONDS,
        max_duration_seconds=MAX_SIMPLE_SEGMENT_SECONDS,
        end_extension_max_duration=MAX_SIMPLE_SEGMENT_SECONDS,
    )
    log.info(
        "pipeline.snap_segments_simple",
        arcs=snap_report.arcs_seen,
        segments=snap_report.segments_seen,
        changed=snap_report.segments_changed,
        failed=snap_report.segments_failed,
    )
    if snap_report.segments_failed:
        log.warning(
            "pipeline.snap_segments_simple_failed",
            failed=snap_report.segments_failed,
            segments=snap_report.segments_seen,
            reasons=snap_report.failure_reasons,
        )
    final, duration_report = filter_arcs_by_duration(
        snapped,
        min_segment_seconds=MIN_SIMPLE_SEGMENT_SECONDS,
        max_segment_seconds=MAX_SIMPLE_SEGMENT_SECONDS,
        min_clip_seconds=MIN_SIMPLE_SEGMENT_SECONDS,
        max_clip_seconds=MAX_SIMPLE_SEGMENT_SECONDS,
    )
    log.info(
        "pipeline.final_duration_guard_simple",
        seen=duration_report.arcs_seen,
        kept=duration_report.arcs_kept,
        dropped_segment=duration_report.arcs_dropped_segment_duration,
        dropped_clip=duration_report.arcs_dropped_clip_duration,
    )
    ctx.story_arcs = final
    return final


def _video_map_json(ctx: JobContext) -> str | None:
    if ctx.video_map is None:
        return None
    return json.dumps(
        {
            "summary": ctx.video_map.summary,
            "events": [
                {
                    "id": e.id,
                    "start": round(e.start, 2),
                    "end": round(e.end, 2),
                    "decor": e.decor,
                    "people": e.people,
                    "objects": e.objects,
                    "action": e.action,
                    "transcript_summary": e.transcript_summary,
                    "visual_importance": e.visual_importance,
                    "narrative_role": e.narrative_role,
                }
                for e in ctx.video_map.events
            ],
        }
    )
