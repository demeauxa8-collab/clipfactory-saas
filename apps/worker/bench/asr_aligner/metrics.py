"""Pure measurements. Raw ASR timings are never repaired before measurement."""

from __future__ import annotations

import math
import random
import re
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from itertools import pairwise


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    end: float

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("empty word")
        if not all(math.isfinite(x) for x in (self.start, self.end)):
            raise ValueError("non-finite timestamp")
        if self.start < 0 or self.end < self.start:
            raise ValueError("invalid timestamp interval")


def parse_words(payload: dict) -> list[Word]:
    """Accept top-level or segment-nested verbose_json, fail on malformed words."""
    entries = payload.get("words")
    if not entries:
        entries = [w for s in payload.get("segments", []) for w in s.get("words", [])]
    if not entries:
        raise ValueError("no word timestamps")
    return [
        Word(str(w.get("word", w.get("text", ""))).strip(), float(w["start"]), float(w["end"]))
        for w in entries
    ]


def timing_metrics(words: list[Word], duration: float, epsilon: float = 1e-6) -> dict:
    if not math.isfinite(duration) or not math.isfinite(epsilon) or duration <= 0 or epsilon < 0:
        raise ValueError("positive duration and nonnegative epsilon required")
    gaps = [b.start - a.end for a, b in pairwise(words)]
    zeros = sum(abs(g) <= epsilon for g in gaps)
    nulls = sum(w.end - w.start <= epsilon for w in words)
    return {
        "words": len(words),
        "gaps": len(gaps),
        "zero_gaps": zeros,
        "zero_gap_fraction": zeros / len(gaps) if gaps else None,
        "zero_duration_words": nulls,
        "zero_duration_fraction": nulls / len(words) if words else None,
        "overlapping_gaps": sum(g < -epsilon for g in gaps),
        "out_of_order_starts": sum(b.start < a.start for a, b in pairwise(words)),
        "out_of_audio_words": sum(w.end > duration + 0.05 for w in words),
        "first_start": words[0].start if words else None,
        "last_end": words[-1].end if words else None,
    }


def normalize_tokens(text: str) -> list[str]:
    """Case/Unicode/punctuation normalization; clitics split, accents retained.

    No number expansion or removal of fillers. Elisions are measured separately
    so c'est and c + 'est do not unfairly change WER tokenization.
    """
    text = unicodedata.normalize("NFC", text).casefold()
    return re.findall(r"[^\W_]+", text, flags=re.UNICODE)


def lexical_metrics(text: str, words: list[Word], language: str) -> dict:
    normalized = text.replace("\u2019", "'").replace("\u2018", "'")
    prefixes = r"(?:j|l|d|c|s|n|m|t|qu|jusqu|puisqu|lorsqu)"
    joined = len(re.findall(rf"\b{prefixes}'[^\W\d_]+", normalized, re.I))
    split = 0
    if language == "fr":
        for a, b in pairwise(words):
            left = a.text.strip().casefold().replace("\u2019", "'").replace("\u2018", "'")
            if re.fullmatch(prefixes + "'?", left):
                if re.match(r"^'?[aeiouyhàâéèêëîïôùûüœ]", b.text.casefold().replace("\u2019", "'")):
                    split += 1
    sentence_marks = len(re.findall(r"[.!?…]+", text))
    return {
        "sentence_marks_in_text": sentence_marks,
        "sentence_marks_per_minute": None,  # filled by the caller with audio duration
        "punctuated_word_tokens": sum(bool(re.search(r"[.!?…,;:]", w.text)) for w in words),
        "joined_french_elisions": joined if language == "fr" else None,
        "joined_french_elision_word_tokens": (
            sum(
                bool(re.search(rf"\b{prefixes}'[^\W\d_]+", w.text.replace("\u2019", "'"), re.I))
                for w in words
            )
            if language == "fr"
            else None
        ),
        "possible_split_french_elisions": split if language == "fr" else None,
    }


def wer_counts(reference: str, hypothesis: str) -> dict:
    """Levenshtein counts, with reproducible substitution/deletion/insertion ties."""
    a, b = normalize_tokens(reference), normalize_tokens(hypothesis)
    prev = [(j, 0, 0, j) for j in range(len(b) + 1)]
    for i, token in enumerate(a, 1):
        row = [(i, 0, i, 0)]
        for j, other in enumerate(b, 1):
            cost, s, d, ins = prev[j - 1]
            diagonal = (cost + (token != other), s + (token != other), d, ins)
            cost, s, d, ins = prev[j]
            deletion = (cost + 1, s, d + 1, ins)
            cost, s, d, ins = row[j - 1]
            insertion = (cost + 1, s, d, ins + 1)
            row.append(min((diagonal, deletion, insertion), key=lambda x: x[0]))
        prev = row
    edits, substitutions, deletions, insertions = prev[-1]
    return {
        "reference_words": len(a),
        "hypothesis_words": len(b),
        "substitutions": substitutions,
        "deletions": deletions,
        "insertions": insertions,
        "edits": edits,
        "wer": edits / len(a) if a else None,
    }


