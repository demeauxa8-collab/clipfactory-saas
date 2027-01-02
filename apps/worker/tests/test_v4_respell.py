"""The words of a finished clip, as its owner reads them, and one of them written otherwise."""

import copy
from itertools import pairwise

import pytest
from test_v4_timeline import CUT, M, built, clip, plain
from tracks_source import clip as drawn

from app.pipeline.tracks import read_timeline
from app.pipeline.v4 import headline, timeline
from app.pipeline.v4.respell import put_right, renamed, respelled, words_of
from app.pipeline.v4.voice import Piece


def said(words):
    return [word["text"] for word in words if word["kind"] == "said"]


def number(words, text, kind="said"):
    return next(n for n, w in enumerate(words) if w["kind"] == kind and w["text"] == text)


def caption(at, until, text, words=None, *, y=1370, size=114, style="word"):
    spoken = {"words": [{"at": a, "text": t} for a, t in words]} if words else {}
    return {"at": at, "until": until, "text": text, "y": y, "size": size, "style": style, **spoken}


def line(*captions, **more):
    return drawn(4000, picture_until(4000), captions=list(captions), **more)


def picture_until(end):
    return {"at": 0, "until": end, "from": 0, "crop": [0.5, 0.5, 1]}


def test_every_word_that_is_heard_is_read_once_and_in_order():
    words = words_of(built(plain()))
    assert " ".join(said(words)) == " ".join(M.word(w.word) for w in CUT.voice.spoken)
    assert [w["text"] for w in words if w["kind"] == "title"] == CUT.strip.split()
    assert words == sorted(words, key=lambda w: (w["kind"] != "title", w["at"]))


def test_a_word_written_on_both_sides_of_a_cut_is_one_word():
    halves = line(
        caption(0, 400, "de Velo", [(0, "de"), (400, "Velo")]),
        caption(400, 800, "de Velo", [(400, "de"), (500, "Velo")], y=960),
        caption(800, 1200, "Velo", [(800, "Velo")], y=960),
    )
    assert said(words_of(halves)) == ["de", "Velo", "Velo"]
    both = respelled(halves, {1: "Vélomiro"})["captions"]
    assert [c["text"] for c in both] == ["de Vélomiro", "de Vélomiro", "Velo"]
    assert [c["at"] for c in both] == [0, 400, 800]


def test_a_sentence_alone_on_the_screen_and_its_captions_are_the_same_words():
    raw = built(plain(cards=[{"from": 19, "to": 23, "on": "face"}]))
    words = words_of(raw)
    assert " ".join(said(words)) == " ".join(M.word(w.word) for w in CUT.voice.spoken)
    third = CUT.voice.spoken[20]
    changed = respelled(raw, {number_of(words, third): "Vélomiro"})
    assert changed["cards"][0]["words"][2]["text"] == "Vélomiro"
    assert sum("Vélomiro" in c["text"] for c in changed["captions"]) == 1
    read_timeline(changed)


def number_of(words, spoken):
    first = next(n for n, w in enumerate(words) if w["kind"] == "said")
    return first + spoken.n - 1


def test_only_the_word_and_the_size_of_its_letters_change():
    raw = built(plain())
    before = copy.deepcopy(raw)
    words = words_of(raw)
    n = number_of(words, CUT.voice.spoken[6])
    changed = respelled(raw, {n: "Établissements-Vélomiro,"})
    assert raw == before
    assert changed.keys() == raw.keys()
    assert {k: v for k, v in changed.items() if k != "captions"} == {
        k: v for k, v in raw.items() if k != "captions"}
    ((old, new),) = [(a, b) for a, b in zip(raw["captions"], changed["captions"], strict=True)
                     if a != b]
    assert {k for k in old if old[k] != new[k]} <= {"text", "words", "size"}
    # the image never writes the comma, the spelt words keep it
    assert "Vélomiro" in new["text"] and "," not in new["text"]
    assert new["words"][-1]["text"].endswith("Vélomiro,")
    assert new["size"] == timeline.sized(new["text"], timeline.CAPTION_SIZE) < old["size"]
    read_timeline(changed)


def test_the_words_beside_a_correction_keep_the_letters_they_had():
    """« Le » opens a sentence: the image writes « le », and still does."""
    raw = line(caption(0, 500, "le velo", [(0, "Le"), (200, "Velo.")]))
    (one,) = respelled(raw, {1: "Vélomiro."})["captions"]
    assert one["text"] == "le Vélomiro"
    assert one["words"] == [{"at": 0, "text": "Le"}, {"at": 200, "text": "Vélomiro."}]


def test_two_words_become_one_and_one_becomes_two():
    raw = line(caption(0, 300, "vélo", [(0, "vélo")]), caption(300, 700, "miro", [(300, "miro")]))
    joined = respelled(raw, {0: "Vélomiro", 1: ""})
    assert [(c["at"], c["until"], c["text"]) for c in joined["captions"]] == [(0, 300, "Vélomiro")]
    parted = respelled(raw, {1: "Miro Sud"})
    assert parted["captions"][1]["text"] == "Miro Sud"
    assert read_timeline(joined).captions and read_timeline(parted).captions


