"""Bounded, anonymous metadata/caption extraction. Never downloads video or audio."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import sys
import tempfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import structlog

from ..budget import Budget
from ..captions import analyze_captions, parse_json3, parse_vtt
from ..models import (
    EVIDENCE_TTL,
    Evidence,
    ResearchError,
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
_THROTTLED = re.compile(rb"HTTP Error 429|Too Many Requests|not a bot", re.IGNORECASE)
# yt-dlp names the posts that have no title. Nobody wrote these words.
_INVENTED_TITLE = re.compile(r"Video by .+|\w+ video #\S+")
_PARSERS = {".json3": parse_json3, ".vtt": parse_vtt, ".srt": parse_vtt}


def _platform(url: str) -> str:
    return next(name for name in ("youtube", "tiktok", "instagram") if f"{name}.com/" in url)


def _youtube_kind(metadata: dict) -> str:
    """The page knows what the official API does not say: whether it is really a Short."""
    known = metadata.get("media_type")
    return "youtube_short" if known in (None, "short") else "youtube_video"


def _spoken_track(tracks: list[str], declared: str | None, platform: str, lang: str) -> str:
    """The track of the language spoken in the video. The others are dubs or translations."""
    if declared:
        tracks = [t for t in tracks if t[:2] == declared[:2]] or tracks
    elif platform == "tiktok":
        # TikTok translates foreign videos into English and does not say which is which.
        tracks = [t for t in tracks if t[:2] != "en"] or tracks
    return next((t for t in tracks if t[:2] == lang), tracks[0])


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
    """One instance per run: it stops asking a platform that refuses."""

    def __init__(self, settings: NicheSettings, budget: Budget | None = None) -> None:
        self.settings = settings
        self.budget = budget
        self.refusals: Counter[str] = Counter()

    def _command(self, url: str, languages: str, temporary: str) -> list[str]:
        captions = (
            ["--write-subs", "--write-auto-subs", "--sub-langs", languages]
            if self.settings.niche_captions_enabled
            else []
        )
        return [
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
            *captions,
            "--sub-format",
            "json3/vtt/srt",
            # A caption file that fails must not lose the metadata already read.
            "--ignore-errors",
            "--ignore-no-formats-error",
            "--extractor-args",
            "youtube:skip=hls,dash,translated_subs",
            "--dump-single-json",
            "--no-simulate",
            "--no-progress",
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

    async def _run(self, command: list[str], temporary: str) -> tuple[bytes, bytes, int]:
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
            raise ResearchError("metadata_unavailable", "Metadata extractor cannot start.") from exc
        limit = self.settings.niche_ytdlp_max_output_bytes
        tasks = [
            asyncio.create_task(_read_bounded(process.stdout, limit)),
            asyncio.create_task(_read_bounded(process.stderr, limit)),
            asyncio.create_task(process.wait()),
        ]
        try:
            return await asyncio.wait_for(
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

    async def _extract(
        self, url: str, lang: str, *, known_language: bool = False
    ) -> tuple[str, dict, VideoAnalysis]:
        """Final canonical URL, raw metadata and observations of one video."""
        url = inspiration_url(url)
        if lang not in ("fr", "en"):
            raise ResearchError("metadata_invalid_language", "Unsupported subtitle language.")
        platform = _platform(url)
        if self.refusals[platform] >= self.settings.niche_throttle_limit:
            raise ResearchError("metadata_throttled", "The platform refuses further requests.")
        # On YouTube, "-orig" is the spoken language. Any other name may be one of 150
        # machine translations, which YouTube refuses to anonymous clients.
        languages = "fr.*,en.*"
        if platform == "youtube":
            languages = f"{lang}-orig" if known_language else "fr-orig,en-orig"
        with tempfile.TemporaryDirectory(prefix="niche-metadata-") as temporary:
            stdout, stderr, returncode = await self._run(
                self._command(url, languages, temporary), temporary
            )
            if self.budget is not None:
                self.budget.record_response("yt_dlp", stdout)
            throttled = _THROTTLED.search(stderr) is not None
            # An isolated refusal is common. Several in a row mean that the platform wants
            # this address to stop.
            self.refusals[platform] = self.refusals[platform] + 1 if throttled else 0
            if throttled:
                log.warning("niche.metadata_throttled", platform=platform)
            if returncode == REFUSED:
                log.warning("niche.destination_refused", platform=platform)
            try:
                metadata = json.loads(stdout)
                if not isinstance(metadata, dict) or metadata.get("_type", "video") != "video":
                    raise ValueError("not an individual video")
                # Without access to a video, YouTube's extractor returns an empty shell
                # that looks like a success.
                if platform == "youtube" and metadata.get("availability") != "public":
                    raise ValueError("not a public video")
                final_url = inspiration_url(metadata.get("webpage_url", url))
                if is_share_link(final_url) or (final_url != url and not is_share_link(url)):
                    raise ValueError("unexpected video")
            except (TypeError, ValueError) as exc:
                raise ResearchError(
                    "metadata_throttled" if throttled else "metadata_unavailable",
                    "Public metadata is unavailable.",
                ) from exc
            analysis = self._captions(Path(temporary), metadata.get("language"), platform, lang)
            analysis.fetched_at = datetime.now(UTC)
            if throttled:
                analysis.limitations.append("metadata_throttled")
            return final_url, metadata, analysis

    def _captions(self, folder: Path, declared, platform: str, lang: str) -> VideoAnalysis:
        if not self.settings.niche_captions_enabled:
            return VideoAnalysis(limitations=["captions_disabled", "no_visual_or_audio_analysis"])
        files = {
            path.name.removeprefix("source.").removesuffix(path.suffix): path
            for path in sorted(folder.glob("source.*"))
            if path.suffix in _PARSERS and path.is_file() and not path.is_symlink()
        }
        if not files:
            return VideoAnalysis(
                limitations=["captions_unavailable", "no_visual_or_audio_analysis"]
            )
        declared = declared if isinstance(declared, str) else None
        track = _spoken_track(list(files), declared, platform, lang)
        limit = self.settings.niche_subtitle_max_bytes
        with files[track].open("rb") as handle:
            content = handle.read(limit + 1)
        if len(content) > limit:
            return VideoAnalysis(limitations=["captions_too_large", "no_visual_or_audio_analysis"])
        try:
            captions = _PARSERS[files[track].suffix](content)
        except (KeyError, TypeError, ValueError, AttributeError):
            log.warning("niche.captions_unreadable", platform=platform)
            return VideoAnalysis(limitations=["captions_unreadable", "no_visual_or_audio_analysis"])
        analysis = analyze_captions(
            captions, track, self.settings, word_timing=files[track].suffix == ".json3"
        )
        if len(files) > 1 and declared is None:
            analysis.limitations.append("captions_may_be_translated")
        return analysis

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
            platform = _platform(url)
            kind = {"tiktok": "tiktok_video", "instagram": "instagram_reel"}.get(platform)
            if (
                platform == "youtube"
                and metrics.get("duration_seconds", 0)
                > self.settings.niche_short_max_duration_seconds
            ):
                raise ValueError("not a short video")
            description = str(metadata.get("description") or "")
            channel = clean_untrusted_text(
                metadata.get("channel") or metadata.get("uploader") or "", 200
            )
            title = metadata["title"]
            if _INVENTED_TITLE.fullmatch(title):
                title = next((line for line in description.splitlines() if line.strip()), channel)
            excerpt = clean_untrusted_text(description, self.settings.niche_excerpt_chars)
            return Evidence(
                kind=kind or _youtube_kind(metadata),
                source="client_inspiration",
                provider="yt_dlp",
                url=url,
                title=clean_untrusted_text(title, 500),
                channel=channel or None,
                published_at=published,
                metrics=metrics,
                analysis=analysis,
                fetched_at=now,
                expires_at=now + EVIDENCE_TTL,
                excerpt=excerpt,
                content_hash=_content_hash(excerpt, analysis),
            )
        except (ValueError, TypeError, OverflowError, OSError) as exc:
            raise ResearchError(
                "metadata_invalid_response", "Public metadata is malformed."
            ) from exc

    async def enrich(self, evidence: Evidence, lang: str) -> Evidence:
        """Add what only the public page says. Official statistics stay authoritative."""
        kind, analysis = evidence.kind, None
        if not self.settings.niche_captions_enabled:
            analysis = VideoAnalysis(
                limitations=["captions_disabled", "no_visual_or_audio_analysis"]
            )
        else:
            try:
                _url, metadata, analysis = await self._extract(
                    evidence.url, lang, known_language=True
                )
                kind = _youtube_kind(metadata)
            except ResearchError as exc:
                log.warning("niche.captions_unavailable", code=exc.code)
                analysis = VideoAnalysis(limitations=[exc.code, "no_visual_or_audio_analysis"])
        if analysis.fetched_at is None:
            # The official API gives a duration, not a format.
            analysis.limitations.append("short_format_unverified")
        return evidence.model_copy(
            update={
                "kind": kind,
                "analysis": analysis,
                "content_hash": _content_hash(evidence.excerpt, analysis),
            }
        )


def _content_hash(excerpt: str, analysis: VideoAnalysis) -> str:
    content = {"excerpt": excerpt, "analysis": analysis.model_dump(mode="json")}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
