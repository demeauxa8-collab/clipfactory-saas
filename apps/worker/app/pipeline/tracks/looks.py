"""How a clip is dressed: a table, one row per look.

A look decides everything that is written on a clip and nothing else. The cut, the faces, the
voice and the sounds are the same under every one of them, so a clip changes its look without
being edited again, and a person chooses by looking at their own clip.

A look is for somebody, and it is a layout before it is a face: two looks that a passer-by takes
for one another are one look too many.

Each takes one colour from the campaign, whatever it is: ``palette`` brings it to where it can be
read. A look has its own colour for a campaign that gives none.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .lettering import BLACK, UNDER, WHITE, YELLOW, Colour, Face, Shadow

# The colour of the campaign as letters, as a box, and the letters written on that box.
Paint = Colour | Literal["accent", "box", "on_box"]
Case = Literal["spelled", "lower", "upper"]
Arrival = Literal["pop", "slam"]

INK: Colour = (17, 17, 19)
# Higher than this, a text is over the face: where a timeline writes what the clip counts.
OVERHEAD = 640

# Letters that stand on their own outline need no halo.
HARD = Shadow(shift=0.05, blur=0.02, strength=0.9, halo=0.0)


@dataclass(frozen=True)
class Plate:
    """A box behind letters, in shares of their size."""

    colour: Paint = "box"
    side: float = 0.42        # room to the left and to the right
    above: float = 0.20       # room over the capitals and under the line
    round: float = 0.30
    lean: float = 0.0         # how far it leans, in shares of its height
    lifts: float = 0.0        # how dark the shadow it throws is


@dataclass(frozen=True)
class Strip:
    """A band behind a text, ``pad`` pixels taller than it on each side, from one edge of the
    screen to the other or as a card between two margins."""

    pad: int
    shade: int = 255          # 0: nothing, 255: nothing is seen through it
    colour: Paint = BLACK
    rows: int = 0             # as tall as so many rows, at least
    margins: tuple[int, int] = (0, 0)
    round: int = 0


@dataclass(frozen=True)
class Mark:
    """What one word has and the others do not."""

    colour: Paint
    plate: Plate | None = None
    grows: float = 0.0        # how much larger it is


@dataclass(frozen=True)
class Writing:
    """One way to write. Lengths are shares of the size of the letters."""

    face: Face
    size: int | None = None   # in pixels, the largest allowed. None: what the timeline asks for
    colour: Paint = WHITE
    case: Case | None = None  # None: character for character what the timeline says
    stops: bool = True        # full stops and commas at the end of a word
    tracking: float = 0.0
    spacing: float = 0.0      # more room between two words
    leading: float = 1.16
    rows: int = 2             # for one line of the timeline, at most
    squeeze: float = 1.3      # how much too long a row may be to get smaller. Longer, it breaks
    justified: bool = False   # each row as wide as the block, as on a poster
    left: int | None = None   # where rows start. None: around the middle of the screen
    outline: float = 0.0
    shadow: Shadow | None = UNDER
    plate: Plate | None = None
    strip: Strip | None = None
    arrives: Arrival | None = None
    waiting: float = 1.0      # how much is seen of a word the voice has not reached
    said: Mark | None = None  # the word the voice is on
    hits: Mark | None = None  # the word that hits, among the others. None: it stands alone
    counts: Mark | None = None    # the word that counts in the sentence


@dataclass(frozen=True)
class Places:
    """Where things are written, on every clip of a campaign."""

    title: int                # its top
    captions: int             # their middle
    note: int                 # its middle


@dataclass(frozen=True)
class Bars:
    """Black above and below the picture for the whole clip, to write on."""

    lid: int                  # the upper one goes down to here
    foot: int                 # the lower one starts there
    seam: int                 # between two faces there is only one, this tall
    pad: int                  # under what is written on one, which makes room for it


@dataclass(frozen=True)
class Look:
    name: str                 # what the person who chooses reads
    good_for: str             # who would choose it, and for which clip
    accent: Colour
    title: Writing            # the text at the top of the clip
    captions: Writing
    big: Writing              # the word that hits, and what the clip counts
    note: Writing             # what is between two stars
    card: Writing             # a sentence alone on the screen
    places: Places | None     # None: where the timeline says
    # Words on the screen together, at most. 1: a strong word, and the small ones that lead to
    # it. None: as the timeline has them.
    together: int | None = None
    bars: Bars | None = None


# Without a look a timeline is drawn as it is written, sizes and places included.
AS_WRITTEN = Look(
    "", "", accent=YELLOW,
    title=Writing("plain", leading=1.28, squeeze=1.25, shadow=None, strip=Strip(18, 160)),
    captions=Writing("bold"),
    big=Writing("bold", arrives="pop"),
    note=Writing("bold", colour="accent"),
    card=Writing("bold", 190, leading=1.06, tracking=-0.02, rows=7, squeeze=1.0, left=110),
    places=None,
)

_MARKER = Mark("on_box", Plate(side=0.14, above=0.10, round=0.06, lean=0.08))

LOOKS: dict[str, Look] = {
    "brut": Look(
        "Brut",
        "Pour qui poste tous les jours : le clip a l’air fait au téléphone, pas en agence.",
        accent=YELLOW,
        title=Writing("plain", 68, case="spelled", leading=1.26, squeeze=1.1, shadow=None,
                      strip=Strip(22, 170)),
        captions=Writing("bold", 84, case="lower", stops=False),
        big=Writing("bold", 150, case="lower", stops=False, arrives="pop"),
        note=Writing("bold", 66, colour="accent", case="spelled", rows=1),
        card=Writing("bold", 200, case="lower", stops=False, leading=1.06, tracking=-0.02,
                     rows=7, squeeze=1.0, left=110),
        places=Places(title=250, captions=1370, note=1488),
    ),
    "choc": Look(
        "Choc",
        "Pour l’entrepreneur ou le coach : un chiffre, une vérité qui dérange, une leçon d’argent.",
        accent=(255, 214, 10),
        title=Writing("heavy", 72, colour="on_box", case="upper", shadow=None, leading=1.24,
                      rows=3, squeeze=1.1, plate=Plate(side=0.32, above=0.17, round=0.10)),
        captions=Writing("heavy", 112, case="upper", stops=False, tracking=-0.01, spacing=0.12,
                         leading=1.04, squeeze=1.0, outline=0.10, shadow=HARD, arrives="pop",
                         said=Mark("accent", grows=0.08)),
        big=Writing("heavy", 168, colour="accent", case="upper", stops=False, tracking=-0.02,
                    spacing=0.10, leading=1.0, squeeze=1.0, outline=0.08, shadow=HARD,
                    arrives="slam"),
        note=Writing("heavy", 54, colour="accent", case="spelled", rows=1, outline=0.13,
                     shadow=HARD),
        card=Writing("heavy", 220, case="upper", stops=False, tracking=-0.02, spacing=0.10,
                     leading=1.0, rows=7, squeeze=1.0, outline=0.07, shadow=HARD,
                     counts=Mark("accent")),
        places=Places(title=250, captions=1352, note=1494),
        together=3,
    ),
    "etiquettes": Look(
        "Étiquettes",
        "Pour le duo ou l’humoriste : une question, une réponse, une réaction qui fait rire.",
        accent=(255, 92, 53),
        title=Writing("bold", 66, colour=INK, case="spelled", rows=3, squeeze=1.1, shadow=None,
                      leading=1.40, plate=Plate(WHITE, lifts=0.30)),
        captions=Writing("bold", 84, colour=INK, case="spelled", stops=False, shadow=None,
                         leading=1.40, plate=Plate(WHITE, lifts=0.30), arrives="pop"),
        big=Writing("bold", 116, colour="on_box", case="spelled", stops=False, shadow=None,
                    leading=1.36, plate=Plate(lifts=0.30, side=0.36, above=0.17), arrives="slam"),
        note=Writing("bold", 52, colour="on_box", case="spelled", rows=1, shadow=None,
                     plate=Plate(lifts=0.30)),
        card=Writing("bold", 150, colour=INK, case="spelled", stops=False, shadow=None,
                     tracking=-0.02, leading=1.30, rows=7, squeeze=1.0,
                     plate=Plate(WHITE, side=0.28, above=0.15, round=0.20)),
        places=Places(title=258, captions=1352, note=1492),
        together=3,
    ),
    "cinema": Look(
        "Cinéma",
        "Pour qui raconte sa vie : un témoignage, un drame, un aveu qu’on écoute jusqu’au bout.",
        accent=(236, 205, 134),
        title=Writing("serif", 66, case="spelled", rows=3, leading=1.20, squeeze=1.1,
                      counts=Mark("accent")),
        captions=Writing("serif", 66, case="spelled", leading=1.18, squeeze=1.0,
                         hits=Mark("accent")),
        big=Writing("serif", 100, colour="accent", case="spelled", leading=1.1),
        note=Writing("serif", 58, colour="accent", case="spelled", rows=1),
        card=Writing("serif", 190, case="spelled", tracking=-0.01, leading=1.08, rows=7,
                     squeeze=1.0),
        places=Places(title=272, captions=1456, note=306),
        together=12, bars=Bars(lid=160, foot=1360, seam=112, pad=16),
    ),
    "karaoke": Look(
        "Karaoké",
        "Pour le podcast qu’on écoute autant qu’on le regarde : une idée longue, une confidence.",
        accent=(20, 92, 66),
        title=Writing("lyric", 70, colour="on_box", case="spelled", tracking=-0.02, leading=1.14,
                      rows=3, squeeze=1.1, left=100, shadow=None,
                      strip=Strip(34, colour="box", margins=(56, 56), round=40)),
        captions=Writing("lyric", 84, colour="on_box", case="spelled", tracking=-0.02,
                         leading=1.14, squeeze=1.0, left=100, shadow=None, waiting=0.45,
                         hits=Mark("on_box"),
                         strip=Strip(36, colour="box", rows=2, margins=(56, 148), round=40)),
        big=Writing("lyric", 150, colour="on_box", case="spelled", tracking=-0.03, leading=1.10,
                    left=100, shadow=None,
                    strip=Strip(20, colour="box", margins=(56, 148), round=40)),
        note=Writing("lyric", 58, colour="on_box", case="spelled", rows=1, left=100, shadow=None,
                     plate=Plate(side=0.42, above=0.30, round=0.42)),
        card=Writing("lyric", 190, case="spelled", tracking=-0.035, leading=1.04, rows=7,
                     squeeze=1.0, left=100, counts=Mark("accent")),
        places=Places(title=250, captions=1364, note=310),
        together=9,
    ),
    "affiche": Look(
        "Affiche",
        "Pour le sportif ou l’artiste : un moment fort, très court, un mot énorme à la fois.",
        accent=(255, 66, 40),
        title=Writing("poster", 170, case="upper", rows=3, leading=0.94, squeeze=1.0,
                      justified=True, outline=0.035, shadow=HARD, counts=Mark("accent")),
        captions=Writing("poster", 260, case="upper", stops=False, rows=2, leading=0.92,
                         squeeze=1.0, justified=True, outline=0.03, shadow=HARD, arrives="pop"),
        big=Writing("poster", 330, colour="accent", case="upper", stops=False, leading=0.92,
                    squeeze=1.0, justified=True, outline=0.03, shadow=HARD, arrives="slam"),
        note=Writing("poster", 66, colour="accent", case="spelled", rows=1, outline=0.08,
                     shadow=HARD),
        card=Writing("poster", 420, case="upper", stops=False, rows=7, leading=0.92, squeeze=1.0,
                     justified=True, outline=0.02, shadow=HARD, counts=Mark("accent")),
        places=Places(title=256, captions=1372, note=330),
        together=1,
    ),
    "surligne": Look(
        "Surligné",
        "Pour qui explique : un conseil, une méthode, une marque qui apprend quelque chose.",
        accent=(255, 226, 60),
        title=Writing("paper", 66, colour=INK, case="spelled", rows=3, leading=1.30, squeeze=1.1,
                      shadow=None, strip=Strip(26, colour=WHITE), counts=_MARKER),
        captions=Writing("paper", 72, colour=INK, case="spelled", leading=1.30, squeeze=1.0,
                         shadow=None, strip=Strip(28, colour=WHITE, rows=2), said=_MARKER,
                         hits=_MARKER),
        big=Writing("paper", 120, colour="on_box", case="spelled", shadow=None,
                    plate=Plate(side=0.22, above=0.06, round=0.05, lean=0.10)),
        note=Writing("paper", 58, colour=INK, case="spelled", rows=1, shadow=None,
                     strip=Strip(18, colour=WHITE)),
        card=Writing("paper", 160, case="spelled", tracking=-0.02, leading=1.16, rows=7,
                     squeeze=1.0, counts=_MARKER),
        places=Places(title=256, captions=1378, note=310),
        together=9,
    ),
}


# --- the colour of the campaign ---------------------------------------------------


@dataclass(frozen=True)
class Palette:
    """One colour, in the three places a look needs it."""

    accent: Colour            # letters, over a picture nobody has seen yet
    box: Colour               # a box takes any colour as it is
    on_box: Colour            # black or white, whichever reads best on it

    def __call__(self, paint: Paint) -> Colour:
        return getattr(self, paint) if isinstance(paint, str) else paint


def luminance(colour: Colour) -> float:
    """Relative luminance, as the accessibility rules count it."""
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
               for v in (c / 255 for c in colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(one: Colour, other: Colour) -> float:
    light, dark = sorted((luminance(one), luminance(other)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


# Letters in the accent stand on black, their outline or their shadow.
_READS = 7.0


def palette(colour: Colour) -> Palette:
    """The same hue, lighter if it has to be: navy written on a night scene cannot be read."""
    light = colour
    for step in range(101):
        light = tuple(round(c + (255 - c) * step / 100) for c in colour)  # type: ignore[assignment]
        if contrast(light, BLACK) >= _READS:
            break
    return Palette(light, colour, max((INK, WHITE), key=lambda ink: contrast(ink, colour)))
