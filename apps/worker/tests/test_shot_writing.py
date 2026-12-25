"""What is written in the picture, and whether it belongs to the scene
(pipeline/shot_writing.py). Readings and faces are made by hand: no Mac, no video."""

import random

import pytest

from app.pipeline import shot_writing
from app.pipeline.face_map import Face
from app.pipeline.shot_cameras import Sitter, View
from app.pipeline.shot_writing import LAID, SCENE, WORN, read_writing, words_of

WIDE = 16 / 9


def face(x, *, y=0.2, height=0.3):
    width = height / WIDE
    return Face(x - width / 2, y, width, height)


def view(start, end, camera=0, people=((0, 0.5),), sway=0.0):
    """One shot, in seconds. ``people``: the seat of each one and where they sit."""
    sitters = [
        Sitter([(ms, face(x + sway * ((ms // 1000) % 5 - 2)))
                for ms in range(int(start * 1000), int(end * 1000), 500)], seat)
        for seat, x in people
    ]
    return View(start * 1000, end * 1000, sitters=sitters, camera=camera)


def line(text, left, top, wide, tall=0.08, confidence=1.0):
    return {"string": text, "box": [left, top, wide, tall], "confidence": confidence}


def read(views, pictures):
    """``pictures``: seconds -> the lines read then."""
    rows = [(at * 1000, words_of(lines, WIDE)) for at, lines in sorted(pictures.items())]
    return read_writing(views, rows, lambda sitter: sitter.seat)


def jumper(ms, sway=0.03):
    """The name on a jumper, which sways with the person who wears it."""
    return line("Marque", 0.45 + sway * (ms % 5 - 2), 0.75, 0.12)


def test_a_question_laid_over_the_picture_is_there_for_a_moment():
    shot = view(0, 60)
    pictures = {at: [] for at in range(0, 60, 2)}
    pictures[20] = pictures[22] = [
        line("Et si c'était", 0.2, 0.40, 0.5), line("à refaire ?", 0.25, 0.50, 0.4)]
    (writing,) = read([shot], pictures)[0]
    assert (writing.kind, writing.text) == (LAID, "Et si c'était à refaire ?")
    # From the last picture without it to the next one.
    assert (writing.start, writing.end) == (18_000, 24_000)
    assert writing.box == pytest.approx((0.2, 0.40, 0.7, 0.58))


def test_the_name_on_a_jumper_is_worn_in_front_of_every_camera():
    near, far, other = view(0, 60, sway=0.03), view(60, 70, 1, ((0, 0.8), (1, 0.2))), view(
        70, 80, 2, ((1, 0.5),))
    pictures = {at: [jumper(at)] for at in range(0, 60, 2)}
    pictures |= {at: [] for at in range(60, 80, 2)}  # too small to be read from far away
    found = read([near, far, other], pictures)
    assert [w.kind for w in found[0]] == [WORN]
    assert found[0][0].start == 0 and found[0][0].end == 60_000
    ((chest,), nothing) = found[1], found[2]
    assert chest.kind == WORN and chest.box[0] < 0.8 < chest.box[2] and chest.box[1] > 0.5
    assert nothing == []


def test_a_poster_stays_where_it_is_and_nobody_wears_it():
    shots = [view(0, 30, sway=0.03), view(30, 40, 1), view(40, 70, sway=0.03)]
    poster = [line("RADIO", 0.42, 0.72, 0.12)]
    pictures = {at: [] if 30 <= at < 40 else poster for at in range(0, 70, 2)}
    found = read(shots, pictures)
    assert [w.kind for w in found[0]] == [SCENE]
    assert found[1] == []


def test_letters_mixed_up_or_hidden_are_still_the_same_name():
    pictures = {at: [jumper(at)] for at in range(0, 60, 2)}
    pictures[10] = [line("Manque", 0.45, 0.75, 0.12)]
    pictures[12] = [line("rque", 0.49, 0.75, 0.08)]  # a hand is over the rest
    pictures[14] = [line("Mz", 0.45, 0.75, 0.05)]
    (writing,) = read([view(0, 60, sway=0.03)], pictures)[0]
    assert (writing.kind, writing.text) == (WORN, "Marque")


def test_subtitles_change_all_the_time_and_are_not_the_decor():
    said = ["on y va", "tout de suite", "sans attendre", "personne", "quelque part", "demain"]
    pictures = {at * 2: [line(text, 0.3, 0.85, 0.3)] for at, text in enumerate(said * 3)}
    found = read([view(0, 36)], pictures)[0]
    assert {writing.kind for writing in found} == {LAID}


def test_captions_cost_the_same_after_hours_of_them(monkeypatch):
    """Each of them is new. The poster behind them, which is not always read the same way, stays
    one poster."""
    draw, compared, like = random.Random(5), [], shot_writing._Spelling.like
    monkeypatch.setattr(shot_writing, "_LATELY", 30)
    monkeypatch.setattr(shot_writing._Spelling, "like",
                        lambda *asked: compared.append(asked) or like(*asked))
    pictures = {at: [
        line("EXPOSITION" if at % 10 else f"EXPO{at // 10}TION", 0.1, 0.1, 0.3),
        line("".join(draw.choices("abcdefghijklmnop", k=14)), 0.3, 0.8, 0.4),
    ] for at in range(0, 1200, 2)}
    found = read([view(0, 1200)], pictures)[0]
    assert [w.text for w in found if w.kind == SCENE] == ["EXPOSITION"]
    assert len(found) > 500 and len(compared) <= 30 * 720


def test_noise_is_not_writing():
    shot = view(0, 60)
    pictures = {at: [] for at in range(0, 60, 2)}
    pictures[4] = [line("1159", 0.26, 0.4, 0.05, 0.3)]  # the mouldings of a door
    pictures[6] = [line("l", 0.2, 0.2, 0.05)]
    pictures[8] = [line("petit", 0.2, 0.2, 0.03, 0.01)]
    pictures[10] = [line("peut-être", 0.2, 0.2, 0.2, confidence=0.1)]
    assert read([shot], pictures)[0] == []


def test_a_shot_nobody_read_says_nothing():
    found = read([view(0, 10), view(10, 20)], {5: []})
    assert found == {0: []}


def test_a_book_on_the_table_is_not_a_title():
    book = [line("ART", 0.40, 0.955, 0.05, 0.03)]
    pictures = {at: book if at == 20 else [] for at in range(0, 60, 2)}
    (writing,) = read([view(0, 60)], pictures)[0]
    assert writing.kind == SCENE


def test_two_questions_that_look_alike_keep_their_own_words():
    asked = ["Comment tu fais pour investir ?", "Comment tu fais pour dormir ?"]
    shots = [view(0, 30), view(30, 60), view(60, 90)]
    pictures = {at: [] for at in range(0, 90, 2)}
    pictures[10] = [line(asked[0], 0.2, 0.45, 0.6)]
    pictures[70] = [line(asked[1], 0.2, 0.45, 0.6)]
    found = read(shots, pictures)
    assert [w.text for w in found[0]] == asked[:1] and [w.text for w in found[2]] == asked[1:]
    assert found[1] == []
