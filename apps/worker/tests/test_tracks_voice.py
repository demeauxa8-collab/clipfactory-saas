"""A cut of the voice is not heard, and moves nothing but its own edge."""

import math
import random
from array import array
from itertools import pairwise

import pytest

from app.pipeline.tracks.timeline import VoicePiece
from app.pipeline.tracks.voice import RATE, assemble, decibels, power, quietest, room_loop

MARGIN = 120 * RATE // 1000


def stereo(values) -> array:
    out = array("f")
    for value in values:
        out.extend((value, value))
    return out


def level(track: array, start_ms: float, end_ms: float) -> float:
    return decibels(power(track[2 * round(start_ms * RATE / 1000):2 * round(end_ms * RATE / 1000)]))


def hum(start_ms: float, end_ms: float, *, quiet=()) -> array:
    """A steady voice between two instants of the source, margins included, silent in ``quiet``."""
    first = round(start_ms * RATE / 1000) - MARGIN
    last = round(end_ms * RATE / 1000) + MARGIN
    return stereo(
        0.0 if any(a <= n * 1000 / RATE < b for a, b in quiet)
        else 0.3 * math.sin(2 * math.pi * 220 * n / RATE)
        for n in range(first, last))


@pytest.fixture(scope="module")
def room() -> array:
    noise = random.Random(3)
    return stereo(0.002 * (noise.random() - 0.5) for _ in range(RATE // 2))


def test_an_edge_goes_to_the_quiet_spot_nearby_and_the_rest_stays(room):
    # The words around the cut are silent 25 ms after its start and 30 ms before its end.
    piece = VoicePiece(500, 2000, 3000)
    sound = hum(2000, 3000, quiet=((2020, 2035), (2962, 2978)))
    track = assemble([piece], [sound], room, 2 * RATE)
    whole = assemble([piece], [hum(2000, 3000)], room, 2 * RATE)
    # Cut in the first silence, not at the middle of the hum before it.
    assert level(track, 500, 518) < -50 < -20 < level(track, 540, 560)
    assert level(track, 985, 1015) > -20
    assert level(track, 1475, 1500) < -50
    # Nothing in between has moved, not by one sample.
    assert track[2 * 600 * 48:2 * 1400 * 48] == whole[2 * 600 * 48:2 * 1400 * 48]


def test_a_hole_is_filled_with_the_room_and_never_with_nothing(room):
    pieces = [VoicePiece(0, 1000, 1400), VoicePiece(900, 5000, 5500)]
    sounds = [hum(1000, 1400), hum(5000, 5500)]
    track = assemble(pieces, sounds, room, round(1.6 * RATE))
    for start in range(500, 880, 20):
        assert -72 < level(track, start, start + 20) < -55, start
    assert level(track, 1590, 1600) > -72


def test_a_sentence_that_goes_on_is_not_cut(room):
    whole = assemble([VoicePiece(0, 1000, 3000)], [hum(1000, 3000)], room, 2 * RATE)
    halves = assemble(
        [VoicePiece(0, 1000, 1700), VoicePiece(700, 1700, 3000)],
        [hum(1000, 1700), hum(1700, 3000)], room, 2 * RATE)
    assert max(abs(a - b) for a, b in zip(whole, halves, strict=True)) < 1e-6


def test_a_cut_in_the_middle_of_a_vowel_dies_away(room):
    # Nowhere quiet within reach: the voice falls over several hundredths, without a step.
    track = assemble([VoicePiece(0, 1000, 1500)], [hum(1000, 1500)], room, RATE)
    falls = [level(track, start, start + 5) for start in range(500, 640, 10)]
    assert falls[0] > -16 and falls[-1] < -55
    assert all(after < before + 1 for before, after in pairwise(falls[:8]))
    steps = [abs(track[2 * n + 2] - track[2 * n]) for n in range(500 * 48, 650 * 48)]
    assert max(steps) < 1.2 * 0.3 * 2 * math.pi * 220 / RATE


def test_two_microphones_reach_one_level(room):
    pieces = [VoicePiece(0, 1000, 1500), VoicePiece(500, 4000, 4500, gain_db=-6)]
    track = assemble(pieces, [hum(1000, 1500), hum(4000, 4500)], room, RATE)
    assert level(track, 100, 400) - level(track, 650, 950) == pytest.approx(6, abs=0.1)


def test_the_room_has_no_seam(room):
    loop = room_loop(room, 3 * RATE)
    assert len(loop) == 6 * RATE
    assert loop[:len(room)] == room
    assert loop[len(room):len(room) + 2] == room[-2:]      # it turns round on itself
    assert len(room_loop(array("f"), 100)) == 200


def test_the_room_is_looked_for_where_someone_recorded_it():
    noise = random.Random(5)

    def some(seconds, size):
        return [size * (noise.random() - 0.5) for _ in range(round(seconds * 8000))]

    # Digital nothing, then a loud voice, then the room, then the voice again.
    mono = array("f", [0.0] * 8000 + some(1, 0.5) + some(0.8, 0.004) + some(1, 0.5))
    place, seconds = quietest(mono)
    assert 1.99 <= place and place + seconds <= 2.81 and seconds == 0.6
    # People who never stop talking still breathe.
    busy = array("f", (some(0.5, 0.5) + some(0.2, 0.004)) * 4)
    place, seconds = quietest(busy)
    assert seconds == 0.14 and place % 0.7 >= 0.49
    assert quietest(array("f", [0.0] * 16000)) is None
