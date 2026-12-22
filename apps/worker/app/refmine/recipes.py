"""Measured features of a recovered edit, and where its moments sit on the replay curve."""

from __future__ import annotations

import bisect
import itertools
from dataclasses import dataclass, replace
from typing import Any

from .alignment import Alignment, Atom, Segment, later_copy


@dataclass(frozen=True)
class RecipeRules:
    # Two moments are different when the edit passes over more than this.
    moment_gap_s: float = 60
    # A line repeated this much later in the clip counts as replayed.
    replay_share: float = 0.6
    max_teaser_share: float = 0.5
    max_teaser_s: float = 20
    min_later_s: float = 1.0
    resume_s: float = 5.0


def merged_ranges(segments: tuple[Segment, ...] | list[Segment]) -> list[tuple[float, float]]:
    """Source ranges in source order, overlaps joined."""
    result: list[tuple[float, float]] = []
    for start, end in sorted((s.source_start, s.source_end) for s in segments):
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    return result


def moment_spans(
    segments: tuple[Segment, ...] | list[Segment], gap_s: float
) -> list[list[tuple[float, float]]]:
    """Source ranges grouped into moments: a new one starts after ``gap_s`` left out."""
    groups: list[list[tuple[float, float]]] = []
    for span in merged_ranges(segments):
        if groups and span[0] - groups[-1][-1][1] <= gap_s:
            groups[-1].append(span)
        else:
            groups.append([span])
    return groups


def _overlap(a: Segment, others: list[Segment]) -> float:
    return sum(
        max(0.0, min(a.source_end, b_end) - max(a.source_start, b_start))
        for b_start, b_end in merged_ranges(others)
    )


def teaser_length(alignment: Alignment, rules: RecipeRules) -> int:
    """Number of opening segments taken from later in the source than what follows them.

    The opening is a teaser when the first jump back lands before the opening's own start.
    Anything longer than ``max_teaser_s`` or half the clip is the body, not a teaser.
    """
    segments = alignment.segments
    if len(segments) < 2:
        return 0
    whole = segments[-1].clip_end - segments[0].clip_start
    for k in range(1, len(segments)):
        opening = min(s.source_start for s in segments[:k])
        if segments[k].source_start <= opening - rules.min_later_s:
            length = segments[k - 1].clip_end - segments[0].clip_start
            if length <= rules.max_teaser_s and length <= rules.max_teaser_share * whole:
                return k
            return 0
    return 0


def restore_trailer_line(alignment: Alignment, source: list[Atom]) -> tuple[Alignment, bool]:
    """Move opening segments found in the episode's own trailer to their original place."""
    moved = []
    for segment in alignment.segments:
        place = None
        if len(moved) < 3 and segment.source_start < 180 and len(alignment.segments) > 1:
            place = later_copy(segment, source)
        if place is None:
            break
        moved.append(replace(segment, source_start=place[0], source_end=place[1]))
    if not moved or len(moved) == len(alignment.segments):
        return alignment, False
    segments = (*moved, *alignment.segments[len(moved) :])
    return replace(alignment, segments=segments), True


