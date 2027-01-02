"""Step 5: from words to milliseconds. The four tracks, exactly as the renderer reads them.

Nothing is chosen here. Times come from the words of the voice, crops from the shot map, and three
things are repaired because an eye sees them at once: a cut inside a picture that nobody asked for,
a frame of the camera before, lips that do not match.
"""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from ..shot_frames import Extent, Head, frames
from ..shot_frames import Picture as Source
from ..shot_frames import titled as with_title
from ..tracks import looks
from ..wording import is_weak_word
from .cut import Cut
from .dress import STRIP_SECONDS, Dress, Picture, View, card_times, shown
from .material import FRAME, SIZES, Crop, Face, Material, Part, Row, Seen, Shot, frame, held
from .voice import Spoken, Voice

FPS = 25
PUSH = 1.10
PUNCH = 0.07
JUMP = 1.08  # a cut inside a sentence changes the size a little: it looks meant
SLOWEST = 0.6  # a silent face can be slowed down to last longer
GLANCE = 0.2  # seconds: somebody looked where the faces are at least this often
# In a frame of the map a face is this tall at least, from the eyebrows to the chin: a smaller one
# goes by, or hangs on a wall. Somebody who moves has a side of the face out for a moment, and an
# ear all along: a face is cut when a third of it is out, during the whole picture.
MAIN_FACE, CUT_FACE = 0.12, 1 / 3
AWHILE = 1.0  # seconds looked at: a head that is turned, or not seen, is there again before
BARE = 1.25  # any closer, a picture without a face is only blurred
EYES = 0.12  # where the eyes are, from the eyebrows to the chin
PHOTO = Source(16 / 9, 720)  # a photo has no more detail than this, whatever the video has
SHORT_FRAMES = 11  # under this, a camera change nobody asked for reads as a mistake
SAME_CUT = 5  # frames: a picture that changes this near a cut of the voice changes on it
STACK_ZOOM = 1.25  # half a screen shows a face half as big
CAPTION_Y, STACK_Y, STACK_TITLED_Y = 1370, 960, 780  # under the chin, between two faces
# Height of a line, 1.37 times its letters: read at arm's length, and on a pale jumper.
CAPTION_SIZE, BIG_SIZE, NOTE_SIZE = 114, 204, 90
# Right under the words, as far over two faces as over one: as low as over one, it was on the mouth
# of the second. The platforms write from 1520 on.
NOTE_Y, STACK_NOTE_Y = 1488, 1078
STRIP_Y, STACK_STRIP_Y = 430, 884
COUNTER_Y, COUNTER_SIZE, COUNTER_WIDE = 262, 170, 960
TITLED_EYES = 0.43  # the strip ends at 0.31 of the height: eyes are kept well under it
# Where a picture can be read, in shares of the height: under the tabs of the applications, or
# under what the clip writes at the top, and over the words that are said. Then on each half of a
# divided screen, where the clip writes across the middle and the applications at the bottom.
ROOF, COVERED_ROOF, FLOOR = 0.13, 0.33, 0.67
HALF_ROOF, HALF_FLOOR = 0.12, 0.58
AIR = 0.88  # of the width of the screen: a longer line touches its edges
BAND = 0.85  # any closer, the ground is two thin bands around the picture: it looks like a mistake
THIN = 0.05  # and so does a single band under this share of the height
PAGE = 60  # letters beside the frame: it is a screen or a slide
WHOLE = 0.1  # further back than any picture is wide: the table stops at its edges
CAPTION_STAY = 0.22
BLINK = 120  # milliseconds: a text that comes or goes for less than this only flickers
_LETTER = 0.43  # width of a bold letter, in shares of its line: the renderer measures the rest
_MARK = re.compile(r"\s*[.,;:?!…]+$")
MAX_GAIN = 5.0
# Two of the sounds have a rhythm of their own: they fight with the beat of a music.
BEATEN = ("impact", "heartbeat")
SOUND_GAIN = {
    "impact": -11,
    "pop": -13,
    "shutter": -12,
    "heartbeat": -9,
    "rewind": -14,
    "whoosh": -18,
    "bleep": -14,
}


def ms(t: float) -> int:
    return round(t * 1000)


def _frame(t: float) -> int:
    return round(t * FPS)


# --- pictures -----------------------------------------------------------------


@dataclass(frozen=True)
class _Live:
    """Frames of the clip during which the camera runs without a break."""

    first: int  # frames of the clip
    last: int  # excluded
    source: int  # frame of the source shown first
    frozen: bool
    shot: Shot | None
    run: int


