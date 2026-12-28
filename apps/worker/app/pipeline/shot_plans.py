"""The shot map of a source: what an editor has to know before it cuts.

``read_plans`` takes a video nobody ever opened and answers, for every shot: the camera it
comes from, who is in the picture, who speaks, three vertical frames per person that keep
the whole head, one more with room for a title, and the moments where somebody's eyes are
closed; then the people and their pictures (shot_people.py). No name is written by hand: the
cameras are letters, the people are "personne 1", "personne 2", unless a model may look at one
board of pictures and say who they seem to be (shot_board.py).

The faces are measured by ``native/facemap``, once for the whole source at a few pictures a
second, then at every picture inside the passages that will be cut (``spans``). What was
measured stays in ``workdir``: a second call only measures what is new.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import os
import tempfile
import zlib
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import Any

import structlog

from ..settings import get_settings
from .face_map import _is_cut, _merge
from .ffmpeg import _run, probe_media
from .shot_board import Ask, Named, named_by, neutral
from .shot_frames import SIZES, Crop, Head, Picture, parts
from .shot_people import find_scenes, persons_of, who_matters
from .shot_reading import (
    BOTH,
    LEAST_FACES,
    UNKNOWN,
    Reading,
    Span,
    closed_eyes,
    edges_of,
    heads_of,
    letter,
    measure,
    read_report,
)
from .shot_voices import owners, who_speaks
from .shot_writing import Writing, read_writing
from .v4.asking import together

log = structlog.get_logger()

# --- measuring ------------------------------------------------------------------
_PACE, _CLOSE_PACE = 6, 25  # pictures a second: everywhere, then inside the passages
_WIDTH = 1280  # pixels: a face of a wide shot still has its lips
_EVERY = 2  # seconds between two measures of the colours and of the heads
_READ, _READ_CLOSE = 20, 1  # seconds between two pictures read for their writing
_AROUND_SPAN = 2.0  # seconds measured around a passage, for a cut that moves
_LIMIT_BASE, _LIMIT_PER_SECOND, _LIMIT_CLOSE = 120.0, 0.5, 2.0
# One look reads 420 pictures a second, two at once 710, three 830 (M1 Max, 28 December 2026).
_LOOKS, _LEAST_LOOK = 3, 60.0  # looks at once, and the least seconds each has for itself
# A look begins before its piece, to know by then how much its pictures usually differ, and goes
# on after it for a while: up to a cut that the next one sees too.
_BEFORE, _AFTER = 2.0, 15.0

# --- what a shot is -------------------------------------------------------------
_TRANSITION = "T"
# Somebody seen for a second or two: maybe one of the people of the episode, in other clothes.
_NOBODY, _ARCHIVE = "visage non reconnu", " : image d'archive, photo ou passant"
_WHOLE: Crop = (0.5, 0.5, 1.0)
_FRAMES = ("crops", "eyes_y", "face_y", "zoom_max")  # what is said of the three sizes
# The second voice of a shot counts from this much, in seconds and as a share.
_SECOND_VOICE, _SECOND_SHARE = 0.6, 0.12
_LEAST_VOICE = 0.25

# --- writing the map ------------------------------------------------------------


def _speaks(turns: Sequence[tuple[float, float, str]], start: float, end: float) -> str:
    said: Counter[str] = Counter()
    for since, until, who in turns:
        if (time := min(until, end) - max(since, start)) > 0:
            said[who] += time
    total = sum(said.values())
    if total < _LEAST_VOICE:
        return UNKNOWN
    ranked = said.most_common(2)
    if len(ranked) > 1 and UNKNOWN not in (ranked[0][0], ranked[1][0]) \
            and ranked[1][1] >= max(_SECOND_VOICE, _SECOND_SHARE * total):
        return BOTH
    return ranked[0][0]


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
    called = [_NOBODY if names[seat.person] == UNKNOWN else names[seat.person] for seat in seats]
    if len(seats) == 1:
        return f"{size}, {called[0]}" + (_ARCHIVE if called[0] == _NOBODY else "")
    places = ("à gauche", "à droite") if len(seats) == 2 else ("à gauche", "au milieu", "à droite")
    return f"{size}, " + ", ".join(
        name + (f" {places[index]}" if len(seats) <= 3 else "")
        for index, name in enumerate(called))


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


class _Map:
    """The map while it is written: what everybody is called, and their frames."""

    def __init__(self, reading: Reading, named: Named) -> None:
        self.reading, self.named = reading, named
        matter = set(who_matters(reading))
        self.names = tuple(
            UNKNOWN if number not in matter and name == neutral(number) else name
            for number, name in enumerate(named.people))
        self.turns = [
            (_seconds(start), _seconds(end), self.names[who] if who >= 0 else UNKNOWN)
            for start, end, who in reading.turns]
        self.writing = read_writing(reading.views, reading.read, reading.person)
        self.scenes = find_scenes(reading)
        self.picture = Picture(reading.aspect, reading.height)
        self.heads: dict[int, list[Head]] = {}  # by the id of a sitter
        self.found: list[dict[int, dict[str, Any]]] = []  # for each shot: seat -> its frames
        of_seat: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for view in reading.views:
            rows = {}
            for sitter in view.sitters:
                if len(sitter.faces) >= LEAST_FACES:
                    heads = heads_of(sitter, reading.seats[sitter.seat])
                    self.heads[id(sitter)] = heads
                    rows[sitter.seat] = measure(heads, self.picture)
            self.found.append(dict(sorted(rows.items())))
            for seat, row in rows.items():
                of_seat[seat].append(row)
        self.usual = {seat: _middle_frames(rows) for seat, rows in sorted(of_seat.items())}
        self.seats: list[list[int]] = [[] for _ in reading.cameras]  # those of each camera
        for seat in self.usual:
            self.seats[reading.seats[seat].camera].append(seat)

    def called(self, seat: int) -> str:
        return self.names[self.reading.seats[seat].person]

    def by_person(self, camera: int, values: Mapping[int, Any]) -> Any:
        """What was measured for the seats of a camera: the value itself when it only films one
        person; by name, for those who have one, when it films several."""
        # Two faces nobody knows have the same name: the one seen the longest keeps it.
        ranked = sorted(values, key=lambda seat: self.reading.seats[seat].lasts)
        if len({self.called(seat) for seat in self.seats[camera]}) == 1:
            return values[ranked[-1]]
        return {self.called(seat): values[seat] for seat in ranked}

    def cameras(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for number, seats in enumerate(self.seats):
            entry = out[letter(number)] = {
                "what": self.named.cameras.get(number) or _what(self.reading, number, self.names),
                "who": UNKNOWN, "crops": _whole(),
            }
            if seats and number not in self.named.unusable:
                entry["who"] = self.called(seats[0]) if len(seats) == 1 else BOTH
                for key in _FRAMES:
                    entry[key] = self.by_person(
                        number, {seat: self.usual[seat][key] for seat in seats})
        if any(view.camera < 0 for view in self.reading.views):
            out[_TRANSITION] = {"what": "transition ou éclair, inutilisable", "who": UNKNOWN,
                                "crops": _whole()}
        return out

    def shot(self, index: int, cameras: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        view = self.reading.views[index]
        start, end = _seconds(view.start), _seconds(view.end)
        shot: dict[str, Any] = {"from": start, "to": end, "camera": _TRANSITION,
                                "speaks": UNKNOWN, "crops": None, "note": ""}
        if view.camera >= 0:
            shot |= {"camera": letter(view.camera), "speaks": _speaks(self.turns, start, end),
                     "scene": self.scenes[view.camera]}
        if (writing := self.writing.get(index)) is not None:
            shot["ecrit"] = bool(writing)
            if writing:
                shot["ecritures"] = [_written(row) for row in writing]
        if self.found[index] and view.camera not in self.named.unusable:
            shot |= self.frames(index)
        seen, heard = cameras[shot["camera"]]["who"], shot["speaks"]
        if heard not in (UNKNOWN, BOTH, seen) and seen not in (UNKNOWN, BOTH):
            shot["note"] = f"on entend {heard}, hors champ"
        return shot

    def frames(self, index: int) -> dict[str, Any]:
        """The frames of a shot. Somebody hardly seen in it has those of the camera, but no room
        for a title: nobody measured where they are."""
        camera, found = self.reading.views[index].camera, self.found[index]
        out = {key: self.by_person(camera, {
            seat: found.get(seat, self.usual[seat])[key] for seat in self.seats[camera]
        }) for key in _FRAMES}
        out["titled"] = self.by_person(
            camera, {seat: row["titled"] for seat, row in found.items()})
        if places := self.places(index):
            out["parts"] = places
            # Every place has its frames: what matters is when the face leaves those.
            gone: dict[str, list[list[float]]] = defaultdict(list)
            for place in places:
                for size, spans in place.get("sort", {}).items():
                    gone[size] += spans
            if gone:
                out["sort"] = dict(gone)
        elif left := {seat: row["sort"] for seat, row in found.items() if "sort" in row}:
            out["sort"] = self.by_person(camera, left)
        return out

    def places(self, index: int) -> list[dict[str, Any]]:
        """Where somebody alone settles in turn during a shot, with the frames of each place;
        nothing for somebody who stays."""
        view = self.reading.views[index]
        if len(self.seats[view.camera]) != 1 or len(view.sitters) != 1:
            return []
        heads = self.heads[id(view.sitters[0])]
        pieces = parts(heads, view.start, view.end)
        if len(pieces) < 2:
            return []
        rows = [{"from": _picture(a), "to": _picture(b), **measure(
            [head for head in heads if a <= head.ms < b] or heads, self.picture)}
            for a, b in pieces]
        rows[0]["from"], rows[-1]["to"] = _seconds(view.start), _seconds(view.end)
        return rows

    def closed(self) -> dict[str, list[list[float]]]:
        """When the eyes of everybody are closed."""
        out: dict[str, list[list[float]]] = {name: [] for name in self.names if name != UNKNOWN}
        for view in self.reading.views:
            for sitter in view.sitters:
                if (name := self.called(sitter.seat)) in out:
                    out[name] += map(list, closed_eyes(
                        sitter.faces, self.reading.aspect, self.reading.pixels))
        return {name: sorted(spans) for name, spans in out.items() if spans}

    def faces(self) -> list[list[float]]:
        """Every face of every picture that was looked at, whoever it is: a photo has some too."""
        return [[_seconds(sample.ms), *(round(edge, 4) for edge in edges_of(face))]
                for view in self.reading.views for sample in view.samples for face in sample.faces]


def write_plans(reading: Reading, named: Named) -> dict[str, Any]:
    """The map, in the shape the editor reads."""
    page = _Map(reading, named)
    cameras = page.cameras()
    return {
        "cameras": cameras,
        "shots": [page.shot(index, cameras) for index in range(len(reading.views))],
        "turns": [list(turn) for turn in page.turns],
        "doubts": [[_seconds(start), _seconds(end)] for start, end in reading.doubts],
        "closed": page.closed(),
        "faces": page.faces(),
        "persons": persons_of(reading, page.names, page.writing, page.scenes),
    }


def _whole() -> dict[str, list[float]]:
    return {size: list(_WHOLE) for size in SIZES}


def _written(writing: Writing) -> dict[str, Any]:
    """Words seen in a shot: what they are part of, where (left, top, right, bottom) and when."""
    return {
        "texte": writing.text, "genre": writing.kind,
        "ou": [round(min(1.0, max(0.0, edge)), 3) for edge in writing.box],
        "de": _seconds(writing.start), "a": _seconds(writing.end),
    }


def _seconds(ms: float) -> float:
    return round(ms / 1000, 2)


def _picture(ms: float) -> float:
    """The time of a picture, in seconds, on a grid of 40 ms."""
    return round(round(ms / 40) * 0.04, 2)


# --- who speaks -----------------------------------------------------------------


def _listen(reading: Reading, turns: Sequence[Sequence[Any]] | None) -> None:
    """The turns of the people, heard here or taken from a diarization."""
    mouths = reading.mouths()
    if turns:
        rows = [(float(a) * 1000, float(b) * 1000, str(who)) for a, b, who, *_ in turns]
        whose = owners(rows, reading.heard, mouths, reading.people)
        reading.turns, reading.doubts = [(a, b, whose[who]) for a, b, who in rows], []
        return
    cuts = [view.start for view in reading.views]
    reading.turns, reading.doubts = who_speaks(reading.heard, mouths, reading.people, cuts)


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


def _kept(path: Path, asked: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the tool said the last time, when it was asked the same thing."""
    if not path.exists():
        return None
    try:
        with gzip.open(path, "rt") as file:
            saved = json.load(file)
    except (OSError, EOFError, ValueError, zlib.error) as exc:  # damaged: measured again
        log.warning("shot_plans.kept_file_unreadable", reason=f"{type(exc).__name__}: {exc}"[:200])
        return None
    return saved["report"] if saved.get("asked") == asked else None


