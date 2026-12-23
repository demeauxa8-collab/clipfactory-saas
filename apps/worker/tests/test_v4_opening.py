"""The first seconds of a clip: something strong at once, the answer near the end. No model call."""

from v4_story import material

from app.pipeline.v4 import cut as cutting
from app.pipeline.v4 import ideas, opening
from app.pipeline.v4.voice import Piece, lay

M = material()
ALL = ((0, 71),)
LOST = (18, 23)  # "On a perdu dix mille euros"
RUIN = (12, 17)  # "Le premier mois fut une catastrophe"
ORDER = (30, 35)  # "Il a commandé deux cents boîtes": why one stayed
MARKS = opening.Marks(ORDER, (LOST, RUIN))
STRIP = "ils ouvrent une boutique seuls\nun client revient les voir"


def story(*pieces, strip=STRIP):
    pieces = [Piece(*p) for p in pieces] or [Piece(0, 35)]
    return ideas.Idea(0, "droit", "La boutique", strip, pieces, lay(M, pieces), ALL)


def span(pair):
    return {"from": pair[0], "to": pair[1]}


def answer(*openings, best=0, strongest=(LOST, RUIN), end=ORDER):
    return {
        "answer": span(end),
        "strongest": [span(s) for s in strongest],
        "openings": [
            {"kind": f"début {k}", "voice": [span(p) for p in voice], "strip": STRIP, "asks": "?"}
            for k, voice in enumerate(openings)
        ],
        "best": best,
    }


def test_a_clip_that_opens_on_its_strongest_sentence_and_ends_on_the_answer_is_fine():
    assert opening.faults(story(LOST, (0, 11), (24, 35)), MARKS, M) == []


def test_a_strong_sentence_that_comes_after_the_thumb_is_told():
    (why,) = opening.faults(story((0, 35)), MARKS, M)
    assert "n'arrive qu'à 6.0 s" in why


def test_an_answer_too_early_or_a_long_tail_empties_the_rest():
    early = opening.faults(story(LOST, (24, 35), (0, 17), (36, 47)), MARKS, M)
    assert any("deuxième moitié" in why for why in early)
    assert any("après la réponse" in why for why in early)
    assert opening.faults(story(LOST, (0, 11), (24, 41)), MARKS, M) == []  # three seconds after it


def test_the_top_text_may_not_give_the_answer_away():
    told = "ils ouvrent une boutique seuls\nun client a commandé des boîtes"
    (why,) = opening.faults(story(LOST, (0, 11), (24, 35), strip=told), MARKS, M)
    assert "boîtes" in why and "commandé" in why
    # a word the strong sentences already say is not a secret any more
    known = opening.Marks((24, 35), ((24, 29),))
    open_secret = story(LOST, (0, 11), (24, 35), strip="un client est revenu les voir")
    assert opening.faults(open_secret, known, M)[1:] == []
    assert "texte du haut" not in "".join(opening.faults(open_secret, known, M))


def test_only_openings_nothing_is_wrong_with_are_kept_the_favourite_first():
    late, good, other = [(0, 35)], [LOST, (0, 11), (24, 35)], [RUIN, LOST, (0, 11), (24, 35)]
    marks, kept, refused = opening.parse(answer(late, good, other, best=2), M, story())
    assert marks == MARKS
    assert [k.kind for k in kept] == ["début 2", "début 1"]
    assert len(refused) == 1 and refused[0].startswith("Début 1 (début 0)")


def test_an_answer_without_its_marks_cannot_be_checked():
    for broken in ({}, "rien", answer([LOST], strongest=()), answer([LOST], end=(90, 95))):
        marks, kept, refused = opening.parse(broken, M, story())
        assert marks is None and kept == [] and refused


def test_the_answer_itself_is_never_one_of_the_strong_things_to_show_first():
    marks, _, _ = opening.parse(answer([LOST], strongest=(ORDER, LOST)), M, story())
    assert marks.strongest == (LOST,)


def test_a_sentence_the_cut_left_out_is_not_heard():
    voice = story((0, 17), (24, 35)).voice
    assert opening.said_at(voice, LOST) is None
    assert opening.said_at(voice, RUIN) == voice.spoken[12].at


def test_the_prompt_holds_the_same_numbers_as_the_code():
    prompt = opening.system_prompt("fr")
    assert "{" not in prompt.split("Réponds avec un seul objet JSON")[0]
    assert "de 2 à 6,5 secondes" in prompt and f"Écris {opening.COUNT} débuts" in prompt
    assert ideas.strip_rules() in prompt


def test_the_voice_cutter_may_mend_an_edge_but_not_explain_the_story():
    told = story(LOST, (0, 11), (30, 35))
    voice = [span(LOST), span((0, 11)), span((24, 35))]
    mended, why = cutting.parse({"voice": voice, "strip": STRIP}, M, told)
    assert mended and not why
    voice[-1] = span((24, 47))
    explained, why = cutting.parse({"voice": voice, "strip": STRIP}, M, told)
    assert explained is None and "on n'explique pas" in why


def test_two_versions_of_a_story_never_begin_with_the_same_words():
    clips = {
        "a": story(LOST, (0, 11), (24, 35)),
        "b": story(LOST, (0, 17), (24, 35)),  # the same first sentence: nothing to choose
        "c": story(RUIN, (0, 11), (24, 35)),
    }
    strength = {"a": 0.9, "b": 0.8, "c": -0.4}
    assert opening.versions(clips, strength) == ["a", "c"]
    assert opening.versions({"a": clips["a"], "b": clips["b"]}, strength) == ["a"]