def test_a_removed_word_leaves_the_others_where_they_are():
    raw = line(caption(0, 500, "de velo", [(0, "de"), (200, "velo")]))
    (one,) = respelled(raw, {0: ""})["captions"]
    assert (one["at"], one["text"], one["words"]) == (0, "velo", [{"at": 200, "text": "velo"}])
    assert respelled(raw, {0: "", 1: ""})["captions"] == []


def test_the_text_at_the_top_is_cut_in_lines_again():
    raw = built(plain(), clip(Piece(0, 23), strip="Velo vend\nsa boutique"))
    words = words_of(raw)
    changed = respelled(raw, {number(words, "Velo", "title"): "Les Établissements Vélomiro"})
    (band,) = changed["bands"]
    assert band["text"].split() == "Les Établissements Vélomiro vend sa boutique".split()
    assert band["text"] == headline.lines(" ".join(band["text"].split()))
    titles = {n: "" for n, w in enumerate(words) if w["kind"] == "title"}
    assert respelled(raw, titles)["bands"] == []


def test_a_note_and_a_count_can_be_put_right_too():
    raw = line(
        caption(0, 900, "*le patron de velo*", y=1488, size=90, style="direction"),
        caption(0, 500, "3 velos", y=262, size=170, style="big"),
        caption(500, 900, "3 velos", y=780, size=170, style="big"),
    )
    words = words_of(raw)
    assert [w["text"] for w in words] == ["le", "patron", "de", "velo", "3", "velos"]
    changed = respelled(raw, {3: "Vélomiro", 5: "vélos"})["captions"]
    assert [c["text"] for c in changed] == ["*le patron de Vélomiro*", "3 vélos", "3 vélos"]


@pytest.mark.parametrize("typed", [
    "<b>Vélomiro</b>", r"{\an8}Vélomiro", "🔥 Vélomiro", "x" * 40, "שלום", "&amp;.",
])
def test_whatever_is_typed_is_written_as_letters(typed):
    raw = line(caption(0, 500, "velo", [(0, "velo")]))
    changed = respelled(raw, {0: typed})
    assert changed["captions"][0]["text"] == timeline.bare(typed)
    read_timeline(changed)


def test_a_name_put_right_wherever_it_is_written_is_a_new_name():
    words = [{"kind": "said", "at": n, "text": t} for n, t in enumerate(
        "Chez Velo, on vend. Merci velo ! Un velo miro de plus, un".split())]
    velo = [n for n, w in enumerate(words) if w["text"].lower().startswith("velo")]
    everywhere = {n: "Vélomiro" for n in velo}
    assert renamed(words, {}, everywhere) == {"velo": "Vélomiro"}
    # one of the three was left: nobody knows that it is wrong elsewhere
    assert renamed(words, {}, {velo[0]: "Vélomiro,"}) == {}
    assert renamed(words, {}, {velo[2]: "Vélomiro", velo[2] + 1: ""}) == {"velo miro": "Vélomiro"}
    assert renamed(words, {}, {0: ""}) == {}
    # a question mark alone is no word to look for, and no new name either
    mark = next(n for n, w in enumerate(words) if w["text"] == "!")
    assert renamed(words, {}, {mark: "demain !"}) == renamed(words, {}, {0: "?"}) == {}
    # put right twice: the texts hold the first correction
    assert renamed(words, everywhere, {n: "Vélomiro²" for n in velo}) == {"Vélomiro": "Vélomiro²"}
    assert renamed(words, everywhere, {**everywhere, 0: "Avec"}) == {"chez": "Avec"}


def test_a_new_name_is_put_in_a_text_word_by_word():
    names = {"velo": "Vélomiro", "miro": r"\1"}
    assert put_right("Velo et (velo), les velos | MIRO.", names) == (
        r"Vélomiro et (Vélomiro), les velos | \1.")


def test_two_faces_on_the_screen_add_no_word():
    asked = plain()
    asked["pictures"][2]["with"] = {"show": "R1", "who": "Bastien", "size": "medium"}
    raw = built(asked)
    assert len({c["y"] for c in raw["captions"]}) > 1
    assert len(said(words_of(raw))) == len(CUT.voice.spoken)


def test_words_put_right_one_by_the_other_do_not_pile_up():
    assert put_right("Paul parle à Jean.", {"paul": "Jean", "jean": "Paul"}) == "Jean parle à Paul."
    chain = "je le la de en un et ne".split()
    names = {was: " ".join([new] * 13) for was, new in pairwise(chain)}
    assert put_right("Je dis ce que je veux", names).split().count("le") == 26
    # correction after correction, a text stops growing
    text = "je " * 200
    for was, new in pairwise(chain):
        text = put_right(text, {was: " ".join([new] * 13)})
    assert len(text) <= 20_000