def _camera(m: Material, voice: Voice, first: int, last: int) -> list[_Live]:
    """What the cameras filmed under the voice, frame by frame: cut where the voice was cut, cut
    where the camera changed, held where the silence was added."""
    out: list[list[Any]] = []
    for f in range(first, last):
        k = max(k for k, run in enumerate(voice.runs) if k == 0 or _frame(run.at) <= f)
        run = voice.runs[k]
        # one shift for the whole run: rounding every frame alone would tear the picture
        source = f + _frame(run.start - run.at)
        end = _frame(run.end) - 1
        frozen = source > end
        source = min(source, end)
        shot = m.shot_at((source + 0.5) / FPS)
        same = (
            out
            and out[-1][3] == frozen
            and out[-1][4] is shot
            and out[-1][5] == k
            and (frozen or source == out[-1][2] + f - out[-1][0])
        )
        if same:
            out[-1][1] = f + 1
        else:
            out.append([f, f + 1, source, frozen, shot, k])
    pieces = [_Live(*x) for x in out]
    fixed: list[_Live] = []
    for n, piece in enumerate(pieces):
        if piece.last - piece.first < SHORT_FRAMES and len(pieces) > 1:
            # a few frames of another camera: hold the neighbour's edge instead
            after = pieces[n + 1] if n + 1 < len(pieces) else None
            before = fixed[-1] if fixed else None
            if after and after.shot is not piece.shot:
                piece = _Live(piece.first, piece.last, after.source, True, after.shot, after.run)
            elif not after and before and before.shot is not piece.shot:
                held = (
                    before.source
                    if before.frozen
                    else before.source + before.last - before.first - 1
                )
                piece = _Live(piece.first, piece.last, held, True, before.shot, before.run)
        fixed.append(piece)
    return fixed


def lowered(crop: Crop, eyes: float, to: float = TITLED_EYES) -> Crop:
    """The same face with its eyes lower in the frame, to leave room for the strip above them."""
    if eyes >= to:
        return crop
    height = crop.y + (eyes - 0.5) / crop.zoom  # of the eyes, in the source
    zoom = max(crop.zoom, to / max(height, 0.05))  # the frame may not start above the picture
    return Crop(crop.x, height + (0.5 - to) / zoom, zoom, max(crop.most, zoom))


def _frame_of(
    shot: Shot, place: Shot | Part, who: str, size: str, start: float, end: float, titled: bool
) -> Crop:
    """The size asked for somebody, or the nearest one in which the face stays whole meanwhile."""
    sizes, asked = place.crops[who], SIZES.index(size)
    names = sorted((n for n in SIZES if n in sizes), key=lambda n: abs(SIZES.index(n) - asked))
    if titled and who in place.titled:
        names.insert(0, "titled")
    start, end = max(start, place.start), min(end, place.end)
    whole = [name for name in names if not shot.leaves(who, name, start, end)]
    name = (whole or names)[0]
    return place.titled[who] if name == "titled" else sizes[name]


def _framed(
    shot: Shot, who: str, size: str, start: float, end: float, titled: bool
) -> Crop | None:
    """One frame for a stretch of a shot; None when the person moves too far for a single one."""
    places = shot.places(start, end)
    return held(
        [place.crops[who] for place in places],
        [_frame_of(shot, place, who, size, start, end, titled) for place in places],
    )


def framing(
    shot: Shot | None,
    view: View,
    start: float,
    end: float,
    face: Face | None,
    *,
    titled: bool = False,
) -> Crop:
    """The crop of a person between two times of the source.
    `titled`: the strip is on the screen, the eyes must stay under it."""
    if face:
        return lowered(face.crop, face.eyes) if titled and face.eyes else face.crop
    if not shot or not shot.crops:
        return Crop(0.5, 0.5, 1.0)
    who = _whose_frames(shot, view)
    one = _framed(shot, who, view.size, start, end, titled)
    if one:
        return one
    # they go too far, for too short a time to cut: the frame of where they stay
    longest = max(shot.places(start, end), key=lambda p: min(p.end, end) - max(p.start, start))
    return _frame_of(shot, longest, who, view.size, start, end, titled)


def legible(rows: Sequence[Row], share: float, roof: float, floor: float) -> Crop:
    """The frame of a picture where something is written and nobody has a face: the closest one
    in which every line it meets is whole, between ``roof`` and ``floor``. The picture fills the
    screen when nothing is lost; otherwise the frame steps back over a blurred ground, as far as
    the lines ask, or to the whole picture. ``share``: of the width of the picture, what the
    frame takes at zoom 1."""

    def met(zoom: float) -> list[Row]:
        half = share / zoom / 2
        return [row for row in rows if row.left < 0.5 + half and row.right > 0.5 - half]

    zoom, lines = 1.0, met(1.0)
    everything = Crop(0.5, 0.5, WHOLE, WHOLE, WHOLE)
    if sum(row.letters for row in rows if row not in lines) >= PAGE:
        return everything
    if not lines:
        return Crop(0.5, 0.5, 1.0)
    while zoom > share:
        top, bottom = min(row.top for row in lines), max(row.bottom for row in lines)
        reach = max(max(0.5 - row.left, row.right - 0.5) for row in lines)
        far = max(
            reach / (AIR * share / 2),
            (bottom - top) / (floor - roof),
            bottom / floor,
            (1 - top) / (1 - roof),
        )
        if far * zoom <= 1 + 1e-9:
            if zoom == 1:
                return Crop(0.5, 0.5, 1.0, most=1 / far)
            lowest, highest = bottom - (floor - 0.5) / zoom, top + (0.5 - roof) / zoom
            y = min(max(0.5, lowest), highest)
            for edge in (0.5 / zoom, 1 - 0.5 / zoom):  # the picture touches the top, or the bottom
                if abs(edge - y) * zoom < THIN and lowest <= edge <= highest:
                    y = edge
            return Crop(0.5, y, zoom, most=zoom, least=share)
        zoom = min(BAND, 1 / far)
        lines = met(zoom)  # further back there may be more to read
    return everything


