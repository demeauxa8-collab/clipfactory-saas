"""Pictures, texts and sounds of a clip, down to the milliseconds the renderer reads."""

from dataclasses import replace
from itertools import pairwise

import pytest
from v4_story import material

from app.pipeline.v4 import dress as dressing
from app.pipeline.v4 import timeline
from app.pipeline.v4.cut import Cut
from app.pipeline.v4.ideas import Idea
from app.pipeline.v4.material import Face
from app.pipeline.v4.voice import Piece, lay

M = material()
ALL = ((0, 71),)
BEDS = {"calme": "tout va bien"}
CROP = (0.5, 0.45, 1.5)


def clip(*pieces, strip="une boutique vide\net un client"):
    pieces = list(pieces) or [Piece(0, 23), Piece(24, 41, wait=0.6), Piece(48, 59)]
    voice = lay(M, pieces)
    return Cut(Idea(0, "droit", "La boutique", strip, pieces, voice, ALL), pieces, voice, strip)


CUT = clip()


def picture(at, show="live", **more):
    return {"at": str(at), "show": show, "who": "Odile", "size": "medium", "move": "still", **more}


def plain(**more):
    """A dress nothing is wrong with: a new picture every few words."""
    pictures = [
        picture(1),
        picture(7, size="close"),
        picture(13),
        picture(19, size="close"),
        picture(25),
        picture(31, size="close"),
        picture(37),
        picture(43, size="close"),
        picture(49),
    ]
    return {"pictures": pictures, "strip_until": "6", **more}


def dressed(payload, cut=CUT, faces=None):
    return dressing.parse(payload, M, cut, M.faces if faces is None else faces, BEDS)


def built(payload, cut=CUT):
    return timeline.build(
        M,
        cut,
        dressed(payload, cut),
        M.faces,
        {"riser": 1.0},
        {"calme": timeline.Bed("/m/calme.wav", (4.0, 40.0, 80.0))},
    )


def test_the_pictures_cover_the_whole_clip_without_a_hole():
    line = built(plain())
    assert timeline.faults(line) == []
    assert line["pictures"][0]["at"] == 0 and line["pictures"][-1]["until"] == line["duration"]
    assert all(a["until"] == b["at"] for a, b in pairwise(line["pictures"]))


def test_a_face_that_does_not_exist_is_told_to_the_editor():
    found = dressed({"pictures": [picture(1), picture(9, "R9")], "strip_until": "6"})
    assert any("R9 n'existe pas" in p for p in found.problems)
    assert len(found.pictures) == 1


def test_a_picture_that_stays_too_long_is_told_unless_a_card_hides_it():
    long = {"pictures": [picture(1), picture(9), picture(25, size="close")], "strip_until": "6"}
    before = [p for p in dressed(long).problems if "elle tient" in p]
    hidden = {
        **long,
        "cards": [{"from": 13, "to": 17, "on": "black"}, {"from": 19, "to": 23, "on": "black"}],
    }
    after = [p for p in dressed(hidden).problems if "elle tient" in p]
    assert [p[:7] for p in before] == ["Image 2", "Image 3"]
    assert [p[:7] for p in after] == ["Image 3"]


def test_a_mouth_that_speaks_on_another_voice_is_refused():
    found = dressed({"pictures": [picture(1), picture(7, "R3"), picture(13)], "strip_until": "6"})
    assert any("la bouche de R3 parle" in p for p in found.problems)


def test_a_sentence_alone_on_the_screen_waits_for_the_strip_to_leave():
    early = dressed(plain(cards=[{"from": 2, "to": 5, "on": "black"}]))
    assert not early.cards and any("tombe pendant la bande" in p for p in early.problems)
    late = built(plain(cards=[{"from": 19, "to": 23, "on": "face"}]))
    (card,) = late["cards"]
    assert card["on"] == "face" and len(card["words"]) == 5
    assert card["at"] <= card["words"][0]["at"] < card["words"][-1]["at"] < card["until"]


def test_one_caption_at_a_time_in_lowercase():
    words = [c for c in built(plain())["captions"] if c["style"] == "word"]
    assert all(a["until"] <= b["at"] for a, b in pairwise(words))
    assert all(c["text"] == c["text"].lower() and "." not in c["text"] for c in words)


def test_the_strip_and_the_counter_never_share_a_place():
    counted = [{"at": "1", "text": "3 erreurs"}, {"at": "19", "text": "2 erreurs"}]
    line = built(plain(counter=counted))
    big = [c for c in line["captions"] if c["style"] == "big"]
    assert [c["text"] for c in big] == ["3 erreurs", "2 erreurs"]
    assert big[0]["until"] == big[1]["at"] and big[1]["until"] == line["duration"]
    assert line["bands"][0]["y"] - big[0]["y"] > 120


def test_only_music_that_exists_is_laid_and_it_stops_where_asked():
    line = built(plain(music={"bed": "calme", "stop": "25"}))
    stop = CUT.voice.spoken[24].at
    assert line["music"] == {
        "file": "/m/calme.wav",
        "gain_db": timeline.MUSIC_DB,
        "duck_db": timeline.MUSIC_DUCK_DB,
        "from": timeline.ms(40.0 - stop),  # its best moment falls on the word it stops at
        "cut": timeline.ms(stop),
    }
    assert built(plain(music={"bed": "tube de l'été", "stop": None}))["music"] is None
    assert built(plain())["music"] is None


