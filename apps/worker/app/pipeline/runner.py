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
import re
import socket
import time
from dataclasses import asdict, dataclass, replace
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
from ..provider_probe import provider_answers
from ..providers import (
    AnthropicProvider,
    LLMProvider,
    OpenRouterProvider,
    ProviderError,
)
from ..settings import get_settings
from ..storage import upload_file
from . import moment_scout, montage_editor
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
from .clauses import MIN_CLAUSES, build_clauses
from .clip_judge import judge_clip, prepare_judge_input
from .clip_render import (
    ClipRejected,
    DeliveredClip,
    file_sha256,
    prepare_candidate_edit,
    render_prepared_candidate,
)
from .clip_review import ClipReview, review_clip
from .clip_store import (
    Clip,
    ClipVersion,
    insert_clip,
    preview_path,
    saved_spans,
    shown_again,
    store_files,
)
from .dossier import name_video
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
from .face_map import map_faces
from .failures import (
    account_refused,
    connection_lost,
    download_timed_out,
    network_down,
    provider_unavailable,
    source_blocked,
    storage_down,
)
from .ffmpeg import (
    FFmpegError,
    detect_black_open_for_segments,
    fetch_audience_heatmap,
    fetch_page_info,
    fetch_source_language,
    is_cut_off,
    probe_duration_seconds,
    probe_media,
    yt_dlp_download,
)
from .job_artifacts import checkpoint_job
from .job_memory import JobMemory, sweep
from .job_state import (
    LEASE_RENEWAL_SECONDS,
    JobStateError,
    claim_job,
    fail_job,
    renew_lease,
    reserve_clips,
    restart_job,
    settle_clips,
    source_minutes,
    trial_plan_limits,
)
from .model_trace import TracedProvider, initialize_trace
from .montage_check import apply_checks, call_check, correction
from .montage_shots import Pauses, shot_windows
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
    NoSpeechError,
    transcribe,
    transcript_to_timestamped_lines,
    words_in_window,
)
from .trial_preview import render_trial_preview
from .v4 import door
from .v4.asking import let_go
from .v4.episode import look_ahead
from .v4.product import make_clips
from .v4.run import NothingToEdit
from .verify import verify_arcs
from .video_map import build_video_map
from .vision import deep_vision_for_arc
from .voice_clock import quiet_runs, removable_pauses, settle_words, sound_levels

log = structlog.get_logger()

ALLOWED_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "youtu.be",
    "m.youtube.com",
    "vimeo.com",
}
# --no-playlist only speaks of a video opened from a list: given a channel or a playlist,
# yt-dlp opens every video of it, one after the other.
_ONE_VIDEO = re.compile(
    r"https?://(?:youtu\.be/|(?:www\.|m\.)?youtube\.com/(?:watch\?(?:[^#]*&)?v=|shorts/|live/))"
    r"[A-Za-z0-9_-]{11}(?![A-Za-z0-9_-])"
    r"|https?://vimeo\.com/\d+(?![A-Za-z0-9_-])"
)

# Deep vision happens on this many top arcs only (cost control).
TOP_ARCS_FOR_DEEP_VISION = 5


# =============================================================
# Domain failure
# =============================================================


class PipelineFailure(RuntimeError):
    """``message`` reaches the customer's browser: a plain sentence, never raw output, which goes
    in ``detail``, for our log alone."""

    def __init__(self, code: str, step: str, message: str, *, detail: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.step = step
        self.message = message
        self.detail = detail[:500]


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
    if isinstance(exc, door.Spent):
        return "video_too_heavy", "analyze", "This video takes more analysis than one may."
    return "internal_error", step, "An unexpected error on our side stopped this video."


# =============================================================
# Helpers
# =============================================================


_REDIRECT_MAX_HOPS = 4
_REDIRECT_TIMEOUT = 5.0
# In Europe, YouTube first sends a visitor without cookies there, from some of its pages. It says
# nothing against the video, and yt-dlp gets past it by itself.
_CONSENT_PAGE = "https://consent.youtube.com/"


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
    if not _ONE_VIDEO.match(url):
        raise PipelineFailure("invalid_url", "validate_url", "URL is not the link of one video")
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
                    if str(next_url).startswith(_CONSENT_PAGE):
                        break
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
    cost_cents: int = 0,
) -> bool:
    """True when the video goes on without this attempt: back in the queue, where a new one can
    succeed, or in the hands of another that took it over.

    Otherwise it failed and was refunded. No ``cause`` means the worker was stopped.
    """
    attempt = {"job_id": job_id, "user_id": user_id, "token": token}
    restart = counted = True
    if cause is not None:
        away = provider_unavailable(cause) or network_down(cause) or connection_lost(cause)
        # A stalled download already took a quarter of an hour: not three times.
        restart = (away or storage_down(cause)
                   or (source_blocked(cause) and not download_timed_out(cause)))
        # Our bill is unpaid, or nobody answers us at all: no video could be made meanwhile,
        # and this one does not pay for it with an attempt.
        counted = not (away and (account_refused(cause) or not await provider_answers()))
    async with pool.acquire() as conn:
        # Paid for, whatever the video gives. The next attempt counts the same answers again.
        await conn.execute(
            """update jobs set total_cost_estimate_cents =
                      greatest(coalesce(total_cost_estimate_cents, 0), $2)
                where id = $1 and worker_id = $3 and $2 > 0""",
            job_id,
            cost_cents,
            token,
        )
        if restart and await restart_job(conn, **attempt, counted=counted):
            log.warning(
                "pipeline.restarted", job_id=job_id, code=code, step=step, counted=counted
            )
            return True
        return not await fail_job(conn, **attempt, code=code, step=step, message=message)


