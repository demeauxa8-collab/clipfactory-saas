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
    AudienceHeatmap,
    JobContext,
    MontageCandidate,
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
from .clip_judge import judge_clip, prepare_judge_input
from .clip_render import (
    ClipRejected,
    file_sha256,
    prepare_candidate_edit,
    render_prepared_candidate,
)
from .failures import (
    account_refused,
    connection_lost,
    download_timed_out,
    network_down,
    provider_unavailable,
    source_blocked,
)
from .ffmpeg import (
    FFmpegError,
    detect_black_open_for_segments,
    fetch_audience_heatmap,
    fetch_source_language,
    is_cut_off,
    probe_duration_seconds,
    probe_media,
    yt_dlp_download,
)
from .job_artifacts import checkpoint_job
from .job_state import (
    LEASE_RENEWAL_SECONDS,
    JobStateError,
    billable_minutes,
    claim_job,
    confirm_reservation,
    fail_job,
    renew_lease,
    reserve_credits,
    restart_job,
    trial_plan_limits,
)
from .model_trace import TracedProvider, initialize_trace
from .onset import decide_leads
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
    NoSpeechError,
    transcribe,
    transcript_to_timestamped_lines,
    words_in_window,
)
from .trial_preview import render_trial_preview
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
    """``message`` reaches the customer's browser: a plain sentence, never raw output."""

    def __init__(self, code: str, step: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.step = step
        self.message = message


class DamagedDownload(PipelineFailure):
    """The file is wrong, not the video: it is fetched again (see failures.source_blocked)."""

    category = "incomplete"

    def __init__(self) -> None:
        super().__init__("download_failed", "probe", "The video did not arrive whole.")


def _public_failure(exc: Exception) -> tuple[str, str, str]:
    """(error_code, failed_step, error_message) the customer may read; the log has the rest."""
    known = isinstance(exc, (PipelineFailure, JobStateError))
    step = exc.step if known else "unknown"
    if provider_unavailable(exc):
        return "provider_unavailable", step, "Our analysis service is unavailable."
    if network_down(exc):
        return "network_unavailable", step, "Our internet connection was interrupted."
    if source_blocked(exc):
        return "source_blocked", step, "The video could not be fetched from our side."
    if known:
        return exc.code, step, exc.message
    return "internal_error", step, "An unexpected error on our side stopped this video."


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


async def _hold_lease(pool: asyncpg.Pool, *, job_id: str, token: str) -> None:
    """Renew the attempt's lease until canceled, whatever the current stage takes."""
    while True:
        await asyncio.sleep(LEASE_RENEWAL_SECONDS)
        try:
            async with pool.acquire() as conn:
                await renew_lease(conn, job_id=job_id, token=token)
        except Exception as exc:
            # The lease outlasts several missed renewals; the next one may pass.
            log.warning(
                "pipeline.lease_renewal_failed", job_id=job_id, error_type=type(exc).__name__
            )


# An unpaid bill on our side never comes from the video: it waits this long in the
# queue, then fails with a clear sentence.
_ACCOUNT_REFUSED_PATIENCE_SECONDS = 3600.0


async def _end_attempt(
    pool: asyncpg.Pool,
    *,
    job_id: str,
    user_id: str,
    token: str,
    code: str,
    step: str,
    message: str,
    cause: Exception | None = None,
) -> bool:
    """True when the video went back to the queue because a new attempt can succeed.

    Otherwise it failed and was refunded. No ``cause`` means the worker was stopped.
    """
    attempt = {"job_id": job_id, "user_id": user_id, "token": token}
    patience = None
    restart = cause is None
    if cause is not None:
        restart = (
            provider_unavailable(cause)
            or network_down(cause)
            or connection_lost(cause)
            # A stalled download already took a quarter of an hour: not three times.
            or (source_blocked(cause) and not download_timed_out(cause))
        )
        if account_refused(cause):
            patience = _ACCOUNT_REFUSED_PATIENCE_SECONDS
    async with pool.acquire() as conn:
        if restart and await restart_job(
            conn, **attempt, step=step, message=message, patience_seconds=patience
        ):
            log.warning("pipeline.restarted", job_id=job_id, code=code, step=step)
            return True
        await fail_job(conn, **attempt, code=code, step=step, message=message)
    return False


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


async def _check_source_media(path: str, *, log_ctx) -> None:
    """Record what was downloaded, and refuse a file no clip can be made from.

    A probe failure here is only logged: the mandatory duration probe right after it
    fails the job with its own error.
    """
    try:
        probe = await probe_media(path)
        size = os.path.getsize(path)
        cut_off = await is_cut_off(path, probe)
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
        has_audio=probe.has_audio,
        has_video=probe.has_video,
        cut_off=cut_off,
    )
    if cut_off:
        raise DamagedDownload
    if not probe.has_audio:
        raise PipelineFailure("no_speech", "probe", "The video has no sound.")
    if not probe.has_video:
        raise PipelineFailure("probe_failed", "probe", "The downloaded file has no picture.")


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


