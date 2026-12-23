"""The shot map of a source: what an editor has to know before it cuts.

``read_plans`` takes a video nobody ever opened and answers, for every shot: the camera it
comes from, who is in the picture, who speaks, three vertical frames per person that keep
the whole head, one more with room for a title, and the moments where somebody's eyes are
closed. No name is written by hand: the cameras are letters, the people are "personne 1",
"personne 2", unless a model may look at one board of pictures (``ask``) and say who they
seem to be.

The faces are measured by ``native/facemap``, once for the whole source at a few pictures a
second, then at every picture inside the passages that will be cut (``spans``). What was
measured stays in ``workdir``: a second call only measures what is new.

``python -m app.pipeline.shot_plans VIDEO --out plans.json`` does the same from a terminal.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import inspect
import json
import math
import os
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import Any

import structlog
from PIL import Image, ImageDraw, ImageFont

from ..settings import get_settings
from .face_map import Face, _merge
from .ffmpeg import _run, probe_media
from .shot_cameras import Seat, Sitter, View, find_cameras, find_people, find_seats, views_of
from .shot_frames import (
    SIZES,
    Crop,
    Extent,
    Head,
    Picture,
    closest,
    exits,
    frames,
    heights,
    parts,
    titled,
)
from .shot_voices import Heard, Mouths, Turn, owners, told_apart, who_speaks
from .shot_writing import Words, Writing, read_writing, words_of

log = structlog.get_logger()

Span = tuple[float, float]
Ask = Callable[..., Any]

# --- measuring ------------------------------------------------------------------
_PACE, _CLOSE_PACE = 6, 25  # pictures a second: everywhere, then inside the passages
_WIDTH = 1280  # pixels: a face of a wide shot still has its lips
_EVERY = 2  # seconds between two measures of the colours and of the heads
_READ, _READ_CLOSE = 20, 1  # seconds between two pictures read for their writing
_AROUND_SPAN = 2.0  # seconds measured around a passage, for a cut that moves
_LIMIT_BASE, _LIMIT_PER_SECOND, _LIMIT_CLOSE = 120.0, 0.5, 2.0

# --- what a shot is -------------------------------------------------------------
_TRANSITION = "T"
BOTH, UNKNOWN = "les deux", "?"
_WHOLE: Crop = (0.5, 0.5, 1.0)
# A person of a camera is measured in the shot from this many pictures on.
_LEAST_FACES = 3
# Somebody seen for less than this share of what the camera shows is a mistake.
_RARE = 0.05
# The second voice of a shot counts from this much, in seconds and as a share.
_SECOND_VOICE, _SECOND_SHARE = 0.6, 0.12
_LEAST_VOICE = 0.25
# What the face box leaves out when the head itself was not measured, in heights and widths.
_ABOVE, _BELOW, _BESIDE = 0.55, 0.14, 0.12
_HEAD_AROUND_MS = 3000

# Pixels of face under which the lips say little about whose voice it is.
_LEAST_LIPS = 100

# --- closed eyes ----------------------------------------------------------------
# Against the usual opening of the same eyes around that time: closed under the first share,
# open again over the second one.
_CLOSING, _OPEN_AGAIN = 0.6, 0.75
_USUAL_MS, _USUAL_SHARE, _USUAL_LEAST = 10_000, 0.7, 0.11
_LEAST_EYES = 90  # pixels of face under which eyelids are noise
_LEAST_CLOSED_MS, _EYES_GAP_MS = 80, 260

# --- the board ------------------------------------------------------------------
# A talk has less than a dozen cameras: one page. A film made of two hundred places needs more
# of them for the same question.
_BOARD_COLUMNS, _BOARD_CELL = 3, (560, 315)
_BOARD_CAMERAS, _BOARD_PAGES = 12, 3
_BOARD_LEAST_MS = 1500
_SYSTEM = (
    "Tu regardes les caméras d'une émission filmée pour préparer son montage. "
    "Tu réponds seulement par un objet JSON."
)
_QUESTION = """\
Une ou plusieurs planches, une image par caméra. La lettre de la caméra est en haut à gauche ;
chaque visage porte un numéro (A1, C2). Plusieurs numéros sont souvent la même personne, vue par
deux caméras, parfois avec d'autres vêtements : fie-toi au visage.

Réponds par cet objet :
{"people": [{"name": "…", "faces": ["A1", "C2"]}], "cameras": {"A": {"what": "…", "usable": true}}}

- "people" : une entrée par personne réelle, avec TOUS ses numéros. "name" dit son rôle en un ou
  deux mots français, en minuscules, accordé à ce que tu vois : "invité", "invitée", "animateur",
  "animatrice", "intervieweur", "professeur"… Jamais un vrai nom, même s'il est écrit à l'image.
  Deux personnes n'ont jamais le même nom : "invité à gauche", "invité en bleu". Un visage sur une
  photo, une affiche ou un écran n'est pas une personne de l'émission : ne le mets nulle part.
