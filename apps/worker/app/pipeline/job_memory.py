"""What a video keeps from one attempt to the next, outside the folder of an attempt.

An attempt can stop half way: the worker restarts, a provider goes away. What it already paid for
is still there when the next one begins, and leaves with the video when it ends for good.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict
from pathlib import Path
from typing import Any

import structlog

from ..models import Transcript, TranscriptSentence, TranscriptWord

log = structlog.get_logger()

SAME_VIDEO_SECONDS = 0.5  # two downloads of one video may differ by a few pictures


class JobMemory:
    """A disk that fails costs money, never the video: what cannot be read is done again."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def read(self, name: str) -> Any:
        try:
            return json.loads((self.folder / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def write(self, name: str, value: Any) -> None:
        path = self.folder / f"{name}.json"
        half = path.with_suffix(".half")
        try:
            self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            half.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
            os.replace(half, path)
        except (OSError, ValueError) as exc:
            log.warning("pipeline.memory_not_written", name=name, error=type(exc).__name__)

    def forget(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)

    def read_transcript(self, duration: float) -> Transcript | None:
        kept = self.read("transcript")
        if not kept or abs(kept["duration"] - duration) > SAME_VIDEO_SECONDS:
            return None
        raw = kept["transcript"]
        return Transcript(
            text=raw["text"],
            words=[TranscriptWord(**word) for word in raw["words"]],
            language=raw["language"],
            sentences=[TranscriptSentence(**sentence) for sentence in raw["sentences"]],
            asr_backend=raw["asr_backend"],
        )

    def write_transcript(self, transcript: Transcript, duration: float) -> None:
        self.write("transcript", {"duration": duration, "transcript": asdict(transcript)})
