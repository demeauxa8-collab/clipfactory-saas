"""From the story to the shots of the timeline.

The editor writes whole pieces of speech (montage_editor.py) and this module
makes them live on screen. Dead air goes. Each cut changes the size of the
picture, so that it reads as a choice and not as a skip. No picture stays still
for long. Nothing here changes what is said: only silences leave.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from ..models import Transcript
from .clauses import pause_after
from .treatments import (
    LABEL_MIN_READING_MS,
    LABEL_READING_MS_PER_CHAR,
    PUSH_EASE_MS,
    REWIND_MS,
    ShotLabel,
    ShotSound,
    ShotTreatment,
    ZoomKey,
)

# Dead air: what a cut must remove to be worth one. The next values serve when a
# clip would have more shots than the renderer takes.
DEAD_AIR_SECONDS = (0.25, 0.4, 0.6, 1.0, float("inf"))
DEAD_AIR_BREATHING_SECONDS = 0.9   # in a plan the model wants to breathe
MAX_TIMING_SECONDS = 1.0           # the silence before the answer is part of it
MIN_SHOT_SECONDS = 0.6             # a shorter shot between two jump cuts is a glitch
MAX_SHOTS = 24                     # the renderer takes 30
# Air left around the words, when the silence is long enough to give it.
PIECE_AIR_SECONDS = 0.08           # one more breath where the story jumps
LAST_AIR_SECONDS = 0.2             # the last word rings
MAX_PRE_SECONDS, MAX_POST_SECONDS = 0.25, 0.4   # edl.MAX_PRE_ROLL_MS, MAX_POST_ROLL_MS
# Without a measured silence: the word clock is late on ends, so half a gap only.
BLIND_PRE_SECONDS, BLIND_POST_SECONDS = 0.12, 0.25

STEP_SCALE = 1.14                  # the other size of a picture that is cut
PUSH_STEP = 0.05                   # a cut during a slow zoom also takes a step closer
SEEN_STEP = 0.05                   # a smaller change is not seen as one
ON_THE_CUT_SECONDS = 0.6           # a zoom this close to a cut lands on it
PUNCH_MS = 160
MAX_SLOW_MS = 4_000                # longer, the picture no longer seems to move
STILL_SECONDS = 4.5
RHYTHM_STEP_SECONDS = 3.4
BREATH_SECONDS = 0.25
LABEL_MARGIN_MS = 80               # two frames of rounding

Pauses = Mapping[int, tuple[float, float]]  # voice_clock.removable_pauses


@dataclass
class Plan:
    """A piece of the story as the model wrote it or, once laid out, one shot of
    the timeline (``part`` then says which piece it comes from)."""

    first: int
    last: int
    role: str
    skips: list[tuple[int, int]] = field(default_factory=list)  # words left out, inside
    breathe: bool = False
    zooms: list[ZoomKey] = field(default_factory=list)
    look: str = "none"
    hidden: list[int] = field(default_factory=list)
    hold_ms: int = 0
    out: str = "hard_cut"
    label: ShotLabel | None = None
    sounds: list[ShotSound] = field(default_factory=list)
    big: list[int] = field(default_factory=list)
    speed: float = 1.0
    part: int = 0

    @property
    def runs(self) -> list[tuple[int, int]]:
        """What is heard of it: its words without the skipped ones."""
        runs, start = [], self.first
        for first, last in self.skips:
            runs.append((start, first - 1))
            start = last + 1
        return [*runs, (start, self.last)]

    @property
    def heard(self) -> list[int]:
        return [i for first, last in self.runs for i in range(first, last + 1)]

    def treatment(self) -> ShotTreatment:
        return ShotTreatment(
            zooms=tuple(self.zooms), look=self.look, hold_ms=self.hold_ms,
            muted_word_ids=tuple(self.hidden), transition_out=self.out, speed=self.speed,
            labels=(self.label,) if self.label else (), sounds=tuple(self.sounds),
            emphasis_word_ids=tuple(self.big),
        )


def said(words: Iterable[int], transcript: Transcript, hidden: Sequence[int] = ()) -> str:
    return " ".join(transcript.words[i].word.strip() for i in words if i not in hidden)


def heard_text(plan: Plan, transcript: Transcript) -> str:
    return " (…) ".join(
        said(range(first, last + 1), transcript, plan.hidden) for first, last in plan.runs
    )


def _dead_air(plan: Plan, index: int, pauses: Pauses, least: float) -> float:
    """Seconds a cut after this word removes, 0 when the silence stays."""
    if index not in pauses:
        return 0.0
    removed = pauses[index][1] - pauses[index][0]
    return removed if removed >= max(least, DEAD_AIR_BREATHING_SECONDS * plan.breathe) else 0.0


def spoken_seconds(plan: Plan, transcript: Transcript, pauses: Pauses | None = None) -> float:
    """How long a plan lasts, without its dead air when ``pauses`` tells it."""
    words = transcript.words
    seconds = sum(words[last].end - words[first].start for first, last in plan.runs)
    if pauses:
        seconds -= sum(
            _dead_air(plan, i, pauses, DEAD_AIR_SECONDS[0])
            for first, last in plan.runs for i in range(first, last)
        )
    return seconds / plan.speed


def readable_label(plan: Plan, text: str, at: int, transcript: Transcript) -> ShotLabel | None:
    """A label leaves with its shot: when its word comes too late to read it, it
    opens the shot instead."""
    for index in (at, plan.first):
        shown = (
            transcript.words[plan.last].end - transcript.words[index].start
        ) * 1000 / plan.speed + plan.hold_ms
        if shown >= _reading_ms(text):
            return ShotLabel(text, index)
    return None


def _reading_ms(text: str) -> int:
    return max(LABEL_MIN_READING_MS, LABEL_READING_MS_PER_CHAR * len(text)) + LABEL_MARGIN_MS


# --- where to cut -------------------------------------------------------------


def _pieces(
    plan: Plan, transcript: Transcript, pauses: Pauses, least: float, answer: int | None
) -> list[tuple[int, int]]:
    """The shots of one plan: cut where words were removed and on dead air."""
    words = transcript.words

    def stays(index: int) -> bool:
        if index + 1 == answer and pauses[index][1] - pauses[index][0] <= MAX_TIMING_SECONDS:
            return True
        if index in plan.hidden or index + 1 in plan.hidden:
            return True  # a bleep needs its own room
        if plan.label is None:
            return False
        read = (words[index].end - words[plan.label.at_word_id].start) * 1000 / plan.speed
        return 0 <= read < _reading_ms(plan.label.text)

    pieces = []
    for first, last in plan.runs:
        cuts = [
            i for i in range(first, last)
            if _dead_air(plan, i, pauses, least) and not stays(i)
        ]
        while True:
            shots = list(zip([first, *(i + 1 for i in cuts)], [*cuts, last], strict=True))
            short = next((
                n for n, (a, b) in enumerate(shots)
                if (words[b].end - words[a].start) / plan.speed < MIN_SHOT_SECONDS
            ), None)
            if short is None or not cuts:
                break
            # Too short to stand alone: joined to the closer of its neighbours.
            around = cuts[max(0, short - 1):short + 1]
            cuts.remove(min(around, key=lambda i: pauses[i][1] - pauses[i][0]))
        pieces += shots
    return pieces


# --- what the picture does ----------------------------------------------------


def _move_picture(
    plan: Plan, shots: list[tuple[int, int]], transcript: Transcript, size: float | None
) -> tuple[list[list[ZoomKey]], float]:
    """The zooms of each shot of one plan, and the size its picture ends at.

    ``size`` is the one just before it, None when nobody can compare (the clip
    starts, or a transition covers the cut). A slow zoom goes on across cuts."""
    words = transcript.words
    clock: dict[int, float] = {}  # when each word is heard, dead air gone
    elapsed = 0.0
    for first, last in shots:
        for i in range(first, last + 1):
            clock[i] = elapsed + (words[i].start - words[first].start) / plan.speed
        elapsed += (words[last].end - words[first].start) / plan.speed
    asked = []
    ends = [*(clock[key.at_word_id] for key in plan.zooms[1:]), elapsed]
    for key, until in zip(plan.zooms, ends, strict=False):  # no zoom, nothing to end
        if key.ease_ms >= PUSH_EASE_MS[0]:
            room = round((until - clock[key.at_word_id]) * 1000)
            key = replace(key, ease_ms=min(MAX_SLOW_MS, max(PUSH_EASE_MS[0], room)))
        asked.append(key)

    tracks: list[list[ZoomKey]] = []
    push: tuple[float, float] | None = None  # the slow zoom under way: its size, seconds left
    for number, (first, last) in enumerate(shots):
        opens = clock[first]
        closes = clock[shots[number + 1][0]] if number + 1 < len(shots) else elapsed
        keys = [key for key in asked if first <= key.at_word_id <= last]
        if keys and clock[keys[0].at_word_id] - opens <= ON_THE_CUT_SECONDS:
            keys[0] = replace(keys[0], at_word_id=first)
        elif push is not None and push[0] - (size or 1.0) > SEEN_STEP:
            target, left = push
            closer = round(min(target, (size or 1.0) + PUSH_STEP), 3)
            start = next((i for i in range(first + 1, last + 1) if clock[i] - opens >= 0.25), None)
            until = clock[keys[0].at_word_id] if keys else closes
            follow = [ZoomKey(first, closer)]
            if start is not None and until - clock[start] >= 0.3:
                follow.append(ZoomKey(start, target, min(
                    MAX_SLOW_MS, max(PUSH_EASE_MS[0], round(left * 1000)))))
            keys = [*follow, *keys]
        else:
            still = STEP_SCALE if size is not None and size < 1 + STEP_SCALE / 2 - 0.5 else 1.0
            if keys and abs(keys[0].scale - still) < SEEN_STEP:
                still = 1.0 if still > 1.0 else STEP_SCALE  # or nobody would see that zoom
            if still > 1.0:
                keys.insert(0, ZoomKey(first, still))
        tracks.append(keys)
        size, push = 1.0, None
        for key in keys:
            left = key.ease_ms / 1000 - (closes - clock[key.at_word_id])
            if key is keys[-1] and key.ease_ms >= PUSH_EASE_MS[0] and left > 0.05:
                push = (key.scale, left)
                size += (key.scale - size) * (1 - left * 1000 / key.ease_ms)
            else:
                size = key.scale
    return tracks, 1.0 if size is None else size


def fill_rhythm(shots: list[Plan], transcript: Transcript, marks: Mapping[int, str]) -> int:
    """Rhythm floor: break any picture still for more than ``STILL_SECONDS``
    with a cut-zoom on the nearest clause start. Returns how many were added."""
    words = transcript.words
    added = 0
    for shot in shots:
        opening = [k for k in shot.zooms if k.at_word_id == shot.first]
        later = [k for k in shot.zooms if k.at_word_id != shot.first]
        first = opening[0] if opening else ZoomKey(shot.first, 1.0)
        keys = [first, *later]
        changes = [*(words[k.at_word_id].start for k in keys), words[shot.last].end]
        fresh: list[ZoomKey] = []
        for key, start, end in zip(keys, changes, changes[1:], strict=False):
            still = (end - start) / shot.speed
            if key.ease_ms >= PUSH_EASE_MS[0] or still <= STILL_SECONDS:
                continue
            steps = round(still / RHYTHM_STEP_SECONDS)
            current = key.scale
            for step in range(1, steps):
                target = start + (end - start) * step / steps
                candidates = [
                    i for i in range(shot.first + 1, shot.last + 1)
                    if start + 1.2 <= words[i].start <= end - 1.2
                    and abs(words[i].start - target) <= 1.3
                ]
                if not candidates:
                    continue
                best = min(candidates, key=lambda i: (
                    not (marks.get(i - 1) or pause_after(i - 1, transcript) >= BREATH_SECONDS),
                    abs(words[i].start - target),
                ))
                if any(k.at_word_id == best for k in fresh):
                    continue
                current = 1.0 if current > 1 + SEEN_STEP else STEP_SCALE
                fresh.append(ZoomKey(best, current))
        if fresh:
            shot.zooms = sorted([*shot.zooms, *fresh], key=lambda k: k.at_word_id)
            added += len(fresh)
    return added


def lay_out(
    story: Sequence[Plan], transcript: Transcript, marks: Mapping[int, str], pauses: Pauses,
    *, answer: int | None = None,
) -> list[Plan]:
    """The shots of the timeline. ``answer`` is the first word of the answer:
    the silence that makes it wait is kept."""
    for least in DEAD_AIR_SECONDS:
        pieces = [_pieces(plan, transcript, pauses, least, answer) for plan in story]
        if sum(map(len, pieces)) <= MAX_SHOTS:
            break
    shots: list[Plan] = []
    size: float | None = None
    for part, (plan, bounds) in enumerate(zip(story, pieces, strict=True)):
        tracks, size = _move_picture(plan, bounds, transcript, size)
        for number, ((first, last), zooms) in enumerate(zip(bounds, tracks, strict=True)):
            leaves = number == len(bounds) - 1
            shot = Plan(
                first, last, plan.role, breathe=plan.breathe, zooms=zooms, look=plan.look,
                hidden=[i for i in plan.hidden if first <= i <= last],
                hold_ms=plan.hold_ms if leaves else 0, out=plan.out if leaves else "hard_cut",
                sounds=[s for s in plan.sounds if first <= s.at_word_id <= last],
                big=[i for i in plan.big if first <= i <= last], speed=plan.speed, part=part,
            )
            if plan.label and first <= plan.label.at_word_id <= last:
                shot.label = readable_label(
                    shot, plan.label.text, plan.label.at_word_id, transcript)
            shots.append(shot)
        if plan.out != "hard_cut" or plan.hold_ms:
            size = None
    fill_rhythm(shots, transcript, marks)
    return shots


# --- the seconds, from the word clock and the sound -----------------------------


def shot_windows(
    shots: Sequence[Plan], transcript: Transcript, pauses: Pauses,
    *, answer: int | None = None, end_pause_ms: int | None = None,
) -> list[tuple[float, float]]:
    """Where each shot starts and stops in the source. A window never reaches
    into a word that is not in it."""
    words = transcript.words
    windows = []
    for number, shot in enumerate(shots):
        final = number == len(shots) - 1
        first, last = words[shot.first], words[shot.last]
        before, after = pauses.get(shot.first - 1), pauses.get(shot.last)
        waited = shot.first == answer and number and shots[number - 1].last == answer - 1
        waits = not final and shot.last + 1 == answer == shots[number + 1].first
        if before and waited:
            start = max(before[0], first.start - MAX_PRE_SECONDS)
        elif before:
            start = before[1]
        else:
            previous_end = words[shot.first - 1].end if shot.first else 0.0
            start = first.start - max(0.0, min(BLIND_PRE_SECONDS, first.start - previous_end))
        if after:
            air = (
                MAX_POST_SECONDS if waits else LAST_AIR_SECONDS if final
                else PIECE_AIR_SECONDS if shots[number + 1].part != shot.part else 0.0
            )
            end = min(after[0] + air, after[1], last.end + MAX_POST_SECONDS)
        else:
            following = words[shot.last + 1].start if shot.last + 1 < len(words) else (
                last.end + 2 * BLIND_POST_SECONDS
            )
            gap = max(0.0, following - last.end)
            air = min(BLIND_POST_SECONDS, 0.5 * gap)
            if final and end_pause_ms is not None:
                air = max(air, min(BLIND_POST_SECONDS, (end_pause_ms + 60) / 1000, gap))
            end = last.end + air
        windows.append((round(start, 3), round(end, 3)))
    return windows


def timeline_seconds(shots: Sequence[Plan], windows: Sequence[tuple[float, float]]) -> float:
    return sum(
        (end - start) / shot.speed
        + (shot.hold_ms + (REWIND_MS if shot.out == "rewind" else 0)) / 1000
        for shot, (start, end) in zip(shots, windows, strict=True)
    )
