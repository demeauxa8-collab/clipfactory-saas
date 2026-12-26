"""What a picture shows of the camera next to its own.

An episode is an edited video. A picture asked a few frames too early or too late shows the end
of the camera before or the start of the one after, framed for somebody else: a flicker, and the
clip looks broken. So every view is looked at while it is drawn, on small grey copies of its frames
and of those around it. Its own camera is the one it shows the longest. What it shows of another
one at its ends is covered by its own nearest frame, while the voice and the move go on.

A cut the viewer has time to see is left alone, and said: the same face after a jump cut and
another person cannot be told apart by numbers, and holding a mouth that speaks would be worse.

The cuts are looked for as in a compiled edit (shot_pictures.py), then doubted: a phone held in a
hand, somebody who walks past the lens or a slow pan look like one too, and a picture frozen for
nothing is a mistake of its own. Nothing is changed in a picture that only shows its own camera:
its command is not even run again.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import groupby, pairwise
from typing import Any

from PIL import Image, ImageChops, ImageStat

from ..edl_render import COMPARED_SIDE
from ..shot_pictures import (
    CALM_REACH,
    MIX_END_RESIDUE,
    MIX_REACH,
    _calmest,
    _likeness,
    _mixes,
    source_cuts,
)
from .pictures import Piece, Seen
from .timeline import View

# A camera that stays this long or less reads as a mistake. With the dissolve that brings it,
# an end of a picture is covered for twice as long at most.
LEFTOVER_MS = 400
# Two cameras: the pictures are less alike than this, and more of their points than this changed.
# In an hour of six episodes that is every change of camera and every dissolve, and neither a
# slow pan (0.67 alike, at least) nor a window that opens on a screen (a third of it changes).
_ALIKE, _CHANGED = 0.45, 0.7
# The same camera after a jump cut: the jump is this many times what moves around it. A gesture
# does not stop as it started.
_STANDS_OUT, _AROUND = 1.5, 3
_COPY = COMPARED_SIDE * COMPARED_SIDE


@dataclass(frozen=True)
class Cut:
    """The source going from one picture to another: the old one is whole before frame ``start``
    of the view, the new one from ``end`` on. ``alike`` is their correlation: under 0.3, what
    comes after is another picture for sure; over it, it may be the same face."""

    start: int
    end: int
    alike: float


@dataclass(frozen=True)
class Own:
    """The frames of a view that show its own camera: ``last`` is excluded. ``inside`` are the
    cuts of the source left among them."""

    first: int
    last: int
    inside: tuple[Cut, ...] = ()


def cuts_of(seen: Seen) -> tuple[list[Cut], list[float]]:
    """The cuts in what was seen, in frames of the view, and how much each of its frames
    differs from the one before it."""
    copies = [seen.copies[n:n + _COPY] for n in range(0, len(seen.copies) - _COPY + 1, _COPY)]
    # A frame of the source shown twice, in slow motion for one, says nothing the second time.
    new = [n for n, copy in enumerate(copies) if n == 0 or copy != copies[n - 1]]
    pictures = [Image.frombytes("L", (COMPARED_SIDE, COMPARED_SIDE), copies[n]) for n in new]
    changes = [0.0] + [
        ImageStat.Stat(ImageChops.difference(one, other)).mean[0] / 2.56
        for one, other in pairwise(pictures)
    ]
    steps = [0.0] * len(copies)
    for n, change in zip(new, changes, strict=True):
        steps[n] = change
    found: list[tuple[int, int]] = []
    for cut in source_cuts(changes, _dissolves(pictures, b"".join(copies[n] for n in new))):
        start, end = cut.start, cut.end
        while found and start <= found[-1][1]:  # a dissolve is proved by each of its frames
            old = found.pop()
            start, end = min(start, old[0]), max(end, old[1])
        found.append((start, end))
    new.append(len(copies))
    cuts = []
    for start, end in found:
        before, after = pictures[max(0, start - 1)], pictures[min(end, len(pictures) - 1)]
        around = changes[max(1, start - _AROUND):start] + changes[end + 1:end + 1 + _AROUND]
        jump = max(changes[start:end + 1], default=0.0)
        if jump >= _STANDS_OUT * max(around, default=0.0) or _two_cameras(before, after):
            cuts.append(Cut(new[start] - seen.before, new[end] - seen.before,
                            round(_likeness(before, after), 2)))
    return cuts, steps[seen.before:]


def _two_cameras(one: Image.Image, other: Image.Image) -> bool:
    changed = ImageChops.difference(one, other).point(lambda v: 255 if v > 10 else 0)
    return (_likeness(one, other) < _ALIKE
            and ImageStat.Stat(changed).mean[0] / 255 >= _CHANGED)


def _dissolves(pictures: Sequence[Image.Image], raw: bytes) -> list[tuple[float, float]]:
    """The mixes that go from one camera to another: a blurred ground that slides behind
    somebody is half way between its neighbours too."""
    mixes, last = _mixes(raw), len(pictures) - 1
    for mixed, group in groupby(range(len(mixes)), key=lambda n: mixes[n][1] <= MIX_END_RESIDUE):
        run = list(group)
        if mixed and not _two_cameras(pictures[max(0, run[0] - MIX_REACH)],
                                      pictures[min(last, run[-1] + MIX_REACH)]):
            mixes[run[0]:run[-1] + 1] = [(0.0, 1.0)] * len(run)
    return mixes


def own_part(seen: Seen, light: Sequence[float], *, fps: int) -> Own:
    """The part of a view that shows its own camera. ``light`` has a level for each of its
    frames: what is in the dark is not seen."""
    cuts, steps = cuts_of(seen)
    frames, slack = len(light), round(LEFTOVER_MS * fps / 1000)

    def shown(first: int, last: int) -> int:
        return sum(level > 0 for level in light[first:last])

    ends = [0, *(cut.end for cut in cuts)]
    parts = [
        (max(0, first), min(frames, last))
        for first, last in zip(ends, [*(cut.start for cut in cuts), frames], strict=True)
        if max(0, first) < min(frames, last)
    ]
    if not parts or not any(light):  # a transition from one end to the other, or the dark
        return Own(0, frames, tuple(cuts) if any(light) else ())
    longest = max(parts, key=lambda part: shown(*part))
    kept = [part for part in parts if part == longest or shown(*part) > slack]
    first, last = kept[0][0], kept[-1][1]
    if shown(0, first) > 2 * slack:
        first = 0
    if shown(last, frames) > 2 * slack:
        last = frames
    if last < frames:  # held for that long, a frame had better not be a blink
        reach = min(CALM_REACH, (frames - last) // 2)
        last = 1 + _calmest(steps[:last], range(max(first, last - 1 - reach), last))
    return Own(first, last, tuple(c for c in cuts if first < c.start and c.end < last))


def on_their_own(
    pieces: Sequence[Piece], seen: Sequence[Sequence[Seen]], fps: int,
) -> tuple[list[Piece], list[dict[str, Any]]]:
    """The same pieces, showing nothing but their own cameras, and what had to be covered.
    A piece that is right comes back as it is."""
    found = [
        [None if view.freeze else own_part(look, piece.light, fps=fps)
         for view, look in zip(piece.picture.views, looks, strict=True)]
        for piece, looks in zip(pieces, seen, strict=True)
    ]
    out, notes = [], []
    for n, (piece, looks, owns) in enumerate(zip(pieces, seen, found, strict=True)):
        views, whole = list(piece.picture.views), (0, piece.frames)
        for side, (view, look, own) in enumerate(zip(views[:], looks, owns, strict=True)):
            note = {"at_frame": piece.first, "frames": piece.frames, "view": side}
            if own is None:
                moved = _followed(view, n, pieces, found, fps)
                if moved is None:
                    moved = view.from_ms + round(_out_of_a_transition(look) * 1000 / fps)
                if moved != view.from_ms:
                    views[side] = replace(view, from_ms=moved)
                    notes.append(note | {"still_from_ms": view.from_ms, "now_from_ms": moved})
                continue
            if (own.first, own.last) != whole:
                notes.append(note | {"own_frames": [own.first, own.last]})
            if own.inside:
                notes.append(note | {"cuts_left_inside": [
                    {"at": cut.end, "alike": cut.alike} for cut in own.inside]})
        if any(own and (own.first, own.last) != whole for own in owns):
            piece = replace(
                piece, own=tuple((own.first, own.last) if own else whole for own in owns))
        if views != list(piece.picture.views):
            piece = replace(piece, picture=replace(piece.picture, views=tuple(views)))
        out.append(piece)
    return out, notes


def _followed(
    still: View, n: int, pieces: Sequence[Piece], found: Sequence[Sequence[Own | None]], fps: int,
) -> int | None:
    """Where a still is taken from when it holds the last frame of the picture before it, or the
    first of the next one: from the last or the first frame that belongs to that picture."""
    for near, end in ((n - 1, True), (n + 1, False)):
        if not 0 <= near < len(pieces):
            continue
        piece = pieces[near]
        for view, own in zip(piece.picture.views, found[near], strict=True):
            if own is None:
                continue
            frame, kept = (piece.frames - 1, own.last - 1) if end else (0, own.first)
            shown, moved = (
                view.from_ms + (piece.skip + k) * 1000 / fps * view.speed for k in (frame, kept))
            if abs(still.from_ms - shown) < 500 / fps * view.speed:
                return still.from_ms if frame == kept else round(moved)
    return None


def _out_of_a_transition(seen: Seen) -> int:
    """How many frames away a still finds a whole picture: none, unless it was taken in the
    middle of a dissolve or a whip."""
    for cut in cuts_of(seen)[0]:
        if cut.start <= 0 < cut.end:
            return min(cut.start - 1, cut.end, key=abs)
    return 0
