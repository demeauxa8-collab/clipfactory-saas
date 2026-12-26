"""The one typeface of everything written on a clip, and how wide it runs.

Avenir Next Condensed Heavy ships with macOS, where every clip is rendered, and
libass finds it by that name. Condensed and heavy: at the same width, its letters
are a fifth taller than Helvetica Bold's, which is what a phone at arm's length
needs. The styles used to name Inter, which was installed nowhere: libass drew
Helvetica in its place, larger than the layout had computed.

Widths were read from the font file, in ems of the ASS font size (ASS counts
ascent + descent, not the em square). The layout never opens the font itself.
"""

from __future__ import annotations

FONT_NAME = "Avenir Next Condensed Heavy"
# The family name already carries the weight: asking for bold on top would have
# libass smear a fake one.
FONT_BOLD = 0

_BY_WIDTH = {
    0.07: "\u202f",
    0.15: " \u00a0",
    0.18: "\u2019\u2018",
    0.19: "'-",
    0.20: "|",
    0.22: "(),.[]`ij{}îïíì·",
    0.23: "/:;\\l°",
    0.24: "IfÎÏÍ",
    0.26: "!t\u2013\u00a1",
    0.28: "crç",
    0.31: '"',
    0.32: "sz“”",
    0.33: "F",
    0.34: "#?ELTÉÈÊË«»—¿",
    0.35: "S",
    0.36: "JZaeàâäáãåéèêë",
    0.37: "*_",
    0.38: "vx",
    0.39: "CYoyôöóòõÿÇŸ",
    0.40: "k",
    0.41: "$0123456789Pbdgpq€£ß",
    0.42: "BGhnuùûüúñ",
    0.43: "R",
    0.44: "AUVXÀÂÄÁÃÅÙÛÜÚ",
    0.45: "D",
    0.46: "HKNÑ",
    0.47: "@OÔÖÓÕ",
    0.48: "&Q",
    0.49: "+<=>~",
    0.52: "^",
    0.53: "æ",
    0.55: "w",
    0.56: "%Œ",
    0.57: "œÆ",
    0.59: "M",
    0.61: "m",
    0.62: "W",
    0.66: "…",
}
_WIDTHS = {char: width for width, chars in _BY_WIDTH.items() for char in chars}
_UNKNOWN_WIDTH = 0.62  # a character we never measured counts as a wide one


def text_width(line: str) -> float:
    """Advance width of a line, in ems of the ASS font size."""
    return sum(_WIDTHS.get(char, _UNKNOWN_WIDTH) for char in line)