def test_a_telephone_is_heard_on_its_words_only():
    line = built(plain(phone=[{"from": 25, "to": 30}]))
    phoned = [v for v in line["voice"] if v.get("tone") == "phone"]
    assert phoned and phoned[0]["at"] == timeline.ms(CUT.voice.spoken[24].at)
    assert sum(v["to"] - v["from"] for v in line["voice"]) == pytest.approx(
        sum(v["to"] - v["from"] for v in built(plain())["voice"]), abs=5
    )


def test_a_view_is_mirrored_only_when_asked_and_when_nothing_is_written_in_it():
    asked = plain()
    asked["pictures"][1]["mirror"] = True
    assert not any("mirror" in p for p in built(asked)["pictures"])  # nobody has looked
    assert "mirror" not in dressing.system_prompt(mirrors=M.mirrors)
    for writing, turned in ((True, False), (False, True)):
        m = material()
        m.shots[:] = [replace(shot, writing=writing) for shot in m.shots]
        assert m.mirrors is turned
        assert any(p.view.mirror for p in dressing.parse(asked, m, CUT, m.faces).pictures) is turned
    assert '"mirror":bool' in dressing.system_prompt(mirrors=True)
    assert not any("mirror" in p for p in built(plain())["pictures"])


def test_two_clips_of_a_batch_never_stop_the_thumb_with_the_same_face():
    m = material()
    m.faces[:] = [
        *(Face(f"S{n}", "Bastien", n * 5.0, n * 5.0 + 2, "rit", CROP, stop=4) for n in range(5)),
        *(Face(f"C{n}", "Bastien", n * 5.0 + 3, n * 5.0 + 4, "écoute", CROP) for n in range(4)),
    ]
    hands = dressing.deal(m, {"a": ((0, 20),), "b": ((40, 60),)})
    strong = {name: {f.id for f in hand if f.stop} for name, hand in hands.items()}
    assert strong["a"] & strong["b"] == set()
    assert strong["a"] | strong["b"] == {f"S{n}" for n in range(5)}
    assert hands["a"][0].id == "S0"  # among equals, the nearest to its words
    assert {f.id for f in hands["a"]} >= {f"C{n}" for n in range(4)}


def test_without_an_editor_the_pictures_still_change_and_cover_the_clip():
    shown = dressing.plain(M, CUT.voice)
    line = timeline.build(M, CUT, shown, M.faces, {})
    assert timeline.faults(line) == []
    assert max(p.seconds for p in shown.pictures) <= dressing.PLAIN_SECONDS[1] + 1
    assert all(a.view != b.view for a, b in pairwise(shown.pictures))


def test_a_face_is_never_brought_so_close_that_it_blurs():
    assert timeline._closer(1.3, 1.25) == pytest.approx(1.625)
    assert timeline._closer(2.0, 1.25) == timeline.SHARPEST
    assert timeline._closer(2.6, 1.1) == 2.6  # the map asked for it: it looked


def test_two_faces_share_the_screen_and_the_strip_goes_between_them():
    asked = plain()
    asked["pictures"][0]["with"] = {"show": "R1", "who": "Bastien", "size": "medium"}
    line = built(asked)
    assert [v["share"] for v in line["pictures"][0]["stack"]] == [0.5, 0.5]
    assert line["bands"][0]["y"] == timeline.STACK_STRIP_Y


def test_eyes_stay_under_the_strip():
    crop = (0.5, 0.45, 1.5)
    x, y, zoom = timeline.lowered(crop, 0.30)
    height = crop[1] + (0.30 - 0.5) / crop[2]  # of the eyes, in the source
    assert (height - y) * zoom + 0.5 == pytest.approx(timeline.TITLED_EYES, abs=1e-6)
    assert y - 0.5 / zoom >= -1e-6 and x == 0.5
    assert timeline.lowered(crop, 0.5) == crop


def test_an_impossible_description_is_named():
    line = built(plain())
    line["pictures"][1]["at"] += 40
    line["voice"][0]["to"] = line["voice"][0]["from"]
    assert any("hole" in f for f in timeline.faults(line))
    assert "empty voice" in timeline.faults(line)


def test_a_stretch_where_nothing_happens_is_told_and_a_zoom_out_fills_it():
    still = [p for p in dressed(plain()).problems if "il ne se passe rien" in p]
    assert len(still) == 9  # nine pictures of three seconds, and not one gesture
    moved = plain()
    moved["pictures"] = [{**p, "move": "pull"} for p in moved["pictures"]]
    assert dressed(moved).problems == []


def test_a_zoom_out_ends_where_a_zoom_in_starts():
    def zooms(move):
        pictures = plain()["pictures"]
        line = built({**plain(), "pictures": [picture(1, move=move), *pictures[1:]]})
        first = line["pictures"][0]
        return first["crop"][2], first["zoom_to"]

    (start, end), (back, home) = zooms("push"), zooms("pull")
    assert end > 1 > home
    assert back == pytest.approx(start * end, rel=0.01)
    assert back * home == pytest.approx(start, rel=0.01)


def test_the_tape_runs_back_in_the_silence_after_the_opening():
    cut = clip(Piece(24, 35, wait=0.6), Piece(0, 17))
    line = built(plain(rewind="S1"), cut)
    (silence,) = cut.voice.silences
    assert line["rewinds"] == [
        {"at": timeline.ms(silence.at), "until": timeline.ms(silence.until), "to": 0}
    ]
    nowhere = dressed(plain(rewind="S4"), cut)
    assert nowhere.rewind is None and any("retour en arrière" in p for p in nowhere.problems)