def _whose_frames(shot: Shot, view: View) -> str:
    """Whose frames a view takes in a shot that has some. A camera on nobody the map names (an
    insert, the whole room) has one set of them, under no name."""
    who = shown(shot, view.who)
    return who if who in shot.crops else next(iter(shot.crops))


def _followed(piece: _Live, view: View, titled: bool) -> list[_Live]:
    """A stretch of one camera, cut where the person moves too far for one frame to hold them."""
    shot = piece.shot
    if piece.frozen or not shot or not shot.crops:
        return [piece]

    def second(f: int) -> float:
        return (piece.source + f - piece.first) / FPS

    who, starts = _whose_frames(shot, view), [piece.first]
    for place in shot.places(second(piece.first), second(piece.last))[1:]:
        cut = piece.first + _frame(place.start) - piece.source
        long_enough = min(cut - starts[-1], piece.last - cut) >= SHORT_FRAMES
        if long_enough and not _framed(shot, who, view.size, second(starts[-1]), place.end, titled):
            starts.append(cut)
    return [
        replace(piece, first=a, last=b, source=piece.source + a - piece.first)
        for a, b in itertools.pairwise([*starts, piece.last])
    ]


class _Bank:
    """Silent faces, played on: the second use of a face goes on where the first one stopped."""

    def __init__(self, faces: Sequence[Face]) -> None:
        self.faces = {face.id: face for face in faces}
        self._next: dict[str, float] = {}

    def take(self, name: str, seconds: float, freeze: bool = False) -> tuple[Face, float, float]:
        face = self.faces[name]
        if freeze and face.peak is not None:
            return face, face.peak, 1.0
        start = self._next.get(name, face.start)
        if name not in self._next and face.peak is not None and face.end - face.peak >= seconds:
            start = face.peak
        if face.end - start < min(seconds, 0.6 * (face.end - face.start)):
            start = face.start
        left = face.end - start
        speed = 1.0 if left >= seconds else max(SLOWEST, left / seconds)
        self._next[name] = start + seconds * speed
        return face, start, speed


def one_place(dress: Dress) -> Dress:
    """The strip lies above one face or between two, and stays there: under it, no picture asks for
    the other place. It leaves with the pictures it came with, when there was time to read it. Too
    early for that, a second face is first seen alone, then beside the first once the strip has
    left; and a clip that opens on two for a blink opens on one."""
    leaves, opening = dress.strip_until, dress.pictures[0]
    # nearer the end of the strip than this, a cut takes it along
    under = [p for p in dress.pictures if p.at < leaves - SAME_CUT / FPS]
    turn = next((p.at for p in under if bool(p.below) != bool(opening.below)), None)
    if turn is None:
        return dress
    if turn >= (STRIP_SECONDS[0] / 2 if opening.below else STRIP_SECONDS[0]):
        return replace(dress, strip_until=turn)
    pictures = []
    for picture in dress.pictures:
        if picture not in under or not picture.below:
            pictures.append(picture)
        elif opening.below:
            pictures.append(replace(picture, below=None))
        else:
            ends = leaves if picture.until - leaves > SHORT_FRAMES / FPS else picture.until
            pictures.append(replace(picture, until=ends, view=picture.below, below=None))
            if ends < picture.until:
                pictures.append(replace(picture, at=ends, enter="cut"))
    return replace(dress, pictures=pictures)


def _pictures(
    m: Material, voice: Voice, dress: Dress, faces: Sequence[Face], frames: int
) -> list[dict[str, Any]]:
    bank, out = _Bank(faces), []
    cuts = [_frame(run.at) for run in voice.runs]

    def edge(t: float) -> int:
        """A picture changes on the word it was asked for. A cut of the voice falls a breath before
        that word: changed after it, the old picture would jump first, two cuts in three frames."""
        f = _frame(t)
        nearest = min(cuts, key=lambda c: abs(c - f))
        return nearest if abs(nearest - f) <= SAME_CUT else f

    edges = [0, *(edge(p.at) for p in dress.pictures[1:]), frames]
    counts = _frame(dress.counter[0][0]) if dress.counter else frames
    for picture, first, last in zip(dress.pictures, edges, edges[1:], strict=False):
        if last <= first:
            continue
        titled = first < _frame(dress.strip_until)
        roof = COVERED_ROOF if titled or last > counts else ROOF
        out += _one(m, voice, bank, picture, first, last, titled=titled, roof=roof)
    return out


