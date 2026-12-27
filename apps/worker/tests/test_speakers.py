"""Who speaks when several faces share the picture (pipeline/speakers.py).

People here are numbers: mouths that move or not, and voices that are two points in
space with noise around them. Nobody's face or voice is needed.
"""

import random

import pytest

from app.pipeline.speakers import Look, Person, Shot, Speech, Voice, who_speaks

STEP = 1000 / 6
VOICE_STEP = 100.0
LEFT, RIGHT = (1.0, -0.5, 0.3, 0.0), (-1.0, 0.5, 0.2, 0.0)


def talks(*spans):
    return lambda ms: any(start <= ms < end for start, end in spans)


def person(start, end, x, speaks, *, side=0, prominence=0.1, quiet=0.001, loud=0.03,
           stir=None, seen=lambda ms: True):
    """A face whose lips open and close when ``speaks(ms)``."""
    looks = []
    for index in range(int((end - start) / STEP) + 1):
        ms = start + index * STEP
        moves = loud if speaks(ms) else quiet
        if seen(ms):
            looks.append(Look(ms, 0.05 + moves * (index % 2), stir(ms) if stir else (2.0, 2.0)))
    return Person(tuple(looks), 100.0, x, side, prominence)


def voices(start, end, speaker, *, noise=1.0, seed=1):
    """Sound where ``speaker(ms)`` gives the voice that is heard."""
    rng = random.Random(seed)
    rows = [
        (0.0, *(value + rng.gauss(0, noise) for value in speaker(start + (i + 0.5) * VOICE_STEP)))
        for i in range(int((end - start) / VOICE_STEP))
    ]
    return Voice(start, VOICE_STEP, tuple(rows))


def always_speaking(start, end):
    """Words of 200 ms without a pause."""
    return Speech((ms, ms + 200) for ms in range(int(start), int(end), 200))


def held(turns, ms):
    return [who for since, who in turns if since <= ms][-1]


def test_the_crop_goes_from_one_speaker_to_the_other():
    left = person(0, 12_000, 0.3, talks((0, 6000)))
    right = person(0, 12_000, 0.7, talks((6000, 12_000)))
    (turns,) = who_speaks([Shot(0, 12_000, (left, right))], always_speaking(0, 12_000))
    assert [who for _, who in turns] == [0, 1]
    assert turns[0][0] == 0
    assert turns[1][0] == pytest.approx(6000, abs=400)


def test_a_turn_waits_for_the_pause_next_to_it():
    left = person(0, 12_000, 0.3, talks((0, 6000)))
    right = person(0, 12_000, 0.7, talks((6000, 12_000)))
    words = [(ms, ms + 200) for ms in range(0, 12_000, 200) if not 5800 <= ms < 6200]
    (turns,) = who_speaks([Shot(0, 12_000, (left, right))], Speech(words))
    assert [who for _, who in turns] == [0, 1]
    assert turns[1][0] == 6200  # the first word after the only silence


def test_a_yes_from_the_other_does_not_move_the_crop():
    left = person(0, 12_000, 0.3, talks((0, 5700), (6300, 12_000)))
    right = person(0, 12_000, 0.7, talks((5700, 6300)))
    (turns,) = who_speaks([Shot(0, 12_000, (left, right))], always_speaking(0, 12_000))
    assert turns == [(0, 0)]


def test_a_mouth_that_moves_without_a_word_is_not_speech():
    left = person(0, 9000, 0.3, talks(), prominence=0.12)
    right = person(0, 9000, 0.7, talks((0, 9000)), prominence=0.10)  # chewing
    (turns,) = who_speaks([Shot(0, 9000, (left, right))], Speech([(20_000, 21_000)]))
    assert turns == [(0, 0)]


