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
"""

from __future__ import annotations

import asyncio
import gzip
import inspect
import json
import os
import tempfile
import zlib
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any

import structlog
from PIL import Image, ImageDraw, ImageFont

from ..settings import get_settings
from .face_map import Face, _merge
from .ffmpeg import _run, probe_media
from .shot_cameras import find_people
from .shot_frames import SIZES, Crop, Head, Picture, parts
from .shot_people import find_scenes, persons_of, who_matters
from .shot_reading import (
    LEAST_FACES,
    Reading,
    Span,
    by_voice,
    closed_eyes,
    heads_of,
    letter,
    measure,
    read_report,
)
from .shot_voices import owners, who_speaks
from .shot_writing import Writing, read_writing

log = structlog.get_logger()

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
# Somebody seen for a second or two: maybe one of the people of the episode, in other clothes.
_NOBODY, _ARCHIVE = "visage non reconnu", " : image d'archive, photo ou passant"
_WHOLE: Crop = (0.5, 0.5, 1.0)
# The second voice of a shot counts from this much, in seconds and as a share.
_SECOND_VOICE, _SECOND_SHARE = 0.6, 0.12
_LEAST_VOICE = 0.25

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


# --- writing the map ------------------------------------------------------------


@dataclass(frozen=True)
class Named:
    """What the people and the cameras are called."""

    people: tuple[str, ...]
    cameras: dict[int, str] = field(default_factory=dict)  # what each one shows
    unusable: frozenset[int] = frozenset()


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
    return ranked[0][0]


def _neutral(number: int) -> str:
    """What somebody is called as long as nobody says who they are."""
    return f"personne {number + 1}"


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


def write_plans(reading: Reading, named: Named) -> dict[str, Any]:
    """The map, in the shape the editor reads."""
    matter = set(who_matters(reading))
    names = tuple(
        UNKNOWN if number not in matter and name == _neutral(number) else name
        for number, name in enumerate(named.people))
    picture = Picture(reading.aspect, reading.height)
    turns = [(round(start / 1000, 2), round(end / 1000, 2), names[who] if who >= 0 else UNKNOWN)
             for start, end, who in reading.turns]
    found: dict[int, dict[int, dict[str, Any]]] = {}
    heads: dict[int, list[Head]] = {}
    for index, view in enumerate(reading.views):
        for sitter in view.sitters:
            if len(sitter.faces) >= LEAST_FACES:
                rows = heads_of(sitter, reading.seats[sitter.seat])
                heads[id(sitter)] = rows
                found.setdefault(index, {})[sitter.seat] = measure(rows, picture)
    usual = {
        seat: _middle_frames([rows[seat] for rows in found.values() if seat in rows])
        for seat in {seat for rows in found.values() for seat in rows}
    }

    cameras: dict[str, Any] = {}
    seats_of: dict[int, list[int]] = defaultdict(list)
    for index, seat in enumerate(reading.seats):
        if index in usual:
            seats_of[seat.camera].append(index)

    def called(seat: int) -> str:
        return names[reading.seats[seat].person]

    def by_person(number: int, values: Mapping[int, Any]) -> Any:
        """What was measured for the seats of a camera: the value itself when it only films one
        person; by name, for those who have one, when it films several."""
        # Two faces nobody knows have the same name: the one seen the longest keeps it.
        ranked = sorted(values, key=lambda seat: reading.seats[seat].lasts)
        alone = len({called(seat) for seat in seats_of[number]}) == 1
        return values[ranked[-1]] if alone else {called(seat): values[seat] for seat in ranked}

    for number in range(len(reading.cameras)):
        seats = seats_of[number]
        entry: dict[str, Any] = {
            "what": named.cameras.get(number) or _what(reading, number, names),
            "who": called(seats[0]) if len(seats) == 1 else BOTH if seats else UNKNOWN,
        }
        if number in named.unusable or not seats:
            entry["who"] = UNKNOWN
            entry["crops"] = {size: list(_WHOLE) for size in SIZES}
        else:
            for key in ("crops", "eyes_y", "face_y", "zoom_max"):
                entry[key] = by_person(number, {seat: usual[seat][key] for seat in seats})
        cameras[letter(number)] = entry
    if any(view.camera < 0 for view in reading.views):
        cameras[_TRANSITION] = {
            "what": "transition ou éclair, inutilisable", "who": UNKNOWN,
            "crops": {size: list(_WHOLE) for size in SIZES},
        }
    writing = read_writing(reading.views, reading.read, reading.person)
    scenes = find_scenes(reading)
    shots = []
    for index, view in enumerate(reading.views):
        start, end = round(view.start / 1000, 2), round(view.end / 1000, 2)
        shot: dict[str, Any] = {
            "from": start, "to": end,
            "camera": letter(view.camera) if view.camera >= 0 else _TRANSITION,
            "speaks": _speaks(turns, start, end) if view.camera >= 0 else UNKNOWN,
            "crops": None, "note": "",
        }
        if view.camera >= 0:
            shot["scene"] = scenes[view.camera]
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
            # Somebody hardly seen in this shot has the frames of the camera, but no room for a
            # title: nobody measured where they are.
            for key in ("crops", "eyes_y", "face_y", "zoom_max"):
                shot[key] = by_person(view.camera, {
                    seat: (row or usual[seat])[key] for seat, row in rows.items()})
            for key in ("titled", "sort"):
                if own := {seat: row[key] for seat, row in rows.items() if row and key in row}:
                    shot[key] = by_person(view.camera, own)
        if len(view.sitters) == 1 and len(seats) == 1 and id(view.sitters[0]) in heads:
            track = heads[id(view.sitters[0])]
            pieces = parts(track, view.start, view.end)
            if len(pieces) > 1:
                shot["parts"] = [
                    {"from": _picture(a), "to": _picture(b), **measure(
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
            for span in closed_eyes(sitter.faces, reading.aspect, reading.pixels)
        )
        if spans and name != UNKNOWN:
            closed[name] = [list(span) for span in spans]
    return {
        "cameras": cameras, "shots": shots, "turns": [list(turn) for turn in turns],
        "doubts": [[round(start / 1000, 2), round(end / 1000, 2)]
                   for start, end in reading.doubts],
        "closed": closed, "persons": persons_of(reading, names, writing, scenes),
    }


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
    if shot["speaks"] in (UNKNOWN, BOTH) or camera["who"] in (BOTH, UNKNOWN):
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
        picture = path.with_name(f"camera-{letter(number)}.jpg")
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
            label = f"{letter(number)}{rank}"
            labels[label] = seat
            left, top = face.x * cell.width, face.y * cell.height
            right, low = left + face.width * cell.width, top + face.height * cell.height
            draw.rectangle((left, top, right, low), outline=(255, 214, 0), width=2)
            _tag(draw, label, left, low + 2, font)
        _tag(draw, letter(number), 6, 6, font)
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
        reading.people = find_people(reading.seats, reading.cameras, by_voice(reading), told)
    names = [_neutral(number) for number in range(reading.people)]
    taken: Counter[str] = Counter()
    for seats, name in zip(told, roles, strict=True):
        taken[name] += 1
        names[reading.seats[seats[0]].person] = (
            name if taken[name] == 1 else f"{name} {taken[name]}")
    what, unusable = {}, set()
    for number in _worth_showing(reading):
        row = (answer.get("cameras") or {}).get(letter(number))
        if isinstance(row, dict):
            if text := " ".join(str(row.get("what") or "").split())[:120]:
                what[number] = text
            if row.get("usable") is False and not any(
                    reading.seats[seat].camera == number for seat in used):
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
    def neutral() -> Named:
        return Named(tuple(map(_neutral, range(reading.people))))

    if ask is None or not reading.cameras:
        return neutral()
    try:
        pages, labels = await _boards(reading, source, workdir)
        said = await asyncio.to_thread(ask, _SYSTEM, _QUESTION, images=list(map(str, pages)))
        answer = _object(await said if inspect.isawaitable(said) else said)
        (workdir / "names.json").write_text(json.dumps(answer, ensure_ascii=False))
        return _apply_names(reading, answer, labels)
    except Exception as exc:  # a name is never a reason to lose the map
        log.warning("shot_plans.not_named", reason=f"{type(exc).__name__}: {exc}"[:200])
        return neutral()  # counted again: the answer may have joined people before it failed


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


async def _look(
    source: str, spans: Sequence[Span], workdir: Path, name: str, pace: float,
) -> dict[str, Any]:
    """Run the tool on these seconds, or read what it said the last time."""
    read = _READ if pace <= _PACE else _READ_CLOSE
    asked = {"spans": [[round(a, 2), round(b, 2)] for a, b in spans], "pace": pace, "read": read,
             "source": f"{Path(source).name}:{os.path.getsize(source)}"}
    kept = workdir / f"{name}.json.gz"
    if report := await asyncio.to_thread(_kept, kept, asked):
        return report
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
    await asyncio.to_thread(_keep, kept, {"asked": asked, "report": report})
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
    named = await _named(reading, source, workdir, ask)
    if ask is not None:  # the people may have been joined otherwise
        await asyncio.to_thread(_listen, reading, turns)
    return await asyncio.to_thread(write_plans, reading, named)