def _track(
    m: Material,
    voice: Voice,
    bank: _Bank,
    view: View,
    first: int,
    last: int,
    freeze: bool,
    titled: bool,
) -> list[dict[str, Any]]:
    """One view over some frames: its source, its speed and its person, cut where it must be."""
    seconds = (last - first) / FPS
    if view.show != "live":
        face, start, speed = bank.take(view.show, seconds, freeze)
        if freeze:
            return [
                {
                    "first": first,
                    "last": last,
                    "source": start,
                    "speed": 1.0,
                    "freeze": True,
                    "view": view,
                    "face": face,
                    "shot": None,
                    "rows": [],
                    "jump": 0,
                }
            ]
        lasts = int((face.end - start) / speed * FPS + 1e-6)
        parts = [(first, min(last, first + max(1, lasts)), start, speed, freeze)]
        if first + lasts < last:
            parts.append((first + lasts, last, max(start, face.end - 1.5 / FPS), 1.0, True))
        return [
            {
                "first": a,
                "last": b,
                "source": s,
                "speed": v,
                "freeze": z,
                "view": view,
                "face": face,
                "shot": None,
                "rows": [],
                "jump": 0,
            }
            for a, b, s, v, z in parts
            if b > a
        ]
    out, jump, before = [], 0, None
    for piece in _camera(m, voice, first, last):
        if before is not None and piece.shot is before.shot and not (piece.frozen or before.frozen):
            jump = 1 - jump
        elif before is not None and piece.shot is not before.shot:
            jump = 0
        before = piece
        if freeze and out:  # the voice goes on under other cameras: a still stays what it was
            out.append({**out[0], "first": piece.first, "last": piece.last, "jump": jump})
            continue
        seen = replace(view, who=shown(piece.shot, view.who))
        # as long as the voice runs: a picture that is held keeps the frame it had
        run = voice.runs[piece.run]
        rows = piece.shot.written(run.start, run.end) if piece.shot else []
        for part in [piece] if freeze else _followed(piece, seen, titled):
            out.append(
                {
                    "first": part.first,
                    "last": part.last,
                    "source": part.source / FPS,
                    "speed": 1.0,
                    "freeze": freeze or part.frozen,
                    "view": seen,
                    "face": None,
                    "shot": part.shot,
                    "rows": rows,
                    "jump": jump,
                }
            )
    return out


def _checked(
    m: Material, part: dict[str, Any], crop: Crop, start: float, end: float, share: float,
    titled: bool,
) -> Crop:
    """The frame of a stretch of a shot, unless the faces seen there say that it was made for
    another picture: a photo slid into the shot, and from the first instant to the last the frame
    cuts its face, or shows what is beside it. That face then has a frame of its own; or the whole
    picture is shown, when the face is wider than a frame or comes with something to read. Where
    nobody has a face there is nothing to come close to: the picture takes the height of the
    screen. `share`: of the width of the picture, what a frame takes at zoom 1."""
    shot, late = part["shot"], max(GLANCE, (AWHILE - (end - start)) / 2)
    start, end = max(shot.start, start - late), min(shot.end, end + late)
    instants = m.seen_between(start, end)
    if not instants and crop.zoom > BARE:
        return Crop(min(max(crop.x, share / 2), 1 - share / 2), 0.5, 1.0)

    def hidden(face: Seen) -> float:
        """The share of a face that is out of the frame, across or down."""
        half, tall = share / crop.zoom / 2, 0.5 / crop.zoom
        across = max(0.0, crop.x - half - face.left) + max(0.0, face.right - crop.x - half)
        down = max(0.0, crop.y - tall - face.brows) + max(0.0, face.chin - crop.y - tall)
        return max(across / (face.right - face.left), down / (face.chin - face.brows))

    main = []
    for faces in instants:
        large = [face for face in faces if (face.chin - face.brows) * crop.zoom >= MAIN_FACE]
        there = [face for face in large if hidden(face) < 1]
        if not there and len(shot.crops) < 2:  # of two people, one may be out of the frame
            there = large
        there = _in_front(there)
        if any(hidden(face) <= CUT_FACE for face in there):
            return crop
        main += there[:1]
    if not main or len(main) * GLANCE < (end - start) / 2:  # nobody, or somebody who goes by
        return crop
    left, right = min(face.left for face in main), max(face.right for face in main)
    if part["rows"] or right - left > AIR * share:
        return Crop(0.5, 0.5, WHOLE, WHOLE, WHOLE)
    place = Extent.of([
        Head(face.at, face.left, face.right, face.crown, face.brows,
             face.brows + EYES * (face.chin - face.brows), face.chin, (face.left, face.right))
        for face in main
    ])
    return frame(with_title(place, PHOTO) if titled else frames(place, PHOTO)[part["view"].size])