- "cameras" : pour chaque lettre, "what" décrit le plan en douze mots au plus, avec les noms que tu
  viens de choisir et qui est à gauche ou à droite quand ils sont plusieurs. "usable" vaut false
  pour un carton, un document, une illustration ou une image de transition.
"""


# --- reading a report -----------------------------------------------------------


@dataclass
class Reading:
    """A measured source, before anybody is named."""

    aspect: float
    height: int
    views: list[View]
    cameras: list[list[View]]
    seats: list[Seat]
    people: int
    heard: Heard
    pixels: float
    read: list[tuple[float, list[Words]]] = field(default_factory=list)  # the writing
    turns: list[Turn] = field(default_factory=list)
    wanted: list[Span] = field(default_factory=list)  # the passages, in ms; empty for all

    @property
    def tall(self) -> float:
        return 1 / self.aspect

    def person(self, sitter: Sitter) -> int:
        return self.seats[sitter.seat].person

    def mouths(self) -> Mouths:
        """The lips of the people, by person."""
        mouths = Mouths(self.heard)
        for number, views in enumerate(self.cameras):
            for view in views:
                for sitter in view.sitters:
                    if sitter.seat >= 0 and self.person(sitter) >= 0:
                        mouths.add(self.person(sitter), sitter.faces, self.pixels, number)
        return mouths


def read_report(report: dict, *, source_height: int | None = None) -> Reading:
    """Shots, cameras and seats of a report of the tool; the people by their colours."""
    pixels = float(report["height"])
    aspect = float(report["width"]) / pixels
    views = [view for window in report["windows"] for view in views_of(window, 1 / aspect)]
    cameras = find_cameras(views)
    seats = find_seats(cameras, 1 / aspect)
    _drop_rare(seats, cameras)
    seats = find_seats(cameras, 1 / aspect)
    heard = Heard([
        (float(window["start_ms"]), window.get("voice") or []) for window in report["windows"]
    ])
    read = sorted(
        ((float(frame["ms"]), words_of(frame["text"], aspect))
         for window in report["windows"] for frame in window["frames"] if "text" in frame),
        key=lambda row: row[0])
    reading = Reading(
        aspect, source_height or int(pixels), views, cameras, seats, 0, heard, pixels, read)
    reading.people = find_people(seats, cameras, _by_voice(reading))
    return reading


def _drop_rare(seats: Sequence[Seat], cameras: Sequence[Sequence[View]]) -> None:
    """Forget the hands and the paintings that were a face for a second."""
    for number, views in enumerate(cameras):
        looked = sum(len(view.samples) for view in views)
        here = [index for index, seat in enumerate(seats) if seat.camera == number]
        rare = {index for index in here if seats[index].lasts < _RARE * looked}
        if len(rare) < len(here):
            for view in views:
                view.sitters = [sitter for sitter in view.sitters if sitter.seat not in rare]


def _by_voice(reading: Reading) -> Callable[[Seat, Seat], float | None]:
    """Tells two seats apart by the voice heard while their lips move."""
    taught: dict[int, list[int]] = {}

    def steps(seat: Seat) -> list[int]:
        if id(seat) not in taught:
            mouths = Mouths(reading.heard)
            for sitter in seat.sitters:
                if sitter.height * reading.pixels >= _LEAST_LIPS:
                    mouths.add(0, sitter.faces, reading.pixels)
            taught[id(seat)] = [step for step in sorted(mouths.seen)
                                if mouths.alone(step) is not None]
        return taught[id(seat)]

    return lambda one, other: told_apart(reading.heard, steps(one), steps(other))


# --- the people of a shot -------------------------------------------------------


def _heads(sitter: Sitter, seat: Seat) -> list[Head]:
    """Where the whole head is on every picture: measured now and then, carried by the face
    box in between."""
    measured = _head_offsets(sitter.faces)
    usual = _usual(measured) or _usual(
        [row for other in seat.sitters for row in _head_offsets(other.faces)])
    times = [row[0] for row in measured]
    out = []
    for ms, face in sitter.faces:
        near = measured[bisect_left(times, ms - _HEAD_AROUND_MS):
                        bisect_right(times, ms + _HEAD_AROUND_MS)]
        above, left, right = _usual(near) or usual or (_ABOVE, _BESIDE, _BESIDE)
        below = face.y + face.height
        chin = max(below, face.chin) if face.chin else below + _BELOW * face.height
        out.append(Head(
            ms, min(face.x + 0.14 * face.width, face.x - left * face.width),
            max(face.x + 0.86 * face.width, face.x + (1 + right) * face.width),
            face.y - above * face.height, face.y - 0.45 * above * face.height,
            face.eye_y, min(chin, face.y + 1.35 * face.height),
            (face.x + 0.14 * face.width, face.x + 0.86 * face.width),
        ))
    return _steady(out)


def _head_offsets(faces: Sequence[tuple[float, Face]]) -> list[tuple[float, ...]]:
    """What the head adds to the box of the face: above, on its left and on its right."""
    return [
        (ms, (face.y - face.head[1]) / face.height, (face.x - face.head[0]) / face.width,
         (face.head[2] - face.x - face.width) / face.width)
        for ms, face in faces if face.head
    ]


def _usual(rows: Sequence[tuple[float, ...]]) -> tuple[float, ...] | None:
    return tuple(median(values) for values in zip(*rows, strict=True))[1:] if rows else None


def _steady(heads: list[Head], reach: float = 0.06) -> list[Head]:
    """Without the boxes that jump away for a picture or two: mistakes, not moves."""
    if len(heads) < 5:
        return heads
    kept = []
    for index, head in enumerate(heads):
        near = heads[max(0, index - 3):index + 4]
        if (
            abs(head.middle - median(h.middle for h in near)) < reach
            and abs(head.eyes - median(h.eyes for h in near)) < reach
            and abs(head.chin - head.crown - median(h.chin - h.crown for h in near)) < reach
        ):
            kept.append(head)
    return kept if len(kept) >= 3 else heads


def _closed(faces: Sequence[tuple[float, Face]], aspect: float, pixels: float) -> list[Span]:
    """When the eyes of somebody are closed, in seconds."""
    rows = []
    for ms, face in faces:
        if face.lids is None or not face.eyes or face.height * pixels < _LEAST_EYES:
            continue
        (x0, y0), (x1, y1) = face.eyes
        gap = math.hypot((x1 - x0) * aspect, y1 - y0)
        if gap > 0:
            rows.append((ms, sum(face.lids) / 2 * face.height / gap))
    if len(rows) < 8:
        return []
    times = [ms for ms, _ in rows]
    opening, reference, until = [], 0.0, -math.inf
    for ms, value in rows:
        if ms > until:  # the usual opening, looked at again every second
            near = sorted(v for _, v in rows[bisect_left(times, ms - _USUAL_MS):
                                             bisect_right(times, ms + _USUAL_MS)])
            reference = max(_USUAL_LEAST, near[int((len(near) - 1) * _USUAL_SHARE)])
            until = ms + 1000
        opening.append(value / reference)
    found: list[Span] = []
    index, step = 0, _usual_step(times)
    while index < len(rows):
        if opening[index] >= _CLOSING:
            index += 1
            continue
        first = last = index
        while first > 0 and opening[first - 1] < _OPEN_AGAIN \
                and times[first] - times[first - 1] <= _EYES_GAP_MS:
            first -= 1
        while last + 1 < len(rows) and opening[last + 1] < _OPEN_AGAIN \
                and times[last + 1] - times[last] <= _EYES_GAP_MS:
            last += 1
        end = times[last] + step
        if end - times[first] >= _LEAST_CLOSED_MS:
            # The picture before the first closed one already shows them closing.
            start = max(times[0], times[first] - min(80.0, step))
            if found and start / 1000 <= found[-1][1]:
                found[-1] = (found[-1][0], round(end / 1000, 2))
            else:
                found.append((round(start / 1000, 2), round(end / 1000, 2)))
        index = last + 1
    return found


def _usual_step(times: Sequence[float]) -> float:
    return min(200.0, median(b - a for a, b in pairwise(times)))


# --- writing the map ------------------------------------------------------------


@dataclass(frozen=True)
class Named:
    """What the people and the cameras are called."""

    people: tuple[str, ...]
    cameras: dict[int, str] = field(default_factory=dict)  # what each one shows
    unusable: frozenset[int] = frozenset()


def _letter(number: int) -> str:
    """A, B… without the T of the transitions, then AA, AB…"""
    letters = "ABCDEFGHIJKLMNOPQRSUVWXYZ"
    return letters[number] if number < len(letters) else (
        letters[number // len(letters) - 1] + letters[number % len(letters)])


def _said(turns: Sequence[tuple[float, float, str]], start: float, end: float) -> Counter[str]:
    said: Counter[str] = Counter()
    for since, until, who in turns:
        if (time := min(until, end) - max(since, start)) > 0:
            said[who] += time
    return said


def _speaks(turns: Sequence[tuple[float, float, str]], start: float, end: float) -> str:
    said = _said(turns, start, end)
    total = sum(said.values())
    if total < _LEAST_VOICE:
        return UNKNOWN
    ranked = said.most_common(2)
    if len(ranked) > 1 and UNKNOWN not in (ranked[0][0], ranked[1][0]) \
            and ranked[1][1] >= max(_SECOND_VOICE, _SECOND_SHARE * total):
        return BOTH
    return ranked[0][0] if ranked[0][1] >= 0.5 * total or len(ranked) > 1 else UNKNOWN


def _what(reading: Reading, number: int, names: Sequence[str]) -> str:
    """A camera in a few words, when nobody looked at it."""
    seats = sorted((seat for seat in reading.seats if seat.camera == number and seat.sitters),
                   key=lambda seat: median(sitter.x for sitter in seat.sitters))
    if not seats:
        return "image sans visage : carton, document ou illustration"
    tall = max(median(sitter.height for sitter in seat.sitters) for seat in seats)
    size = next(name for least, name in (
        (0.32, "gros plan"), (0.2, "plan rapproché"), (0.11, "plan moyen"), (0.0, "plan large")
    ) if tall >= least)
    if len(seats) == 1:
        return f"{size}, {names[seats[0].person]}"
    places = ("à gauche", "à droite") if len(seats) == 2 else ("à gauche", "au milieu", "à droite")
    return f"{size}, " + ", ".join(
        names[seat.person] + (f" {places[index]}" if len(seats) <= 3 else "")
        for index, seat in enumerate(seats))


def _measure(heads: Sequence[Head], picture: Picture) -> dict[str, Any]:
    """The frames of a person, and where the eyes and the face fall in them."""
    extent = Extent.of(heads)
    crops = frames(extent, picture)
    band = titled(extent, picture)
    levels = {size: heights(heads, crop) for size, crop in crops.items()}
    eyes, face = heights(heads, band)
    out = {
        size: [[round(start / 1000, 2), round(end / 1000, 2)] for start, end in gone]
        for size, crop in (*crops.items(), ("titled", band))
        if (gone := exits(heads, crop, picture))
    }
    return {
        "crops": {size: list(crop) for size, crop in crops.items()},
        "eyes_y": {size: level[0] for size, level in levels.items()},
        "face_y": {size: list(level[1]) for size, level in levels.items()},
        "zoom_max": {size: closest(extent, crop, picture) for size, crop in crops.items()},
        "titled": {"crop": list(band), "eyes_y": eyes, "face_y": list(face),
                   "zoom_max": closest(extent, band, picture)},
        **({"sort": out} if out else {}),
    }


def _middle_frames(found: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The usual frames of a camera: the middle of those of its shots."""
    return {
        "crops": {size: [round(median(row["crops"][size][axis] for row in found), 4)
                         for axis in range(3)] for size in SIZES},
        "eyes_y": {size: round(median(row["eyes_y"][size] for row in found), 3)
                   for size in SIZES},
        "face_y": {size: [round(median(row["face_y"][size][edge] for row in found), 3)
                          for edge in range(2)] for size in SIZES},
        "zoom_max": {size: round(median(row["zoom_max"][size] for row in found), 3)
                     for size in SIZES},
    }


