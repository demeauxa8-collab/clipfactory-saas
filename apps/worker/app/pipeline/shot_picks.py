"""The right picture of somebody for a moment of a clip.

``best_shot(plans, who, at)`` answers the stretch of the source to show while the words that
start at ``at`` are heard. Only three pictures of a person are honest there:

- the one of that very moment (``sync``): the lips and the words are the same;
- one of their silences, a little before or after, in the same scene;
- a shot of everybody, when nobody's lips move in it, or at that very moment.

Somebody who is heard is only shown in sync: any other picture of them would have their lips say
something else. When there is nothing honest within reach, the answer is None, and the editor
stays on what it had.

Times are in seconds of the source.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator, Mapping, Sequence
from itertools import zip_longest
from typing import Any

from .shot_people import FACING, described, warned
from .shot_writing import LAID

LISTENS, LENS, TOGETHER, SPEAKS = KINDS = "listening", "camera", "both", "speaking"

# How far a picture may be taken from, in seconds. In a talk where the host is filmed one second
# out of nine, 90 leaves 48 % of the instants without a silent face of the host, 300 leaves 15 %
# and 600 leaves 1 %; the nearest one still wins.
REACH = 600.0
# Their own voice for this long under a picture of them: they speak.
_HEARD = 0.2
# A picture shorter than this is a flash.
_LEAST = 0.64
_EDGE = 0.04  # one picture, against the cuts of the source
# How fast a silence loses its worth when it goes away from the words, in seconds. A face answers
# what was just said: one that comes before the words counts as if it was further.
_NEAR, _BEFORE = 30.0, 1.4
_SYNC = 1.6  # what the very moment is worth, against a silence taken next to it
_LARGE_ZOOM = 1.8  # over this zoom the face is small in the source, and soft on a phone


def best_shot(
    plans: Mapping[str, Any], who: str, at: float, *, seconds: float = 1.6,
    kind: str | None = None, reach: float = REACH, used: Iterable[Sequence[float]] = (),
) -> dict[str, Any] | None:
    """The best picture of ``who`` for the words heard from ``at`` on, or None.

    ``kind``: "listening", "camera" (they look into the lens), "both" (with somebody else), None
    for the best of them, their own words in sync included ("speaking"). ``reach``: how far it
    may be taken from. ``used``: the stretches already shown, not to show them twice.

    Answers the keys of the bank of faces (``id``, ``who``, ``from``, ``to``, ``peak``, ``crop``,
    ``eyes_y``, ``face_y``, ``zoom_max``, ``feels``, ``mood``, ``never_on``, ``stop``, ``talks``,
    ``ecrit``: letters can be read, on clothes too; ``overlay``: the show wrote over it), with
    ``kind``, ``sync``, ``camera``, ``score`` and ``why``. ``to - from`` may be shorter than
    ``seconds``, never longer. A shot of two has ``crops``, one frame for each, and ``crop`` is
    None when no vertical frame holds them all."""
    return next(iter(shots_for(
        plans, who, at, seconds=seconds, kind=kind, reach=reach, used=used)), None)


def bank(plans: Mapping[str, Any], most: int = 15) -> list[dict[str, Any]]:
    """The strongest silent faces of everybody, up to ``most`` each, in the shape of the bank
    of faces. The people take turns, the one who speaks the most first. A face with words over
    it is there only for somebody who has no other."""
    rows = []
    for person in plans["persons"]:
        clean = [row for row in person["expressions"] if not row.get("overlay")]
        rows.append((clean or person["expressions"])[:most])
    return [row for rank in zip_longest(*rows) for row in rank if row is not None]


def shots_for(
    plans: Mapping[str, Any], who: str, at: float, *, seconds: float = 1.6,
    kind: str | None = None, reach: float = REACH, used: Iterable[Sequence[float]] = (),
) -> list[dict[str, Any]]:
    """All the pictures ``best_shot`` chooses from, the best one first."""
    if kind is not None and kind not in KINDS:
        raise ValueError(f"unknown kind of picture: {kind!r}, not one of {KINDS}")
    number, person = next(((number, row) for number, row in enumerate(plans["persons"], start=1)
                           if row["id"] == who), (0, None))
    here = _shot_at(plans, at)
    if person is None or here is None:
        return []
    seen = [(float(span[0]), float(span[1])) for span in used]
    enough = min(_HEARD, 0.5 * seconds)
    speaks = _overlap(person["turns"], at, at + seconds) >= enough
    found = list(_now(plans, person, here, at, seconds, speaks))
    # When nobody can tell who speaks, a silent face may be the one of the speaker.
    if not speaks and _overlap(plans.get("doubts") or (), at, at + seconds) < enough:
        found += _silent(person, here["scene"], at, seconds)
        found += _of_two(person, here["scene"], at, seconds)
    out = []
    for row in found:
        if row["to"] - row["from"] < min(_LEAST, seconds) - 1e-6 \
                or (kind is not None and row["kind"] != kind) \
                or abs(row["from"] - at) > reach \
                or any(row["from"] < end and row["to"] > start for start, end in seen):
            continue
        row["score"] = round(_score(row, at, seconds), 3)
        row["why"] = _why(plans, row, at, seconds)
        row["id"] = f"P{number}@{row['from']:.2f}"
        out.append(row)
    return sorted(out, key=lambda row: (-row["score"], row["from"]))


# --- where we are ---------------------------------------------------------------


def _overlap(spans: Iterable[Sequence[float]], start: float, end: float) -> float:
    return sum(max(0.0, min(span[1], end) - max(span[0], start)) for span in spans)


def _shot_at(plans: Mapping[str, Any], at: float) -> Mapping[str, Any] | None:
    """The shot of this instant, the nearest one with a scene during a transition."""
    known = [shot for shot in plans["shots"] if "scene" in shot]
    return min(known, key=lambda shot: max(shot["from"] - at, at - shot["to"], 0.0), default=None)


# --- the three honest pictures --------------------------------------------------


def _now(
    plans: Mapping[str, Any], person: Mapping[str, Any], shot: Mapping[str, Any], at: float,
    seconds: float, speaks: bool,
) -> Iterator[dict[str, Any]]:
    """What the source shows of them at that very moment."""
    seen = next((row for row in person["shots"]
                 if row["from"] <= at + _EDGE and row["to"] >= at + _LEAST
                 and row["camera"] == shot["camera"]), None)
    if seen is None:
        return
    who, start, end = person["id"], max(at, seen["from"]), min(at + seconds, seen["to"])
    # Somebody who moves during the shot has frames for each place they stay at: the picture
    # stops when they leave this one.
    place = next((part for part in shot.get("parts") or () if part["to"] >= start + _LEAST), shot)
    end = min(end, place["to"])
    frame = _frame(place, who, start, end)
    if frame is None or any(shut <= at + _EDGE and at < opened for shut, opened in
                            plans.get("closed", {}).get(who, ())):
        return  # nothing to look at, or closed eyes to begin with
    strongest = max((moment for quiet in person["quiet"] for moment in quiet["moments"]
                     if start <= moment["at"] <= end), key=lambda moment: moment["force"],
                    default={"at": round(start, 2), "force": 0.0})
    row = {
        "who": who, "from": round(start, 2), "to": round(end, 2), "peak": strongest["at"],
        "camera": seen["camera"], "scene": seen["scene"], "sync": True, **frame,
        "force": strongest["force"], "mood": strongest.get("mood", ""),
        "ecrit": shot.get("ecrit"),
        "overlay": any(row["genre"] == LAID and row["de"] < end and row["a"] > start
                       for row in shot.get("ecritures") or ()),
        "kind": SPEAKS if speaks else LISTENS,
    }
    described(row, listens=True)
    if speaks or not row["mood"]:
        row.pop("never_on", None)  # their own words, or how they really took the ones we hear
    if speaks:
        row |= {"feels": "parle, en direct", "stop": 2, "talks": True}
    yield row
    for shared in person["together"]:
        if shared["from"] <= at + _EDGE and shared["to"] >= end - _EDGE:
            yield {**row, "kind": TOGETHER, "crop": shared["crop"], "crops": shared["crops"],
                   "feels": f"les deux, en direct : {row['feels']}"}


def _frame(
    place: Mapping[str, Any], who: str, start: float, end: float
) -> dict[str, Any] | None:
    """The closest frame that keeps their whole face from ``start`` to ``end``."""
    def of(key: str) -> Any:
        value = place.get(key) or {}
        return value.get(who) or {} if who in value else value

    crops, gone = of("crops"), of("sort")
    sizes = [size for size in ("close", "medium", "wide") if size in crops]
    if not sizes:
        return None
    size = next((size for size in sizes if not _overlap(gone.get(size) or (), start, end)),
                sizes[-1])
    return {"crop": crops[size], **{
        key: of(key)[size] for key in ("eyes_y", "face_y", "zoom_max")}}


def _window(start: float, end: float, seconds: float, peak: float | None) -> tuple[float, float]:
    """``seconds`` of a silence, its strongest moment a little after the beginning."""
    if end - start <= seconds:
        return start, end
    first = (start + end - seconds) / 2 if peak is None else peak - 0.4 * seconds
    first = min(max(start, first), end - seconds)
    return first, first + seconds


def _silent(
    person: Mapping[str, Any], scene: int, at: float, seconds: float
) -> Iterator[dict[str, Any]]:
    """Their silences of this scene, one window around each of their moments."""
    for quiet in person["quiet"]:
        if quiet["scene"] != scene:
            continue
        for moment in quiet["moments"] or [None]:
            start, end = _window(
                quiet["from"], quiet["to"], seconds, moment and moment["at"])
            row = {key: value for key, value in quiet.items() if key not in ("moments", "alone")}
            row |= {
                "who": person["id"], "from": round(start, 2), "to": round(end, 2),
                "peak": moment["at"] if moment else round((start + end) / 2, 2),
                "force": moment["force"] if moment else 0.0, "sync": False,
                "mood": (moment or {}).get("mood", ""), "kind": LISTENS,
            }
            described(row, quiet["listens"])
            yield row
            if quiet.get("lens"):
                yield {**row, "kind": LENS, "feels": f"regarde l'objectif, {row['feels']}"}


def _of_two(
    person: Mapping[str, Any], scene: int, at: float, seconds: float
) -> Iterator[dict[str, Any]]:
    """The shots they share, while nobody's lips move."""
    for shared in person["together"]:
        if shared["scene"] != scene:
            continue
        for still in shared["still"]:
            start, end = _window(still[0], still[1], seconds, None)
            yield warned({
                "who": person["id"], "from": round(start, 2), "to": round(end, 2),
                "peak": round((start + end) / 2, 2), "camera": shared["camera"], "scene": scene,
                "crop": shared["crop"], "crops": shared["crops"], "ecrit": shared.get("ecrit"),
                "overlay": shared.get("overlay", False), "mood": "", "stop": 2, "talks": False,
                "feels": "les deux, personne ne parle", "sync": False, "kind": TOGETHER,
            })