def _in_front(faces: Sequence[Seen]) -> list[Seen]:
    """The largest face first, then the others, without those far behind it or on a jumper."""
    tall = max((face.chin - face.brows for face in faces), default=0.0)
    return sorted(
        (face for face in faces if face.chin - face.brows >= tall / 2),
        key=lambda face: face.brows - face.chin)


def _in_frame(faces: Sequence[Seen], x: float, width: float) -> list[Seen]:
    """The faces a frame shows."""

    def shown_enough(face: Seen) -> bool:
        inside = min(face.right, x + width / 2) - max(face.left, x - width / 2)
        return inside > 0.25 * (face.right - face.left)

    return _in_front([face for face in faces if shown_enough(face)])


def _faces(
    m: Material, start: float, end: float, x: float, width: float
) -> list[tuple[float, ...]]:
    """Where the faces of a view are while it is shown, for nothing to be written on them: their
    eyebrows, their mouth and their chin. `x` and `width`: the frame, in shares of the picture. A
    still, or a blink, has those of the nearest instant of its shot."""
    instants, shot = m.seen_between(start, end), m.shot_at(start)
    if not instants and shot:
        around = m.seen_between(max(shot.start, start - GLANCE), min(shot.end, end + GLANCE))
        instants = sorted(around, key=lambda faces: abs(faces[0].at - start))[:1]
    out = []
    for faces in instants:
        if there := _in_frame(faces, x, width):
            edges = min(f.brows for f in there), max(f.mouth for f in there), max(
                f.chin for f in there)
            out.append((max(0, ms(faces[0].at - start)), *(min(1.0, max(0.0, y)) for y in edges)))
    return out


def _move(crop: Crop, scale: float, start: float, end: float, widest: float) -> tuple[float, float]:
    """The zoom at both ends of a move. A move that would come too close steps back as a whole: cut
    short, it would stop dead before its picture does. `widest`: its furthest point, in any part."""
    back = min(1.0, max(crop.most, crop.zoom) / (crop.zoom * scale * widest))
    first, last = (max(crop.least, crop.zoom * scale * back * x) for x in (start, end))
    return first, last


def _at(track: list[dict[str, Any]], f: int) -> dict[str, Any]:
    return next(x for x in track if x["first"] <= f < x["last"])


def _one(
    m: Material,
    voice: Voice,
    bank: _Bank,
    picture: Picture,
    first: int,
    last: int,
    *,
    titled: bool,
    roof: float,
) -> list[dict[str, Any]]:
    titled = titled and not picture.below  # on a divided screen it goes between the two
    room = (2 * FRAME, HALF_ROOF, HALF_FLOOR) if picture.below else (FRAME, roof, FLOOR)
    top = _track(m, voice, bank, picture.view, first, last, picture.freeze, titled)
    below = (
        _track(m, voice, bank, picture.below, first, last, picture.freeze, titled)
        if picture.below
        else []
    )
    edges = sorted({x["first"] for x in top + below} | {last})
    out = []
    for a, b in itertools.pairwise(edges):

        def grow(f: int) -> float:
            done = (f - first) / (last - first)
            if picture.move == "push":
                return 1 + (PUSH - 1) * done
            return PUSH - (PUSH - 1) * done if picture.move == "pull" else 1.0

        widest, views = PUSH if picture.move in ("push", "pull") else 1.0, []
        for track in (top, below):
            if not track:
                continue
            part = _at(track, a)
            speed = 0 if part["freeze"] else part["speed"]
            source = part["source"] + (a - part["first"]) / FPS * speed
            until = source + (b - a) / FPS * speed
            crop = (
                legible(part["rows"], *room)
                if part["rows"]
                else framing(part["shot"], part["view"], source, until, part["face"], titled=titled)
            )
            if m.seen and part["shot"]:
                crop = _checked(m, part, crop, source, until, room[0], titled)
            scale = (JUMP if part["jump"] else 1.0) * (STACK_ZOOM if below else 1.0)
            zoom, zoom_end = _move(crop, scale, grow(a), grow(b), widest)
            faces = _faces(m, source, until, crop.x, room[0] / zoom)
            views.append(
                {
                    "from": ms(source),
                    "crop": [round(crop.x, 4), round(crop.y, 4), round(zoom, 3)],
                    "zoom_to": round(zoom_end / zoom, 4),
                    "speed": round(part["speed"], 3),
                    "freeze": part["freeze"],
                    **({"mirror": True} if part["view"].mirror else {}),
                    **({"writing": True} if part["rows"] else {}),
                    **({"faces": faces} if faces else {}),
                }
            )
        entry = {
            "at": ms(a / FPS),
            "until": ms(b / FPS),
            **views[0],
            "punch": PUNCH if picture.move == "punch" and a == first else 0,
            "look": picture.look,
            "enter": picture.enter if a == first else "cut",
            "stack": None,
        }
        if len(views) == 2:
            entry["stack"] = [{**view, "share": 0.5} for view in views]
        out.append(entry)
    return out


