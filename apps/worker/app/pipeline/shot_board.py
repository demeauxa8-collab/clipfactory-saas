"""One board of pictures, a camera in each, and what somebody who looks at it says.

The map calls the people "personne 1" and "personne 2". When a model can look at pictures
(``ask``), one board shows every camera with a number on each face, and the answer says which
numbers are the same person, what they do in the show and what each camera films. Never a real
name: those only come from what is said and written (shot_names.py).
"""

from __future__ import annotations

import asyncio
import inspect
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any

import structlog
from PIL import Image, ImageDraw, ImageFont

from ..settings import get_settings
from .face_map import Face
from .ffmpeg import _run
from .shot_cameras import find_people
from .shot_reading import BOTH, UNKNOWN, Reading, by_voice, letter

log = structlog.get_logger()

Ask = Callable[..., Any]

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


@dataclass(frozen=True)
class Named:
    """What the people and the cameras are called."""

    people: tuple[str, ...]
    cameras: dict[int, str] = field(default_factory=dict)  # what each one shows
    unusable: frozenset[int] = frozenset()


def neutral(number: int) -> str:
    """What somebody is called as long as nobody says who they are."""
    return f"personne {number + 1}"


async def named_by(ask: Ask | None, reading: Reading, source: str, workdir: Path) -> Named:
    """What everybody is called: by the answer of ``ask`` in front of the board, else a number."""
    def nameless() -> Named:
        return Named(tuple(map(neutral, range(reading.people))))

    if ask is None or not reading.cameras:
        return nameless()
    try:
        pages, labels = await _boards(reading, source, workdir)
        said = await asyncio.to_thread(ask, _SYSTEM, _QUESTION, images=list(map(str, pages)))
        answer = _object(await said if inspect.isawaitable(said) else said)
        (workdir / "names.json").write_text(json.dumps(answer, ensure_ascii=False))
        return _apply_names(reading, answer, labels)
    except Exception as exc:  # a name is never a reason to lose the map
        log.warning("shot_board.not_named", reason=f"{type(exc).__name__}: {exc}"[:200])
        return nameless()  # counted again: the answer may have joined people before it failed


# --- the board ------------------------------------------------------------------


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
            log.warning("shot_board.no_picture", reason=errors.strip()[:200])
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


# --- the answer -----------------------------------------------------------------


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
    names = [neutral(number) for number in range(reading.people)]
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