def _cost_cents(ctx: JobContext) -> int:
    """What the questions of this video were billed, as far as it went."""
    analysis = (
        ctx.analysis_cost_usd * 100  # what was billed, for the methods that keep it
        or ctx.analysis_tokens / 1000.0 * get_settings().cost_text_cents_per_1k_tokens
    )
    return (
        (ctx.transcription_cost_cents or 0)
        + (ctx.video_map_cost_cents or 0)
        + (ctx.deep_vision_cost_cents or 0)
        + round(analysis)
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


def _segment_rows(candidate: MontageCandidate, *, clip_fields: dict | None = None) -> list[dict]:
    """Per-segment rows, each carrying the arc-level reasons (and clip-level
    evidence such as the judge verdict) so any reader of the list gets them
    without a positional convention. Stored in clips.segments: no migration.
    A montage has up to two dozen shots: its record goes on the first row only."""
    arc = candidate.arc
    shared = {
        "link_reason": arc.link_reason if arc is not None else None,
        "campaign_fit_reason": arc.campaign_fit_reason if arc is not None else None,
        **(clip_fields or {}),
    }
    montage = shared.pop("montage", None)
    return [
        {
            "role": s.role,
            "start": round(s.start, 3),
            "end": round(s.end, 3),
            "transcript_excerpt": s.transcript_excerpt,
            "why": s.why,
            **shared,
            **({"montage": montage} if montage and index == 0 else {}),
        }
        for index, s in enumerate(candidate.segments)
    ]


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


async def _measure_faces(
    ctx: JobContext, cand: MontageCandidate, *, source_duration: float
) -> None:
    """Complete ``ctx.face_map`` with the shots of this candidate it does not cover."""
    if not get_settings().face_map_enabled or ctx.face_map_failed or ctx.transcript is None:
        return
    unseen = [
        (seg.start, seg.end) for seg in cand.segments
        if ctx.face_map is None or not ctx.face_map.covers(seg.start, seg.end)
    ]
    if not unseen:
        return
    found = await map_faces(
        ctx.source_path or "", unseen, words=ctx.transcript.words, duration=source_duration
    )
    if found is None:
        ctx.face_map_failed = True
    else:
        ctx.face_map = found if ctx.face_map is None else ctx.face_map.joined(found)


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

    The model says what the picture is; where the face is, it only guesses from a
    few frames. When faces were measured (face_map.py) the crop is centred on the
    one who speaks (and follows them, see FaceMap.track), and a clear face makes up
    for a missing vision.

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
        elif cand.arc_type == "montage" and vision is not None and (
            vision.decor != "desktop screen" and "unreadable slide" not in vision.problems
        ):
            # A street, a robot, a view: it fills the frame. Blurred bars are for
            # what has to be read.
            mode = "face_crop"
        measured = None
        if ctx.face_map is not None and not source_captioned[seg_idx]:
            measured = ctx.face_map.framing(seg.start, seg.end)
        if measured is not None:
            if vision is None and measured.is_portrait:
                mode = "face_crop"
            if mode == "face_crop":
                center = measured.center_x
        framings.append((mode, center))
        log_ctx.info(
            "pipeline.framing",
            candidate_idx=candidate_idx,
            seg_idx=seg_idx,
            mode=mode,
            center_x=center,
            source_captions=source_captioned[seg_idx],
            faces=asdict(measured) if measured is not None else None,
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


async def _read_page(ctx: JobContext, memory: JobMemory) -> None:
    """Title, channel, language and curve of the video. Every attempt starts from the same ones:
    the questions asked to the models are made of them, and only the same question is free."""
    kept = memory.read("page")
    if kept is None:
        page = await fetch_page_info(ctx.source_url, ctx.workdir)
        kept = {
            "page": page,
            "curve": await fetch_audience_heatmap(ctx.source_url, ctx.workdir),
            "language": await fetch_source_language(ctx.source_url, ctx.workdir),
        }
        if page:  # a page that did not answer is asked again
            memory.write("page", kept)
    ctx.page, ctx.source_language = kept["page"], kept["language"]
    ctx.audience_heatmap = AudienceHeatmap.from_points(kept["curve"])


async def run_job(pool: asyncpg.Pool, job_id: str, *, attempt_journal=None) -> str | None:
    """Run one queued video to its end; returns its error code, None when delivered.

    "not_queued" is no ending: another worker has it, or it left the queue.
    """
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
        return "not_queued"
    user_id = str(job_row["user_id"])
    token = job_row["worker_id"]
    workdir = os.path.join(settings.worker_tmp_dir, job_id, token)
    ctx = JobContext(
        job_id=job_id,
        user_id=user_id,
        campaign={},
        source_url=job_row["source_url"],
        target_clip_count=int(job_row["target_clip_count"]),
        look=job_row["look"],
        posting_brief=job_row["posting_brief"],
        workdir=workdir,
        run_token=token,
        sent_on=job_row["queued_at"].date().isoformat(),
        model_trace=initialize_trace(settings),
    )
    lease = asyncio.create_task(_hold_lease(pool, job_id=job_id, token=token))
    memory, again = JobMemory.beside(workdir), False

    try:
        sweep(settings.worker_tmp_dir)
        Path(workdir).mkdir(parents=True, exist_ok=True)
        async with pool.acquire() as conn:
            plan = await conn.fetchrow(
                """select p.max_video_minutes, p.max_clips_per_video
                   from subscriptions s join plan_definitions p on p.code = s.plan_code
                   where s.user_id = $1 and s.status in ('trialing', 'active')
                   order by s.current_period_end desc nulls last, s.created_at desc limit 1""",
                user_id,
            )
            ctx.on_trial = plan is None
            if ctx.on_trial:
                plan = await trial_plan_limits(conn, user_id)
            if plan is None:
                raise PipelineFailure("no_active_subscription", "check_plan", "No active plan.")
            if ctx.target_clip_count > int(plan["max_clips_per_video"]):
                raise PipelineFailure(
                    "clip_count_exceeded", "check_plan", "Clip count exceeds plan."
                )
            max_minutes = int(plan["max_video_minutes"])
            if job_row["campaign_id"]:
                # The name of a campaign made for the video is a link, then its title: its owner
                # did not write it, and the page already says it.
                campaign = await conn.fetchrow(
                    """select case when origin = 'owner' then name end as name,
                              audience, niche, tone, goal, avoid_topics, example_hooks
                       from campaigns where id = $1 and user_id = $2""",
                    job_row["campaign_id"],
                    user_id,
                )
                if campaign is None:
                    raise PipelineFailure(
                        "campaign_not_found", "check_campaign", "No owned campaign."
                    )
                ctx.campaign = dict(campaign)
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
            ctx.source_path = await yt_dlp_download(
                ctx.source_url, workdir, max_minutes=max_minutes
            )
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

        # Step 2b — what the public page says of it (bonus, never blocking)
        await _read_page(ctx, memory)
        await name_video(pool, ctx)
        curve = ctx.audience_heatmap
        log_ctx.info(
            "pipeline.page",
            read=bool(ctx.page),
            language=ctx.source_language,
            replayed=[(round(p.start, 1), round(p.value, 3)) for p in curve.peaks(3)]
            if curve
            else None,
        )

        # Step 3 — probe
        async with pool.acquire() as conn:
            await _set_status(conn, job_id, token=token, status="downloading", current_step="probe")
        try:
            dur = await probe_duration_seconds(ctx.source_path)
        except FFmpegError as exc:
            log_ctx.warning("pipeline.probe_failed", err=str(exc))
            raise DamagedDownload from exc

        # Reserve the clips atomically before any paid analysis. From here on the video
        # makes what it could reserve, which may be less than what was asked.
        minutes = source_minutes(dur, max_minutes)
        ctx.duration_seconds = math.ceil(dur)
        async with pool.acquire() as conn:
            ctx.target_clip_count = await reserve_clips(
                conn, job_id=job_id, user_id=user_id, token=token, asked=ctx.target_clip_count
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

        # The editor has to know every shot: minutes of work, on this machine, that need nothing
        # but the file. They run while the words are being written down.
        if settings.selection_method == "v4":
            ctx.seen = asyncio.create_task(look_ahead(ctx.source_path, workdir=memory.folder))

        # Step 7 — transcribe
        async with pool.acquire() as conn:
            await _set_status(
                conn, job_id, token=token, status="transcribing", current_step="transcribe"
            )
        try:
            ctx.transcript = memory.read_transcript(dur) or await transcribe(
                ctx.source_path, trace_ctx=ctx, language=ctx.source_language, memory=memory
            )
            if not ctx.transcript.words:
                raise NoSpeechError
        except NoSpeechError as exc:
            raise PipelineFailure(
                "no_speech", "transcribe", "Nobody speaks in this video."
            ) from exc
        except Exception as exc:
            # Its own code: the page says what failed, and that it was our side.
            raise PipelineFailure(
                "transcription_failed", "transcribe", "The video could not be transcribed.",
                detail=f"{type(exc).__name__}: {exc}",
            ) from exc
        memory.write_transcript(ctx.transcript, dur)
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
        run_method = {
            "editorial": _run_editorial, "montage": _run_montage, "v4": _run_v4,
        }.get(mode)
        if run_method is not None:
            try:
                planned = await run_method(
                    pool=pool, ctx=ctx, primary=primary, fallback=fallback,
                    source_duration=dur, source_digest=source_digest, log_ctx=log_ctx,
                )
            finally:
                # Kept when the selection fails too: it says why.
                await checkpoint_job(ctx, "editorial", {
                    "source_sha256": source_digest, "report": ctx.editorial_report})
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

            ready = await saved_spans(pool, job_id)
            clips_saved = len(ready)
            render_outcomes = []
            for candidate_idx, cand in enumerate(ctx.montage_candidates):
                if clips_saved >= ctx.target_clip_count:
                    break
                if shown_again([(s.start, s.end) for s in cand.segments], ready):
                    render_outcomes.append(
                        {"candidate_index": candidate_idx, "status": "already_delivered",
                         "title": cand.title}
                    )
                    continue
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
            if ctx.crash is not None:
                raise ctx.crash
            raise PipelineFailure(
                "render_qc_failed",
                "render_qc",
                "No rendered clip passed quality control.",
            )

        # Step 17 — finalize
        async with pool.acquire() as conn:
            async with conn.transaction():
                charged = await settle_clips(
                    conn, job_id=job_id, user_id=user_id, token=token
                )
                total_cost_cents = _cost_cents(ctx)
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
                    charged,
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
                    "credits_charged": charged,
                    "fallback_used": bool(ctx.fallback_used),
                    "primary_provider": ctx.primary_provider,
                },
            )
        )
        return None

    except asyncio.CancelledError:
        again = True  # as long as the database has not said that the video ended
        again = await asyncio.shield(
            _end_attempt(
                pool,
                job_id=job_id,
                user_id=user_id,
                token=token,
                code="worker_interrupted",
                step="interrupted",
                message="Worker attempt was canceled.",
                cost_cents=_cost_cents(ctx),
            )
        )
        raise
    except Exception as exc:
        code, step, message = _public_failure(exc)
        if isinstance(exc, (PipelineFailure, JobStateError)):
            why = getattr(exc, "detail", "") or exc.message
            log_ctx.error("pipeline.failed", step=step, code=code, err=why)
        else:
            log_ctx.exception("pipeline.crashed", code=code, err=str(exc))
        again = True  # when nobody can be told, the video is taken again: its memory stays
        again = await _end_attempt(
            pool,
            job_id=job_id,
            user_id=user_id,
            code=code,
            step=step,
            message=message,
            token=token,
            cause=exc,
            cost_cents=_cost_cents(ctx),
        )
        if not again:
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
        await let_go(ctx.seen)
        await checkpoint_job(ctx, "model_trace", {})
        if not again:
            memory.forget()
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