def write_plans(reading: Reading, named: Named) -> dict[str, Any]:
    """The map, in the shape the editor reads."""
    names = named.people
    picture = Picture(reading.aspect, reading.height)
    turns = [(round(start / 1000, 2), round(end / 1000, 2), names[who] if who >= 0 else UNKNOWN)
             for start, end, who in reading.turns]
    found: dict[int, dict[int, dict[str, Any]]] = {}
    heads: dict[int, list[Head]] = {}
    for index, view in enumerate(reading.views):
        for sitter in view.sitters:
            if len(sitter.faces) >= _LEAST_FACES:
                rows = _heads(sitter, reading.seats[sitter.seat])
                heads[id(sitter)] = rows
                found.setdefault(index, {})[sitter.seat] = _measure(rows, picture)
    usual = {
        seat: _middle_frames([rows[seat] for rows in found.values() if seat in rows])
        for seat in {seat for rows in found.values() for seat in rows}
    }

    def by_person(values: dict[int, Any]) -> Any:
        """One person: the value itself. Several: by name."""
        named_values = {names[reading.seats[seat].person]: value for seat, value in values.items()}
        return next(iter(named_values.values())) if len(named_values) == 1 else named_values

    cameras: dict[str, Any] = {}
    seats_of: dict[int, list[int]] = defaultdict(list)
    for index, seat in enumerate(reading.seats):
        if index in usual:
            seats_of[seat.camera].append(index)
    for number in range(len(reading.cameras)):
        seats = sorted(seats_of[number],
                       key=lambda index: median(s.x for s in reading.seats[index].sitters))
        entry: dict[str, Any] = {
            "what": named.cameras.get(number) or _what(reading, number, names),
            "who": names[reading.seats[seats[0]].person] if len(seats) == 1
            else BOTH if seats else UNKNOWN,
        }
        if number in named.unusable or not seats:
            entry["who"] = UNKNOWN
            entry["crops"] = {size: list(_WHOLE) for size in SIZES}
        else:
            for key in ("crops", "eyes_y", "face_y", "zoom_max"):
                entry[key] = by_person({seat: usual[seat][key] for seat in seats})
        cameras[_letter(number)] = entry
    if any(view.camera < 0 for view in reading.views):
        cameras[_TRANSITION] = {
            "what": "transition ou éclair, inutilisable", "who": UNKNOWN,
            "crops": {size: list(_WHOLE) for size in SIZES},
        }
    writing = read_writing(reading.views, reading.read, reading.person)
    shots = []
    for index, view in enumerate(reading.views):
        start, end = round(view.start / 1000, 2), round(view.end / 1000, 2)
        shot: dict[str, Any] = {
            "from": start, "to": end,
            "camera": _letter(view.camera) if view.camera >= 0 else _TRANSITION,
            "speaks": _speaks(turns, start, end) if view.camera >= 0 else UNKNOWN,
            "crops": None, "note": "",
        }
        if index in writing:
            shot["ecrit"] = bool(writing[index])
            if writing[index]:
                shot["ecritures"] = [_written(row) for row in writing[index]]
        shots.append(shot)
        if view.camera < 0 or view.camera in named.unusable or not seats_of[view.camera]:
            continue
        measured = found.get(index, {})
        seats = seats_of[view.camera]
        rows = {seat: measured.get(seat) for seat in seats}
        if any(rows.values()):
            shot["crops"] = by_person({
                seat: (row or usual[seat])["crops"] for seat, row in rows.items()})
            for key in ("eyes_y", "face_y", "zoom_max"):
                shot[key] = by_person({
                    seat: (row or usual[seat])[key] for seat, row in rows.items()})
            shot["titled"] = by_person({
                seat: row["titled"] for seat, row in rows.items() if row} or {})
            if gone := {seat: row["sort"] for seat, row in rows.items() if row and "sort" in row}:
                shot["sort"] = by_person(gone) if len(seats) == 1 else {
                    names[reading.seats[seat].person]: out for seat, out in gone.items()}
            if len(seats) > 1 and len([row for row in rows.values() if row]) == 1:
                only = next(seat for seat, row in rows.items() if row)
                shot["titled"] = {names[reading.seats[only].person]: rows[only]["titled"]}
        if len(view.sitters) == 1 and len(seats) == 1 and id(view.sitters[0]) in heads:
            track = heads[id(view.sitters[0])]
            pieces = parts(track, view.start, view.end)
            if len(pieces) > 1:
                shot["parts"] = [
                    {"from": _picture(a), "to": _picture(b), **_measure(
                        [head for head in track if a <= head.ms < b] or track, picture)}
                    for a, b in pieces
                ]
                shot["parts"][0]["from"], shot["parts"][-1]["to"] = start, end
                shot.pop("sort", None)
                if gone := _joined(part["sort"] for part in shot["parts"] if "sort" in part):
                    shot["sort"] = gone
        shot["note"] = _note(shot, cameras[shot["camera"]], turns)
    closed: dict[str, list[list[float]]] = {}
    for person, name in enumerate(names):
        spans = sorted(
            span for view in reading.views for sitter in view.sitters
            if reading.person(sitter) == person
            for span in _closed(sitter.faces, reading.aspect, reading.pixels)
        )
        if spans:
            closed[name] = [list(span) for span in spans]
    return {"cameras": cameras, "shots": shots, "turns": [list(turn) for turn in turns],
            "closed": closed}


