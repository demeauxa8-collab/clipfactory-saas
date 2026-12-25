"""What happens to the light of a picture, frame by frame, as one colour table per frame.

A grade, a black and white, a red light that turns, a white flash, a fade: each is a function
from a colour to a colour, so all of them go through one FFmpeg filter (``haldclut``) fed with
a small video of tables. Adding a look is writing a function, not another filter graph.
"""

from __future__ import annotations

import math
import sys
from array import array
from collections.abc import Callable, Sequence
from functools import lru_cache

from .timeline import Look

Colour = tuple[float, float, float]

LEVEL = 5                       # 25 steps for each of red, green and blue
SIDE = LEVEL**3                 # pixels of the square picture that holds a table
_STEPS = LEVEL**2

# One white flash, as the best clips of the raw style do it: the light of the picture that
# leaves bursts, one frame is all white, and the next picture comes out of the light.
FLASH_LEAVING = (2.6, 14.0)
FLASH_ENTERING = (math.inf, 14.0, 2.6)

ALARM_HZ = 2.2
_ALARM_LEVELS = 12


def clear(r: float, g: float, b: float) -> Colour:
    """Studio light made for a phone: brighter in the middle, less orange, a soft contrast."""
    r, g, b = 0.985 * r**0.88, g**0.88, 1.05 * b**0.88
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return tuple(  # type: ignore[return-value]
        v + 0.16 * (v - 0.5) * (1 - abs(2 * v - 1))
        for v in (min(1.0, max(0.0, luma + 1.10 * (c - luma))) for c in (r, g, b))
    )


def black_and_white(r: float, g: float, b: float) -> Colour:
    """A red filter in front of the lens: the skin lights up, the blacks stay deep."""
    r, g, b = 0.985 * r**0.88, g**0.88, 1.05 * b**0.88
    grey = 0.5 * r + 0.4 * g + 0.1 * b
    grey = min(1.0, max(0.0, (grey - 0.5) * 1.18 + 0.48))
    return grey, grey, grey


def alarm(strength: float) -> Callable[[float, float, float], Colour]:
    """A red light turning over the picture; ``strength`` from 0 to 1."""
    share = 0.72 * strength

    def turn(r: float, g: float, b: float) -> Colour:
        r, g, b = clear(r, g, b)
        grey = 0.35 * r + 0.5 * g + 0.15 * b
        red = (min(1.0, grey * 1.25 + 0.12), grey * 0.10, grey * 0.12)
        return tuple(c * (1 - share) + d * share  # type: ignore[return-value]
                     for c, d in zip((r, g, b), red, strict=True))

    return turn


@lru_cache(maxsize=256)
def table(look: Look, strength: int, exposure: float, light: float) -> bytes:
    """The table of one frame. ``strength`` counts in twelfths, ``exposure`` multiplies the
    light until it bursts, ``light`` dims it down to 0."""
    paint = {"none": clear, "bw": black_and_white}.get(look) or alarm(strength / _ALARM_LEVELS)
    out = array("H")
    scale = 65535 * light
    for blue in range(_STEPS):
        for green in range(_STEPS):
            for red in range(_STEPS):
                colour = paint(red / (_STEPS - 1), green / (_STEPS - 1), blue / (_STEPS - 1))
                if exposure != 1.0:
                    colour = tuple(1.0 if math.isinf(exposure) else min(1.0, c * exposure)
                                   for c in colour)
                out.extend(round(c * scale) for c in colour)
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


def tables(
    look: Look, *, first: int, frames: int, fps: int, enters: bool, leaves: bool,
    light: Sequence[float],
) -> list[bytes]:
    """One table per frame of a picture. ``enters`` and ``leaves`` say on which side it
    flashes, ``light`` how much of it is left, from 0 (black) to 1."""
    exposures = [1.0] * frames
    if leaves:
        for n, value in enumerate(reversed(FLASH_LEAVING), start=1):
            if n <= frames:
                exposures[-n] = value
    if enters:
        for n, value in enumerate(FLASH_ENTERING[:frames]):
            exposures[n] = value
    out = []
    for n in range(frames):
        turn = 0.5 - 0.5 * math.cos(2 * math.pi * ALARM_HZ * (first + n) / fps)
        strength = round(turn * _ALARM_LEVELS) if look == "alarm" else 0
        out.append(table(look, strength, exposures[n], light[n]))
    return out