def _keep(path: Path, saved: Mapping[str, Any]) -> None:
    """In one move: a call that is stopped in the middle never leaves half a file."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as file:
            temporary = Path(file.name)
        with gzip.open(temporary, "wt") as file:
            json.dump(saved, file)
        os.replace(temporary, path)
    except OSError as exc:  # a full disk: what was measured is there all the same
        log.warning("shot_plans.not_kept", reason=str(exc)[:200])
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _seams(start: float, end: float) -> list[float]:
    """Where several looks share a stretch. In whole seconds from its start: each of them then
    takes its pictures at the instants a single one would."""
    looks = max(1, min(_LOOKS, int((end - start) // _LEAST_LOOK)))
    return [start + round((end - start) * look / looks) for look in range(1, looks)]


def _joined(looks: Sequence[dict[str, Any]], seams: Sequence[float]) -> dict[str, Any]:
    """What a single look would have said. One hands over to the next on a cut they both saw,
    where the tool starts afresh anyway, or at the seam when nobody cuts for so long."""
    report = looks[0]
    for seam, look in zip(seams, looks[1:], strict=True):
        before, after = report["windows"][0], look["windows"][0]
        middle, step = seam * 1000, report["voice_step_ms"]
        cuts = {change["ms"] for change in before["changes"] if _is_cut(change)}
        there = next((change["ms"] for change in after["changes"]
                      if change["ms"] >= middle and change["ms"] in cuts), middle)
        heard, unheard = (round((middle - look["start_ms"]) / step) for look in (before, after))
        report = {**report, "windows": [{
            **before, "end_ms": after["end_ms"],
            "voice": before["voice"][:heard] + after["voice"][unheard:],
            **{told: [row for row in before.get(told, ()) if row["ms"] < there]
               + [row for row in after.get(told, ()) if row["ms"] >= there]
               for told in ("frames", "changes", "melts")},
        }]}
    return report


async def _look(
    source: str, spans: Sequence[Span], workdir: Path, name: str, pace: float,
) -> dict[str, Any]:
    """What the tool sees in these seconds, or what it said the last time."""
    read = _READ if pace <= _PACE else _READ_CLOSE
    asked = {"spans": [[round(a, 2), round(b, 2)] for a, b in spans], "pace": pace, "read": read,
             "source": f"{Path(source).name}:{os.path.getsize(source)}"}
    kept = workdir / f"{name}.json.gz"
    if report := await asyncio.to_thread(_kept, kept, asked):
        return report
    shared, seams = [spans], []
    if len(spans) == 1:
        (start, end), = spans
        seams = _seams(start, end)
        shared = [[(max(start, a - _BEFORE), min(end, b + _AFTER))]
                  for a, b in pairwise([start, *seams, end])]
    looks = await together(*(_measured(source, part, pace, read) for part in shared))
    report = _joined(looks, seams)
    await asyncio.to_thread(_keep, kept, {"asked": asked, "report": report})
    return report


async def _measured(
    source: str, spans: Sequence[Span], pace: float, read: float
) -> dict[str, Any]:
    """Run the tool on these seconds."""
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
    if unread := report.pop("unread", 0):  # the titles of these clips may cover something written
        log.warning("shot_plans.unread", pictures=unread, seconds=round(seconds))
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
                after = bisect_left(times, frame["ms"])
                at = min(range(max(0, after - 1), min(len(times), after + 1)),
                         key=lambda i: abs(times[i] - frame["ms"]))
                if abs(times[at] - frame["ms"]) <= 1000 / _CLOSE_PACE:
                    seen[at] = {**rare, **seen[at]}
        windows.append(
            {**window, "frames": sorted(kept + seen, key=lambda frame: frame["ms"])})
    return {**whole, "windows": windows}


async def read_plans(
    source: str, *, workdir: str, spans: Sequence[Span] | None = None,
    turns: Sequence[Sequence[Any]] | None = None, ask: Ask | None = None,
) -> dict[str, Any]:
    """The shot map of ``source``. Times are in seconds of the source, places in shares of the
    picture. A frame is ``[x, y, zoom]``: the middle of a 9:16 frame, at zoom 1 when it is as
    high as the picture.

    - ``cameras``: by letter, "T" for the transitions. ``what`` it shows, ``who``, and for the
      sizes "wide", "medium" and "close": ``crops``, the frame; ``eyes_y`` and ``face_y``, where
      the eyes, then the top of the face and the chin are, in shares of its height; ``zoom_max``,
      how close one may come around its middle.
    - ``shots``: ``from``, ``to``, ``camera``, ``speaks``, ``note`` and ``crops``, None when there
      is nobody to frame. When there is something to say: ``scene``, the same number for the
      cameras that film the same moment; ``eyes_y``, ``face_y``, ``zoom_max``; ``titled``, one more
      frame, ``crop``, with room for a title, and the same three things about it; ``parts``, the
      places of somebody who moves, each with its frames; ``sort``, when a face goes out of a
      frame, by size; ``ecrit`` and ``ecritures``, the writing (shot_writing.py).
    - ``turns``: [from, to, who]. ``doubts``: [from, to], when it is not clear who speaks.
      ``closed``: {who: [[from, to]]}, their eyes. ``persons``: see ``shot_people.persons_of``.
    - ``faces``: every face, each time somebody looked: [when, left, right, top of the hair, top
      of the eyebrows, bottom of the mouth, chin].

    "personne 1" is the one who speaks the most, "les deux" several people, "?" a face or a voice
    nobody knows. A camera that films one person gives the values themselves, a camera that films
    several gives them by name.

    ``workdir`` keeps what was measured, for the next call. ``spans``: the passages that matter.
    Only they are measured, unless the whole source already was in this ``workdir``: then the map
    stays whole, and is finer there. ``turns``: ``(from, to, who)`` when somebody already told the
    voices apart; the lips say whose they are. ``ask(system, text, images=[path])`` shows a board
    to a model and answers its text, or a dict that holds ``json`` or ``text``.

    Raises a ``RuntimeError`` that says why when the video cannot be read, when a passage starts
    after its end, or when the tool is missing, fails or takes too long.
    """
    folder = Path(workdir)
    folder.mkdir(parents=True, exist_ok=True)
    media = await probe_media(source)
    duration = float(media.duration_seconds)
    for start, _ in spans or ():
        if start >= duration:
            raise RuntimeError(f"a passage at {start:.1f} s, in a video of {duration:.1f} s")
    whole: dict[str, Any] | None = None
    if not spans or (folder / "whole.json.gz").exists():
        whole = await _look(source, [(0.0, duration)], folder, "whole", _PACE)
    report = whole
    if spans:
        wide = _merge((max(0.0, a - _AROUND_SPAN), min(duration, b + _AROUND_SPAN))
                      for a, b in spans)
        close = await _look(source, wide, folder, "close", _CLOSE_PACE)
        report = _closer(whole, close) if whole else close
    assert report is not None
    if media.has_audio and not any(window.get("voice") for window in report["windows"]):
        log.warning("shot_plans.no_sound")  # nobody will be heard, and nothing else says why
    return await plans_from(report, source=source, workdir=folder, turns=turns, ask=ask,
                            source_height=media.height, spans=spans)


async def plans_from(
    report: dict[str, Any], *, workdir: Path, source: str = "",
    spans: Sequence[Span] | None = None, turns: Sequence[Sequence[Any]] | None = None,
    ask: Ask | None = None, source_height: int | None = None,
) -> dict[str, Any]:
    """The same map, from what the tool measured."""
    reading = await asyncio.to_thread(read_report, report, source_height=source_height)
    reading.wanted = [(start * 1000, end * 1000) for start, end in spans or []]
    await asyncio.to_thread(_listen, reading, turns)
    _by_voice_time(reading)
    named = await named_by(ask, reading, source, workdir)
    if ask is not None:  # the people may have been joined otherwise
        await asyncio.to_thread(_listen, reading, turns)
    return await asyncio.to_thread(write_plans, reading, named)