# --- texts --------------------------------------------------------------------


def sized(text: str, most: int, wide: int = 980) -> int:
    """The size of a line that fits in `wide` pixels: `most`, when it is short."""
    return min(most, int(wide / (_LETTER * max(1, len(text)))))


def bare(text: str) -> str:
    """A word alone on the screen, without the marks of its sentence."""
    text = text.strip().strip(' ,.;:…«»"').replace("\u2019", "'")
    return re.sub(r"\s+", " ", text)


def _written(cut: Cut, word: Spoken) -> str:
    """A word as a sentence writes it, spelt right."""
    right, mark = cut.spelling.get(word.word), _MARK.search(word.text)
    return word.text.strip() if right is None else right + (mark[0] if mark else "")


def _shown(m: Material, cut: Cut, word: Spoken) -> str:
    """A word alone on the screen: no full stop, no comma, no capital but the one of a name."""
    if word.word in cut.spelling:
        return bare(_written(cut, word))
    return bare(m.uncapped(word.word))


def cues(
    voice: Voice, spelling: dict[int, str], language: str | None, big: Sequence[int] = ()
) -> list[list[Spoken]]:
    """One word at a time; a small word waits for the one it introduces."""
    out: list[list[Spoken]] = []
    current: list[Spoken] = []
    for n, word in enumerate(voice.spoken):
        after = voice.spoken[n + 1] if n + 1 < len(voice.spoken) else None
        current.append(word)
        written = spelling.get(word.word, word.text)
        letters = sum(len(bare(spelling.get(w.word, w.text))) for w in current)
        stops = (
            after is None
            or after.piece != word.piece
            or after.at - word.until > 0.25
            or written.strip()[-1:] in ".?!,:;…"
            or after.n in big
            or word.n in big
        )
        small = is_weak_word(written, language) or word.until - current[0].at < 0.14
        if stops or not small or len(current) >= 3 or letters > 12:
            out.append(current)
            current = []
    return out


def _captions(
    m: Material, cut: Cut, dress: Dress, pictures: list[dict[str, Any]], duration: float
) -> list[dict[str, Any]]:
    voice = cut.voice
    groups = cues(voice, cut.spelling, m.transcript.language, dress.big)
    out: list[dict[str, Any]] = []
    for n, group in enumerate(groups):
        text = " ".join(_shown(m, cut, w) for w in group).strip()
        if not text:
            continue
        start, end = group[0].at, group[-1].until + CAPTION_STAY
        after = groups[n + 1][0].at if n + 1 < len(groups) else duration
        end = min(end if (after - end) * 1000 > BLINK else after, after, duration)
        large = any(w.n in dress.big for w in group)
        size = sized(text, BIG_SIZE if large else CAPTION_SIZE)
        out.append(
            {
                "at": ms(start),
                "until": max(ms(end), ms(start) + 80),
                "text": text,
                "size": size,
                "style": "big" if large else "word",
                "words": [{"at": ms(w.at), "text": _written(cut, w)} for w in group],
            }
        )
    leaves = _strip_leaves(cut, dress, pictures)
    counts = ms(dress.counter[0][0]) if dress.counter else ms(duration)

    def words_go(picture: dict[str, Any]) -> int:
        if not picture["stack"]:
            return CAPTION_Y
        parted = picture["at"] < leaves or picture["until"] > counts
        return STACK_TITLED_Y if parted else STACK_Y

    def counter_goes(picture: dict[str, Any]) -> int | None:
        if not picture["stack"]:
            return COUNTER_Y
        return STACK_Y if picture["at"] >= leaves else None

    out = _placed(out, _runs(pictures, words_go))
    notes = _runs(pictures, lambda picture: STACK_NOTE_Y if picture["stack"] else NOTE_Y)
    for note in dress.notes:
        size = sized(note.text, NOTE_SIZE)
        text = {"text": note.text, "size": size, "style": "direction"}
        out += _wherever(text, ms(note.at), ms(note.until), notes)
    return out + _counter(dress, duration, _runs(pictures, counter_goes))