async def _render_candidate(
    *,
    ctx: JobContext,
    cand: MontageCandidate,
    candidate_idx: int,
    source_duration: float,
    source_digest: str,
    log_ctx,
    extra_manifest: dict | None = None,
    expected_bounds: list[tuple[int, int]] | None = None,
    hook_overlay: str | None = None,
    joints: list[str] | None = None,
    min_segment_seconds: float = MIN_SEGMENT_SECONDS,
    min_clip_seconds: float = MIN_CLIP_SECONDS,
    edit: montage_editor.Edit | None = None,
) -> tuple[str, DeliveredClip]:
    """Render one candidate through every gate and return its local file.
    Raises ClipRejected or FFmpegError when it cannot be delivered.

    Shared by every selection method: framing, leads, joints, captions, render
    and QC are the same for all.
    ``expected_bounds`` (editorial, montage) are the inclusive word ranges the
    compiled edit must keep exactly; any drift rejects the candidate.
    ``hook_overlay``, ``joints`` and the minimum lengths (montage) burn a
    written hook, fix the joint of every cut and allow short beats.
    ``edit`` (montage) carries the tools asked for on each segment. They are
    fitted to the framing; one the renderer refuses is dropped and noted.
    """
    workdir = ctx.workdir
    out_clip = os.path.join(workdir, f"clip_{candidate_idx}.mp4")
    guarded: set[int] = set()
    if not await _guard_black_open(
        ctx=ctx, cand=cand, candidate_idx=candidate_idx, log_ctx=log_ctx, guarded=guarded,
    ):
        raise ClipRejected("unsafe_black_opening")
    await _measure_faces(ctx, cand, source_duration=source_duration)
    framings = _framing_for_candidate(ctx, cand, candidate_idx=candidate_idx, log_ctx=log_ctx)
    tracks = [
        ctx.face_map.track(seg.start, seg.end)
        if ctx.face_map is not None and mode == "face_crop" else ()
        for seg, (mode, _center) in zip(cand.segments, framings, strict=True)
    ]
    source_captioned = _source_captioned_segments(cand)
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
            "pipeline.lead", candidate_idx=candidate_idx, seg_idx=seg_idx, **asdict(lead),
        )
    treatments = None if edit is None else montage_editor.fit_treatments(
        edit, framings=framings, source_captioned=source_captioned
    )
    while True:
        try:
            prepared = prepare_candidate_edit(
                cand,
                ctx.transcript,
                source_duration_seconds=source_duration,
                framings=framings,
                leads=leads,
                transitions=transitions,
                source_captioned=source_captioned,
                tracks=tracks,
                min_segment_seconds=min_segment_seconds,
                min_clip_seconds=min_clip_seconds,
                treatments=treatments,
                hook_text=hook_overlay,
            )
            break
        except ClipRejected as exc:
            # Each pass removes one tool, so this ends.
            treatments = montage_editor.relax_treatments(treatments or [], str(exc))
            if treatments is None:
                raise
            edit.notes.append(f"tool_dropped:{exc}")
            log_ctx.info("montage.tool_dropped", candidate_idx=candidate_idx, refusal=str(exc))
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
    )
    if ctx.on_trial:
        await render_trial_preview(out_clip, preview_path(out_clip))
    return out_clip, delivered