def _joined(rows: Iterable[dict[str, list[list[float]]]]) -> dict[str, list[list[float]]]:
    out: dict[str, list[list[float]]] = {}
    for row in rows:
        for size, spans in row.items():
            out.setdefault(size, []).extend(spans)
    return out


def _written(writing: Writing) -> dict[str, Any]:
    """Words seen in a shot: what they are part of, where (left, top, right, bottom) and when."""
    return {
        "texte": writing.text, "genre": writing.kind,
        "ou": [round(min(1.0, max(0.0, edge)), 3) for edge in writing.box],
        "de": round(writing.start / 1000, 2), "a": round(writing.end / 1000, 2),
    }


def _picture(ms: float) -> float:
    """The time of a picture, in seconds, on a grid of 40 ms."""
    return round(round(ms / 40) * 0.04, 2)


def _note(shot: dict[str, Any], camera: dict[str, Any], turns: Sequence[tuple]) -> str:
    if shot["speaks"] in (UNKNOWN, BOTH, "") or camera["who"] in (BOTH, UNKNOWN):
        return ""
    return "" if shot["speaks"] == camera["who"] else f"on entend {shot['speaks']}, hors champ"


# --- naming ---------------------------------------------------------------------


def _shown(reading: Reading, number: int) -> tuple[float, list[tuple[int, Face]]]:
    """The best instant to show a camera: all its people, their eyes open."""
    seats = {index for index, seat in enumerate(reading.seats)
             if seat.camera == number and seat.sitters}
    best: tuple[tuple, float, list[tuple[int, Face]]] | None = None
    usual_lids = median([
        min(face.lids) for view in reading.cameras[number] for sitter in view.sitters
        for _, face in sitter.faces if face.lids
    ] or [0.0])
    for view in reading.cameras[number]:
        by_time: dict[float, list[tuple[int, Face]]] = defaultdict(list)
        for sitter in view.sitters:
            for ms, face in sitter.faces:
                by_time[ms].append((sitter.seat, face))
        for ms, faces in by_time.items():
            if min(ms - view.start, view.end - ms) < min(400.0, view.lasts / 4):
                continue
            lids = min((min(face.lids) for _, face in faces if face.lids), default=0.0)
            # The longest shot is the most ordinary one: nothing is written over it.
            rank = (len({seat for seat, _ in faces} & seats), lids >= usual_lids, view.lasts, lids)
            if best is None or rank > best[0]:
                best = rank, ms, faces
    if best is not None:
        return best[1], best[2]
    longest = max(reading.cameras[number], key=lambda view: view.lasts)
    return (longest.start + longest.end) / 2, []