def _runs(
    pictures: list[dict[str, Any]], place: Callable[[dict[str, Any]], int | None]
) -> list[tuple[int, int, int]]:
    """From when to when a text keeps one place: it moves on a cut, and only when the picture
    asks for it. `place`: where it goes on a picture, None when there is no room."""
    out: list[tuple[int, int, int]] = []
    for picture in pictures:
        y = place(picture)
        if y is None:
            continue
        if out and out[-1][1:] == (picture["at"], y):
            out[-1] = (out[-1][0], picture["until"], y)
        else:
            out.append((picture["at"], picture["until"], y))
    return out


def _placed(
    captions: list[dict[str, Any]], screens: list[tuple[int, int, int]]
) -> list[dict[str, Any]]:
    """Every word where no face is. One that is said over a cut between two faces and one is
    written on both sides of it, each time at its place; when one side is only a blink, it keeps
    the other, and the word it touches on that side fills the blink."""
    last = len(screens) - 1
    kept: list[list[list[int]]] = []
    for caption in captions:
        start, end = caption["at"], caption["until"]
        sides = [
            [max(start, at), end if n == last else min(end, until), y]
            for n, (at, until, y) in enumerate(screens)
            if start < until and end > at
        ]
        longest = max(sides, key=lambda side: side[1] - side[0])
        kept.append([s for s in sides if s is longest or s[1] - s[0] >= BLINK])
    for (a, before), (b, after) in itertools.pairwise(zip(captions, kept, strict=True)):
        if a["until"] != b["at"]:
            continue
        if before[-1][1] == a["until"]:
            before[-1][1] = after[0][0]
        else:
            after[0][0] = before[-1][1]
    return [
        {
            **caption,
            "at": at,
            "until": until,
            "y": y,
            "words": [{**w, "at": min(max(w["at"], at), until)} for w in caption["words"]],
        }
        for caption, sides in zip(captions, kept, strict=True)
        for at, until, y in sides
    ]


def _strip_leaves(cut: Cut, dress: Dress, pictures: list[dict[str, Any]]) -> int:
    """At the latest with the pictures it came with: it never jumps from a place to another."""
    if not cut.strip:
        return 0
    leaves = _on_cuts(0.0, _frame(dress.strip_until) / FPS, _cuts(pictures))[1]
    divided = bool(pictures[0]["stack"])
    return min(leaves, next((p["at"] for p in pictures if bool(p["stack"]) != divided), leaves))