def _render_crashed(
    ctx: JobContext, cand: MontageCandidate, candidate_idx: int, exc: Exception, *, log_ctx
) -> dict:
    """A bug met on one passage costs that passage, not the whole video."""
    ctx.crash = exc
    log_ctx.exception("pipeline.candidate_crashed", candidate_idx=candidate_idx)
    return {
        "candidate_index": candidate_idx,
        "status": "crashed",
        "reason": f"{type(exc).__name__}: {exc}",
        "title": cand.title,
    }


def _render_rejected(
    cand: MontageCandidate, candidate_idx: int, exc: Exception, *, log_ctx
) -> dict:
    log_ctx.warning("pipeline.candidate_rejected", candidate_idx=candidate_idx, reason=str(exc))
    return {
        "candidate_index": candidate_idx,
        "status": "rejected",
        "reason": str(exc),
        "title": cand.title,
    }


async def _save_clip(
    *,
    pool: asyncpg.Pool,
    ctx: JobContext,
    cand: MontageCandidate,
    candidate_idx: int,
    clip_idx: int,
    out_clip: str,
    delivered: DeliveredClip,
    log_ctx,
    clip_fields: dict | None = None,
) -> dict:
    """Upload a rendered clip and save it as clip ``clip_idx``."""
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

    stored = await store_files(ctx, str(clip_idx), out_clip, delivered.manifest_path)
    start_seconds, end_seconds = _edited_span_seconds(cand)
    fields = {**(clip_fields or {})}
    if verdict is not None:
        fields["judge"] = verdict
    version = ClipVersion(
        hook_text=cand.hook,
        rationale=cand.rationale,
        transcript_excerpt=cand.transcript_excerpt,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        segments=_segment_rows(cand, clip_fields=fields or None),
        rendered_duration_seconds=round(rendered_dur, 3),
        r2_key=stored.r2_key,
        preview_r2_key=stored.preview_r2_key,
        bytes=stored.bytes,
    )
    clip = Clip(
        idx=clip_idx, title=cand.title, versions=[version], score_total=cand.score_total,
        score_breakdown=cand.score_breakdown, visual_summary=cand.visual_summary,
    )
    await insert_clip(pool, ctx, clip)
    return {
        "candidate_index": candidate_idx,
        "status": "delivered",
        "clip_index": clip_idx,
        "manifest_key": stored.manifest_key,
        "duration_seconds": rendered_dur,
        "judge": verdict,
    }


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
) -> dict:
    """Render one candidate and, if it passes every gate, save it as clip
    ``clip_idx``. Returns the render outcome ("delivered" or "rejected")."""
    try:
        out_clip, delivered = await _render_candidate(
            ctx=ctx, cand=cand, candidate_idx=candidate_idx, source_duration=source_duration,
            source_digest=source_digest, log_ctx=log_ctx, extra_manifest=extra_manifest,
            expected_bounds=expected_bounds,
        )
    except (ClipRejected, FFmpegError) as exc:
        return _render_rejected(cand, candidate_idx, exc, log_ctx=log_ctx)
    except Exception as exc:
        return _render_crashed(ctx, cand, candidate_idx, exc, log_ctx=log_ctx)
    return await _save_clip(
        pool=pool, ctx=ctx, cand=cand, candidate_idx=candidate_idx, clip_idx=clip_idx,
        out_clip=out_clip, delivered=delivered, log_ctx=log_ctx, clip_fields=clip_fields,
    )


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