def test_lips_seen_from_the_side_are_told_by_the_pixels_of_the_mouth():
    # The same noise on both pairs of lips; one mouth changes more than the face above it.
    left = person(0, 9000, 0.3, talks((0, 9000)), stir=lambda ms: (2.0, 2.0))
    right = person(0, 9000, 0.7, talks((0, 9000)), stir=lambda ms: (5.0, 2.0))
    (turns,) = who_speaks([Shot(0, 9000, (left, right))], always_speaking(0, 9000))
    assert turns == [(0, 1)]


def test_somebody_who_leaves_is_not_waited_for():
    left = person(0, 12_000, 0.3, talks((0, 4000)), prominence=0.2, seen=lambda ms: ms < 5000)
    right = person(0, 12_000, 0.7, talks())
    (turns,) = who_speaks([Shot(0, 12_000, (left, right))], always_speaking(0, 12_000))
    assert held(turns, 3000) == 0
    assert held(turns, 9000) == 1
    # But a face that is only missed for a second is still there.
    missed = person(0, 12_000, 0.3, talks((0, 12_000)), seen=lambda ms: not 5000 < ms < 6200)
    (turns,) = who_speaks([Shot(0, 12_000, (missed, right))], always_speaking(0, 12_000))
    assert turns == [(0, 0)]


# --- the voice ------------------------------------------------------------------

# An interview: a close-up of each, then a wide shot where no mouth can be read.
WIDE = (40_000, 64_000)
SECOND_HALF = talks((52_000, 64_000))


def interview(first=LEFT, second=RIGHT, *, laughs=lambda ms: False):
    """The left one speaks in the first half of the wide shot, the right one in the other."""
    shots = [
        Shot(0, 20_000, (person(0, 20_000, 0.4, talks((0, 20_000)), side=1),)),
        Shot(20_000, 40_000, (person(20_000, 40_000, 0.6, talks((20_000, 40_000)), side=-1),)),
        Shot(*WIDE, (person(*WIDE, 0.3, laughs), person(*WIDE, 0.7, talks()))),
    ]

    def speaker(ms):
        if ms < 40_000:
            return first if ms < 20_000 else second
        return RIGHT if SECOND_HALF(ms) else LEFT

    return shots, always_speaking(0, 64_000), [voices(0, 64_000, speaker)]


def test_close_ups_teach_the_voices_that_tell_the_wide_shot():
    shots, speech, sound = interview()
    turns = who_speaks(shots, speech, sound)
    assert turns[:2] == [[(0, 0)], [(20_000, 0)]]
    assert [who for _, who in turns[2]] == [0, 1]
    assert turns[2][1][0] == pytest.approx(52_000, abs=700)
    # The mouths of the wide shot say nothing: without the sound nobody moves the crop.
    assert len(who_speaks(shots, speech)[2]) == 1


def test_the_one_who_laughs_is_not_the_one_who_speaks():
    shots, speech, sound = interview(laughs=talks((54_000, 60_000)))
    assert held(who_speaks(shots, speech, sound)[2], 57_000) == 1
    assert held(who_speaks(shots, speech)[2], 57_000) == 0  # what the lips alone would say


def test_a_voice_that_nobody_owns_is_ignored():
    # The same narrator over every close-up: nothing tells the left one from the right one.
    shots, speech, sound = interview(first=LEFT, second=LEFT)
    assert who_speaks(shots, speech, sound) == who_speaks(shots, speech)


def test_a_shot_alone_is_not_told_by_its_own_mistakes():
    # Too short to teach anything but itself.
    shot = Shot(0, 6000, (person(0, 6000, 0.3, talks((0, 6000))), person(0, 6000, 0.7, talks())))
    sound = [voices(0, 6000, lambda ms: RIGHT)]
    assert who_speaks([shot], always_speaking(0, 6000), sound) == [[(0, 0)]]


def test_one_face_or_none_needs_no_decision():
    alone = Shot(0, 5000, (person(0, 5000, 0.5, talks()),))
    assert who_speaks([alone, Shot(5000, 6000, ())], Speech([])) == [[(0, 0)], []]
