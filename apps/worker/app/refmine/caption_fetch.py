"""Slow, bounded reader of public automatic captions and replay curves. No media.

Every video is asked for once, whatever the outcome. Requests are spaced by a random
delay; the first refusal for rate (HTTP 429, or a bot check) stops everything and the
stop is remembered, so a restart does not try again behind the operator's back.
"""

from __future__ import annotations

import json
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class CaptionStop(RuntimeError):
    """The platform asked us to slow down, or the study's allowance is used up."""


@dataclass(frozen=True)
class CaptionResult:
    video_id: str
    status: str  # "ok", "no_captions" or "unavailable"
    language: str | None = None
    path: str | None = None
    duration_s: float | None = None
    replay: tuple[tuple[float, float, float], ...] = ()


class Pace:
    """At most one request every ``low`` to ``high`` seconds."""

    def __init__(
        self,
        low: float = 4,
        high: float = 8,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        seed: int | None = None,
    ) -> None:
        self._low, self._high = low, high
        self._clock, self._sleep = clock, sleep
        self._random = random.Random(seed)
        self._last: float | None = None
        self.requests = 0

    def wait(self) -> None:
        if self._last is not None:
            left = self._last + self._random.uniform(self._low, self._high) - self._clock()
            if left > 0:
                self._sleep(left)
        self._last = self._clock()
        self.requests += 1


def pick_track(info: dict[str, Any], language: str) -> tuple[str, str] | None:
    """(language key, json3 url) of the original spoken track, never a translation."""
    tracks = info.get("automatic_captions") or {}
    spoken = (info.get("language") or language).split("-")[0]
    if spoken != language:
        return None
    for key in (f"{language}-orig", language):
        for entry in tracks.get(key) or []:
            if entry.get("ext") == "json3" and entry.get("url") and "tlang=" not in entry["url"]:
                return key, entry["url"]
    return None


def refused(error: BaseException) -> bool:
    text = str(error).lower()
    return (
        getattr(error, "status", None) == 429
        or getattr(getattr(error, "cause", None), "status", None) == 429
        or "429" in text
        or "too many requests" in text
        or "not a bot" in text
    )


class CaptionReader:
    def __init__(
        self,
        folder: Path,
        *,
        allowance: int = 200,
        pace: Pace | None = None,
        extractor: Any = None,
    ) -> None:
        self.folder = folder
        self.allowance = allowance
        self.pace = pace or Pace()
        self.asked = folder / "asked.jsonl"
        self.stop_file = folder / "STOPPED"
        folder.mkdir(parents=True, exist_ok=True)
        self._cache: dict[str, CaptionResult] = {}
        if self.asked.is_file():
            for line in self.asked.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                row["replay"] = tuple(tuple(p) for p in row["replay"])
                self._cache[row["video_id"]] = CaptionResult(**row)
        self._extractor = extractor

    @property
    def used(self) -> int:
        return len(self._cache)

    def cached(self, video_id: str) -> CaptionResult | None:
        return self._cache.get(video_id)

    def results(self) -> list[CaptionResult]:
        return list(self._cache.values())

    def _client(self) -> Any:
        if self._extractor is None:
            import yt_dlp

            pace = self.pace

            class Paced(yt_dlp.YoutubeDL):
                refusal: BaseException | None = None

                def urlopen(self, request):  # every request goes through the pace
                    if self.refusal is not None:
                        raise self.refusal
                    pace.wait()
                    try:
                        return super().urlopen(request)
                    except Exception as exc:
                        if refused(exc):  # yt-dlp may swallow it: keep it
                            self.refusal = exc
                        raise

            self._extractor = Paced(
                {
                    "quiet": True,
                    "no_warnings": True,
                    "skip_download": True,
                    "ignore_no_formats_error": True,
                    "retries": 0,
                    "extractor_retries": 0,
                    "cachedir": False,
                    "extractor_args": {
                        "youtube": {"skip": ["dash", "hls", "translated_subs"]},
                    },
                }
            )
        return self._extractor

    def _stop(self, error: BaseException) -> CaptionStop:
        self.stop_file.write_text(str(error)[:300], encoding="utf-8")
        return CaptionStop(str(error)[:300])

    def fetch(self, video_id: str, language: str = "fr") -> CaptionResult:
        if video_id in self._cache:
            return self._cache[video_id]
        if self.stop_file.exists():
            raise CaptionStop("stopped_earlier")
        if self.used >= self.allowance:
            raise CaptionStop(f"allowance:{self.allowance}")
        client = self._client()
        try:
            info = client.extract_info(
                f"https://www.youtube.com/watch?v={video_id}", download=False, process=False
            )
            track = pick_track(info, language)
            payload = client.urlopen(track[1]).read() if track else b""
            if getattr(client, "refusal", None) is not None:
                raise client.refusal
        except Exception as exc:  # yt-dlp wraps many error types
            if refused(exc) or getattr(client, "refusal", None) is not None:
                raise self._stop(exc) from exc
            return self._remember(CaptionResult(video_id, "unavailable"))
        replay = tuple(
            (float(p["start_time"]), float(p["end_time"]), float(p["value"]))
            for p in info.get("heatmap") or []
        )
        duration = info.get("duration")
        if not track or not payload:
            return self._remember(
                CaptionResult(video_id, "no_captions", None, None, duration, replay)
            )
        path = self.folder / f"{video_id}.json3"
        path.write_bytes(payload)
        return self._remember(CaptionResult(video_id, "ok", track[0], str(path), duration, replay))

    def _remember(self, result: CaptionResult) -> CaptionResult:
        self._cache[result.video_id] = result
        with self.asked.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(result.__dict__, ensure_ascii=False) + "\n")
        return result
