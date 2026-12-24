"""Whose voice is heard (pipeline/shot_voices.py), on voices and lips drawn at random: two
people who never sound quite the same twice, and a camera that does not always show them."""

import random
from dataclasses import replace

import pytest

from app.pipeline.face_map import Face
from app.pipeline.shot_voices import (
    STEP_MS,
    Heard,
    Mouths,
    owners,
    told_apart,
    who_speaks,
)

LOUD, QUIET = 10.0, 0.0
VOICES = ((1.0, -0.5, 0.3, 0.0), (-0.2, 0.7, -0.6, 0.5))


class Talk:
    """A conversation: who speaks at every step, and who is in the picture."""

    def __init__(self, turns, *, seed=1, apart=1.0):
        draw = random.Random(seed)
        self.said = [who for who, steps in turns for _ in range(steps)]
        self.rows = []
        for who in self.said:
            if who is None:
                self.rows.append([QUIET, *(draw.gauss(0, 0.3) for _ in VOICES[0])])
            else:
                self.rows.append([LOUD, *(
                    apart * value + draw.gauss(0, 0.9) for value in VOICES[who])])
        self.heard = Heard([(0.0, self.rows)])
        self.draw = draw

    def faces(self, who, first, last, *, height=0.3, step=1):
        """The face of ``who`` between two steps: the lips move while they speak."""
        out = []
        for index in range(first, last, step):
            speaks = self.said[index] == who
            wide = self.draw.uniform(0.02, 0.12) if speaks else 0.02
            out.append(((index + 0.5) * STEP_MS, Face(0.4, 0.2, 0.17, height, mouth=wide)))
        return out

    def right(self, turns):
        """Share of the spoken steps given to the one who speaks."""
        named = {}
        for start, end, who in turns:
            for index in range(round(start / STEP_MS), round(end / STEP_MS)):
                named[index] = who
        spoken = [index for index, who in enumerate(self.said) if who is not None]
        return sum(named.get(index) == self.said[index] for index in spoken) / len(spoken)


def interview(minutes, *, seed=1):
    """Long answers, short questions, a breath in between."""
    draw, turns, steps = random.Random(seed), [], 0
    while steps < minutes * 600:
        for who, length in ((1, draw.randint(15, 60)), (0, draw.randint(80, 300))):
            turns += [(who, length), (None, 5)]
            steps += length + 5
    return turns


def test_the_voice_answers_when_the_lips_do_not_show():
    talk = Talk(interview(12))
    mouths, size = Mouths(talk.heard), len(talk.said)
    # The camera shows whoever it likes, one at a time, and nobody a third of the time.
    for first in range(0, size - 50, 150):
        if (first // 150) % 3 < 2:
            who = (first // 150) % 3
            mouths.add(who, talk.faces(who, first, first + 150), 720)
    turns, doubts = who_speaks(talk.heard, mouths, 2)
    assert talk.right(turns) > 0.97
    assert sum(end - start for start, end in doubts) < 0.05 * size * STEP_MS


def test_a_voice_that_sounds_like_both_is_a_doubt():
    talk = Talk([(0, 300), (None, 5), (1, 120), (None, 5)] * 8)
    for index in range(150, 185):  # three seconds under the music of the show
        talk.rows[index] = [LOUD, *((a + b) / 2 for a, b in zip(*VOICES, strict=True))]
    talk.heard = Heard([(0.0, talk.rows)])
    mouths = Mouths(talk.heard)
    for first in range(200, len(talk.said) - 100, 200):
        who = (first // 200) % 2
        mouths.add(who, talk.faces(who, first, first + 100), 720)
    _, doubts = who_speaks(talk.heard, mouths, 2)
    assert any(start < 17_000 < end for start, end in doubts)
    assert not any(start < 12_000 < end for start, end in doubts)


def test_a_laugh_over_somebody_does_not_take_their_turn():
    talk = Talk([(0, 300), (None, 5), (1, 60), (None, 5)] * 8)
    # The other one laughs for half a second in the middle of an answer.
    for index in range(150, 155):
        talk.rows[index] = [LOUD, *VOICES[1]]
    talk.heard = Heard([(0.0, talk.rows)])
    mouths = Mouths(talk.heard)
    for first in range(0, len(talk.said) - 100, 200):
        who = (first // 200) % 2
        mouths.add(who, talk.faces(who, first, first + 100), 720)
    turns, _ = who_speaks(talk.heard, mouths, 2)
    inside = [who for start, end, who in turns if start < 15_500 and end > 15_000]
    assert inside == [0]


def test_a_voice_that_nobody_seen_has_is_nobody():
    talk = Talk([(0, 400), (None, 5), (1, 200), (None, 5)] * 8)
    mouths = Mouths(talk.heard)
    # Only the first person is ever filmed, silent while somebody else speaks.
    mouths.add(0, talk.faces(0, 0, len(talk.said)), 720)
    turns, _ = who_speaks(talk.heard, mouths, 1)
    assert {who for _, _, who in turns} == {0, -1}
    said = [0 if who == 0 else -1 for who in talk.said if who is not None]
    named = {round(start / STEP_MS) + k: who for start, end, who in turns
             for k in range(round((end - start) / STEP_MS))}
    spoken = [index for index, who in enumerate(talk.said) if who is not None]
    right = sum(named.get(index) == who for index, who in zip(spoken, said, strict=True))
    assert right / len(spoken) > 0.95


def test_two_people_whose_lips_cannot_be_read_have_no_voice():
    talk = Talk([(0, 200), (None, 5), (1, 200), (None, 5)] * 3)
    masked = [(ms, replace(face, mouth=None)) for ms, face in talk.faces(0, 0, len(talk.said))]
    mouths = Mouths(talk.heard)
    mouths.add(0, masked, 720)
    mouths.add(1, masked, 720)
    turns, doubts = who_speaks(talk.heard, mouths, 2)
    assert {who for _, _, who in turns} == {-1}
    assert sum(b - a for a, b in doubts) >= 0.95 * sum(b - a for a, b, _ in turns)
    # Somebody who is alone in the video keeps their voice: there is nobody to mistake them for.
    alone = Mouths(talk.heard)
    alone.add(0, masked, 720)
    assert {who for _, _, who in who_speaks(talk.heard, alone, 1)[0]} == {0}


def test_the_same_voice_twice_is_not_two_people():
    talk = Talk([(0, 6000), (1, 6000)])
    one, again = range(0, 6000, 2), range(1, 6000, 2)
    other = range(6000, 12_000)
    assert told_apart(talk.heard, one, again) == pytest.approx(0.5, abs=0.06)
    assert told_apart(talk.heard, one, other) > 0.8
    assert told_apart(talk.heard, range(50), other) is None


def test_the_labels_of_a_diarization_find_their_owner():
    talk = Talk([(0, 100), (None, 5), (1, 100), (None, 5)] * 4)
    mouths = Mouths(talk.heard)
    mouths.add(0, talk.faces(0, 0, 300), 720)
    mouths.add(1, talk.faces(1, 300, len(talk.said)), 720)
    rows, at = [], 0
    for who, steps in [(0, 100), (None, 5), (1, 100), (None, 5)] * 4:
        if who is not None:
            rows.append((at * STEP_MS, (at + steps) * STEP_MS, "AB"[who]))
        at += steps
    assert owners(rows, talk.heard, mouths, 2) == {"A": 0, "B": 1}


def test_a_source_without_a_sound_has_no_turns():
    heard = Heard([])
    assert who_speaks(heard, Mouths(heard), 2) == ([], [])