def _bands(cut: Cut, dress: Dress, pictures: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The strip, where the eyes are not: it parts two faces, it lies above one."""
    leaves = _strip_leaves(cut, dress, pictures)
    y = STACK_STRIP_Y if pictures[0]["stack"] else STRIP_Y
    band = {"at": 0, "until": leaves, "text": cut.strip, "y": y, "bare": False}
    return [band] if leaves else []


def _counter(
    dress: Dress, duration: float, places: list[tuple[int, int, int]]
) -> list[dict[str, Any]]:
    """What the clip counts, at the top: it hits every time it changes."""
    out = []
    for n, (t, text) in enumerate(dress.counter):
        ends = dress.counter[n + 1][0] if n + 1 < len(dress.counter) else duration
        size = sized(text, COUNTER_SIZE, COUNTER_WIDE)
        out += _wherever({"text": text, "size": size, "style": "big"}, ms(t), ms(ends), places)
    return out


def _wherever(
    text: dict[str, Any], at: int, until: int, places: list[tuple[int, int, int]]
) -> list[dict[str, Any]]:
    """What the clip adds, each time at its place on the picture, but for a blink of it."""
    sides = [(max(at, begins), min(until, leaves), y) for begins, leaves, y in places]
    return [
        {**text, "at": start, "until": end, "y": y}
        for start, end, y in sides
        if end - start >= BLINK
    ]


# --- voice and sounds ---------------------------------------------------------


def _phoned(voice: Voice, dress: Dress) -> list[tuple[float, float]]:
    """The times of the clip heard through a telephone, from the first word to the last."""
    return [(voice.spoken[a - 1].at, voice.spoken[b - 1].until) for a, b in dress.phones]


def _voice(m: Material, voice: Voice, dress: Dress) -> list[dict[str, Any]]:
    """The runs, brought to one level: two microphones, two distances, one clip."""
    loud = m.gaps.loud
    levels = [_speech(loud.data[loud._index(r.start) : loud._index(r.end)]) for r in voice.runs]
    middle = sorted(levels)[len(levels) // 2]
    out = []
    phoned = _phoned(voice, dress)
    for run, level in zip(voice.runs, levels, strict=True):
        gain = max(-MAX_GAIN, min(MAX_GAIN, middle - level))
        edges = sorted(
            {run.at, run.until, *(t for pair in phoned for t in pair if run.at < t < run.until)}
        )
        for a, b in itertools.pairwise(edges):
            if ms(b) - ms(a) < 1:
                continue
            tone = any(x <= (a + b) / 2 < y for x, y in phoned)
            out.append(
                {
                    "at": ms(a),
                    "from": ms(run.start + a - run.at),
                    "to": ms(run.start + b - run.at),
                    "gain_db": round(gain, 1) if abs(gain) >= 1 else 0,
                    **({"tone": "phone"} if tone else {}),
                }
            )
    return out


def _speech(part: bytes) -> float:
    """The level of the loud third of a stretch, in dB: silences must not count."""
    ordered = sorted(part)
    top = ordered[len(ordered) * 2 // 3 :] or [0]
    return sum(top) / len(top) / 2 - 100


def _sounds(dress: Dress, beaten: bool) -> list[dict[str, Any]]:
    return [
        {"at": ms(t), "kind": kind, "gain_db": SOUND_GAIN.get(kind, -14)}
        for t, kind in dress.sounds
        if not (beaten and kind in BEATEN)
    ]


def _on_cuts(start: float, end: float, cuts: Sequence[int]) -> tuple[int, int]:
    """What covers the pictures begins and ends on the cut next to it, when there is one. A frame
    beside it, the new picture flashes before the screen goes dark, or under it."""

    def on(t: float) -> int:
        nearest = min(cuts, key=lambda c: abs(c - ms(t)))
        return nearest if _beside(nearest, ms(t)) else ms(t)

    at, until = on(start), on(end)
    return at, until if until > at else ms(end)


def _beside(cut: int, t: int) -> bool:
    return abs(cut - t) * FPS <= SAME_CUT * 1000


def _cuts(pictures: Sequence[dict[str, Any]]) -> list[int]:
    return [0, *(p["until"] for p in pictures)]


def _cards(
    m: Material, cut: Cut, dress: Dress, pictures: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    voice, out = cut.voice, []
    for card in dress.cards:
        at, until = _on_cuts(*card_times(card, voice), _cuts(pictures))
        words = [
            {"at": max(at, ms(w.at)), "text": _shown(m, cut, w)}
            for w in voice.spoken[card.first - 1 : card.last]
        ]
        words = [w for w in words if w["text"]]
        covered = [p for p in pictures if p["at"] < until and p["until"] > at]
        # one sentence over another: neither can be read
        written = any("writing" in view for p in covered for view in p["stack"] or [p])
        on = "black" if written else card.on
        out.append({"at": at, "until": until, "words": words, "on": on})
    return out


def build(
    m: Material,
    cut: Cut,
    dress: Dress,
    faces: Sequence[Face],
    music: dict[str, Any] | None = None,
    look: str | None = None,
) -> dict[str, Any]:
    """`music`: the beat, as music.py laid it. `look`: how its owner wants it written, if they
    said."""
    voice, dress = cut.voice, one_place(dress)
    frames = math.ceil(voice.duration * FPS - 1e-6)
    duration = frames / FPS
    pictures = _pictures(m, voice, dress, faces, frames)
    return {
        "fps": FPS,
        "duration": ms(duration),
        "voice": _voice(m, voice, dress),
        "pictures": pictures,
        "bands": _bands(cut, dress, pictures),
        "captions": _captions(m, cut, dress, pictures, duration),
        "sounds": _sounds(dress, music is not None),
        "cards": _cards(m, cut, dress, pictures),
        "rewinds": [{"at": ms(dress.rewind[0]), "until": ms(dress.rewind[1]), "to": 0}]
        if dress.rewind
        else [],
        "music": music,
        "look": look or looks.DEFAULT,
    }


def faults(timeline: dict[str, Any]) -> list[str]:
    """What would render wrong. Empty when the description can be trusted."""
    out, pictures = [], timeline["pictures"]
    if not pictures or pictures[0]["at"] != 0 or pictures[-1]["until"] != timeline["duration"]:
        out.append("the pictures do not cover the clip")
    for a, b in itertools.pairwise(pictures):
        if a["until"] != b["at"]:
            out.append(f"hole between pictures at {a['until']} ms")
    for picture in pictures:
        if picture["until"] <= picture["at"]:
            out.append(f"empty picture at {picture['at']} ms")
        for view in picture["stack"] or [picture]:
            cx, cy, zoom = view["crop"]
            if not (0 <= cx <= 1 and 0 <= cy <= 1 and zoom >= WHOLE):
                out.append(f"crop outside the picture at {picture['at']} ms")
    cuts = _cuts(pictures)
    for card in timeline["cards"]:
        for t in (card["at"], card["until"]):
            if t not in cuts and any(_beside(cut, t) for cut in cuts):
                out.append(f"a picture flashes beside what covers it at {t} ms")
    voice = timeline["voice"]
    for a, b in itertools.pairwise(voice):
        if a["at"] + a["to"] - a["from"] > b["at"] + 2:
            out.append(f"two voices at {b['at']} ms")
    if any(v["to"] <= v["from"] for v in voice):
        out.append("empty voice")
    return out
