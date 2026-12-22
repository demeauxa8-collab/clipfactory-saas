"""Discrete ruptures: framing changes at word boundaries, every few seconds.

A rupture is an instant change of framing (cut-zoom) placed between two words,
preferably on a jump cut (it hides the jump), then on a sentence end, then on a
clause end. The first one lands before ``first_before_s``; the next ones every
``interval`` seconds. Zoom is piecewise constant: no ramp, no shake, no flash, no
permanent zoom (the framing returns to 1.0 every other segment).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from itertools import pairwise

from .captions import CaptionWord


@dataclass(frozen=True)
class Boundary:
    time_s: float
    priority: int  # 0 jump cut, 1 sentence end, 2 clause end, 3 pause, 4 word boundary
    after_word_id: int


@dataclass(frozen=True)
class RupturePlan:
    times: tuple[float, ...]
    kinds: tuple[int, ...]
    zoomed: tuple[tuple[float, float], ...]  # output intervals at the tight framing


def boundaries(
    words: tuple[CaptionWord, ...],
    cut_times: tuple[float, ...],
    marks: dict[int, str],
    *,
    pause_s: float = 0.04,
    cut_tolerance_s: float = 0.02,
) -> list[Boundary]:
    result = []
    for left, right in pairwise(words):
        cut = next(
            (
                c
                for c in cut_times
                if left.end_s - cut_tolerance_s <= c <= right.start_s + cut_tolerance_s
            ),
            None,
        )
        mark = marks.get(left.word_id, "")
        if cut is not None:
            result.append(Boundary(cut, 0, left.word_id))
        elif re.search(r"[.!?\u2026]", mark):
            result.append(Boundary((left.end_s + right.start_s) / 2, 1, left.word_id))
        elif re.search(r"[,;:]", mark):
            result.append(Boundary((left.end_s + right.start_s) / 2, 2, left.word_id))
        elif right.start_s - left.end_s >= pause_s:
            result.append(Boundary((left.end_s + right.start_s) / 2, 3, left.word_id))
        else:
            result.append(Boundary(right.start_s, 4, left.word_id))
    return result


def plan_ruptures(
    candidates: list[Boundary],
    duration_s: float,
    *,
    first_before_s: float = 1.5,
    first_after_s: float = 0.5,
    interval_min_s: float = 3.0,
    interval_max_s: float = 5.0,
    target_s: float = 4.0,
    end_guard_s: float = 1.0,
    forced: tuple[float, ...] = (),
    start_zoomed: bool = True,
    zoom_at: float | None = None,
) -> RupturePlan:
    """Greedy placement; ``forced`` times (teaser cut) are kept; ``zoom_at`` (the payoff)
    is guaranteed to be inside a tight segment."""
    usable = sorted(
        (c for c in candidates if first_after_s <= c.time_s <= duration_s - end_guard_s),
        key=lambda c: c.time_s,
    )
    chosen: list[Boundary] = [Boundary(t, 0, -1) for t in forced]

    def pick(lo: float, hi: float, aim: float) -> Boundary | None:
        window = [c for c in usable if lo <= c.time_s <= hi]
        if not window:
            return None
        return min(window, key=lambda c: (c.priority, abs(c.time_s - aim)))

    if not any(t <= first_before_s for t in forced):
        first = pick(first_after_s, first_before_s, (first_after_s + first_before_s) / 2)
        if first:
            chosen.append(first)
    chosen.sort(key=lambda c: c.time_s)
    last = chosen[0].time_s if chosen else 0.0
    cursor_index = 0
    while True:
        later_forced = [c for c in chosen if c.time_s > last + 1e-6]
        if later_forced and later_forced[0].time_s <= last + interval_max_s:
            last = later_forced[0].time_s
            continue
        nxt = pick(last + interval_min_s, last + interval_max_s, last + target_s)
        if nxt is None:
            beyond = [c for c in usable if c.time_s > last + interval_max_s]
            if not beyond:
                break
            nxt = beyond[0]
        if later_forced and nxt.time_s > later_forced[0].time_s:
            last = later_forced[0].time_s
            continue
        chosen.append(nxt)
        chosen.sort(key=lambda c: c.time_s)
        last = nxt.time_s
        cursor_index += 1
        if cursor_index > 200:
            break
    times = [c.time_s for c in chosen]
    kinds = [c.priority for c in chosen]

    def zoomed_intervals(ts: list[float]) -> list[tuple[float, float]]:
        edges = [0.0, *ts, duration_s]
        state = start_zoomed
        out = []
        for a, b in pairwise(edges):
            if state and b > a:
                out.append((a, b))
            state = not state
        return out

    intervals = zoomed_intervals(times)
    if zoom_at is not None and not any(a <= zoom_at < b for a, b in intervals):
        # Cut-zoom on the payoff: a rupture on the boundary just before it.
        before = [c for c in usable if c.time_s <= zoom_at + 1e-6]
        if before:
            anchor = before[-1]
            kept = [
                (t, k)
                for t, k in zip(times, kinds, strict=True)
                if abs(t - anchor.time_s) >= 1.2 or t in forced
            ]
            kept.append((anchor.time_s, anchor.priority))
            kept.sort()
            times = [t for t, _ in kept]
            kinds = [k for _, k in kept]
            intervals = zoomed_intervals(times)
            if not any(a <= zoom_at < b for a, b in intervals):
                # Removing a neighbour flipped the parity: drop the latest earlier rupture.
                earlier = [i for i, t in enumerate(times) if t < anchor.time_s and t not in forced]
                if earlier:
                    del times[earlier[-1]]
                    del kinds[earlier[-1]]
                    intervals = zoomed_intervals(times)
    return RupturePlan(tuple(times), tuple(kinds), tuple(intervals))


@dataclass(frozen=True)
class ZoomWindow:
    start_s: float
    end_s: float
    scale: float
    anchor_x: float
    anchor_y: float


def project_face(
    box: dict, mode: str, center_x: float, aspect: float
) -> tuple[float, float, float, float] | None:
    """Source-normalised face box -> output-normalised box for a framing preset."""
    x, y, w, h = (box[k] for k in ("x", "y", "width", "height"))
    if mode == "locked_face":
        fraction = min(1.0, (9 / 16) / aspect)
        left = max(0.0, min(1 - fraction, center_x - fraction / 2))
        x, w = (x - left) / fraction, w / fraction
    else:
        fw = min(1.0, aspect / (9 / 16))
        fh = min(1.0, (9 / 16) / aspect)
        x, y = (1 - fw) / 2 + x * fw, (1 - fh) / 2 + y * fh
        w, h = w * fw, h * fh
    if x < 0 or y < 0 or x + w > 1 or y + h > 1:
        return None
    return x, y, w, h


def contained(face: tuple[float, float, float, float], scale: float, ax: float, ay: float) -> bool:
    left, top = ax * (1 - 1 / scale), ay * (1 - 1 / scale)
    x, y, w, h = face
    return x >= left and y >= top and x + w <= left + 1 / scale and y + h <= top + 1 / scale


def step_zoom_filter(windows: tuple[ZoomWindow, ...], width: int, height: int, fps: int) -> str:
    """zoompan with constant zoom per window: instant changes, anchors kept on screen."""
    active = [w for w in windows if w.scale > 1.0 and w.end_s > w.start_s]
    if not active:
        return "null"
    if any(w.scale > 1.5 or not (0 <= w.anchor_x <= 1 and 0 <= w.anchor_y <= 1) for w in active):
        raise ValueError("invalid_zoom_window")
    zoom, xs, ys = "1", "0", "0"
    for w in active:
        a, b = round(w.start_s * fps), max(round(w.start_s * fps), round(w.end_s * fps) - 1)
        on = f"between(on,{a},{b})"
        zoom += f"+{w.scale - 1:.6f}*{on}"
        xs += f"+{on}*{w.anchor_x:.6f}*(iw-iw/zoom)"
        ys += f"+{on}*{w.anchor_y:.6f}*(ih-ih/zoom)"
    return (
        f"zoompan=z='{zoom}':x='min(iw-iw/zoom,max(0,{xs}))':"
        f"y='min(ih-ih/zoom,max(0,{ys}))':d=1:s={width}x{height}:fps={fps}"
    )


def frames(value_s: float, fps: int) -> int:
    return math.floor(value_s * fps + 0.5)