def majority_reference(transcripts: dict[str, str]) -> dict:
    """Medoid-anchored confusion network with explicit abstention/tie metadata.

    Vote over token spans, including deletions/insertions; never call a tie a
    majority. This draft is not human ground truth. Stable engine IDs break ties.
    """
    if len(transcripts) < 3:
        raise ValueError("at least three independent engines required for voting")
    ids = sorted(transcripts)
    tokens = {k: normalize_tokens(v) for k, v in transcripts.items()}
    medoid = min(
        ids,
        key=lambda k: (sum(wer_counts(transcripts[k], transcripts[j])["edits"] for j in ids), k),
    )
    base = tokens[medoid]
    columns = [[(t,)] for t in base]
    insertions = [[()] for _ in range(len(base) + 1)]
    for engine in ids:
        if engine == medoid:
            continue
        for tag, i, end, j, other_end in SequenceMatcher(
            None, base, tokens[engine], autojunk=False
        ).get_opcodes():
            if tag == "insert":
                insertions[i].append(tuple(tokens[engine][j:other_end]))
            elif tag == "equal":
                for offset in range(end - i):
                    columns[i + offset].append((tokens[engine][j + offset],))
            else:
                # Span replacement assigned once, followed by empty slots.
                columns[i].append(tuple(tokens[engine][j:other_end]))
                for position in range(i + 1, end):
                    columns[position].append(())
    out, votes = [], []
    for position in range(len(base) + 1):
        for kind, choices in (
            ("insertion", insertions[position]),
            ("token", columns[position] if position < len(base) else []),
        ):
            if not choices:
                continue
            choices = choices + [()] * (len(ids) - len(choices))
            counts = Counter(choices)
            winner, count = min(counts.items(), key=lambda p: (-p[1], p[0]))
            out.extend(winner)
            if len(counts) > 1:
                votes.append(
                    {
                        "position": position,
                        "kind": kind,
                        "winner": list(winner),
                        "votes": count,
                        "strict_majority": count > len(ids) / 2,
                        "alternatives": [
                            {"tokens": list(k), "votes": v} for k, v in counts.items()
                        ],
                    }
                )
    return {
        "text": " ".join(out),
        "medoid": medoid,
        "engines": ids,
        "disagreements": votes,
        "status": "unreviewed_majority_draft",
    }


def matched_word_indices(reference: list[Word], hypothesis: list[Word]) -> dict[int, int]:
    """Map only unambiguous exact normalized word spans; never interpolate errors."""

    def flatten(words):
        tokens, indices = [], []
        for i, word in enumerate(words):
            terms = normalize_tokens(word.text)
            tokens.extend(terms)
            indices.extend([i] * len(terms))
        return tokens, indices

    a, ai = flatten(reference)
    b, bi = flatten(hypothesis)
    candidates: dict[int, set[int]] = {}
    for match in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for offset in range(match.size):
            candidates.setdefault(ai[match.a + offset], set()).add(bi[match.b + offset])
    # All lexical pieces of a word must match the same hypothesis word.
    result = {}
    for i, choices in candidates.items():
        if len(choices) == 1:
            j = next(iter(choices))
            if normalize_tokens(reference[i].text) == normalize_tokens(hypothesis[j].text):
                result[i] = j
    return result


def sample_words(words: list[Word], count: int, seed: int) -> list[int]:
    if count < 0:
        raise ValueError("negative sample count")
    candidates = [i for i, w in enumerate(words) if normalize_tokens(w.text)]
    return sorted(random.Random(seed).sample(candidates, min(count, len(candidates))))