async def _transcript_holes(
    ctx: JobContext, span: tuple[int, int], known: dict[int, bool]
) -> frozenset[int]:
    """The words of ``span`` after which people go on talking without a
    transcript. ``known`` keeps each answer: extracts overlap."""
    words = ctx.transcript.words
    for index in set(range(span[0], span[1] + 1)) - known.keys():
        if index + 1 >= len(words) or (
            words[index + 1].start - words[index].end <= HOLE_GAP_SECONDS
        ):
            continue
        speaking, _ = await speech_continues_after(
            ctx.source_path or "", last_word_start=words[index].start,
            last_word_end=words[index].end, workdir=ctx.workdir,
        )
        known[index] = bool(speaking)
    return frozenset(index for index, speaking in known.items() if speaking)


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


def _scene_specs(
    segments: list[MontageSegment], scenes: list[int] | None
) -> list[ArcSegmentSpec]:
    """What the vision model looks at: each segment, or each scene as a whole."""
    groups: dict[int, list[MontageSegment]] = {}
    for index, segment in enumerate(segments):
        groups.setdefault(index if scenes is None else scenes[index], []).append(segment)
    return [
        ArcSegmentSpec(group[0].role, group[0].start, group[-1].end,
                       " ".join(segment.transcript_excerpt or "" for segment in group))
        for _, group in sorted(groups.items())
    ]


def _montage_segments(
    transcript, edit: montage_editor.Edit, pauses: Pauses, *, end_pause_ms: int | None
) -> list[MontageSegment]:
    """The shots of a montage as source windows (montage_shots.shot_windows)."""
    windows = shot_windows(
        edit.plans, transcript, pauses, end_pause_ms=end_pause_ms,
        answer=edit.reveal[0] if edit.reveal else None,
    )
    last = len(windows) - 1
    return [
        MontageSegment(
            role="single" if not last else "setup" if index == 0 else (
                "payoff" if index == last else "transition"),
            start=start, end=end,
            transcript_excerpt=montage_editor.said(plan.heard, transcript),
        )
        for index, (plan, (start, end)) in enumerate(zip(edit.plans, windows, strict=True))
    ]