def features(
    alignment: Alignment,
    clip_duration_s: float,
    episode_duration_s: float,
    rules: RecipeRules | None = None,
) -> dict[str, Any]:
    rules = rules or RecipeRules()
    segments = alignment.segments
    if not segments:
        raise ValueError("empty_alignment")
    k = teaser_length(alignment, rules)
    teaser, body = list(segments[:k]), list(segments[k:])
    real = [b for b in alignment.boundaries if b.kind != "tightened"]
    body_real = [b for b in alignment.boundaries[k:] if b.kind != "tightened"]
    ranges = merged_ranges(segments)
    body_ranges = merged_ranges(body)
    kept_s = sum(b - a for a, b in ranges)
    start, end = ranges[0][0], ranges[-1][1]
    moments = 1 + sum(b[0] - a[1] > rules.moment_gap_s for a, b in itertools.pairwise(ranges))
    row: dict[str, Any] = {
        "coverage": round(alignment.coverage, 3),
        "speed": alignment.speed,
        "end_first": k > 0,
        "teaser_s": None,
        "teaser_words": None,
        "teaser_from_later_s": None,
        "teaser_replayed": None,
        "teaser_outcome": None,
        "teaser_place": None,
        "segments": len(segments),
        "jumps": len(real),
        "body_jumps": len(body_real),
        "backward_jumps": sum(b.kind == "backward" for b in real),
        "tightened_pauses": sum(b.kind == "tightened" for b in alignment.boundaries),
        "skipped_s": round((end - start) - kept_s, 1),
        "kept_s": round(kept_s, 1),
        "source_span_s": round(end - start, 1),
        "body_span_s": round(body_ranges[-1][1] - body_ranges[0][0], 1),
        "compression": round(kept_s / (end - start), 3) if end > start else 1.0,
        "moments": moments,
        "position": round(start / episode_duration_s, 3) if episode_duration_s else None,
        "unmatched_head_s": round(segments[0].clip_start, 2),
        "unmatched_tail_s": round(max(0.0, clip_duration_s - segments[-1].clip_end), 2),
        "loops_to_start": len(segments) > 1 and _loops(segments, rules),
        "clip_order": " > ".join(
            str(1 + sorted(range(len(segments)), key=lambda n: segments[n].source_start).index(n))
            for n in range(len(segments))
        ),
    }
    if k:
        duration = sum(s.source_end - s.source_start for s in teaser)
        replayed = sum(_overlap(s, body) for s in teaser) / duration if duration else 0.0
        last_teaser = max(s.source_end for s in teaser)
        body_end = body_ranges[-1][1]
        if replayed >= rules.replay_share:
            outcome = "replayed"
        elif any(-1 <= s.source_start - last_teaser <= rules.resume_s for s in body):
            outcome = "resumed"  # what was said right after the line comes later
        elif body_end >= last_teaser:
            outcome = "passed_without_it"  # the body goes further but leaves the line out
        else:
            outcome = "stops_before"  # the body ends before the line: it is never paid off
        row.update(
            teaser_s=round(teaser[-1].clip_end - teaser[0].clip_start, 2),
            teaser_words=sum(s.words for s in teaser),
            teaser_from_later_s=round(teaser[0].source_start - body[0].source_start, 1),
            teaser_replayed=round(replayed, 2),
            teaser_outcome=outcome,
            # 0 = the line sits where the body starts, 1 = at its very end or beyond.
            teaser_place=round(
                min(
                    1.0,
                    (teaser[0].source_start - body_ranges[0][0])
                    / max(body_end - body_ranges[0][0], 1.0),
                ),
                2,
            ),
        )
    return row


def replay_percentile(
    curve: ReplayCurve, segments: tuple[Segment, ...], rules: RecipeRules | None = None
) -> float | None:
    """Replay percentile of the chosen moments, weighted by the seconds kept in each."""
    rules = rules or RecipeRules()
    total = weight = 0.0
    for spans in moment_spans(segments, rules.moment_gap_s):
        value = curve.percentile(spans)
        if value is not None:
            seconds = sum(b - a for a, b in spans)
            total += seconds * value
            weight += seconds
    return round(total / weight, 4) if weight else None


def _loops(segments: tuple[Segment, ...], rules: RecipeRules) -> bool:
    """The last line is the first one again, or runs straight into it in the source."""
    first, last = segments[0], segments[-1]
    same = _overlap(last, [first]) >= rules.replay_share * (last.source_end - last.source_start)
    return same or 0 <= first.source_start - last.source_end <= 0.8


@dataclass(frozen=True)
class ReplayPoint:
    start_s: float
    end_s: float
    value: float


class ReplayCurve:
    """Public "most replayed" curve; integrates it over any span."""

    def __init__(self, points: list[ReplayPoint]) -> None:
        self.points = sorted(points, key=lambda p: p.start_s)
        self._starts = [p.start_s for p in self.points]

    @property
    def end_s(self) -> float:
        return self.points[-1].end_s

    def mean(self, spans: list[tuple[float, float]]) -> float:
        area = length = 0.0
        for start, end in spans:
            i = max(0, bisect.bisect_right(self._starts, start) - 1)
            while i < len(self.points) and self.points[i].start_s < end:
                p = self.points[i]
                share = max(0.0, min(end, p.end_s) - max(start, p.start_s))
                area += share * p.value
                length += share
                i += 1
        return area / length if length else 0.0

    def percentile(
        self,
        spans: list[tuple[float, float]],
        *,
        skip_start_share: float = 0.05,
        steps: int = 400,
    ) -> float | None:
        """Share of equally shaped spans, slid over the episode, that are replayed less.

        The first 5 % are left out of the comparison: every curve starts high because
        everybody plays the beginning. Returns None when the chosen span lies there.
        """
        first, last = spans[0][0], spans[-1][1]
        low = skip_start_share * self.end_s
        room = self.end_s - (last - first) - low
        if first < low or room <= 0:
            return None
        chosen = self.mean(spans)
        less = 0.0
        for n in range(steps):
            shift = low + room * n / (steps - 1) - first
            other = self.mean([(a + shift, b + shift) for a, b in spans])
            less += 1.0 if other < chosen else 0.5 if other == chosen else 0.0
        return less / steps
