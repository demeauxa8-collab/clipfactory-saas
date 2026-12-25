"""Deterministic heuristics. These are flags, not human publishability labels."""

from __future__ import annotations

import random
import re
import unicodedata

ENDING = frozenset(
    (
        "et mais donc si que parce alors car lorsque puisque avec pour de du des un une le la "
        "les au aux and but so if that because when with for of the a an to or"
    ).split()
)
OPENING = frozenset(
    (
        "et mais donc si que parce alors car lorsque puisque and but so if that because when or "
        "ca ceci cela il elle ils elles ce cette ces lui eux on it they he she this "
        "those these them"
    ).split()
)
SENTENCE_TOLERANCE = 0.5


def normalize(word):
    text = unicodedata.normalize("NFKD", word.lower().strip())
    return "".join(c for c in text if c.isalpha() and not unicodedata.combining(c))


def union(intervals):
    result = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    return result


def overlap(intervals, selected):
    return sum(
        max(0, min(b, d) - max(a, c)) for a, b in union(intervals) for c, d in union(selected)
    )


def audience_overlap(segments, heatmap, source_duration, seed=0):
    if not heatmap:
        return None
    top = sorted(heatmap, key=lambda p: (-p["value"], p["start_time"]))[
        : max(1, len(heatmap) // 10)
    ]
    selected = [(p["start_time"], p["end_time"]) for p in top]
    # Keep shot multiplicity: replaying the same passage twice also doubles its
    # playback duration. Only curve buckets are unioned to avoid double counting.
    intervals = [(a, b) for a, b in segments if b > a]
    duration = sum(b - a for a, b in intervals)
    if duration <= 0 or source_duration < duration:
        return None
    rng = random.Random(seed)
    baseline = []
    for _ in range(1000):
        start = rng.uniform(0, source_duration - duration)
        baseline.append(overlap([(start, start + duration)], selected) / duration)
    return {
        "selected_fraction": sum(overlap([(a, b)], selected) for a, b in intervals) / duration,
        "random_same_duration_fraction": sum(baseline) / len(baseline),
        "samples": 1000,
    }


def shots_of(manifest, words):
    """What a clip says, piece by piece: the shots of a compiled edit, or the voice of a
    timeline with the words that each of its pieces holds."""
    if "edl" in manifest:
        return manifest["edl"]["shots"]
    shots = []
    for piece in manifest["timeline"]["voice"]:
        said = [
            i for i, word in enumerate(words)
            if piece["from"] <= 500 * (word["start"] + word["end"]) < piece["to"]
        ]
        if said:
            shots.append({
                "source_in_ms": piece["from"], "source_out_ms": piece["to"],
                "from_word_id": said[0], "to_word_id": said[-1],
            })
    return shots


def clip_metrics(manifest, transcript, heatmap=None, source_duration=0):
    words, sentences = transcript["words"], transcript.get("sentences", [])
    flags = []
    intervals = []
    for shot in shots_of(manifest, words):
        start, end = shot["source_in_ms"] / 1000, shot["source_out_ms"] / 1000
        intervals.append((start, end))
        first, last = words[shot["from_word_id"]], words[shot["to_word_id"]]
        connector = normalize(last["word"]) in ENDING
        boundary = any(
            abs(end - s["end"]) <= SENTENCE_TOLERANCE
            and s.get("text", "").rstrip().rstrip("\"'»”)] ").endswith((".", "?", "!", "…"))
            for s in sentences
        )
        # A start placed on a measured acoustic onset (onset.py) lies inside
        # the previous word's ASR span by design: the audio, not the ASR,
        # says where that word ends. Only the other edges are checked.
        onset_start = shot.get("onset_ms") is not None
        edges = (end,) if onset_start else (start, end)
        cut_word = any(
            w["start"] + 0.001 < edge < w["end"] - 0.001 for edge in edges for w in words
        )
        # Word-level punctuation (what large-v3 returns): the last word itself
        # ends a sentence. The segment-end test above needs short ASR
        # segments and flags almost every large-v3 ending.
        word_terminal = last["word"].rstrip("\"'»”)] ").endswith((".", "?", "!", "…"))
        flags.append(
            {
                "suspended_ending": connector or not boundary,
                "ending_connector": connector,
                "sentence_end_match": boundary,
                "word_sentence_end": word_terminal,
                "suspended_ending_word_level": connector or not word_terminal,
                "dependent_opening": normalize(first["word"]) in OPENING,
                "cut_inside_word": cut_word,
                "starts_on_measured_onset": onset_start,
            }
        )
    qc = manifest["technical_qc"]
    duration = qc["duration_seconds"]
    return {
        "segments": flags,
        "suspended_ending": flags[-1]["suspended_ending"] if flags else None,
        "any_segment_suspended": any(s["suspended_ending"] for s in flags),
        "suspended_ending_word_level": (
            flags[-1]["suspended_ending_word_level"] if flags else None
        ),
        "dependent_opening": flags[0]["dependent_opening"] if flags else None,
        "cut_inside_word": any(s["cut_inside_word"] for s in flags),
        "black_seconds": sum(b - a for a, b in union(qc.get("black_intervals", []))),
        "silence_seconds": sum(b - a for a, b in union(qc.get("silence_intervals", []))),
        "duration_seconds": duration,
        "duration_in_target_15_60": 15 <= duration <= 60,
        "audience_overlap": audience_overlap(intervals, heatmap, source_duration),
    }


_TERMINAL_MARK = re.compile(r"[.!?…]")


def boundary_diagnostic(manifest, transcript, marks):
    """B1 step 0: where each clip really ends, measured on the transcript.

    ``marks`` is phrases.punctuation_marks of the source transcript (word index
    -> trailing punctuation). For the last shot: the last word, its mark,
    whether that is a sentence end, how far the next sentence end was, and the
    ASR gap after the cut (a long gap can hide untranscribed speech). For the
    first shot: the opening word.
    """
    words = transcript["words"]
    shots = shots_of(manifest, words)
    if not shots:
        return None
    last = shots[-1]["to_word_id"]
    first = shots[0]["from_word_id"]
    mark = marks.get(last, "")
    following = next(
        (i for i in range(last + 1, min(len(words), last + 400))
         if _TERMINAL_MARK.search(marks.get(i, ""))),
        None,
    )
    return {
        "last_word": words[last]["word"],
        "last_mark": mark,
        "ends_on_sentence_end": bool(_TERMINAL_MARK.search(mark)),
        "words_to_next_sentence_end": None if following is None else following - last,
        "seconds_to_next_sentence_end": (
            None if following is None else round(words[following]["end"] - words[last]["end"], 2)
        ),
        "gap_after_seconds": (
            round(words[last + 1]["start"] - words[last]["end"], 3)
            if last + 1 < len(words) else None
        ),
        "first_word": words[first]["word"],
        "opens_on_dependent_word": normalize(words[first]["word"]) in OPENING,
    }