def detect_energy_onset(
    audio, sample_rate: int, anchor: float, radius: float = 0.4, frame_ms: float = 5.0
) -> dict:
    """Local energy proxy, not a phonetic word boundary or VAD ground truth.

    A rise must follow >=20 ms of low energy and precede >=20 ms of high
    energy. Continuous speech/music can yield no identifiable onset; do not
    replace missing measurements by zero or by the model's timestamp.
    """
    import numpy as np

    samples = np.asarray(audio, dtype=float)
    if (
        samples.ndim != 1
        or not np.all(np.isfinite(samples))
        or not all(math.isfinite(x) for x in (sample_rate, anchor, radius, frame_ms))
        or sample_rate <= 0
        or anchor < 0
        or radius <= 0
        or frame_ms <= 0
    ):
        raise ValueError("mono audio, positive sample rate/radius/frame required")
    step = max(1, round(sample_rate * frame_ms / 1000))
    lo, hi = (
        max(0, int((anchor - radius) * sample_rate)),
        min(len(samples), int((anchor + radius) * sample_rate)),
    )
    frames = (hi - lo) // step
    if frames < 10:
        return {"onset": None, "reason": "short_window"}
    rms = np.sqrt(np.mean(samples[lo : lo + frames * step].reshape(frames, step) ** 2, axis=1))
    floor, peak = np.percentile(rms, [15, 90])
    if peak < 1e-4 or peak < max(floor, 1e-8) * 2.5:
        return {"onset": None, "reason": "no_energy_contrast"}
    threshold = floor + 0.2 * (peak - floor)
    run = max(1, math.ceil(20 / frame_ms))
    candidates = [
        i
        for i in range(run, frames - run + 1)
        if np.all(rms[i - run : i] < threshold) and np.all(rms[i : i + run] >= threshold)
    ]
    if not candidates:
        return {"onset": None, "reason": "no_isolated_rise"}
    times = [lo / sample_rate + i * step / sample_rate for i in candidates]
    onset = min(times, key=lambda t: abs(t - anchor))
    return {
        "onset": onset,
        "reason": "energy_rise",
        "candidates": len(times),
        "threshold_rms": float(threshold),
        "anchor": anchor,
    }


def onset_summary(errors: list[float]) -> dict:
    import numpy as np

    if not all(math.isfinite(x) for x in errors):
        raise ValueError("non-finite onset error")
    if not errors:
        return {
            "measured": 0,
            "median_signed_ms": None,
            "mae_ms": None,
            "median_absolute_ms": None,
            "p90_absolute_ms": None,
        }
    ms = np.asarray(errors) * 1000
    return {
        "measured": len(errors),
        "median_signed_ms": float(np.median(ms)),
        "mae_ms": float(np.mean(abs(ms))),
        "median_absolute_ms": float(np.median(abs(ms))),
        "p90_absolute_ms": float(np.percentile(abs(ms), 90)),
    }


def consensus_energy_onset(
    audio,
    sample_rate: int,
    starts: list[float],
    min_engines: int,
    max_spread: float,
    radius: float,
    frame_ms: float,
) -> dict:
    """Use native clocks only to find one shared energy proxy for every variant."""
    import statistics

    if min_engines < 2 or not math.isfinite(max_spread) or max_spread <= 0:
        raise ValueError("at least two engines and positive finite spread required")
    if not all(math.isfinite(x) and x >= 0 for x in starts):
        raise ValueError("invalid native onset anchor")
    if len(starts) < min_engines:
        return {"onset": None, "reason": "insufficient_matching_native_engines"}
    if max(starts) - min(starts) > max_spread:
        return {"onset": None, "reason": "native_anchors_disagree"}
    return detect_energy_onset(audio, sample_rate, statistics.median(starts), radius, frame_ms)


def word_dicts(words: list[Word]) -> list[dict]:
    return [asdict(word) for word in words]


def edge_diagnostics(
    words: list[Word], audio, sample_rate: int, edge_seconds: float, silence_db: float
) -> dict:
    """Flag timestamps over silence at the edges; this cannot confirm hallucination.

    Music can conceal hallucinations, and quiet speech can trigger this flag.
    No word is deleted or moved by this diagnostic.
    """
    import numpy as np

    samples = np.asarray(audio, dtype=float)
    if (
        samples.ndim != 1
        or not np.all(np.isfinite(samples))
        or not math.isfinite(sample_rate)
        or sample_rate <= 0
        or not math.isfinite(edge_seconds)
        or edge_seconds <= 0
        or not math.isfinite(silence_db)
        or silence_db >= 0
    ):
        raise ValueError("finite mono audio and valid edge/silence settings required")
    duration = len(samples) / sample_rate
    edges = {"opening": [], "ending": []}
    for word in words:
        for side, inside in (
            ("opening", word.start < edge_seconds),
            ("ending", word.end > duration - edge_seconds),
        ):
            if not inside:
                continue
            lo, hi = max(0, round(word.start * sample_rate)), min(
                len(samples), round(word.end * sample_rate)
            )
            if hi <= lo:
                reason = "unmeasurable_word_interval"
            else:
                rms = float(np.sqrt(np.mean(samples[lo:hi] ** 2)))
                reason = "low_energy" if rms < 10 ** (silence_db / 20) else "audible_energy"
            edges[side].append(reason)
    return {
        side: {"word_intervals": len(values), **dict(Counter(values))}
        for side, values in edges.items()
    }