def _already_delivered(candidate: MontageCandidate, ready_clips: list) -> bool:
    """Would this candidate mostly show a moment an earlier attempt already delivered?"""
    ready = [
        (float(segment["start"]), float(segment["end"]))
        for clip in ready_clips
        for segment in json.loads(clip["segments"] or "[]")
    ]
    total = sum(segment.end - segment.start for segment in candidate.segments)
    shared = sum(
        max(0.0, min(segment.end, end) - max(segment.start, start))
        for segment in candidate.segments
        for start, end in ready
    )
    return total > 0 and shared / total > 0.5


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


async def run_job(pool: asyncpg.Pool, job_id: str, *, attempt_journal=None) -> str | None:
    """Run one queued video to its end; returns its error code, None when delivered."""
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
        return None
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
    lease = asyncio.create_task(_hold_lease(pool, job_id=job_id, token=token))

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
            on_trial = plan is None
            if on_trial:
                plan = await trial_plan_limits(conn, user_id)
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
            # Clips an interrupted attempt already rendered: kept, never made twice.
            ready_clips = await conn.fetch(
                "select segments from clips where job_id = $1 order by idx", job_id
            )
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
                err=str(exc),
                stderr_tail=getattr(exc, "stderr_tail", "")[-2000:],
            )
            # error_code stays "download_failed" (the web maps it); the closed
            # category leads the message so an operator can act on it at once.
            raise PipelineFailure(
                "download_failed", "download", f"[{category}] The video could not be downloaded."
            ) from exc
        await _check_source_media(ctx.source_path, log_ctx=log_ctx)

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
            log_ctx.warning("pipeline.probe_failed", err=str(exc))
            raise DamagedDownload from exc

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
        try:
            ctx.transcript = await transcribe(
                ctx.source_path, trace_ctx=ctx, language=ctx.source_language
            )
            if not ctx.transcript.words:
                raise NoSpeechError
        except NoSpeechError as exc:
            raise PipelineFailure(
                "no_speech", "transcribe", "Nobody speaks in this video."
            ) from exc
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

        # Step 8-12 — select arcs (story or simple)
        async with pool.acquire() as conn:
            await _set_status(
                conn, job_id, token=token, status="analyzing", current_step="select_arcs"
            )
        story_mode = is_long_video(ctx.duration_seconds, settings.story_pipeline_threshold_seconds)
        if story_mode:
            arcs = await _run_story_path(ctx=ctx, primary=primary, fallback=fallback, pool=pool)
        else:
            arcs = await _run_simple_path(ctx=ctx, primary=primary, fallback=fallback, pool=pool)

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
        unseen = 0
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
            except ProviderError as exc:
                unseen += 1
                if account_refused(exc) or unseen == len(top_for_vision):
                    # Nobody looked at the picture: refund instead of selling clips
                    # framed blind.
                    raise
                per_seg, frames, tokens = [], 0, 0
            ctx.vision_frames_count += frames
            ctx.analysis_tokens += tokens
            ctx.deep_vision_cost_cents += round(frames * settings.cost_vision_deep_cents_per_frame)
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
            await _set_status(conn, job_id, token=token, status="rendering", current_step="render")

        render_start = time.monotonic()
        clips_saved = len(ready_clips)
        crash: Exception | None = None
        render_outcomes = []
        for candidate_idx, cand in enumerate(ctx.montage_candidates):
            if clips_saved >= ctx.target_clip_count:
                break
            if _already_delivered(cand, ready_clips):
                render_outcomes.append(
                    {"candidate_index": candidate_idx, "status": "already_delivered",
                     "title": cand.title}
                )
                continue
            out_clip = os.path.join(workdir, f"clip_{candidate_idx}.mp4")
            preview = os.path.join(workdir, f"clip_{candidate_idx}.preview.mp4")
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
                transitions = _transitions_for_candidate(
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
                    source_duration_seconds=dur,
                    framings=framings,
                    leads=leads,
                    transitions=transitions,
                    source_captioned=_source_captioned_segments(cand),
                )
                delivered = await render_prepared_candidate(
                    prepared=prepared,
                    source=ctx.source_path or "",
                    transcript=ctx.transcript,
                    out_path=out_clip,
                    source_sha256=source_digest,
                    extra_manifest={"leads": [asdict(lead) for lead in leads]},
                )
                if on_trial:
                    await render_trial_preview(out_clip, preview)
            except (ClipRejected, FFmpegError) as exc:
                render_outcomes.append(
                    {
                        "candidate_index": candidate_idx,
                        "status": "rejected",
                        "reason": str(exc),
                        "title": cand.title,
                    }
                )
                log_ctx.warning(
                    "pipeline.candidate_rejected", candidate_idx=candidate_idx, reason=str(exc)
                )
                continue
            except Exception as exc:
                # A bug met on one passage costs that passage, not the whole video.
                crash = exc
                render_outcomes.append(
                    {
                        "candidate_index": candidate_idx,
                        "status": "crashed",
                        "reason": f"{type(exc).__name__}: {exc}",
                        "title": cand.title,
                    }
                )
                log_ctx.exception("pipeline.candidate_crashed", candidate_idx=candidate_idx)
                continue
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

            clip_idx = clips_saved
            clip_key = f"clips/{user_id}/{job_id}/{token}/{clip_idx}.mp4"
            bytes_uploaded = await asyncio.to_thread(upload_file, out_clip, clip_key)
            manifest_key = clip_key.removesuffix(".mp4") + ".manifest.json"
            ctx.storage_bytes += await asyncio.to_thread(
                upload_file, delivered.manifest_path, manifest_key, "application/json"
            )
            ctx.storage_bytes += bytes_uploaded
            preview_key = None
            if on_trial:
                preview_key = clip_key.removesuffix(".mp4") + ".preview.mp4"
                ctx.storage_bytes += await asyncio.to_thread(upload_file, preview, preview_key)

            start_seconds, end_seconds = _edited_span_seconds(cand)

            async with pool.acquire() as conn:
                saved = await conn.fetchval(
                    """
                    insert into clips
                      (job_id, user_id, idx, title, hook_text, rationale,
                       visual_summary, transcript_excerpt,
                       start_seconds, end_seconds, score_total, score_breakdown,
                       segments, rendered_duration_seconds,
                       r2_key, bytes, width, height, preview_r2_key)
                    select
                       $1, $2, $3, $4, $5, $6,
                       $7, $8,
                       $9, $10, $11, $12::jsonb,
                       $13::jsonb, $14,
                       $15, $16, 1080, 1920, $18
                    from jobs where id = $1 and worker_id = $17 and status = 'rendering'
                    returning id
                    """,
                    job_id,
                    user_id,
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
                    _segments_to_jsonb(
                        cand, clip_fields={"judge": verdict} if verdict is not None else None
                    ),
                    round(rendered_dur, 3),
                    clip_key,
                    bytes_uploaded,
                    token,
                    preview_key,
                )
                if saved is None:
                    raise JobStateError("job_ownership_lost", "Cannot publish a replaced attempt.")
            clips_saved += 1
            render_outcomes.append(
                {
                    "candidate_index": candidate_idx,
                    "status": "delivered",
                    "clip_index": clip_idx,
                    "manifest_key": manifest_key,
                    "duration_seconds": rendered_dur,
                    "judge": verdict,
                }
            )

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
            if crash is not None:
                raise crash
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
            mode="story" if story_mode else "simple",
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
                    "mode": "story" if story_mode else "simple",
                    "duration_seconds": ctx.duration_seconds,
                    "cost_cents": int(total_cost_cents),
                    "credits_charged": int(final_debit),
                    "fallback_used": bool(ctx.fallback_used),
                    "primary_provider": ctx.primary_provider,
                },
            )
        )
        return None

    except asyncio.CancelledError:
        await asyncio.shield(
            _end_attempt(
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
    except Exception as exc:
        code, step, message = _public_failure(exc)
        if isinstance(exc, (PipelineFailure, JobStateError)):
            log_ctx.error("pipeline.failed", step=step, code=code, err=exc.message)
        else:
            log_ctx.exception("pipeline.crashed", code=code, err=str(exc))
        restarted = await _end_attempt(
            pool,
            job_id=job_id,
            user_id=user_id,
            code=code,
            step=step,
            message=message,
            token=token,
            cause=exc,
        )
        if not restarted:
            analytics.fire_and_forget(
                analytics.track(
                    pool,
                    event_name="job_failed",
                    user_id=user_id,
                    properties={"job_id": job_id, "code": code, "step": step},
                )
            )
        return code
    finally:
        lease.cancel()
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
