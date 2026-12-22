"""Bounded, anonymous metadata/subtitle extraction. Never downloads video or audio."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import structlog

from ..budget import Budget
from ..models import (
    EVIDENCE_TTL,
    Evidence,
    ResearchError,
    SubtitleCue,
    VideoAnalysis,
    add_view_velocity,
    inspiration_url,
    is_share_link,
)
from ..settings import NicheSettings
from ..validator import clean_untrusted_text
from .ytdlp_guard import REFUSED

log = structlog.get_logger()
_GUARD = Path(__file__).with_name("ytdlp_guard.py")
# Never "generic": it would fetch any address a page points to.
_EXTRACTORS = "youtube,TikTok,Instagram,vm.tiktok"
_LANGUAGES = {
    "fr": ("fr", "fr-FR", "fr-CA", "fra-FR", "en", "en-US", "en-GB", "eng-US"),
    "en": ("en", "en-US", "en-GB", "eng-US"),
}
_STAMP = r"(?:\d+:)?\d{2}:\d{2}[.,]\d{3}"
_TIMING = re.compile(rf"^({_STAMP})\s+-->\s+({_STAMP})(?:\s.*)?$")
_CTA = re.compile(
    r"\b(?:abonne[rz]?|abonnez[- ]vous|abonne[- ]toi|suivez|suis[- ]moi|"
    r"commente[rz]?|partage[rz]?|lien en bio|subscribe|follow|comment|share|link in bio)\b",
    re.IGNORECASE,
)


def parse_vtt(text: str) -> list[SubtitleCue]:
    """Parse VTT/SRT cues, ignoring headers/styles and duplicate rolling captions."""
    lines = text.replace("\r\n", "\n").splitlines()
    cues = []
    index = 0

    def seconds(stamp: str) -> float:
        parts = [float(p) for p in stamp.replace(",", ".").split(":")]
        return sum(p * 60**i for i, p in enumerate(reversed(parts)))

    while index < len(lines):
        timing = _TIMING.fullmatch(lines[index].strip())
        index += 1
        if timing is None:
            continue
        parts = []
        while index < len(lines) and lines[index].strip():
            parts.append(lines[index])
            index += 1
        start, end = seconds(timing[1]), seconds(timing[2])
        content = clean_untrusted_text(" ".join(parts), 400)
        if end > start and content:
            cue = SubtitleCue(start_seconds=start, end_seconds=end, text=content)
            if not cues or cues[-1].text != cue.text:
                cues.append(cue)
    return sorted(cues, key=lambda c: (c.start_seconds, c.end_seconds))


def analyze_subtitles(
    cues: list[SubtitleCue], lang: str | None, settings: NicheSettings
) -> VideoAnalysis:
    if not cues:
        return VideoAnalysis(limitations=["subtitles_unavailable", "no_visual_or_audio_analysis"])
    hook = clean_untrusted_text(
        " ".join(c.text for c in cues if c.start_seconds < settings.niche_hook_seconds), 400
    )
    cta = next((c.text for c in reversed(cues) if _CTA.search(c.text)), None)
    limit = settings.niche_subtitle_max_cues
    indices = sorted({round(i * (len(cues) - 1) / (limit - 1)) for i in range(limit)})
    sampled, size = [], 0
    for index in indices:
        cue = cues[index]
        if size + len(cue.text) <= settings.niche_subtitle_max_chars:
            sampled.append(cue)
            size += len(cue.text)
    return VideoAnalysis(
        subtitles_status="available",
        subtitle_language=lang,
        subtitle_cues=sampled,
        hook_text=hook or None,
        cta_text=cta,
        limitations=[
            "subtitle_sample_not_full_transcript",
            "hook_uses_overlapping_subtitle_cues",
            "cta_is_text_match_not_verified_intent",
            "no_visual_or_audio_analysis",
        ],
    )


async def _read_bounded(stream, limit: int) -> bytes:
    chunks, size = [], 0
    while True:
        chunk = await stream.read(min(65536, limit + 1 - size))
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)
        size += len(chunk)
        if size > limit:
            raise ResearchError("metadata_output_too_large", "Metadata output exceeded its limit.")


class YtDlpMetadataProvider:
    def __init__(self, settings: NicheSettings, budget: Budget | None = None) -> None:
        self.settings = settings
        self.budget = budget

    async def _extract(self, url: str, lang: str) -> tuple[str, dict, VideoAnalysis]:
        """Final canonical URL, raw metadata and observations of one video."""
        url = inspiration_url(url)
        if lang not in ("fr", "en"):
            raise ResearchError("metadata_invalid_language", "Unsupported subtitle language.")
        with tempfile.TemporaryDirectory(prefix="niche-metadata-") as temporary:
            command = [
                sys.executable,
                "-I",
                str(_GUARD),
                "--use-extractors",
                _EXTRACTORS,
                "--proxy",
                "",
                "--no-js-runtimes",
                "--no-remote-components",
                "--ignore-config",
                "--no-plugin-dirs",
                "--no-cache-dir",
                "--no-playlist",
                "--no-cookies",
                "--no-cookies-from-browser",
                "--skip-download",
                "--write-subs",
                "--write-auto-subs",
                "--sub-langs",
                ",".join(_LANGUAGES[lang]),
                "--sub-format",
                "vtt/srt",
                "--dump-single-json",
                "--no-simulate",
                "--no-progress",
                "--no-warnings",
                "--quiet",
                "--retries",
                "0",
                "--extractor-retries",
                "0",
                "--file-access-retries",
                "0",
                "--socket-timeout",
                str(self.settings.niche_ytdlp_socket_timeout_seconds),
                "--paths",
                temporary,
                "--output",
                "source.%(ext)s",
                "--",
                url,
            ]
            try:
                process = await asyncio.create_subprocess_exec(
                    *command,
                    cwd=temporary,
                    # Nothing inherited: the worker's own environment holds the database
                    # URL and the provider keys, and may define a proxy.
                    env={"PATH": "/usr/bin:/bin", "HOME": temporary, "TMPDIR": temporary},
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            except OSError as exc:
                raise ResearchError(
                    "metadata_unavailable", "Metadata extractor cannot start."
                ) from exc
            tasks = [
                asyncio.create_task(
                    _read_bounded(process.stdout, self.settings.niche_ytdlp_max_output_bytes)
                ),
                asyncio.create_task(
                    _read_bounded(process.stderr, self.settings.niche_ytdlp_max_output_bytes)
                ),
                asyncio.create_task(process.wait()),
            ]
            try:
                stdout, _stderr, returncode = await asyncio.wait_for(
                    asyncio.gather(*tasks), timeout=self.settings.niche_ytdlp_timeout_seconds
                )
            except TimeoutError as exc:
                raise ResearchError("metadata_timeout", "Metadata extraction timed out.") from exc
            finally:
                if process.returncode is None:
                    process.kill()
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await process.wait()
            if returncode == REFUSED:
                log.warning("niche.destination_refused", platform=url.split("/")[2])
            try:
                if self.budget is not None:
                    self.budget.record_response("yt_dlp", stdout)
                metadata = json.loads(stdout)
                if not isinstance(metadata, dict) or metadata.get("_type", "video") != "video":
                    raise ValueError("not an individual video")
                final_url = inspiration_url(metadata.get("webpage_url", url))
                if is_share_link(final_url) or (final_url != url and not is_share_link(url)):
                    raise ValueError("unexpected video")
            except (TypeError, ValueError) as exc:
                raise ResearchError(
                    "metadata_unavailable", "Public metadata is unavailable."
                ) from exc
            cues, subtitle_language = [], None
            for language in _LANGUAGES[lang]:
                for extension in ("vtt", "srt"):
                    path = Path(temporary) / f"source.{language}.{extension}"
                    if path.is_file() and not path.is_symlink():
                        with path.open("rb") as handle:
                            content = handle.read(self.settings.niche_subtitle_max_bytes + 1)
                        if len(content) > self.settings.niche_subtitle_max_bytes:
                            raise ResearchError(
                                "subtitle_too_large", "Subtitles exceeded their limit."
                            )
                        cues = parse_vtt(content.decode("utf-8", errors="replace"))
                        if cues:
                            subtitle_language = language
                            break
                if cues:
                    break
            analysis = analyze_subtitles(cues, subtitle_language, self.settings)
            analysis.fetched_at = datetime.now(UTC)
            if returncode:
                # yt-dlp can emit usable metadata before a subtitle request fails.
                log.warning("niche.subtitle_fetch_failed", code="subtitle_fetch_failed")
                analysis.limitations.append("subtitle_fetch_failed")
            return final_url, metadata, analysis

    async def collect(self, url: str, lang: str) -> Evidence:
        url, metadata, analysis = await self._extract(url, lang)
        now = datetime.now(UTC)
        try:
            if not isinstance(metadata.get("title"), str):
                raise ValueError("missing title")
            metrics = {}
            for key in ("view_count", "like_count", "comment_count", "duration"):
                value = metadata.get(key)
                if value is None:
                    continue
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    raise ValueError("invalid metric")
                if key != "duration" and type(value) is not int:
                    raise ValueError("noninteger count")
                metrics["duration_seconds" if key == "duration" else key] = value
            published = None
            timestamp = metadata.get("timestamp")
            if timestamp is not None:
                if type(timestamp) not in (int, float) or not math.isfinite(timestamp):
                    raise ValueError("invalid timestamp")
                published = datetime.fromtimestamp(timestamp, UTC)
            elif metadata.get("upload_date"):
                published = datetime.strptime(metadata["upload_date"], "%Y%m%d").replace(tzinfo=UTC)
                analysis.limitations.append("publication_date_day_precision")
            if published and published > now:
                raise ValueError("future publication date")
            metrics = add_view_velocity(metrics, published, now)
            kind = (
                "youtube_short"
                if "youtube.com/" in url
                else "tiktok_video"
                if "tiktok.com/" in url
                else "instagram_reel"
            )
            if (
                kind == "youtube_short"
                and metrics.get("duration_seconds", 0)
                > self.settings.niche_short_max_duration_seconds
            ):
                raise ValueError("not a short video")
            excerpt = clean_untrusted_text(
                metadata.get("description", ""), self.settings.niche_excerpt_chars
            )
            return Evidence(
                kind=kind,
                source="client_inspiration",
                provider="yt_dlp",
                url=url,
                title=clean_untrusted_text(metadata["title"], 500),
                channel=clean_untrusted_text(
                    metadata.get("channel") or metadata.get("uploader") or "", 200
                )
                or None,
                published_at=published,
                metrics=metrics,
                analysis=analysis,
                fetched_at=now,
                expires_at=now + EVIDENCE_TTL,
                excerpt=excerpt,
                content_hash=hashlib.sha256(
                    json.dumps(
                        {"excerpt": excerpt, "analysis": analysis.model_dump(mode="json")},
                        sort_keys=True,
                    ).encode()
                ).hexdigest(),
            )
        except (ValueError, TypeError, OverflowError, OSError) as exc:
            raise ResearchError(
                "metadata_invalid_response", "Public metadata is malformed."
            ) from exc

    async def enrich(self, evidence: Evidence, lang: str) -> Evidence:
        """Keep official API statistics and their collection date authoritative."""
        try:
            _url, _metadata, analysis = await self._extract(evidence.url, lang)
        except ResearchError as exc:
            log.warning("niche.subtitle_unavailable", code=exc.code)
            analysis = VideoAnalysis(limitations=[exc.code, "no_visual_or_audio_analysis"])
        return evidence.model_copy(
            update={
                "analysis": analysis,
                "content_hash": hashlib.sha256(
                    json.dumps(
                        {"excerpt": evidence.excerpt, "analysis": analysis.model_dump(mode="json")},
                        sort_keys=True,
                    ).encode()
                ).hexdigest(),
            }
        )
