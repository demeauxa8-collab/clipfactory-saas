"""A model may answer anything. One odd value costs that value, never the episode."""

import copy

import pytest
from v4_story import material

from app.pipeline.v4 import (
    campaign,
    cut,
    dress,
    duel,
    headline,
    ideas,
    music,
    opening,
    passages,
    scout,
    straight,
    timeline,
)
from app.pipeline.v4.scout import Moment
from app.pipeline.v4.voice import MAX_WAIT, Piece, lay, pieces_from

M = material()
ALL = ((0, 71),)
PLACE = Moment(0, 0, 11, 0, 11, "x", "", "", "histoire", 8)
PIECES = [Piece(18, 23), Piece(0, 11, wait=0.6), Piece(24, 35)]
IDEA = ideas.Idea(0, "droit", "t", PIECES, lay(M, PIECES), ALL)
CUT = cut.Cut(IDEA, PIECES, IDEA.voice, strip="a\nb")
CLIPS = [headline.Clip("a", "On a perdu notre boutique en deux ans.", "deux ans", "Odile")]
TEXTS = {"a": ["Leur boutique a failli couler", "Odile garde la boutique"]}
BEATS = {"dur": music.Beat("dur", "/m/dur.mp3", "ose", 140.0, (16.0,))}
PAGE = campaign.Page(title="Odile raconte sa boutique")

ODD = [
    None, True, False, 0, 1, -1, 3.7, float("nan"), float("inf"), -float("inf"), 10**400, "", " ",
    "²", "E²", "①", "٣", "1", "S1", "S1 +\u00a00,8", "12+\u202f0.5", "9" * 5000, "U" + "9" * 5000,
    "E" + "9" * 5000, [], {}, ["dur"], [[1, 2]], [[1, 2, None]], {"a": 1}, {"from": 1},
    "\ud83d", "\x00", "a\nb", "日本語", "{\\an8}", "%s", "x" * 3000, [None], [[]], {"²": "x"},
    {"9" * 5000: "x"},
]  # fmt: skip


def span(first, last, **more):
    return {"from": first, "to": last, **more}


def dressed(payload):
    shown = dress.parse(payload, M, CUT, M.faces, stars=["Bastien"])
    if shown:
        beat = music.under(CUT, opening.Marks((30, 35), ((18, 23),)), BEATS["dur"])
        timeline.faults(timeline.build(M, CUT, shown, M.faces, beat))