def _worth_showing(reading: Reading) -> list[int]:
    """The cameras a name is asked for: those that last. When there are too many of them, the
    ones of the passages first, then the ones with a face."""
    def rank(number: int) -> tuple[bool, bool, int]:
        views = reading.cameras[number]
        outside = bool(reading.wanted) and not any(
            view.start < end and view.end > start
            for view in views for start, end in reading.wanted)
        return outside, not any(view.sitters for view in views), number

    lasting = [number for number, views in enumerate(reading.cameras)
               if sum(view.lasts for view in views) >= _BOARD_LEAST_MS]
    return sorted(sorted(lasting, key=rank)[:_BOARD_CAMERAS * _BOARD_PAGES])


async def _boards(reading: Reading, source: str, folder: Path) -> tuple[list[Path], dict[str, int]]:
    """One picture per camera, faces numbered. Answers the pages, and the seat of every number."""
    pages, labels = [], {}
    numbers = _worth_showing(reading)
    for first in range(0, len(numbers), _BOARD_CAMERAS):
        path = folder / (f"cameras-{len(pages) + 1}.jpg" if pages else "cameras.jpg")
        labels |= await _page(reading, source, path, numbers[first:first + _BOARD_CAMERAS])
        pages.append(path)
    return pages, labels


async def _page(
    reading: Reading, source: str, path: Path, numbers: Sequence[int]
) -> dict[str, int]:
    width, height = _BOARD_CELL
    rows = -(-len(numbers) // _BOARD_COLUMNS)
    page = Image.new("RGB", (_BOARD_COLUMNS * width, rows * height), (20, 20, 20))
    labels: dict[str, int] = {}
    font = ImageFont.load_default(26)
    for place, number in enumerate(numbers):
        ms, faces = _shown(reading, number)
        picture = path.with_name(f"camera-{_letter(number)}.jpg")
        code, _, errors = await _run([
            get_settings().ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{ms / 1000:.3f}", "-i", source, "-frames:v", "1",
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease",
            "-q:v", "3", str(picture),
        ])
        if code or not picture.exists():
            log.warning("shot_plans.no_picture", reason=errors.strip()[:200])
            continue
        with Image.open(picture) as image:
            cell = image.convert("RGB")
        picture.unlink()
        draw = ImageDraw.Draw(cell)
        faces.sort(key=lambda item: item[1].center_x)
        for rank, (seat, face) in enumerate(faces, start=1):
            label = f"{_letter(number)}{rank}"
            labels[label] = seat
            left, top = face.x * cell.width, face.y * cell.height
            right, low = left + face.width * cell.width, top + face.height * cell.height
            draw.rectangle((left, top, right, low), outline=(255, 214, 0), width=2)
            _tag(draw, label, left, low + 2, font)
        _tag(draw, _letter(number), 6, 6, font)
        page.paste(cell, ((place % _BOARD_COLUMNS) * width, (place // _BOARD_COLUMNS) * height))
    page.save(path, quality=90)
    return labels


def _tag(draw: ImageDraw.ImageDraw, text: str, x: float, y: float, font: Any) -> None:
    draw.rectangle(draw.textbbox((x + 4, y + 2), text, font=font), fill=(0, 0, 0))
    draw.text((x + 4, y + 2), text, fill=(255, 214, 0), font=font)


def _object(answer: Any) -> dict[str, Any]:
    """The JSON object of an answer, whatever wraps it."""
    if isinstance(answer, dict):
        inner = answer.get("json")
        if isinstance(inner, dict):
            return inner
        if "people" in answer or "cameras" in answer:
            return answer
        answer = answer.get("text") or ""
    text = str(answer)
    first, last = text.find("{"), text.rfind("}")
    value = json.loads(text[first:last + 1]) if 0 <= first < last else {}
    return value if isinstance(value, dict) else {}


def _apply_names(reading: Reading, answer: dict[str, Any], labels: dict[str, int]) -> Named:
    """Join the seats somebody recognised, and call everybody by their role."""
    told, roles = [], []
    used: set[int] = set()
    for person in answer.get("people") or []:
        seats = {labels[face] for face in person.get("faces") or [] if face in labels} - used
        name = " ".join(str(person.get("name") or "").lower().split())[:32]
        if seats and name and name not in (UNKNOWN, BOTH):
            told.append(sorted(seats))
            roles.append(name)
            used |= seats
    if told:
        _forget_portraits(reading, set(labels.values()) - used, used)
        told = [[seat for seat in seats if reading.seats[seat].sitters] for seats in told]
        reading.people = find_people(reading.seats, reading.cameras, _by_voice(reading), told)
    names = [f"personne {number + 1}" for number in range(reading.people)]
    taken: Counter[str] = Counter()
    for seats, name in zip(told, roles, strict=True):
        taken[name] += 1
        names[reading.seats[seats[0]].person] = (
            name if taken[name] == 1 else f"{name} {taken[name]}")
    what, unusable = {}, set()
    for number in _worth_showing(reading):
        row = (answer.get("cameras") or {}).get(_letter(number))
        if isinstance(row, dict):
            if text := " ".join(str(row.get("what") or "").split())[:120]:
                what[number] = text
            if row.get("usable") is False and not any(
                label.startswith(_letter(number)) and seat in used for label, seat in labels.items()
            ):
                unusable.add(number)
    return Named(tuple(names), what, frozenset(unusable))


def _forget_portraits(reading: Reading, left_out: set[int], named: set[int]) -> None:
    """A face that was shown and that nobody named is a photo, a poster or a screen: it goes
    away when somebody else was named in the same camera."""
    cameras = {reading.seats[seat].camera for seat in named}
    for seat in left_out:
        if reading.seats[seat].camera in cameras:
            reading.seats[seat].sitters.clear()
            for view in reading.views:
                view.sitters = [sitter for sitter in view.sitters if sitter.seat != seat]


async def _named(reading: Reading, source: str, workdir: Path, ask: Ask | None) -> Named:
    neutral = Named(tuple(f"personne {number + 1}" for number in range(reading.people)))
    if ask is None or not reading.cameras:
        return neutral
    try:
        pages, labels = await _boards(reading, source, workdir)
        (workdir / "cameras.json").write_text(json.dumps(labels))
        call = (ask if inspect.iscoroutinefunction(ask) else
                lambda *a, **k: asyncio.to_thread(ask, *a, **k))
        answer = _object(await call(_SYSTEM, _QUESTION, images=[str(page) for page in pages]))
        (workdir / "names.json").write_text(json.dumps(answer, ensure_ascii=False))
        return _apply_names(reading, answer, labels)
    except Exception as exc:  # a name is never a reason to lose the map
        log.warning("shot_plans.not_named", reason=f"{type(exc).__name__}: {exc}"[:200])
        return neutral


# --- who speaks -----------------------------------------------------------------


def _listen(reading: Reading, turns: Iterable[Sequence[Any]] | None) -> list[Turn]:
    """The turns of the people, heard here or taken from a diarization."""
    mouths = reading.mouths()
    if turns:
        rows = [(float(a) * 1000, float(b) * 1000, str(who)) for a, b, who, *_ in turns]
        whose = owners(rows, reading.heard, mouths, reading.people)
        return [(a, b, whose[who]) for a, b, who in rows]
    cuts = [view.start for view in reading.views]
    return who_speaks(reading.heard, mouths, reading.people, cuts)


def _by_voice_time(reading: Reading) -> None:
    """Number the people by the time they speak: the first one is the one to follow."""
    said: Counter[int] = Counter()
    for start, end, who in reading.turns:
        said[who] += end - start
    seen: Counter[int] = Counter()
    for seat in reading.seats:
        seen[seat.person] += seat.lasts
    order = sorted(range(reading.people), key=lambda who: (-said[who], -seen[who]))
    rank = {who: number for number, who in enumerate(order)}
    for seat in reading.seats:
        seat.person = rank.get(seat.person, seat.person)
    reading.turns = [(a, b, rank.get(who, who)) for a, b, who in reading.turns]


# --- measuring ------------------------------------------------------------------


async def _look(
    source: str, spans: Sequence[Span], workdir: Path, name: str, pace: float,
) -> dict[str, Any]:
    """Run the tool on these seconds, or read what it said the last time."""
    read = _READ if pace <= _PACE else _READ_CLOSE
    asked = {"spans": [[round(a, 2), round(b, 2)] for a, b in spans], "pace": pace, "read": read,
             "source": f"{Path(source).name}:{os.path.getsize(source)}"}
    kept = workdir / f"{name}.json.gz"
    if kept.exists():
        with gzip.open(kept, "rt") as file:
            saved = json.load(file)
        if saved.get("asked") == asked:
            return saved["report"]
    settings = get_settings()
    seconds = sum(b - a for a, b in spans)
    command = [
        settings.facemap_bin, "--ffmpeg", settings.ffmpeg_bin, "--fps", str(pace),
        "--width", str(_WIDTH), "--tones", str(_EVERY), "--heads", str(_EVERY),
        "--text", str(read),
    ]
    for start, end in spans:
        command += ["--window", f"{start * 1000:.0f}:{end * 1000:.0f}"]
    limit = _LIMIT_BASE + seconds * (_LIMIT_CLOSE if pace > _PACE else _LIMIT_PER_SECOND)
    code, answer, errors = await _run([*command, source], timeout_seconds=limit)
    if code:
        reason = errors.strip().splitlines()[-1] if errors.strip() else f"exit {code}"
        raise RuntimeError(f"the face tool failed: {reason[:200]}")
    report = json.loads(answer)
    with gzip.open(kept, "wt") as file:
        json.dump({"asked": asked, "report": report}, file)
    return report


def _closer(whole: dict[str, Any], close: dict[str, Any]) -> dict[str, Any]:
    """The whole source, with every picture of the passages that were looked at closely."""
    windows = []
    for window in whole["windows"]:
        inside = [
            other for other in close["windows"]
            if other["frames"] and other["start_ms"] >= window["start_ms"] - 1
            and other["end_ms"] <= window["end_ms"] + 1
        ]
        kept, seen = [], [frame for other in inside for frame in other["frames"]]
        seen.sort(key=lambda frame: frame["ms"])
        times = [frame["ms"] for frame in seen]
        for frame in window["frames"]:
            if not any(w["start_ms"] <= frame["ms"] < w["end_ms"] for w in inside):
                kept.append(frame)
            elif rare := {key: frame[key] for key in ("tones", "text") if key in frame}:
                # What is only measured now and then stays on the same picture: the light
                # names its camera, and the writing may have been read this once.
                at = min(range(len(times)), key=lambda i: abs(times[i] - frame["ms"]))
                if abs(times[at] - frame["ms"]) <= 1000 / _CLOSE_PACE:
                    seen[at] = {**rare, **seen[at]}
        windows.append(
            {**window, "frames": sorted(kept + seen, key=lambda frame: frame["ms"])})
    return {**whole, "windows": windows}


async def read_plans(
    source: str, *, workdir: str, spans: list[Span] | None = None, turns=None, ask=None,
) -> dict:
    """The shot map of ``source`` (see the module's docstring), as the editor reads it:
    ``cameras``, ``shots``, ``turns`` and ``closed``, in seconds of the source.

    ``spans``: the passages that matter, in seconds. Only they are measured, unless the whole
    source already was in this ``workdir``: then the map stays whole, and is finer there.
    ``turns``: ``(from, to, who)`` in seconds, when somebody already told the voices apart;
    the lips say whose they are. ``ask(system, text, images=[path])`` shows a board to a
    model and answers its text, or a dict that holds ``json`` or ``text``.
    """
    folder = Path(workdir)
    folder.mkdir(parents=True, exist_ok=True)
    media = await probe_media(source)
    duration = float(media.duration_seconds)
    whole: dict[str, Any] | None = None
    if spans is None or (folder / "whole.json.gz").exists():
        whole = await _look(source, [(0.0, duration)], folder, "whole", _PACE)
    report = whole
    if spans is not None:
        wide = _merge((max(0.0, a - _AROUND_SPAN), min(duration, b + _AROUND_SPAN))
                      for a, b in spans)
        close = await _look(source, wide, folder, "close", _CLOSE_PACE)
        report = _closer(whole, close) if whole else close
    assert report is not None
    return await plans_from(report, source=source, workdir=folder, turns=turns, ask=ask,
                            source_height=media.height, spans=spans)


async def plans_from(
    report: dict[str, Any], *, source: str = "", workdir: Path, turns=None,
    ask: Ask | None = None, source_height: int | None = None, spans: list[Span] | None = None,
) -> dict[str, Any]:
    reading = await asyncio.to_thread(read_report, report, source_height=source_height)
    reading.wanted = [(start * 1000, end * 1000) for start, end in spans or []]
    reading.turns = await asyncio.to_thread(_listen, reading, turns)
    _by_voice_time(reading)
    named = await _named(reading, source, workdir, ask)
    if ask is not None:  # the people may have been joined otherwise
        reading.turns = await asyncio.to_thread(_listen, reading, turns)
    return await asyncio.to_thread(write_plans, reading, named)


def main() -> None:
    parser = argparse.ArgumentParser(description="The shot map of a video, as plans.json")
    parser.add_argument("video")
    parser.add_argument("--out", required=True)
    parser.add_argument("--workdir")
    parser.add_argument("--span", action="append", metavar="FROM:TO", help="seconds")
    options = parser.parse_args()
    spans = [tuple(map(float, span.split(":"))) for span in options.span or []] or None
    folder = options.workdir or f"{options.out}.work"
    plans = asyncio.run(read_plans(options.video, workdir=folder, spans=spans))
    Path(options.out).write_text(json.dumps(plans, ensure_ascii=False, indent=0))


if __name__ == "__main__":
    main()
