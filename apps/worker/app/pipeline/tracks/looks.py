"""How a clip is dressed: a table, one row per look.

A look decides how everything is written on a clip, and nothing else. The cut, the faces, the
voice and the sounds are the same under every one of them: a clip changes its look without being
edited again, and a person chooses by looking at their own clip.

Each takes one colour from the campaign, whatever it is: ``palette`` brings it to where it can be
read. A look has its own colour for a campaign that gives none.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from .lettering import BLACK, UNDER, WHITE, YELLOW, Colour, Face, Shadow

INK: Colour = (17, 17, 19)

# A colour, or a part of the palette of the campaign.
Paint = Colour | Literal["light", "box", "on_box"]
# As in a book, or without the full stops and the commas.
Spelling = Literal["full", "bare"]
# How a text lands: its letters settle from smaller or from larger, or its marker is drawn.
Arrival = Literal["pop", "slam", "stroke"]


@dataclass(frozen=True)
class Strip:
    """A band behind a text, from one edge of the screen to the other, in pixels."""

    colour: Paint
    pad: int                  # over the first row and under the last
    shade: int = 255          # 255: nothing is seen through it
    tall: int = 0             # at least so tall, whatever is written on it


@dataclass(frozen=True)
class Plate:
    """A box behind letters, in shares of their size."""

    colour: Paint
    side: float               # past the letters, on the left and on the right
    above: float              # over the line and under it
    round: float
    lean: float = 0.0         # how far its top is to the right, in shares of its height
    lifts: float = 0.0        # how dark the shadow it throws is


@dataclass(frozen=True)
class Writing:
    """One way to write. Lengths are shares of the size of the letters, unless they say pixels."""

    face: Face
    size: int | None = None   # in pixels, the largest allowed. None: what the timeline asks for
    spelling: Spelling | None = None    # None: character for character what the timeline says
    colour: Paint = WHITE
    shadow: Shadow | None = UNDER
    leading: float = 1.16
    tracking: float = 0.0
    rows: int = 2             # for one line of the timeline, at most
    squeeze: float = 1.0      # how much too long a row may be, and get smaller rather than break
    left: int | None = None   # in pixels, where rows start. None: around the middle of the screen
    strip: Strip | None = None
    plate: Plate | None = None
    marker: Plate | None = None    # behind the last word said that means something
    arrives: Arrival | None = None


@dataclass(frozen=True)
class Look:
    accent: Colour
    title: Writing            # the text at the top of the clip
    caption: Writing          # what is said
    hit: Writing              # the word that hits
    count: Writing            # what the clip counts, over the face
    note: Writing             # what is between two stars
    card: Writing             # a sentence alone on the screen
    seam: Strip | None = None    # under what has none, where one picture ends on another
    together: int = 0         # about how many words are read at once. 0: as the timeline says


# Without a look a clip is written as its timeline says, sizes and places included.
AS_WRITTEN = Look(
    accent=YELLOW,
    title=Writing("plain", shadow=None, leading=1.28, squeeze=1.25,
                  strip=Strip(BLACK, pad=18, shade=160)),
    caption=Writing("bold", squeeze=1.3),
    hit=Writing("bold", squeeze=1.3, arrives="pop"),
    count=Writing("bold", squeeze=1.3, arrives="pop"),
    note=Writing("bold", colour="light", squeeze=1.3),
    card=Writing("bold", 190, leading=1.06, tracking=-0.02, rows=7, left=110),
)

# White letters on a cream jumper, a white wall or the sky: 4.5 to 1 at least, where the shadow
# of the raw style gives 2.
_DEEPER = Shadow(halo=0.75, halo_blur=0.08)
_TAPE = Strip(BLACK, pad=14, shade=210)

_LABEL = Writing("bold", 80, "bare", INK, shadow=None, leading=1.40,
                 plate=Plate(WHITE, side=0.42, above=0.20, round=0.30, lifts=0.30))
_ON_ACCENT = replace(_LABEL, colour="on_box",
                     plate=Plate("box", side=0.42, above=0.20, round=0.30, lifts=0.30))

_MARKER = Plate("light", side=0.09, above=0.08, round=0.06, lean=0.06)
_PAPER = Writing("paper", 72, "full", INK, shadow=None, leading=1.26,
                 strip=Strip(WHITE, pad=22, tall=226), marker=_MARKER)

LOOKS: dict[str, Look] = {
    # Filmed and written on a phone. For whoever posts every day.
    "brut": Look(
        accent=YELLOW,
        title=Writing("plain", 68, "full", shadow=None, leading=1.26, rows=3, squeeze=1.1,
                      strip=replace(_TAPE, pad=22)),
        caption=Writing("bold", 84, "bare", shadow=_DEEPER, squeeze=1.1),
        hit=Writing("bold", 150, "bare", shadow=_DEEPER, squeeze=1.3, arrives="pop"),
        count=Writing("bold", 150, "bare", shadow=_DEEPER, squeeze=1.3, arrives="pop"),
        note=Writing("plain", 68, "full", colour="light", shadow=None, leading=1.26, rows=1,
                     strip=_TAPE),
        card=Writing("bold", 200, "bare", leading=1.06, tracking=-0.02, rows=7, squeeze=2,
                     left=110),
        seam=replace(_TAPE, tall=226),
        together=2,
    ),
    # Labels: white for what is said, in the colour for what matters. For two people who answer
    # each other, and for what makes people laugh.
    "etiquettes": Look(
        accent=(255, 92, 53),
        title=replace(_ON_ACCENT, size=66, spelling="full", rows=3, squeeze=1.1),
        caption=replace(_LABEL, squeeze=1.1, arrives="pop"),
        hit=replace(_ON_ACCENT, size=116, arrives="slam"),
        count=replace(_ON_ACCENT, size=116, arrives="slam"),
        note=replace(_LABEL, size=66, spelling="full", rows=1),
        card=replace(_ON_ACCENT, size=124, rows=7, squeeze=2),
        together=4,
    ),
    # Paper across the screen, and a marker that follows the voice. For whoever explains.
    "surligne": Look(
        accent=(255, 226, 60),
        title=replace(_PAPER, size=66, rows=3, squeeze=1.1, strip=Strip(WHITE, pad=20)),
        caption=replace(_PAPER, squeeze=1.05),
        hit=replace(_PAPER, size=120, spelling="bare", marker=None, plate=_MARKER,
                    arrives="stroke"),
        count=replace(_PAPER, size=120, strip=None, marker=None, plate=_MARKER, arrives="stroke"),
        note=replace(_PAPER, size=66, rows=1, strip=Strip(WHITE, pad=18), marker=None),
        card=replace(_PAPER, size=116, leading=1.24, rows=7, squeeze=2,
                     strip=Strip(WHITE, pad=40)),
        seam=Strip(WHITE, pad=18),
        together=9,
    ),
}
# For a clip whose owner chose none. The renderer never takes it by itself: the editor writes it in
# its timelines (v4/timeline.py).
DEFAULT = "brut"


# --- the colour of the campaign -------------------------------------------------------


@dataclass(frozen=True)
class Palette:
    """One colour, everywhere a look needs it."""

    light: Colour             # read on black, and ink is read on it
    box: Colour               # a box takes any colour as it is
    on_box: Colour            # black or white, whichever reads best on it

    def __call__(self, paint: Paint) -> Colour:
        return getattr(self, paint) if isinstance(paint, str) else paint


def contrast(one: Colour, other: Colour) -> float:
    """From 1 to 21, as the accessibility rules count it."""
    light, dark = sorted((_luminance(one), _luminance(other)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _luminance(colour: Colour) -> float:
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
               for v in (c / 255 for c in colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


# What the rules ask of a small text. Ours is large, and seen for a second.
_READS = 7.0


def palette(colour: Colour) -> Palette:
    """The same hue, lighter where it has to be: navy written on a night scene cannot be read."""
    shades = (tuple(round(c + (255 - c) * step / 100) for c in colour) for step in range(101))
    light = next(shade for shade in shades if contrast(shade, INK) >= _READS)
    return Palette(light, colour, max((BLACK, WHITE), key=lambda ink: contrast(ink, colour)))
