"""What a video keeps from one attempt to the next, outside the folder of an attempt.

An attempt can stop half way: the worker restarts, a provider goes away. What it already paid for
is still there when the next one begins, and leaves with the video when it ends for good.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import structlog

from ..models import Transcript, TranscriptSentence, TranscriptWord

log = structlog.get_logger()

FOLDER = "memory"
SAME_VIDEO_SECONDS = 0.5  # two downloads of one video may differ by a few pictures
LEFT_BEHIND_SECONDS = 2 * 86_400.0  # no video is still being tried after two days


class JobMemory:
    """A disk that fails costs money, never the video: what cannot be read is done again."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    @classmethod
    def beside(cls, workdir: str) -> JobMemory:
        """In the folder of the video, next to the one of each attempt."""
        return cls(Path(workdir).parent / FOLDER)

    def read(self, name: str) -> Any:
        try:
            return json.loads((self.folder / f"{name}.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            log.warning("pipeline.memory_not_read", name=name, error=type(exc).__name__)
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

    def read_transcript(self, duration: float, name: str = "transcript") -> Transcript | None:
        """None when it was kept for a sound of another length, or in a shape this version does
        not write: it is transcribed again."""
        kept = self.read(name)
        if kept is None:
            return None
        try:
            if abs(kept["duration"] - duration) > SAME_VIDEO_SECONDS:
                return None
            raw = kept["transcript"]
            words = [TranscriptWord(**word) for word in raw["words"]]
            sentences = [TranscriptSentence(**sentence) for sentence in raw["sentences"]]
            return Transcript(**{**raw, "words": words, "sentences": sentences})
        except (KeyError, TypeError) as exc:
            log.warning("pipeline.memory_not_read", name=name, error=type(exc).__name__)
            return None

    def write_transcript(
        self, transcript: Transcript, duration: float, name: str = "transcript"
    ) -> None:
        self.write(name, {"duration": duration, "transcript": asdict(transcript)})


def sweep(root: str) -> None:
    """Forget the videos whose worker was killed: nobody else will."""
    for folder in Path(root).glob(f"*/{FOLDER}"):
        try:
            if time.time() - folder.stat().st_mtime > LEFT_BEHIND_SECONDS:
                shutil.rmtree(folder, ignore_errors=True)
                folder.parent.rmdir()
        except OSError:
            continue