async def _editorial_montage_candidate(
    ctx: JobContext, candidate, *, primary, fallback, arc_idx: int,
    arc_type: ArcType = "continuous", segments: list[MontageSegment] | None = None,
    scenes: list[int] | None = None,
) -> MontageCandidate:
    """Turn an editorial candidate or a montage into the shared render contract,
    with deep vision for framing and joints (the same per-segment vision as
    legacy).

    ``segments`` replaces the windows read off the word bounds. ``scenes`` gives
    each segment the number of its scene: segments of one scene show the same
    picture, so the vision model looks at it once."""
    settings = get_settings()
    hook = " ".join((candidate.hook or "").split()) or None
    if segments is None:
        segments = _editorial_segments(
            ctx.transcript, candidate.bounds, end_pause_ms=candidate.end_pause_ms
        )
    arc = StoryArc(
        title=candidate.title or "Clip",
        arc_type=arc_type,
        segments=_scene_specs(segments, scenes),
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
    if scenes is not None:
        looked = {seen.segment_idx: seen for seen in per_seg}
        per_seg = [replace(looked[scene], segment_idx=index)
                   for index, scene in enumerate(scenes) if scene in looked]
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
                    "editorial_selection_failed", "editorial_select",
                    "The clips could not be chosen.", detail=f"{exc.kind}: {exc}",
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
                        "editorial_audit_failed", "editorial_audit",
                        "The clips could not be checked.", detail=f"{exc.kind}: {exc}",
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
    return clips_saved, outcomes


# =============================================================
# Montage selection (SELECTION_METHOD=montage)
# =============================================================

MONTAGE_MAX_BATCHES = 3
MONTAGE_SPARE_CLIPS = 2         # edited and rendered beyond the clips asked for
MONTAGE_EDIT_ATTEMPTS = 2       # the edit, then one repair with the reason
MONTAGE_EDIT_CONCURRENCY = 6
# A rendered clip a stranger marks at least this high (0..10) is left alone.
MONTAGE_RETOUCH_BELOW = 8.0
# Two montages may share a setup line; more than this and they are one clip.
MONTAGE_MAX_OVERLAP = 0.35
# Compiled windows can lose a few frames to the lead rules, never a word.
MONTAGE_MIN_WINDOW_SECONDS = 0.4


@dataclass
class _Montage:
    """One rendered montage waiting to be compared with the others."""

    edit: montage_editor.Edit
    cand: MontageCandidate
    candidate_idx: int
    out_clip: str
    delivered: DeliveredClip
    review: ClipReview | None = None

    @property
    def rank(self) -> tuple[float, int]:
        """What a stranger thought of the clip, then what the editorial check
        thought of the edit. An unwatched clip ranks between good and weak."""
        return (self.review.score if self.review else 5.0, self.edit.audit_score)


async def _review_montage(
    ctx: JobContext, out_clip: str, *, seconds: float, language: str | None, log_ctx
) -> ClipReview | None:
    """What a stranger says after watching the file. None when it cannot be
    watched: the clip is then ranked on its editorial check alone."""
    settings = get_settings()
    if not settings.openrouter_api_key:
        return None
    proxy = str(Path(out_clip).with_suffix(".review-input.mp4"))
    try:
        watched, _ = await prepare_judge_input(
            out_clip, max_video_mb=settings.clip_judge_max_video_mb, proxy_path=proxy
        )
        review = await review_clip(
            watched,
            provider=TracedProvider(OpenRouterProvider(), ctx, "judge", "montage_review"),
            model=settings.montage_viewer_model or settings.clip_judge_model,
            language=language, seconds=seconds, max_video_mb=settings.clip_judge_max_video_mb,
        )
    except Exception as exc:  # taste, never a gate
        log_ctx.warning("montage.review_failed", error_type=type(exc).__name__)
        return None
    finally:
        Path(proxy).unlink(missing_ok=True)
    ctx.analysis_tokens += review.tokens_in + review.tokens_out
    log_ctx.info("montage.review", score=review.score, stop=review.stop, stay=review.stay,
                 end=review.end, edit=review.edit, swipe_at=review.swipe_at)
    return review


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
    """Work like a clipper: note the moments, edit each one, watch the result
    as a stranger would, retouch, deliver the best.

    Returns (clips_saved, render_outcomes), or None when the transcript is too
    short to assemble anything (the caller then runs the legacy selection and
    the report says so). The caller checkpoints the report, with its own
    ``method``, under "editorial": the selection funnel's stage.
    """
    settings = get_settings()
    # The word clock says which word, the sound says when the voice stops.
    levels = await sound_levels(ctx.source_path or "", workdir=ctx.workdir)
    quiet = await asyncio.to_thread(quiet_runs, levels) if levels else None
    transcript = ctx.transcript = settle_words(ctx.transcript, quiet or [])
    pauses = removable_pauses(transcript, quiet)
    marks = punctuation_marks(transcript)
    units = build_clauses(transcript, marks)
    report: dict = {"method": montage_editor.METHOD, "units": len(units), "batches": [],
                    "rejected": [], "pauses": len(pauses), "sound_read": quiet is not None}
    ctx.editorial_report = report
    log_ctx.info("montage.units", units=len(units), words=len(transcript.words))
    if len(units) < MIN_CLAUSES:
        report["fallback"] = "legacy:too_few_units"
        return None
    brief = campaign_brief(ctx.campaign)
    language = transcript.language or ctx.source_language
    heatmap = ctx.audience_heatmap
    text_model = settings.primary_text_model

    async def step(status: str, name: str) -> None:
        async with pool.acquire() as conn:
            await _set_status(conn, ctx.job_id, token=ctx.run_token, status=status,
                              current_step=name)

    async def ask(label: str, model: str, call):
        """One traced model call with the usual fallback; counts its tokens."""
        used, answer = await _call_with_fallback(
            primary, fallback, model or text_model, settings.fallback_text_model, call,
            label=label, ctx=ctx, stage="text",
        )
        ctx.fallback_used = ctx.fallback_used or used.name != primary.name
        ctx.analysis_tokens += answer.tokens_total
        return answer.payload

    def reject(title: str, reason: str) -> None:
        report["rejected"].append({"title": title[:80], "reason": reason})
        log_ctx.info("montage.rejected", title=title[:80], reason=reason)

    # 1. Scout the whole episode.
    await step("analyzing", "montage_scout")
    try:
        payload = await ask("montage_scout", settings.montage_scout_model,
                            lambda p, m: moment_scout.call_scout(
                                p, m, brief=brief, units=units, language=language,
                                heatmap=heatmap))
    except ProviderError as exc:
        raise PipelineFailure(
            "montage_scout_failed", "montage_scout", "The clips could not be chosen.",
            detail=f"{exc.kind}: {exc}",
        ) from exc
    moments = moment_scout.parse_moments(payload, units, heatmap=heatmap)
    queue = moment_scout.pick_moments(moments, units, wanted=len(moments))
    report["moments"] = [moment.record() for moment in moments]
    log_ctx.info("montage.scout", found=len(moments), usable=len(queue),
                 replay_curve=heatmap is not None)
    if not queue:
        report["fallback"] = "legacy:no_moment"
        return None

    slots = asyncio.Semaphore(MONTAGE_EDIT_CONCURRENCY)
    known_holes: dict[int, bool] = {}

    async def edit_moment(
        moment: moment_scout.Moment, structure: str, taken: list[str], candidate_id: int,
        *, previous: list[dict] | None = None, refusal: str | None = None,
        viewer: str | None = None,
    ) -> montage_editor.Edit | None:
        span = montage_editor.extract_span(moment, units)
        holes = await _transcript_holes(ctx, span, known_holes)
        extract = montage_editor.extract_text(span, units, transcript, marks, holes)
        kind, model = "correction" if refusal else "edit", settings.montage_editor_model
        if viewer:
            kind, model = "retouch", settings.montage_retouch_model or model
        reason = "no_answer"
        for attempt in range(1, MONTAGE_EDIT_ATTEMPTS + 1):
            request = montage_editor.editor_request(
                moment, structure=structure, taken=taken, brief=brief, extract=extract,
                previous=previous, refusal=refusal, viewer=viewer,
            )
            try:
                async with slots:
                    payload = await ask(
                        "montage_edit", model,
                        lambda p, m, request=request: montage_editor.call_editor(
                            p, m, request=request, language=language,
                            effort=settings.montage_editor_effort),
                    )
            except ProviderError as exc:
                reason = f"model:{exc.kind}"
                break
            try:
                return montage_editor.parse_edit(
                    payload, moment=moment, structure=structure, span=span,
                    transcript=transcript, marks=marks, candidate_id=candidate_id, holes=holes,
                    pauses=pauses, last_try=attempt == MONTAGE_EDIT_ATTEMPTS,
                )
            except montage_editor.EditRejection as exc:
                reason, refusal = exc.reason, exc.detail
                previous = montage_editor.compact_plans(payload)
        reject(moment.question, f"{kind}:{reason}")
        return None

    async def check(edits: list[montage_editor.Edit]) -> None:
        apply_checks(edits, await ask(
            "montage_check", settings.montage_judge_model,
            lambda p, m: call_check(
                p, m, brief=brief, edits=edits, transcript=transcript),
        ))

    async def correct(edits: list[montage_editor.Edit]) -> list[montage_editor.Edit]:
        """Send back, once, the edits the check is not happy with. Each keeps
        the better of its two versions."""
        again = [(position, edit, what) for position, edit in enumerate(edits)
                 if (what := correction(edit))]
        if not again:
            return edits
        redone = await asyncio.gather(*(
            edit_moment(edit.moment, edit.structure,
                        [e.structure for e in edits if e is not edit], edit.candidate_id,
                        previous=edit.source_plans, refusal=what)
            for _position, edit, what in again
        ))
        fresh = [(position, new) for (position, _, _), new in zip(again, redone, strict=True)
                 if new is not None]
        if not fresh:
            return edits
        try:
            await check([new for _position, new in fresh])
        except ProviderError:
            return edits  # the first check still stands
        for position, new in fresh:
            old = edits[position]
            if (new.approved, new.audit_score) > (old.approved, old.audit_score):
                edits[position] = new
        report["corrected"] = report.get("corrected", 0) + len(fresh)
        return edits

    renders = 0

    async def render(edit: montage_editor.Edit) -> _Montage | None:
        """Every gate, the render, then a first viewing."""
        nonlocal renders
        last = edit.plans[-1].last
        if last not in pauses:  # no silence long enough to cut: is there one at all?
            edit.end_pause_ms, _ = await pause_after_word(
                ctx.source_path or "", word_start=transcript.words[last].start,
                word_end=transcript.words[last].end, workdir=ctx.workdir,
            )
        index = renders
        renders += 1
        cand = await _editorial_montage_candidate(
            ctx, edit, primary=primary, fallback=fallback, arc_idx=renders, arc_type="montage",
            segments=_montage_segments(
                transcript, edit, pauses, end_pause_ms=edit.end_pause_ms),
            scenes=[plan.part for plan in edit.plans],
        )
        try:
            out_clip, delivered = await _render_candidate(
                ctx=ctx, cand=cand, candidate_idx=index, source_duration=source_duration,
                source_digest=source_digest, log_ctx=log_ctx, expected_bounds=edit.bounds,
                hook_overlay=edit.hook,
                # Cuts inside one story are plain unless the editor says otherwise.
                joints=["cut"] * (len(edit.bounds) - 1),
                min_segment_seconds=MONTAGE_MIN_WINDOW_SECONDS,
                min_clip_seconds=montage_editor.MIN_TOTAL_SECONDS, edit=edit,
            )
        except (ClipRejected, FFmpegError) as exc:
            outcomes.append(_render_rejected(cand, index, exc, log_ctx=log_ctx))
            reject(edit.title, f"render:{str(exc).split(':', 1)[0]}")
            return None
        montage = _Montage(edit, cand, index, out_clip, delivered)
        montage.review = await _review_montage(
            ctx, out_clip, seconds=delivered.rendered_duration_seconds, language=language,
            log_ctx=log_ctx,
        )
        return montage

    ready: list[_Montage] = []
    outcomes: list[dict] = []
    structures: list[str] = []
    retouches: list[dict] = []
    target = ctx.target_clip_count

    async def holds(name: str, work) -> bool:
        """Do a step. Once a clip is ready nothing that breaks may lose it: the
        run then stops there (False) and delivers what it has."""
        try:
            await work
        except JobStateError:
            raise  # the job is not ours any more
        except Exception as exc:
            if not ready:
                raise
            reject("", f"{name}:{type(exc).__name__}")
            log_ctx.warning("montage.stopped", step=name, error_type=type(exc).__name__,
                            ready=len(ready))
            return False
        return True

    async def run_batch(batch_no: int, batch: list[moment_scout.Moment]) -> None:
        # 2. Edit every moment, each with its own structure.
        await step("analyzing", "montage_edit")
        chosen = montage_editor.assign_structures(batch, used=structures)
        edits = [edit for edit in await asyncio.gather(*(
            edit_moment(moment, structure, [*structures, *chosen[:i], *chosen[i + 1:]], i)
            for i, (moment, structure) in enumerate(zip(batch, chosen, strict=True))
        )) if edit is not None]
        batch_report = {"batch": batch_no, "moments": len(batch), "edits": len(edits),
                        "rendered": 0}
        report["batches"].append(batch_report)
        if not edits:
            return
        # 3. Check them against what was really said.
        await step("analyzing", "montage_check")
        try:
            await check(edits)
            edits = await correct(edits)
        except ProviderError as exc:
            if not ready and (batch_no == MONTAGE_MAX_BATCHES or not queue):
                raise PipelineFailure(
                    "montage_check_failed", "montage_check", "The clips could not be checked.",
                    detail=f"{exc.kind}: {exc}",
                ) from exc
            reject("", f"check:{exc.kind}")
            return
        # 4. Render the faithful ones and watch them.
        await step("rendering", "render")
        for edit in sorted(edits, key=lambda e: e.audit_score, reverse=True):
            if not edit.approved:
                reject(edit.title, "meaning_changed" if not edit.audit["keeps_meaning"]
                       else "not_standalone")
                continue
            if any(word_overlap(edit.bounds, k.edit.bounds) > MONTAGE_MAX_OVERLAP for k in ready):
                reject(edit.title, "repeats_a_kept_clip")
                continue
            montage = await render(edit)
            if montage is not None:
                ready.append(montage)
                structures.append(edit.structure)
                batch_report["rendered"] += 1

    async def retouch(position: int, montage: _Montage) -> None:
        """Edit once more a clip a stranger did not love, and keep the better one."""
        await step("rendering", "montage_retouch")
        first = montage.edit
        note = {"title": first.title[:80], "before": montage.review.score, "after": None}
        retouches.append(note)
        better = await edit_moment(
            first.moment, first.structure, [m.edit.structure for m in ready if m is not montage],
            first.candidate_id, previous=first.source_plans, viewer=montage.review.notes(),
        )
        if better is None:
            return
        try:
            await check([better])
        except ProviderError:
            return
        if not better.approved:
            return
        better.retouched = True
        second = await render(better)
        if second is None or second.review is None:
            return
        note["after"] = second.review.score
        if second.review.score > montage.review.score:
            ready[position] = second

    for batch_no in range(1, MONTAGE_MAX_BATCHES + 1):
        missing = target - len(ready)
        if missing <= 0 or not queue:
            break
        size = missing + (MONTAGE_SPARE_CLIPS if batch_no == 1 else 1)
        batch, queue = queue[:size], queue[size:]
        if not await holds("batch", run_batch(batch_no, batch)):
            break

    # 5. Retouch the clips about to be delivered that a stranger did not love.
    ready.sort(key=lambda m: m.rank, reverse=True)
    for position, montage in enumerate(ready[:target]):
        if len(retouches) >= settings.montage_retouches * target or montage.review is None or (
            montage.review.score >= MONTAGE_RETOUCH_BELOW
        ):
            continue
        if not await holds("retouch", retouch(position, montage)):
            break
    report["retouches"] = retouches

    # 6. Deliver the best, best first.
    clips_saved = 0
    if ready:
        await step("rendering", "render")
    for montage in sorted(ready, key=lambda m: m.rank, reverse=True)[:target]:
        record = montage_editor.edit_record(montage.edit)
        record["review"] = montage.review.as_dict() if montage.review else None
        _amend_manifest(montage.delivered.manifest_path, {"montage": record})
        outcome = await _save_clip(
            pool=pool, ctx=ctx, cand=montage.cand, candidate_idx=montage.candidate_idx,
            clip_idx=clips_saved, out_clip=montage.out_clip, delivered=montage.delivered,
            log_ctx=log_ctx, clip_fields={"montage": record},
        )
        outcome["montage"] = {"structure": montage.edit.structure,
                              "score": montage.review.score if montage.review else None}
        outcomes.append(outcome)
        clips_saved += 1
    report.update(clips=clips_saved, renders=renders, rejected=report["rejected"][-60:],
                  structures=[m.edit.structure for m in ready])
    log_ctx.info("montage.done", clips=clips_saved, renders=renders, retouches=len(retouches))
    return clips_saved, outcomes


# =============================================================
# The editor (SELECTION_METHOD=v4, v4/product.py)
# =============================================================


async def _run_v4(
    *,
    pool: asyncpg.Pool,
    ctx: JobContext,
    primary: LLMProvider,
    fallback: LLMProvider | None,
    source_duration: float,
    source_digest: str,
    log_ctx,
) -> tuple[int, list[dict]]:
    """The editor asks its own models, and waits for them longer than the other methods do."""

    async def follow(status: str, step: str) -> None:
        async with pool.acquire() as conn:
            await _set_status(
                conn, ctx.job_id, token=ctx.run_token, status=status, current_step=step
            )

    try:
        return await make_clips(
            pool=pool, ctx=ctx, provider=OpenRouterProvider(timeout_seconds=door.TIMEOUT),
            settings=get_settings(), source_digest=source_digest, follow=follow, log_ctx=log_ctx,
        )
    except NothingToEdit as exc:
        raise PipelineFailure(
            "no_clips_selected", "edit", "No scene of this video can stand alone."
        ) from exc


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