ANSWERS = {
    "campaign": (
        lambda p: campaign.parse(p, page=PAGE, m=M, given={}, links=["https://exemple.test/a"]),
        {"people": [{"name": "Odile", "role": "guest", "voice": "Odile", "known_for": "k",
                     "facts": [{"says": "Elle tient une boutique.", "source": "video"}]}],
         "stars": ["Odile"], "audience": "a",
         "works": [{"says": "w", "source": "https://exemple.test/a"}],
         "words": ["w"], "avoid": ["a"]},
    ),
    "scout": (
        lambda p: (scout.parse(p, M), scout.who_speaks(p, M)),
        {"moments": [{"from": "U0001", "to": "U0004", "more": [{"from": "U0007", "to": "U0008"}],
                      "first": "U0001", "last": "U0004", "scene": "s", "missing": "m", "stop": "s",
                      "send": "s", "form": "histoire", "force": 8, "doubt": ""}],
         "who": [{"from": "U0001", "to": "U0002"}]},
    ),
    "split": (
        lambda p: passages.parse(p, M),
        {"passages": [{"from": "U0001", "to": "U0004", "what": "w"}]},
    ),
    "duel": (
        lambda p: duel.parse(p, [("a", "b"), ("c", "d")]),
        {"pairs": [{"n": n, "won": "A", "sure": 3, "why": "x"} for n in (1, 2)]},
    ),
    "plain": (
        lambda p: straight.parse(p, M, [(PLACE, ALL)]),
        {"cuts": [{"place": "E1", "title": "t", "keep": [span(0, 41)], "sent": "s"}]},
    ),
    "ideas": (
        lambda p: ideas.parse(p, M, ALL, 0),
        {"ideas": [{"form": "f", "title": "t", "voice": [span(0, 41, wait=0.5, breathe=False)],
                    "first_second": "a", "beats": ["b"], "last_second": "c", "sent": "d",
                    "leaves_if": "e"}],
         "best": 0},
    ),
    "opening": (
        lambda p: opening.parse(p, M, IDEA),
        {"answer": span(30, 35), "strongest": [span(18, 23, why="w")],
         "openings": [{"kind": "k", "voice": [span(18, 23, wait=0.4), span(0, 11), span(24, 35)],
                       "asks": "q", "first_second": "f", "last_second": "l"}],
         "best": 0},
    ),
    "cut": (
        lambda p: cut.parse(p, M, IDEA),
        {"voice": [span(18, 23), span(0, 11, wait=0.6, breathe=True), span(24, 35)],
         "spelling": {"4": "Boutique"}, "reads": "", "answer": "a"},
    ),
    "check": (cut.refusal, {"true": True, "clear": True, "joins": False, "problem": "p"}),
    "title": (
        lambda p: (headline.parse(p, CLIPS), headline.refusals(p, CLIPS)),
        {"clips": [{"id": "a", "concret": ["c"],
                    "textes": [{"facon": "f", "texte": "Leur boutique a failli couler"}]}]},
    ),
    "pick": (
        lambda p: headline.pick_parse(p, TEXTS, seed=7),
        {"clips": [{"id": "a", "faux": ["a"], "machine": ["b"], "ordre": ["b", "a"],
                    "pourquoi": "p"}]},
    ),
    "music": (
        lambda p: music.parse(p, [music.Clip("a", "h", "r")], BEATS),
        {"clips": [{"id": "a", "beat": "dur", "why": "w"}]},
    ),
    "dress": (
        dressed,
        {"pictures": [
            {"at": "1", "show": "live", "who": "Odile", "size": "medium", "move": "push",
             "look": "none", "enter": "cut", "freeze": False, "mirror": True, "why": "w",
             "with": {"show": "R1", "who": "Bastien", "size": "medium"}},
            {"at": "7", "show": "R2", "size": "close", "move": "still"},
            {"at": "13", "show": "live", "size": "close", "move": "pull"}],
         "strip_until": "6", "cards": [span(19, 23, on="black")],
         "rewind": "S1",
         "notes": [{"at": "8", "until": "10", "text": "aïe"}], "big": [12],
         "counter": [{"at": "3", "text": "1"}], "sounds": [{"at": "9", "kind": "pop"}],
         "phone": [span(4, 6)]},
    ),
}  # fmt: skip


def places(value, at=()):
    """Every place of an answer where a model can write something else."""
    yield at
    rows = value.items() if isinstance(value, dict) else ()
    for key, item in enumerate(value) if isinstance(value, list) else rows:
        yield from places(item, (*at, key))


def changed(value, at, new):
    if not at:
        return new
    out = copy.deepcopy(value)
    spot = out
    for key in at[:-1]:
        spot = spot[key]
    spot[at[-1]] = new
    return out


@pytest.mark.parametrize("step", ANSWERS)
def test_one_odd_value_never_breaks_the_reading_of_an_answer(step):
    read, answer = ANSWERS[step]
    read(answer)
    for at in list(places(answer)):
        for odd in ODD:
            try:
                read(changed(answer, at, odd))
            except Exception as exc:
                pytest.fail(f"{type(exc).__name__} on {odd!r:.40} at {at}: {exc!s:.80}")


def test_two_notes_are_never_written_on_each_other():
    def written(*notes):
        rows = [{"at": at, "until": until, "text": text} for at, until, text in notes]
        payload = ANSWERS["dress"][1] | {"notes": rows}
        return [note.text for note in dress.parse(payload, M, CUT, M.faces).notes]

    assert written(("8", "10", "aïe"), ("9", "11", "outch")) == ["*aïe*"]
    assert written(("9", "11", "outch"), ("8", "10", "aïe")) == ["*outch*"]
    assert written(("8", "10", "aïe"), ("20", "22", "outch")) == ["*aïe*", "*outch*"]


@pytest.mark.parametrize("odd", ["6 +\u00a00,5", "6 +\u202f0,5", " 6+0.5 ", "6 + 0,5"])
def test_a_place_reads_the_same_however_its_spaces_are_typed(odd):
    voice = CUT.voice
    assert voice.position(odd) == pytest.approx(voice.position("6") + 0.5)


@pytest.mark.parametrize("odd", [float("nan"), True, "0,5", [1], -2, None])
def test_a_silence_that_is_not_a_number_of_seconds_is_no_silence(odd):
    assert pieces_from([span(0, 5, wait=odd)], ALL)[0].wait == 0.0


@pytest.mark.parametrize("long", [30, float("inf"), 10**400])
def test_a_silence_is_never_longer_than_allowed(long):
    assert pieces_from([span(0, 5, wait=long)], ALL)[0].wait == MAX_WAIT
