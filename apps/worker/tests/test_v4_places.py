"""The places of an episode worth writing: what the scout names and what the judge sorted."""

from v4_story import material

from app.pipeline.v4 import passages, scout
from app.pipeline.v4.scout import Moment

M = material()  # twelve sentences, about three seconds each


def scene(first, last, force=8):
    return {"from": f"U{first + 1:04d}", "to": f"U{last + 1:04d}", "scene": "s", "force": force}


def test_two_seconds_or_five_minutes_are_not_a_scene():
    long = material([f"Phrase numéro {n} de cet épisode." for n in range(80)])
    assert [m.last for m in scout.parse({"moments": [scene(0, 0), scene(0, 3)]}, M)] == [3]
    assert scout.parse({"moments": [scene(0, 79)]}, long) == []


def test_the_scout_keeps_a_quarter_of_the_places_for_scenes_the_judge_did_not_put_on_top():
    sorted_ = [passages.Passage(f"P{n}", n, n, "p") for n in range(8)]
    strength = {p.id: -float(n) for n, p in enumerate(sorted_)}
    scenes = [
        Moment(n, at, at, at, at, "s", "", "", "histoire", force=9 - n)
        for n, at in enumerate((8, 9, 10, 11))
    ]
    places = passages.gather(M, sorted_, strength, scenes, wanted=8)
    assert [place.first for place in places] == [0, 1, 2, 3, 4, 5, 8, 9]
    assert [place.rank for place in places] == list(range(8))
    alone = passages.gather(M, sorted_, strength, [], wanted=8)
    assert [place.first for place in alone] == list(range(8))


def test_a_passage_given_twice_is_sorted_once():
    """A model that repeats itself to the end of its answer has the judge paid for every copy."""
    rows = [{"from": "U0001", "to": "U0004", "what": "w"}] * 40
    rows.append({"from": "U0005", "to": "U0008", "what": "w"})
    assert [(p.id, p.first, p.last) for p in passages.parse({"passages": rows}, M)] == [
        ("P01", 0, 3),
        ("P02", 4, 7),
    ]

