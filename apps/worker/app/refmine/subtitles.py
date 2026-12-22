"""YouTube automatic captions (json3) and a token-level agreement measure."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path


@dataclass(frozen=True)
class TimedToken:
    text: str
    start_s: float


def parse_json3(path: Path) -> list[TimedToken]:
    """Word tokens with their start time. Line-break events are ignored."""
    data = json.loads(path.read_text(encoding="utf-8"))
    tokens = []
    for event in data.get("events") or []:
        base = float(event.get("tStartMs") or 0) / 1000
        for seg in event.get("segs") or []:
            text = str(seg.get("utf8") or "").strip()
            if not text or text == "\n":
                continue
            start = base + float(seg.get("tOffsetMs") or 0) / 1000
            for word in text.split():
                tokens.append(TimedToken(word, start))
    tokens.sort(key=lambda t: t.start_s)
    return tokens


def normalize(text: str) -> list[str]:
    """Casefolded word atoms; elisions split so "j'ai" == "j ai"."""
    text = unicodedata.normalize("NFKC", text).casefold().replace("\u2019", "'")
    text = re.sub(r"[^\w']+", " ", text)
    atoms = []
    for word in text.split():
        atoms.extend(a for a in re.split(r"'+", word) if a)
    return atoms


@dataclass(frozen=True)
class Agreement:
    reference_tokens: int
    model_tokens: int
    precision: float
    recall: float
    f1: float
    sequence_ratio: float


def agreement(
    model_text: str,
    tokens: list[TimedToken],
    *,
    window_s: float = 3.0,
    tolerance_s: float = 0.5,
) -> Agreement:
    """Compare a model's "first 3 seconds" with the captions of the same window.

    Recall uses captions starting before ``window_s``; precision accepts model words
    found in captions up to ``window_s + tolerance_s`` (a word that starts at 2.9 s
    may be reported or not). Counts are multiset matches.
    """
    reference = normalize(" ".join(t.text for t in tokens if t.start_s < window_s))
    widened = normalize(" ".join(t.text for t in tokens if t.start_s < window_s + tolerance_s))
    model = normalize(model_text)

    def matched(a: list[str], b: list[str]) -> int:
        pool: dict[str, int] = {}
        for token in b:
            pool[token] = pool.get(token, 0) + 1
        hits = 0
        for token in a:
            if pool.get(token):
                pool[token] -= 1
                hits += 1
        return hits

    precision = matched(model, widened) / len(model) if model else float(not reference)
    recall = matched(reference, model) / len(reference) if reference else float(not model)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    ratio = (
        SequenceMatcher(a=model, b=reference, autojunk=False).ratio() if model or reference else 1.0
    )
    return Agreement(len(reference), len(model), precision, recall, f1, ratio)
