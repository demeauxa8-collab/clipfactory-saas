"""What the editor asks for, read and checked before a single frame is decoded.

A clip is four tracks that do not know each other: the voice, the pictures, the texts and
the sounds. A picture may run over a cut of the voice, and the other way round. Every time
is in milliseconds: ``from`` and ``to`` in the source, ``at`` and ``until`` in the clip.

A description that is wrong is refused, with every fault it has: a code, and its place. It is
never repaired in silence, and never rendered wrong.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, Literal

from . import looks

WIDTH, HEIGHT = 1080, 1920
LONGEST_CLIP_MS = 180_000

# A face at an instant: milliseconds of the source after ``from``, then the top of the eyebrows,
# the bottom of the mouth and the chin, in shares of its height. With several faces, the highest
# eyebrows and the lowest chin.
FaceAt = tuple[int, float, float, float]
Tone = Literal["phone"]
Look = Literal["none", "bw", "alarm"]
Ground = Literal["black", "face"]
Side = Literal["left", "right"]
Enter = Literal["cut", "flash"]
Style = Literal["word", "big", "direction"]
LOOKS, ENTERS, STYLES = ("none", "bw", "alarm"), ("cut", "flash"), ("word", "big", "direction")
GROUNDS, TONES, SIDES = ("black", "face"), ("phone",), ("left", "right")
# A black shorter than this is a glitch, and longer than that a broken video.
CARD_MS, BLACK_MS, REWIND_MS = (400, 3000), (120, 1500), (200, 1200)
MESSAGE_MS = (600, 8000)
SOUNDS = ("whoosh", "impact", "riser", "rewind", "pop", "shutter", "heartbeat", "bleep")


@dataclass(frozen=True)
class Fault:
    code: str
    where: str
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.where}: {self.code}" + (f" ({self.detail})" if self.detail else "")


class TimelineRefused(ValueError):
    """The description cannot be rendered. ``faults`` says everything that is wrong."""

    def __init__(self, faults: Sequence[Fault]) -> None:
        self.faults = tuple(faults)
        self.code = self.faults[0].code
        super().__init__("; ".join(map(str, self.faults[:8])))


# --- what a checked timeline is made of -----------------------------------------


@dataclass(frozen=True)
class VoicePiece:
    at_ms: int
    from_ms: int
    to_ms: int
    gain_db: float = 0.0
    tone: Tone | None = None

    @property
    def until_ms(self) -> int:
        return self.at_ms + self.to_ms - self.from_ms


@dataclass(frozen=True)
class View:
    """A part of the source: its centre in shares of the picture, and how close it is.

    ``zoom`` is 1 when the frame takes the full height of the source, 2 for half of it. Under 1,
    the frame is taller than the source, which lies over its own middle, enlarged and blurred. It
    stops at the full width of the source: 0.32 for a 16:9 picture.
    """

    from_ms: int
    cx: float
    cy: float
    zoom: float
    zoom_to: float = 1.0      # how much closer it ends, as a ratio
    speed: float = 1.0
    freeze: bool = False
    share: float = 1.0        # of the height of the screen
    mirror: bool = False      # left for right, once it is framed
    writing: bool = False     # something can be read in it: it is never mirrored
    faces: tuple[FaceAt, ...] = ()    # each time somebody looked; empty when nobody did


@dataclass(frozen=True)
class Picture:
    first: int                # frames of the clip
    last: int                 # excluded
    views: tuple[View, ...]   # one, or two on top of each other
    punch: float = 0.0
    look: Look = "none"
    enter: Enter = "cut"

    @property
    def frames(self) -> int:
        return self.last - self.first


@dataclass(frozen=True)
class Band:
    first: int
    last: int
    text: str
    y: int                    # its top
    size: int
    bare: bool = False        # the text alone, without the dark strip


@dataclass(frozen=True)
class Word:
    first: int
    text: str


@dataclass(frozen=True)
class Caption:
    first: int
    last: int
    text: str
    y: int                    # the middle of its line
    size: int
    style: Style
    words: tuple[Word, ...] = ()   # the same text as it is spelled, each word when it is said


@dataclass(frozen=True)
class Card:
    """A sentence alone on the screen. Each word lands when it is said, in its final place."""

    first: int
    last: int
    words: tuple[Word, ...]
    on: Ground = "black"


@dataclass(frozen=True)
class Message:
    """A sentence somebody is quoted for, written in a bubble and then sent.

    A drawing, and it looks like one: no name, no time, nothing of a real application."""

    first: int
    last: int
    words: tuple[Word, ...]
    who: str
    side: Side
    sent: int                 # the frame it leaves on
    y: int                    # the middle of the bubble


@dataclass(frozen=True)
class Black:
    """The screen goes out, the voice goes on alone."""

    first: int
    last: int


@dataclass(frozen=True)
class Rewind:
    """What was just seen runs backwards on tape, down to frame ``to`` of the clip."""

    first: int
    last: int
    to: int = 0


@dataclass(frozen=True)
class Sound:
    at_ms: int
    kind: str
    gain_db: float
    lasts_ms: int | None = None   # played faster or slower to last this long


@dataclass(frozen=True)
class MusicPiece:
    """A stretch of the music. Its two levels count from the voice, however loud the file is."""

    at_ms: int
    from_ms: int
    to_ms: int
    under_db: float           # under the voice, while somebody speaks
    alone_db: float           # under the voice still, but when nobody does
    thin: bool = False        # without its lows: it waits. With them, it hits

    @property
    def until_ms(self) -> int:
        return self.at_ms + self.to_ms - self.from_ms


@dataclass(frozen=True)
class Music:
    file: str
    pieces: tuple[MusicPiece, ...]


@dataclass(frozen=True)
class Kept:
    """What the rushes of a clip hold (rushes.py): stretches, from one millisecond to another."""

    pictures: tuple[tuple[int, int], ...]
    voice: tuple[tuple[int, int], ...]
    room: tuple[int, int]     # where the room behind the voice is, whatever the voice becomes


@dataclass(frozen=True)
class Timeline:
    fps: int
    frames: int
    voice: tuple[VoicePiece, ...]
    pictures: tuple[Picture, ...]
    bands: tuple[Band, ...] = ()
    captions: tuple[Caption, ...] = ()
    sounds: tuple[Sound, ...] = ()
    cards: tuple[Card, ...] = ()
    blacks: tuple[Black, ...] = ()
    rewinds: tuple[Rewind, ...] = ()
    messages: tuple[Message, ...] = ()
    music: Music | None = None
    kept: Kept | None = None
    look: str | None = None        # how it is written: one of looks.py. None: as described
    accent: tuple[int, int, int] | None = None    # the colour of the campaign

    def covered(self, frame: int) -> bool:
        """A card has the screen for itself, a black has nothing, and a tape runs back without
        its texts: nothing else is written there."""
        return any(item.first <= frame < item.last
                   for item in (*self.cards, *self.blacks, *self.rewinds))

    @property
    def seconds(self) -> float:
        return self.frames / self.fps

    @property
    def duration_ms(self) -> int:
        return round(self.seconds * 1000)


# --- reading --------------------------------------------------------------------

_REQUIRED: Any = object()


class _Fields:
    """Takes the fields out of one object, and writes down what is wrong with them."""

    def __init__(self, raw: object, where: str, faults: list[Fault]) -> None:
        self.where, self.faults = where, faults
        self.left = dict(raw) if isinstance(raw, Mapping) else {}
        if not isinstance(raw, Mapping):
            self.fail("not_an_object")

    def place(self, field: str = "") -> str:
        return ".".join(part for part in (self.where, field) if part) or "timeline"

    def fail(self, code: str, detail: str = "", field: str = "") -> None:
        self.faults.append(Fault(code, self.place(field), detail))

    def take(self, field: str, default: Any = _REQUIRED) -> Any:
        value = self.left.pop(field, _REQUIRED)
        if value is _REQUIRED or value is None:
            if default is _REQUIRED:
                self.fail("missing_field", field=field)
                return None
            return default
        return value

    def number(self, field: str, low: float, high: float, default: Any = _REQUIRED) -> float:
        value = self.take(field, default)
        if type(value) not in (int, float) or not math.isfinite(value):
            if value is not None:
                self.fail("not_a_number", field=field)
            return low
        if not low <= value <= high:
            self.fail("out_of_bounds", f"{value:g}, between {low:g} and {high:g}", field)
            return min(high, max(low, value))
        return value

    def ms(self, field: str, default: Any = _REQUIRED) -> int:
        return round(self.number(field, 0, 48 * 3_600_000, default))

    def maybe_ms(self, field: str) -> int | None:
        if self.left.get(field) is None:
            return self.take(field, None)
        return self.ms(field)

    def choice(self, field: str, among: Sequence[str], code: str, default: Any = _REQUIRED) -> Any:
        value = self.take(field, default)
        if value is not None and value not in among:
            self.fail(code, f"{value!r}, one of {', '.join(among)}", field)
            return among[0]
        return value

    def flag(self, field: str) -> bool:
        value = self.take(field, False)
        if not isinstance(value, bool):
            self.fail("not_a_yes_or_no", field=field)
        return bool(value)

    def text(self, field: str, longest: int) -> str:
        value = self.take(field)
        if not isinstance(value, str) or not value.strip():
            if value is not None:
                self.fail("text_empty", field=field)
            return ""
        if len(value) > longest:
            self.fail("text_too_long", f"{len(value)} characters, {longest} at most", field)
        return value

    def colour(self, field: str) -> tuple[int, int, int] | None:
        value = self.take(field, None)
        if value is None:
            return None
        if not isinstance(value, str) or not re.fullmatch("#[0-9a-fA-F]{6}", value):
            self.fail("not_a_colour", f"{value!r}, written #RRGGBB", field)
            return None
        return int(value[1:3], 16), int(value[3:5], 16), int(value[5:], 16)

    def one(self, field: str, build: Any, *, needed: bool = False) -> Any:
        """A single object, or nothing."""
        value = self.take(field, _REQUIRED if needed else None)
        if value is None:
            return None
        fields = _Fields(value, self.place(field), self.faults)
        built = build(fields) if isinstance(value, Mapping) else None
        fields.done()
        return built

    def items(self, field: str, build: Any, *, needed: bool = False) -> list[Any]:
        value = self.take(field, _REQUIRED if needed else ())
        if value is None:
            return []
        if not isinstance(value, Sequence) or isinstance(value, str):
            self.fail("not_a_list", field=field)
            return []
        out = []
        for n, raw in enumerate(value):
            fields = _Fields(raw, self.place(f"{field}[{n}]"), self.faults)
            if isinstance(raw, Mapping):
                out.append(build(fields))
                fields.done()
        return out

    def done(self) -> None:
        """A name nobody reads is a gesture nobody sees: say it, do not drop it."""
        for field in self.left:
            self.fail("unknown_field", field=str(field))


def _view(fields: _Fields, *, share: bool = False) -> View:
    crop = fields.take("crop")
    if not (isinstance(crop, Sequence) and len(crop) == 3
            and all(isinstance(v, int | float) and math.isfinite(v) for v in crop)):
        if crop is not None:
            fields.fail("crop_not_three_numbers", field="crop")
        crop = (0.5, 0.5, 1.0)
    cx, cy, zoom = map(float, crop)
    if not (0 <= cx <= 1 and 0 <= cy <= 1 and 0.1 <= zoom <= 8):
        fields.fail("crop_outside_the_picture", f"{cx:g}, {cy:g}, zoom {zoom:g}", "crop")
        cx, cy, zoom = 0.5, 0.5, 1.0
    return View(
        from_ms=fields.ms("from"), cx=cx, cy=cy, zoom=zoom,
        zoom_to=fields.number("zoom_to", 0.5, 2.0, 1.0),
        speed=fields.number("speed", 0.25, 4.0, 1.0),
        freeze=fields.flag("freeze"),
        share=fields.number("share", 0.2, 0.8, 0.5) if share else 1.0,
        mirror=fields.flag("mirror"),
        writing=fields.flag("writing"),
        faces=_faces(fields),
    )


def _faces(fields: _Fields) -> tuple[FaceAt, ...]:
    rows = fields.take("faces", ())
    if not (isinstance(rows, Sequence) and all(
            isinstance(row, Sequence) and len(row) == 4
            and all(type(value) in (int, float) for value in row)
            and 0 <= row[0] <= 4 * LONGEST_CLIP_MS and 0 <= row[1] <= row[2] <= row[3] <= 1
            for row in rows)):
        fields.fail("not_a_face", "its time, its eyebrows, its mouth and its chin", "faces")
        return ()
    return tuple((round(row[0]), *map(float, row[1:])) for row in rows)


def read_timeline(raw: object) -> Timeline:
    """The description as checked objects, or ``TimelineRefused`` with all its faults."""
    faults: list[Fault] = []
    top = _Fields(raw, "", faults)
    fps = round(top.number("fps", 24, 60))
    duration_ms = round(top.number("duration", 500, LONGEST_CLIP_MS))
    frames = max(1, _frame(duration_ms, fps))

    def span(fields: _Fields, *, to_the_frame: bool = False) -> tuple[int, int]:
        """Frames of an event of the clip. The nearest frame, for the start and the end alike:
        two events that touch in milliseconds touch in frames. A text may be written past the
        end of the clip, nobody sees it; a picture may not."""
        at, until = fields.ms("at"), fields.ms("until")
        first, last = _frame(at, fps), _frame(until, fps)
        if until <= at:
            fields.fail("ends_before_it_starts", f"{at} to {until} ms")
        elif last <= first:
            fields.fail("shorter_than_a_frame", f"{at} to {until} ms")
        if first >= frames or (to_the_frame and last > frames):
            fields.fail("after_the_end_of_the_clip", f"{at} to {until} ms, of {duration_ms}")
        return first, max(first + 1, min(last, frames))

    def lasting(fields: _Fields, bounds: tuple[int, int], code: str) -> tuple[int, int]:
        first, last = span(fields)
        lasts = (last - first) * 1000 / fps
        if not bounds[0] <= lasts <= bounds[1]:
            fields.fail(code, f"{lasts:.0f} ms, between {bounds[0]} and {bounds[1]}")
        return first, last

    def voice(fields: _Fields) -> VoicePiece:
        piece = VoicePiece(fields.ms("at"), fields.ms("from"), fields.ms("to"),
                           fields.number("gain_db", -24, 24, 0.0),
                           fields.choice("tone", TONES, "unknown_tone", None))
        if piece.to_ms <= piece.from_ms:
            fields.fail("ends_before_it_starts", f"{piece.from_ms} to {piece.to_ms} ms")
        return piece

    def picture(fields: _Fields) -> Picture:
        first, last = span(fields, to_the_frame=True)
        views = [_view(fields)]
        stack = fields.items("stack", lambda item: _view(item, share=True))
        if stack:
            views = stack
            if len(stack) != 2:
                fields.fail("stack_is_two_views", f"{len(stack)} given", "stack")
            elif abs(sum(view.share for view in stack) - 1) > 0.01:
                fields.fail("stack_does_not_fill_the_screen", field="stack")
        return Picture(
            first, last, tuple(views),
            punch=fields.number("punch", 0, 0.5, 0.0),
            look=fields.choice("look", LOOKS, "unknown_look", "none"),
            enter=fields.choice("enter", ENTERS, "unknown_enter", "cut"),
        )

    def band(fields: _Fields) -> Band:
        first, last = span(fields)
        return Band(first, last, fields.text("text", 160), round(fields.number("y", 0, HEIGHT)),
                    round(fields.number("size", 16, 240, 46)), fields.flag("bare"))

    def caption(fields: _Fields) -> Caption:
        first, last = span(fields)
        text = fields.text("text", 80)
        words = said(fields, first, last, 16) if fields.left.get("words") else ()
        fields.take("words", None)
        if words and _letters(" ".join(word.text for word in words)) != _letters(text):
            fields.fail("words_say_something_else", field="words")
        return Caption(first, last, text, round(fields.number("y", 0, HEIGHT)),
                       round(fields.number("size", 16, 400, 64)),
                       fields.choice("style", STYLES, "unknown_style", "word"), words)

    def said(fields: _Fields, first: int, last: int, most: int) -> tuple[Word, ...]:
        """The words of a sentence, each on the frame it is said."""
        def word(item: _Fields) -> Word:
            at = _frame(item.ms("at"), fps)
            if not first - 1 <= at <= last:
                item.fail("outside_its_sentence", field="at")
            # One frame away is a rounding: a very short word has the frame its sentence ends on.
            return Word(min(last - 1, max(first, at)), item.text("text", 40).strip())

        words = tuple(fields.items("words", word, needed=True))
        if not 1 <= len(words) <= most:
            fields.fail("too_few_or_too_many_words", f"{len(words)}, 1 to {most}", "words")
        if any(b.first < a.first for a, b in pairwise(words)):
            fields.fail("words_out_of_order", field="words")
        return words

    def card(fields: _Fields) -> Card:
        first, last = lasting(fields, CARD_MS, "card_too_short_or_too_long")
        return Card(first, last, said(fields, first, last, 16),
                    fields.choice("on", GROUNDS, "unknown_ground", "black"))

    def message(fields: _Fields) -> Message:
        first, last = lasting(fields, MESSAGE_MS, "message_too_short_or_too_long")
        words = said(fields, first, last, 30)
        who = fields.text("who", 16).strip().upper()
        # It leaves when it is written, and stays long enough to be seen leaving.
        sent = min(last - 1, (words[-1].first if words else first) + _frame(400, fps))
        if (asked := fields.maybe_ms("sent")) is not None:
            sent = _frame(asked, fps)
            if words and not words[-1].first <= sent < last:
                fields.fail("sent_before_it_is_written", f"{asked} ms", "sent")
        return Message(
            first, last, words, who,
            side=fields.choice("side", SIDES, "unknown_side", "right" if who == "ELLE" else "left"),
            sent=sent, y=round(fields.number("y", 300, 1500, 1320)))

    def rewind(fields: _Fields) -> Rewind:
        first, last = lasting(fields, REWIND_MS, "rewind_too_short_or_too_long")
        item = Rewind(first, last, _frame(fields.ms("to", 0), fps))
        if item.to >= first:
            fields.fail("nothing_to_rewind", "it goes back from `at` to `to`", "to")
        return item

    def sound(fields: _Fields) -> Sound:
        item = Sound(fields.ms("at"), fields.choice("kind", SOUNDS, "unknown_sound"),
                     fields.number("gain_db", -60, 6, -12.0))
        if item.at_ms >= duration_ms:
            fields.fail("after_the_end_of_the_clip", f"{item.at_ms} ms")
        return item

    def music_piece(fields: _Fields) -> MusicPiece:
        piece = MusicPiece(
            fields.ms("at"), fields.ms("from"), fields.ms("to"),
            under_db=fields.number("under_db", 0, 40), alone_db=fields.number("alone_db", 0, 40),
            thin=fields.flag("thin"))
        if piece.to_ms <= piece.from_ms:
            fields.fail("ends_before_it_starts", f"{piece.from_ms} to {piece.to_ms} ms")
        return piece

    def music(fields: _Fields) -> Music:
        item = Music(fields.text("file", 1024),
                     tuple(fields.items("pieces", music_piece, needed=True)))
        for n, (one, after) in enumerate(pairwise(item.pieces)):
            if after.at_ms < one.until_ms - 2:
                fields.fail("two_musics_at_once", f"at {after.at_ms} ms", f"pieces[{n + 1}]")
        return item

    def stretch(fields: _Fields) -> tuple[int, int]:
        return fields.ms("from"), fields.ms("to")

    def kept(fields: _Fields) -> Kept:
        return Kept(*(tuple(fields.items(track, stretch, needed=True))
                      for track in ("pictures", "voice")),
                    room=fields.one("room", stretch, needed=True))

    line = Timeline(
        fps=fps, frames=frames,
        voice=tuple(top.items("voice", voice, needed=True)),
        pictures=tuple(top.items("pictures", picture, needed=True)),
        bands=tuple(top.items("bands", band)),
        captions=tuple(top.items("captions", caption)),
        sounds=tuple(top.items("sounds", sound)),
        cards=tuple(top.items("cards", card)),
        blacks=tuple(top.items("blacks", lambda fields: Black(
            *lasting(fields, BLACK_MS, "black_too_short_or_too_long")))),
        rewinds=tuple(top.items("rewinds", rewind)),
        messages=tuple(top.items("messages", message)),
        music=top.one("music", music),
        kept=top.one("kept", kept),
        look=top.choice("look", tuple(looks.LOOKS), "unknown_look", None),
        accent=top.colour("accent"),
    )
    top.done()
    _check_voice(line, faults)
    _check_pictures(line, faults)
    for n, (one, after) in enumerate(pairwise(line.rewinds)):
        if after.first < one.last:
            faults.append(Fault("two_rewinds_at_once", f"rewinds[{n + 1}]"))
    if faults:
        raise TimelineRefused(faults)
    return line


def _frame(ms: float, fps: int) -> int:
    return math.floor(ms * fps / 1000 + 0.5)


def _letters(text: str) -> str:
    """What two spellings of the same words have in common."""
    return "".join(letter for letter in text.casefold() if letter.isalnum())


def _check_voice(line: Timeline, faults: list[Fault]) -> None:
    if not line.voice:
        faults.append(Fault("no_voice", "voice"))
    for n, piece in enumerate(line.voice):
        if piece.until_ms > line.duration_ms + 1000 / line.fps:
            faults.append(Fault("after_the_end_of_the_clip", f"voice[{n}]",
                                f"{piece.until_ms} ms, {line.duration_ms} at most"))
        # Two milliseconds of rounding are nobody's fault.
        if n and piece.at_ms < line.voice[n - 1].until_ms - 2:
            faults.append(Fault("two_voices_at_once", f"voice[{n}]", f"at {piece.at_ms} ms"))


def _check_pictures(line: Timeline, faults: list[Fault]) -> None:
    if not line.pictures:
        faults.append(Fault("no_picture", "pictures"))
        return
    expected = 0
    for n, picture in enumerate(line.pictures):
        if picture.first != expected:
            code = "hole_between_pictures" if picture.first > expected else "two_pictures_at_once"
            faults.append(Fault(code, f"pictures[{n}]",
                                f"starts at frame {picture.first}, expected {expected}"))
        expected = picture.last
    if expected != line.frames:
        faults.append(Fault("the_last_picture_stops_early", f"pictures[{len(line.pictures) - 1}]",
                            f"at frame {expected} of {line.frames}"))
