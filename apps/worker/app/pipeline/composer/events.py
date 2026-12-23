"""What happens on the screen, and how much each thing matters to an ear.

The music answers what is seen: a cut, a zoom, a card, a counter that moves, the dark, a word
written big. This reads them in the timeline of a clip, with one weight each, and says where the
music has to stop dead and on which word it comes back.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any

# Two things closer than this are one blow for the ear.
SAME_MS = 170
# A framing that changes by less than this is a joint nobody is meant to see.
_SAME_CENTRE, _SAME_ZOOM = 0.02, 0.035
_ELSEWHERE_MS = 1500
# How long the music may stay silent before the word that brings it back.
LONGEST_STOP_MS, SHORTEST_STOP_MS = 2600, 250
_AFTER_THE_DARK_MS = 450
_SEAM_MS = 240
# How far a picture may move to fall on the beat. A word never moves.
MOST_MOVE_MS = 80


@dataclass(frozen=True)
class Event:
    at: int                    # milliseconds of the clip
    kind: str                  # start, cut, zoom, card, black, count, word, sent, rewind, end
    weight: float              # 1: a detail, 2: a gesture, 3: a blow
    step: int | None = None    # which one of its counter, from 0
    picture: int | None = None  # the picture that starts there, when it may move
    moves: tuple[int, ...] = (0,)


@dataclass(frozen=True)
class Stop:
    """The music stops dead at ``at`` and is back at ``back``. When no word calls it back it is
    ``free``: the grid then makes the silence last a whole number of beats."""

    at: int
    back: int
    free: bool = False


@dataclass(frozen=True)
class Story:
    duration: int
    events: tuple[Event, ...]
    stops: tuple[Stop, ...]

    def at(self, kind: str) -> list[Event]:
        return [event for event in self.events if event.kind == kind]


def _items(timeline: Mapping[str, Any], field: str) -> list[dict[str, Any]]:
    return [dict(item) for item in timeline.get(field) or ()]


def _end_view(picture: Mapping[str, Any]) -> tuple[float, float, float, float]:
    cx, cy, zoom = picture["crop"]
    runs = 0 if picture.get("freeze") else (picture["until"] - picture["at"]) * (
        picture.get("speed") or 1)
    return cx, cy, zoom * (picture.get("zoom_to") or 1), picture["from"] + runs


def _change(before: Mapping[str, Any], after: Mapping[str, Any]) -> tuple[str, float] | None:
    """What the eye sees between two pictures: its name and its weight, or nothing."""
    ax, ay, az, seen = _end_view(before)
    bx, by, bz = after["crop"]
    if (before.get("look") or "none") != (after.get("look") or "none"):
        return "cut", 3
    if bool(before.get("stack")) != bool(after.get("stack")) or after.get("enter") == "flash":
        return "cut", 3
    if (after.get("punch") or 0) >= 0.03:
        return "zoom", 3
    ratio, moved = bz / az, max(abs(ax - bx), abs(ay - by))
    if moved < _SAME_CENTRE:
        return ("zoom", 2) if abs(ratio - 1) > _SAME_ZOOM else None
    far = abs(after["from"] - seen) > _ELSEWHERE_MS
    return "cut", 2.5 if far else 2


def _seen(ms: float, fps: float) -> int:
    """When the eye sees what is written at an instant: on a frame, the one the renderer takes."""
    return round(math.floor(ms * fps / 1000 + 0.5) * 1000 / fps)


def _cuts(pictures: Sequence[Mapping[str, Any]], fps: float) -> list[Event]:
    found = []
    most = math.floor(MOST_MOVE_MS * fps / 1000)
    for n, (before, after) in enumerate(pairwise(pictures), 1):
        if change := _change(before, after):
            earlier, later = _spare(before, fps), _spare(after, fps)
            moves = tuple(round(k * 1000 / fps) for k in sorted(range(-most, most + 1), key=abs)
                          if -earlier <= k <= later)
            found.append(Event(_seen(after["at"], fps), *change, picture=n, moves=moves))
    return found


def _spare(picture: Mapping[str, Any], fps: float) -> int:
    """How many frames a picture can lose at one end, and still be there if its other end moves
    too."""
    return max(0, math.floor(((picture["until"] - picture["at"]) * fps / 1000 - 1) / 2))


def _counters(captions: Sequence[Mapping[str, Any]]) -> tuple[list[Event], set[int]]:
    """Numbers written big that go up, or down, one after the other: a counter, wherever it is
    written. A number nobody knows yet, "???", is one more step of it."""
    runs: list[list[tuple[int, int | None, list[int]]]] = [[]]
    for at, n in sorted((c["at"], n) for n, c in enumerate(captions) if c.get("style") == "big"
                        and re.search(r"\d|\?\?", c["text"])):
        digits = re.sub(r"\D", "", captions[n]["text"])
        value, run = int(digits) if digits else None, runs[-1]
        known = [step[1] for step in run if step[1] is not None]
        if run and value is not None and value == run[-1][1]:
            run[-1][2].append(n)      # the same number, written twice
        elif value is None or len(known) < 2 or (value - known[-1]) * (known[-1] - known[-2]) > 0:
            run.append((at, value, [n]))
        else:
            runs.append([(at, value, [n])])
    runs = [run for run in runs if len(run) >= 3]
    return [Event(at, "count", 2.5, step=k) for run in runs
            for k, (at, _, _) in enumerate(run)], {n for run in runs for _, _, own in run
                                                   for n in own}


def read_story(timeline: Mapping[str, Any]) -> Story:
    """Everything the music has to answer, in order, and where it stops."""
    duration = int(timeline["duration"])
    fps = timeline.get("fps") or 25
    captions, cards = _items(timeline, "captions"), _items(timeline, "cards")
    blacks, sounds = _items(timeline, "blacks"), _items(timeline, "sounds")
    counts, counted = _counters(captions)
    found = [Event(0, "start", 3), *_cuts(_items(timeline, "pictures"), fps), *counts]
    found += [Event(c["at"], "word", 3) for n, c in enumerate(captions)
              if c.get("style") == "big" and n not in counted]
    for card in cards:
        found.append(Event(_seen(card["at"], fps), "card", 3))
        found.append(Event(_seen(card["until"], fps), "cut", 2))
    for black in blacks:              # the light comes back on the word, when one follows
        after = any(0 <= s["at"] - black["until"] <= _AFTER_THE_DARK_MS for s in sounds
                    if s["kind"] == "impact")
        found.append(Event(black["at"], "black", 3))
        found += [] if after else [Event(black["until"], "word", 3)]
    found += [Event(s["at"], "word", 3) for s in sounds if s["kind"] == "impact"]
    found += [Event(m.get("sent") or m["until"], "sent", 1.5) for m in _items(timeline, "messages")]
    found += [Event(r["until"], "cut", 3) for r in _items(timeline, "rewinds")]
    # A picture that changes on the last frames is the seam of the loop, not a gesture.
    found = [event for event in found if 0 <= event.at < duration and not (
        event.kind in _GESTURES and event.at > duration - _SEAM_MS)]
    return Story(duration, _merged(found), _stops(timeline, found, cards, blacks))


_GESTURES = {"cut", "zoom"}
_ORDER = {"start": 9, "word": 8, "black": 7, "card": 6, "count": 5, "cut": 4, "zoom": 3, "sent": 2}


def _merged(events: Sequence[Event]) -> tuple[Event, ...]:
    """One blow where several things happen together. The word decides when, the picture follows."""
    kept: list[Event] = []
    for event in sorted(events, key=lambda e: (e.at, -_ORDER[e.kind])):
        if kept and event.at - kept[-1].at <= SAME_MS:
            first, second = sorted((kept[-1], event), key=lambda e: -_ORDER[e.kind])
            if {first.kind, second.kind} <= _GESTURES:
                first = max(first, second, key=lambda e: (e.weight, e.at))
            kept[-1] = replace(first, weight=min(3.0, max(first.weight, second.weight) + 0.5),
                               step=second.step if first.step is None else first.step)
        else:
            kept.append(event)
    return tuple(kept)


def _stops(
    timeline: Mapping[str, Any], events: Sequence[Event], cards: Sequence[Mapping[str, Any]],
    blacks: Sequence[Mapping[str, Any]],
) -> tuple[Stop, ...]:
    """Silence before the hardest sentence, music again on the word that hits.

    The editor says where with ``music.cut``. The dark is silent too, and so is a card that ends
    on a blow. Without any of them there is no stop: a silence nobody asked for is a hole."""
    asked = [timeline["music"]["cut"]] if (timeline.get("music") or {}).get("cut") else []
    hits = sorted(event.at for event in events if event.kind == "word")
    asked += [black["at"] for black in blacks]
    asked += [card["at"] for card in cards if card["words"] and any(
        abs(hit - card["words"][-1]["at"]) <= SAME_MS for hit in hits)]
    stops: list[Stop] = []
    for at in sorted(set(asked)):
        if stops and at < stops[-1].back + 400:
            continue
        # A card is a sentence: its last word is the one that hits.
        words = [card["words"][-1]["at"] for card in cards
                 if card["words"] and card["at"] - SAME_MS <= at < card["until"]]
        near = [hit for hit in [*words, *hits] if SHORTEST_STOP_MS <= hit - at <= LONGEST_STOP_MS]
        later = [e.at for e in events
                 if e.kind in _GESTURES and 700 <= e.at - at <= LONGEST_STOP_MS]
        back = min(near, default=min(later, default=at + 1000))
        if back < timeline["duration"]:
            stops.append(Stop(int(at), int(back), free=not near and not later))
    return tuple(stops)