# --- choosing -------------------------------------------------------------------


def _score(row: Mapping[str, Any], at: float, seconds: float) -> float:
    gap = max(0.0, row["from"] - at - seconds) if row["from"] >= at else \
        _BEFORE * max(0.0, at - row["to"])
    worth = _SYNC if row["sync"] else math.exp(-gap / _NEAR)
    worth *= 1 + 0.25 * min(4.0, row.get("force", 0.0))
    worth *= min(1.0, (row["to"] - row["from"]) / seconds) ** 0.5
    if row.get("listens") is False:
        worth *= 0.7  # a pause in their own words: they do not listen to anybody
    if row.get("crop"):
        worth *= min(1.0, _LARGE_ZOOM / row["crop"][2]) ** 0.5
    if "turned" in row:
        worth *= 1 - 0.3 * min(1.0, max(0.0, abs(row["turned"]) - FACING) / 0.6)
    return worth * (0.3 if row.get("overlay") else 1.0)


def _why(plans: Mapping[str, Any], row: Mapping[str, Any], at: float, seconds: float) -> str:
    """In a few words, for the editor and for whoever checks it."""
    if row["sync"]:
        others = [person["id"] for person in plans["persons"] if person["id"] != row["who"]
                  and _overlap(person["turns"], at, at + seconds) >= _HEARD]
        if row["talks"]:
            return "l'image de cet instant : ses lèvres disent ce qu'on entend"
        return "l'image de cet instant" + (f", pendant que {others[0]} parle" if others else "")
    gap = row["from"] - at
    when = f"{abs(gap):.0f} s {'après' if gap > 0 else 'avant'}"
    what = "personne ne parle" if row["kind"] == TOGETHER else "aucun mot sur ses lèvres"
    return f"pris {when}, dans la même scène : {what}"
