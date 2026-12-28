"""Pictures, texts and sounds of a clip, down to the milliseconds the renderer reads."""

from dataclasses import replace
from itertools import pairwise

import pytest
from v4_story import CROP, material

from app.pipeline.tracks import looks, read_timeline
from app.pipeline.v4 import dress as dressing
from app.pipeline.v4 import timeline
from app.pipeline.v4.cut import Cut
from app.pipeline.v4.ideas import Idea
from app.pipeline.v4.material import FRAME, SHARPEST, SIZES, Face, Row, Seen, frame, shot_from
from app.pipeline.v4.timeline import WHOLE
from app.pipeline.v4.voice import Piece, lay

M = material()
ALL = ((0, 71),)


def clip(*pieces, strip="Ils vendent leur boutique"):
    pieces = list(pieces) or [Piece(0, 23), Piece(24, 41, wait=0.6), Piece(48, 59)]
    voice = lay(M, pieces)
    return Cut(Idea(0, "droit", "La boutique", pieces, voice, ALL), pieces, voice, strip=strip)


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
    return dressing.parse(payload, M, cut, M.faces if faces is None else faces)


def built(payload, cut=CUT, music=None):
    return timeline.build(M, cut, dressed(payload, cut), M.faces, music)


def test_the_pictures_cover_the_whole_clip_without_a_hole():
    line = built(plain())
    assert timeline.faults(line) == []
    assert line["pictures"][0]["at"] == 0 and line["pictures"][-1]["until"] == line["duration"]
    assert all(a["until"] == b["at"] for a, b in pairwise(line["pictures"]))


@pytest.mark.parametrize("chosen", [None, *looks.LOOKS])
def test_a_clip_is_written_in_the_look_its_owner_chose_or_in_the_default_one(chosen):
    line = timeline.build(M, CUT, dressed(plain()), M.faces, None, chosen)
    assert read_timeline(line).look == (chosen or looks.DEFAULT)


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


END = len(CUT.voice.spoken)


@pytest.mark.parametrize(("first", "last"), [(19, 23), (20, 24), (END - 3, END)])
def test_a_card_and_the_cut_next_to_it_are_one(first, last):
    """One frame between the two, and the new picture flashes before the sentence or after it."""
    line = built(plain(cards=[{"from": first, "to": last, "on": "face"}]))
    (card,) = line["cards"]
    cuts = [0, *(p["until"] for p in line["pictures"])]
    for edge in (card["at"], card["until"]):
        away = min(abs(edge - c) for c in cuts)
        assert away == 0 or away > timeline.SAME_CUT * 1000 / timeline.FPS
    assert card["at"] <= card["words"][0]["at"] < card["until"]
    assert timeline.faults(line) == []


def test_a_card_as_short_as_the_beat_around_a_cut_keeps_its_length():
    cuts = [0, 1000, 5000]
    assert timeline._on_cuts(0.9, 1.12, cuts) == (1000, 1120)
    assert timeline._on_cuts(1.04, 4.9, cuts) == (1000, 5000)
    assert timeline._on_cuts(1.3, 4.0, cuts) == (1300, 4000)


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


def test_a_counter_never_lies_on_the_face_at_the_top_of_a_divided_screen():
    """Between the two, where the strip was: the words then move up, as they did for it."""
    counts = [{"at": "13", "text": "1/3"}, {"at": "31", "text": "2/3"}]
    asked = plain(counter=counts)
    asked["pictures"][2] = split(13)
    line = built(asked)
    count = [(c["text"], c["y"]) for c in line["captions"] if c["style"] == "big"]
    between, above = timeline.STACK_Y, timeline.COUNTER_Y
    assert count == [("1/3", between), ("1/3", above), ("2/3", above)]
    shared = line["pictures"][2]
    assert {
        c["y"]
        for c in line["captions"]
        if c["style"] == "word" and shared["at"] <= c["at"] < shared["until"]
    } == {timeline.STACK_TITLED_Y}
    # while the strip parts the faces there is no room for both: it waits for it to leave
    first = plain(strip_until="7", counter=[{"at": "1", "text": "1/3"}])
    first["pictures"][0] = split(1)
    line = built(first)
    (counter,) = (c for c in line["captions"] if c["style"] == "big")
    assert (counter["at"], counter["until"]) == (line["bands"][0]["until"], line["duration"])


def test_nothing_climbs_over_the_voice():
    """He left the clip on it: a riser is heard as music, and as a mistake."""
    asked = plain(sounds=[{"at": "13", "kind": "riser"}, {"at": "25", "kind": "impact"}])
    (sound,) = built(asked)["sounds"]
    assert (sound["kind"], sound["at"]) == ("impact", timeline.ms(CUT.voice.spoken[24].at))
    assert "riser" not in dressing.system_prompt()


def test_what_has_its_own_rhythm_is_silent_under_a_beat():
    asked = plain(sounds=[{"at": "13", "kind": "heartbeat"}, {"at": "19", "kind": "pop"},
                          {"at": "25", "kind": "impact"}])
    assert [x["kind"] for x in built(asked)["sounds"]] == ["heartbeat", "pop", "impact"]
    beat = {"file": "/m/beat.mp3", "pieces": []}
    line = built(asked, music=beat)
    assert [x["kind"] for x in line["sounds"]] == ["pop"] and line["music"] is beat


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


def test_a_long_episode_has_more_strong_faces_than_hands_and_still_shows_none_twice():
    m = material()
    m.faces[:] = [
        Face(f"S{n:02d}", "Bastien", n * 3.0, n * 3.0 + 2, "rit", CROP, stop=4)
        for n in range(2 * dressing.STRONG + 4)
    ]
    first, second = dressing.deal(m, {"a": ((0, 20),), "b": ((40, 60),)}).values()
    assert not {face.id for face in first} & {face.id for face in second}


def test_a_face_of_the_bank_is_shown_once_in_a_clip():
    twice = plain()
    twice["pictures"][1] = picture(7, "R1", who="Bastien")
    twice["pictures"][3] = picture(19, "R1", who="Bastien")
    assert any("R1 a déjà servi" in problem for problem in dressed(twice).problems)
    twice["pictures"][3] = picture(19, "R2", who="Bastien")
    assert not any("a déjà servi" in problem for problem in dressed(twice).problems)


def test_without_an_editor_the_pictures_still_change_and_cover_the_clip():
    shown = dressing.plain(M, CUT)
    line = timeline.build(M, CUT, shown, M.faces, {})
    assert timeline.faults(line) == []
    assert max(p.seconds for p in shown.pictures) <= dressing.PLAIN_SECONDS[1] + 1
    assert all(a.view != b.view for a, b in pairwise(shown.pictures))


def test_a_move_stays_inside_the_frame_it_was_given():
    push = timeline.PUSH
    free = frame((0.5, 0.45, 1.3))
    assert timeline._move(free, 1.0, 1.0, push, push) == pytest.approx((1.3, 1.3 * push))
    tight = frame((0.5, 0.45, 1.3), 1.35)  # past 1.35 the hair is cut
    start, end = timeline._move(tight, 1.0, 1.0, push, push)
    assert end == pytest.approx(1.35) and end / start == pytest.approx(push)
    assert timeline._move(tight, 1.0, push, 1.0, push) == pytest.approx((end, start))
    assert frame((0.5, 0.45, 2.6)).most == 2.6  # the map asked for it: it looked


def test_a_face_that_leaves_the_frame_asked_is_shown_in_the_next_one():
    m = material()
    raw = {"from": 0.0, "to": 11.0, "camera": "odile", "sort": {"close": [[2.0, 2.6]]}}
    m.shots[0] = shot_from(raw, {"odile": {"who": "Odile", "crops": {"medium": [0.5, 0.45, 1.3],
                                                                    "close": [0.5, 0.45, 2.0]}}})
    view = dressing.View("live", "Odile", "close")
    assert timeline.framing(m.shots[0], view, 0.0, 1.5, None).zoom == 2.0
    assert timeline.framing(m.shots[0], view, 1.5, 2.2, None).zoom == 1.3


def test_a_face_that_leaves_every_frame_is_told_to_the_editor():
    m = material()
    out = {"medium": [[1.0, 1.8]], "close": [[0.9, 2.0]]}
    m.shots[0] = replace(m.shots[0], away={"Odile": {k: tuple(map(tuple, v))
                                                    for k, v in out.items()}})
    told = dressing.parse(plain(), m, CUT, m.faces).problems
    assert any("sort du cadre" in p for p in told)
    assert not any("sort du cadre" in p for p in dressed(plain()).problems)


def test_an_editor_without_a_bank_is_not_asked_for_a_face_of_the_bank():
    """Nobody listens in this clip. What cannot be corrected is not a mistake to pay twice for."""
    m, asked = material(), plain()
    m.shots[0] = replace(m.shots[0], away={"Odile": {k: ((0.9, 2.0),) for k in SIZES}})
    asked["pictures"][0]["who"] = "Bastien"
    with_a_bank = " ".join(dressing.parse(asked, m, CUT, m.faces).problems)
    without = " ".join(dressing.parse(asked, m, CUT, []).problems)
    assert "sort du cadre" in with_a_bank and "Prends un visage de la banque" in with_a_bank
    assert "Bastien n'est pas filmée" in without and "banque" not in without


def test_two_faces_share_the_screen_and_the_strip_goes_between_them():
    asked = plain()
    asked["pictures"][0]["with"] = {"show": "R1", "who": "Bastien", "size": "medium"}
    line = built(asked)
    assert [v["share"] for v in line["pictures"][0]["stack"]] == [0.5, 0.5]
    assert line["bands"][0]["y"] == timeline.STACK_STRIP_Y


def split(at, **more):
    return picture(at, **{"with": picture(1, "R1", who="Bastien"), **more})


@pytest.mark.parametrize(("strip_until", "opening", "leaves", "divided"), [
    # it leaves with the pictures it came with, once there was time to read it
    ("10", [picture(1), split(7), picture(13)], 3000, [False, True, False]),
    ("10", [split(1), picture(7), picture(13)], 3000, [True, False, False]),
    # too early for that, the second face is seen alone until it has left
    ("6", [picture(1), split(4), picture(8)], 2480, [False, False, True, False]),
    ("8", [picture(1), split(4), picture(8)], 3520, [False, False, False]),
    # and nobody has seen two faces in a blink
    ("10", [split(1), picture(2), picture(8)], 4480, [False, False, False]),
])
def test_the_strip_has_one_place_and_never_lies_on_the_eyes(
        strip_until, opening, leaves, divided):
    """Between two faces on a divided screen, above them on a single one, and it does not jump from
    one to the other."""
    line = built(plain(strip_until=strip_until, pictures=[*opening, *plain()["pictures"][3:]]))
    (band,) = line["bands"]
    assert (band["at"], band["until"]) == (0, leaves)
    assert band["y"] == (timeline.STACK_STRIP_Y if divided[0] else timeline.STRIP_Y)
    screens = [bool(p["stack"]) for p in line["pictures"] if not p["at"] or p["enter"] == "cut"]
    assert screens[: len(divided)] == divided and timeline.faults(line) == []
    assert {bool(p["stack"]) for p in line["pictures"] if p["at"] < leaves} == {divided[0]}


def test_the_strip_leaves_on_the_cut_beside_it():
    asked = plain(strip_until="7+0.1")
    asked["pictures"][0] = split(1)
    line = built(asked)
    (band,) = line["bands"]
    assert (band["at"], band["until"]) == (0, line["pictures"][0]["until"])


def test_a_word_said_over_a_cut_is_never_written_on_a_face():
    """Two faces then one: the word has its place on each side of the cut."""
    two, one = timeline.STACK_TITLED_Y, timeline.CAPTION_Y

    def placed(*captions):
        said = [
            {"at": at, "until": until, "text": "demain", "words": [{"at": at, "text": "demain"}]}
            for at, until in captions
        ]
        out = timeline._placed(said, [(0, 1000, two), (1000, 3000, one)])
        assert all(c["at"] <= w["at"] <= c["until"] for c in out for w in c["words"])
        return [(c["at"], c["until"], c["y"]) for c in out]

    assert placed((0, 900), (1000, 1500)) == [(0, 900, two), (1000, 1500, one)]
    assert placed((600, 1400)) == [(600, 1000, two), (1000, 1400, one)]
    # a few frames beside the cut it waits for it, and the word before it stays until then
    assert placed((500, 900), (900, 1500)) == [(500, 1000, two), (1000, 1500, one)]
    assert placed((100, 500), (900, 1500)) == [(100, 500, two), (1000, 1500, one)]
    # or it leaves on it, and the word after it takes its place
    assert placed((500, 1100), (1100, 1500)) == [(500, 1000, two), (1000, 1500, one)]
    assert placed((500, 1100), (1400, 1500)) == [(500, 1000, two), (1400, 1500, one)]
    # as short as the beat around the cut, it still has one side; the last word may outlive the clip
    assert placed((920, 1100)) == [(1000, 1100, one)]
    assert placed((2900, 3080)) == [(2900, 3080, one)]


def test_every_word_of_a_clip_has_the_place_of_the_picture_under_it():
    asked = plain(strip_until="7")
    asked["pictures"][0], asked["pictures"][3] = split(1), split(19, size="close")
    line = built(asked)
    leaves = line["bands"][-1]["until"]
    for caption in line["captions"]:
        for shown in line["pictures"]:
            if caption["at"] < shown["until"] and caption["until"] > shown["at"]:
                between = timeline.STACK_TITLED_Y if shown["at"] < leaves else timeline.STACK_Y
                assert caption["y"] == (between if shown["stack"] else timeline.CAPTION_Y)


def test_a_note_is_under_the_words_and_never_on_the_second_face():
    """It moves with the picture under it, on the cut."""
    asked = plain(strip_until="2", notes=[{"at": "15", "until": "23", "text": "il sourit"}])
    asked["pictures"][3] = split(19, size="close")
    line = built(asked)
    over_one, over_two, *_ = (c for c in line["captions"] if c["style"] == "direction")
    assert (over_one["y"], over_two["y"]) == (timeline.NOTE_Y, timeline.STACK_NOTE_Y)
    assert over_one["until"] == over_two["at"] == line["pictures"][3]["at"]
    under = {picture["stack"] is None: caption["y"] for picture in line["pictures"][2:4]
             for caption in line["captions"] if caption["style"] == "word"
             and picture["at"] <= caption["at"] < picture["until"]}
    assert over_one["y"] - under[True] == over_two["y"] - under[False] == 118
    # The brows of the second face are at 1160 at the highest, and a note is 76 pixels tall.
    assert timeline.STACK_NOTE_Y + 38 < 1160


def test_what_would_be_a_blink_of_a_note_beside_a_cut_is_not_written():
    places = [(0, 1000, timeline.NOTE_Y), (1000, 3000, timeline.STACK_NOTE_Y)]
    written = timeline._wherever({"text": "*il sourit*"}, 900, 2500, places)
    assert written == [
        {"text": "*il sourit*", "at": 1000, "until": 2500, "y": timeline.STACK_NOTE_Y}]


def test_a_divided_screen_opens_the_clip_or_waits_for_the_strip_to_leave():
    def told(strip_until, *pictures):
        payload = plain(strip_until=strip_until)
        payload["pictures"][: len(pictures)] = pictures
        return any("tombe sur les yeux" in p for p in dressed(payload).problems)

    assert told("13", picture(1), split(7))
    assert told("13", split(1), picture(7, size="close"))
    assert not told("7", split(1), picture(7, size="close"))
    assert not told("7+0.1", split(1), picture(7, size="close"))
    assert not told("7", picture(1), split(7))


def looked(*faces):
    """The same source, where somebody looked for faces five times a second. A face: its left, its
    right, its eyebrows, its mouth and its chin."""
    return replace(M, seen=[
        Seen(n / 5, left, right, brows - 0.1, brows, mouth, chin)
        for n in range(300)
        for left, right, brows, mouth, chin in faces
    ])


def test_a_picture_says_where_its_faces_are_for_nothing_to_be_written_on_them():
    """Each time somebody looked, from its first frame on."""
    odile, bastien = (0.42, 0.5, 0.3, 0.45, 0.5), (0.52, 0.6, 0.35, 0.5, 0.56)
    away, at_the_back = (0.0, 0.1, 0.2, 0.3, 0.35), (0.57, 0.6, 0.1, 0.15, 0.17)

    def told(*faces, **asked):
        m = looked(*faces)
        found = dressed(plain(**asked))
        return timeline.build(m, CUT, found, m.faces)["pictures"]

    first, second, *_ = told(odile, away, at_the_back)
    each = [(ms, 0.3, 0.45, 0.5) for ms in range(0, 3000, 200)]
    assert (first["at"], first["until"], second["from"]) == (0, 3000, 3000)
    assert first["faces"] == second["faces"] == each
    # The highest eyebrows and the lowest mouth and chin, when there are two.
    assert told(odile, bastien)[0]["faces"][0] == (0, 0.3, 0.5, 0.56)
    # Each half of a divided screen has its own, and a still has one instant.
    [divided, *_] = told(odile, pictures=[split(1), *plain()["pictures"][1:]])
    assert [view["faces"][0] for view in divided["stack"]] == [each[0]] * 2
    [still, *_] = told(odile, pictures=[picture(1, freeze=True), *plain()["pictures"][1:]])
    assert still["freeze"] and still["faces"] == each[:1]
    # Nobody there but somebody far away, or nobody who looked: nothing is said.
    far = (0.0, 0.03, 0.2, 0.22, 0.24)
    assert "faces" not in told(far)[0] and "faces" not in told()[0]


def filmed(m):
    """The frames of the plain clip in this source, with the camera each comes from."""
    found = dressing.parse(plain(), m, CUT, m.faces)
    shown = timeline.build(m, CUT, found, m.faces)["pictures"]
    return [(m.shot_at(view["from"] / 1000).camera, view["crop"]) for view in shown]


def whole(crop, face):
    """Both sides of a face, its eyebrows and its chin are in this frame."""
    (x, y, zoom), (left, right, brows, _, chin) = crop, face
    return (x - FRAME / zoom / 2 <= left and right <= x + FRAME / zoom / 2
            and y - 0.5 / zoom <= brows and chin <= y + 0.5 / zoom)


@pytest.mark.parametrize("photo", [
    (0.55, 0.72, 0.3, 0.5, 0.6),  # the frame cuts the face
    (0.05, 0.25, 0.1, 0.35, 0.45),  # or shows what is beside it
])
def test_a_photo_that_slid_into_a_shot_is_framed_on_its_own_face(photo):
    """The map did not see it come: its frames are those of the person it interrupts."""
    alone = [crop for camera, crop in filmed(looked(photo)) if camera == "odile"]
    assert not any(whole(crop, photo) for _, crop in filmed(M))
    assert alone and all(whole(crop, photo) and crop[2] < SHARPEST for crop in alone)


def test_a_face_wider_than_a_frame_is_shown_with_its_whole_picture():
    wide = filmed(looked((0.52, 0.95, 0.1, 0.7, 0.9)))
    assert [crop for camera, crop in wide if camera == "odile"] == [
        [0.5, 0.5, WHOLE] for camera, _ in wide if camera == "odile"]


def test_a_picture_without_a_face_is_not_enlarged():
    """Faces were seen in this source, a minute later: a building slid into this shot."""
    m = looked((0.42, 0.5, 0.3, 0.45, 0.5))
    later = replace(m, seen=[face._replace(at=face.at + 100) for face in m.seen])
    # A cut inside a sentence still comes a little closer.
    assert all(crop[2] in (1, timeline.JUMP) for _, crop in filmed(later))
    assert all(crop[0] == 0.5 for _, crop in filmed(later))


@pytest.mark.parametrize("faces", [
    [(0.42, 0.5, 0.3, 0.45, 0.5)],
    [(0.51, 0.59, 0.3, 0.45, 0.5)],  # an ear is out of the closest frame
    [(0.42, 0.5, 0.3, 0.45, 0.5), (0.6, 0.72, 0.3, 0.5, 0.56)],  # somebody taller at the edge
    [(0.6, 0.63, 0.3, 0.33, 0.35)],  # far behind, or on a wall
])
def test_a_frame_that_cuts_nobody_does_not_change(faces):
    assert filmed(looked(*faces)) == filmed(M)


def test_somebody_who_leaves_a_frame_and_comes_back_does_not_change_it():
    """Neither does somebody who goes by while nobody else is seen."""
    m = looked((0.42, 0.5, 0.3, 0.45, 0.5))
    away = [face._replace(left=0.6, right=0.7) for face in m.seen]
    swaying = [here if n % 5 == 0 else out
               for n, (here, out) in enumerate(zip(m.seen, away, strict=True))]
    assert filmed(replace(m, seen=swaying)) == filmed(M)
    assert filmed(replace(m, seen=away[::6])) == filmed(M)


def test_a_document_that_carries_a_portrait_is_shown_whole():
    rows = (Row(0, 99, 0.4, 0.45, 0.6, 0.5, letters=12),)
    slides = replace(M, shots=[replace(shot, crops={}, titled={}, rows=rows) for shot in M.shots])
    portrait = looked((0.6, 0.72, 0.3, 0.5, 0.6)).seen
    assert all(crop[2] >= 1 for _, crop in filmed(slides))
    assert {tuple(crop) for _, crop in filmed(replace(slides, seen=portrait))} == {
        (0.5, 0.5, WHOLE)}


def test_a_still_stays_the_same_picture_when_the_voice_changes_camera():
    """It is the camera under the voice that changes: the picture on the screen is held."""
    elsewhere = {"Odile": {"medium": frame((0.25, 0.5, 1.2))}}
    m = replace(M, shots=[
        shot if shot.camera == "odile" else replace(shot, crops=elsewhere) for shot in M.shots])
    held = [picture(1, freeze=True), picture(37), picture(43, size="close"), picture(49)]
    found = dressing.parse(plain(pictures=held), m, CUT, m.faces)
    still = [view for view in timeline.build(m, CUT, found, m.faces)["pictures"]
             if view["until"] <= found.pictures[0].until * 1000]
    under = {m.shot_at(CUT.voice.source_time(view["at"] / 1000)).camera for view in still}
    assert under == {"odile", "large"}
    assert {(view["freeze"], view["from"], *view["crop"][:2]) for view in still} == {
        (True, 0, 0.5, 0.45)}


def test_one_person_is_never_on_both_halves_of_the_screen():
    asked = plain()
    asked["pictures"][2]["with"] = {"show": "live", "who": "Odile", "size": "close"}
    shown = dressed(asked)
    assert shown.pictures[2].below is None
    assert any("montre Odile des deux côtés" in p for p in shown.problems)
    # filmed together they can face each other, until the camera comes back to her alone
    both = {"show": "live", "who": "Bastien", "size": "medium"}
    wide = [w.n for w in CUT.voice.spoken if len(M.shot_at(CUT.voice.source_time(w.at)).crops) == 2]
    face_to_face = [picture(1), {**picture(wide[0]), "with": both}]
    for pictures, wrong in ((face_to_face, True), ([*face_to_face, picture(wide[5])], False)):
        problems = dressed({"pictures": pictures, "strip_until": "6"}).problems
        assert any("deux côtés" in p for p in problems) is wrong


def test_eyes_stay_under_the_strip():
    low = timeline.lowered(CROP, 0.30)
    height = CROP.y + (0.30 - 0.5) / CROP.zoom  # of the eyes, in the source
    assert (height - low.y) * low.zoom + 0.5 == pytest.approx(timeline.TITLED_EYES, abs=1e-6)
    assert low.y - 0.5 / low.zoom >= -1e-6 and low.x == 0.5
    assert timeline.lowered(CROP, 0.5) == CROP


def test_a_clip_can_go_without_a_text_at_the_top():
    bare = clip(strip="")
    line = built(plain(), bare)
    assert line["bands"] == [] and dressed(plain(), bare).strip_until == 0
    assert "bande_en_haut" not in dressing.request(bare, M, M.faces, brief={})
    assert line["pictures"][0]["crop"][1] == pytest.approx(0.45)  # nobody makes room for it


def test_a_name_keeps_its_capital_and_a_sentence_loses_its_own():
    said = ["Un jour Marie appelle son frère.", "Marie habitait déjà à Lyon.",
            "Le patron de la SNCF passe.", "Un patron, c'est rare à Lyon."]
    m = material(said)
    pieces = [Piece(0, len(m.transcript.words) - 1)]
    voice = lay(m, pieces)
    cut = Cut(Idea(0, "droit", "", pieces, voice, ((0, pieces[0].last),)), pieces, voice)
    line = timeline.build(m, cut, dressing.plain(m, cut), m.faces, {})
    words = " ".join(c["text"] for c in line["captions"] if c["style"] == "word").split()
    assert [w for w in words if w != w.lower()] == ["Marie", "Marie", "Lyon", "SNCF", "Lyon"]
    timed = [w for c in line["captions"] for w in c["words"]]
    assert [w["text"] for w in timed][:6] == ["Un", "jour", "Marie", "appelle", "son", "frère."]
    assert all(a["at"] < b["at"] for a, b in pairwise(timed))


def test_a_picture_that_flashes_beside_a_card_is_named():
    line = built(plain())
    cut = line["pictures"][2]["at"]
    line["cards"] = [{"at": cut + 20, "until": cut + 900, "words": [], "on": "face"}]
    assert any("flashes" in f for f in timeline.faults(line))


def test_the_screen_never_goes_dark_even_when_an_answer_asks_for_it():
    asked = plain(blacks=[{"at": "20", "seconds": 0.4}])
    assert dressed(asked) == dressed(plain())
    line = built(asked)
    assert line == built(plain()) and read_timeline(line).blacks == ()
    assert "blacks" not in dressing.system_prompt(mirrors=True, stars=True, beats=True)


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


# --- somebody who moves ---------------------------------------------------------


def moving(here, there, *, at=5.0, most=None):
    """One camera on Odile, who sits somewhere until `at`, and elsewhere after it. `most`: the zoom
    at which the map says that her face begins to be cut."""

    def crops(x):
        return {"wide": [x, 0.5, 1.0], "medium": [x, 0.45, 1.12], "close": [x, 0.45, 1.25]}

    def place(start, end, x):
        limits = {"zoom_max": dict.fromkeys(crops(x), most)} if most else {}
        return {"from": start, "to": end, "crops": crops(x), **limits}

    parts = [place(0.0, at, here), place(at, 60.0, there)]
    cameras = {"odile": {"who": "Odile", "crops": crops(here)}}
    raw = {"from": 0.0, "to": 60.0, "camera": "odile", "speaks": "Odile", "parts": parts}
    return replace(M, shots=[shot_from(raw, cameras)])


def sides(entry, head=0.17):
    """How far a head of the usual width stays from both sides of the frame, for each place."""
    x, _, zoom = entry["crop"]
    half = 81 / 256 / (zoom * max(1.0, entry["zoom_to"])) / 2
    return lambda place: half - head / 2 - abs(place - x)


def one_picture(m, cut, size="close", move="still"):
    view = dressing.View("live", "Odile", size)
    alone = dressing.Dress([dressing.Picture(0.0, cut.voice.duration, view, move=move)], 0.0)
    return timeline.build(m, cut, alone, [], {})["pictures"]


def test_somebody_who_leans_inside_a_picture_stays_whole_in_it():
    cut = clip(Piece(0, 23))
    for move in ("still", "push", "pull"):
        shown = one_picture(moving(0.63, 0.53), cut, move=move)
        assert len(shown) == 1, "nothing asks for a cut: one frame can hold both places"
        assert sides(shown[0])(0.63) >= 0 and sides(shown[0])(0.53) >= 0, move


def test_a_head_that_sways_keeps_the_width_it_was_measured_at():
    cut, most = clip(Piece(0, 23)), 1.3
    for move in ("still", "push", "pull"):
        shown = one_picture(moving(0.63, 0.59, most=most), cut, move=move)
        assert len(shown) == 1
        side = sides(shown[0], head=81 / 256 / most)
        assert side(0.63) >= -1e-3 and side(0.59) >= -1e-3, move


def test_somebody_who_moves_too_far_for_one_frame_is_followed_by_a_cut():
    cut = clip(Piece(0, 23))
    shown = one_picture(moving(0.75, 0.25), cut)
    assert [round(p["crop"][0], 2) for p in shown] == [0.75, 0.25]
    start = shown[0]["from"] + shown[0]["until"] - shown[0]["at"]
    assert shown[1]["from"] == start == 5000, "the picture goes on, only the frame changes"


@pytest.mark.parametrize("at", [10.0, 10.01, 303 / 30, 241 / 23.976, 301 * 1001 / 30000])
def test_a_new_camera_brings_its_own_frame(at):
    cameras = {
        "a": {"who": "Odile", "crops": {"medium": [0.2, 0.45, 1.8]}},
        "b": {"who": "Odile", "crops": {"medium": [0.8, 0.45, 1.8]}},
    }
    shots = [
        shot_from({"from": 0.0, "to": at, "camera": "a"}, cameras),
        shot_from({"from": at, "to": 60.0, "camera": "b"}, cameras),
    ]
    shown = one_picture(replace(M, shots=shots), clip(Piece(0, 41)), size="medium")
    assert shown[-1]["crop"][0] == 0.8


def test_a_camera_on_nobody_the_map_names_is_still_a_picture():
    """An insert, the whole room: the map gives such a camera one set of frames and no name."""
    cameras = {
        "odile": {"who": "Odile", "crops": {"close": [0.6, 0.45, 2.0]}},
        "room": {"who": "?", "crops": {"medium": [0.4, 0.5, 1.3], "close": [0.4, 0.5, 1.8]}},
    }
    shots = [
        shot_from({"from": 0.0, "to": 5.0, "camera": "odile"}, cameras),
        shot_from({"from": 5.0, "to": 60.0, "camera": "room"}, cameras),
    ]
    m, cut = replace(M, shots=shots), clip(Piece(0, 23))
    assert [p["crop"] for p in one_picture(m, cut)] == [[0.6, 0.45, 2.0], [0.4, 0.5, 1.8]]
    nobody_answered = timeline.build(m, cut, dressing.plain(m, cut), [], {})
    assert not timeline.faults(nobody_answered)


# --- a picture where something is written and nobody has a face ----------------------------------

FULL = (FRAME, timeline.ROOF, timeline.FLOOR)
HALF = (2 * FRAME, timeline.HALF_ROOF, timeline.HALF_FLOOR)


def line(left, top, right, bottom, letters=20):
    return Row(0.0, 60.0, left, top, right, bottom, letters)


def on_screen(crop, share=FRAME):
    """Where a point of a 16:9 picture falls on the screen, in shares of it. The table stops a
    frame at the whole width of the picture."""
    x, y, zoom = crop[0], crop[1], max(crop[2], share)
    return lambda a, b: (0.5 + (a - x) * zoom / share, 0.5 + (b - y) * zoom)


def read(crop, rows, share, roof, floor):
    """The lines of the frame that can be read whole, then the ones it cuts or covers."""
    at, whole, lost = on_screen(crop, share), [], []
    for one in rows:
        (left, top), (right, bottom) = at(one.left, one.top), at(one.right, one.bottom)
        if right <= 0 or left >= 1:
            continue
        inside = min(left, 1 - right) >= (1 - timeline.AIR) / 2 - 1e-6
        ok = inside and top >= roof - 1e-6 and bottom <= floor + 1e-6
        (whole if ok else lost).append(one)
    return whole, lost


@pytest.mark.parametrize("rows", [
    [],
    [line(0.4, 0.4, 0.6, 0.5)],
    [line(0.4, 0.4, 0.6, 0.5), line(0.0, 0.9, 0.2, 0.95), line(0.8, 0.1, 1.0, 0.2)],
    [line(0.4, timeline.ROOF, 0.6, timeline.FLOOR)],
])
def test_a_picture_that_loses_nothing_fills_the_screen(rows):
    """A landscape, a hand, a sign in the middle, two signs of the street far from the frame."""
    assert timeline.legible(rows, *FULL)[:3] == (0.5, 0.5, 1.0)


@pytest.mark.parametrize("one", [
    line(0.4, 0.4, 0.6, 0.5), line(0.37, 0.4, 0.6, 0.5), line(0.45, 0.5, 0.55, 0.66),
    line(0.45, 0.14, 0.55, 0.2),
])
def test_a_push_towards_a_line_stops_before_it_is_cut(one):
    crop = timeline.legible([one], *FULL)
    assert crop.zoom == 1 and 1 <= crop.most < 2
    assert read((0.5, 0.5, crop.most), [one], *FULL) == ([one], [])


HARD = {
    "too wide": [line(0.3, 0.45, 0.7, 0.55)],
    "under the words of the clip": [line(0.4, 0.75, 0.6, 0.85)],
    "under the tabs of the applications": [line(0.4, 0.02, 0.6, 0.1)],
    "to the left": [line(0.12, 0.6, 0.55, 0.7)],
    "to the right": [line(0.45, 0.6, 0.88, 0.7)],
    "met further back": [line(0.25, 0.3, 0.75, 0.4), line(0.1, 0.5, 0.23, 0.55, letters=9)],
    "at the top and at the bottom": [line(0.4, 0.05, 0.6, 0.12), line(0.4, 0.8, 0.6, 0.9)],
}


@pytest.mark.parametrize(
    ("rows", "room"),
    [(rows, FULL) for rows in HARD.values()] + [(rows, HALF) for rows in list(HARD.values())[:6]],
    ids=[*HARD, *(f"{name}, on half a screen" for name in list(HARD)[:6])],
)
def test_the_frame_steps_back_until_every_line_it_meets_is_read(rows, room):
    crop = timeline.legible(rows, *room)
    assert crop.zoom == 1 or room[0] == crop.least <= crop.zoom == crop.most <= timeline.BAND
    assert read(crop, rows, *room) == (rows, [])
    # never a thread of ground between the picture and an edge of the screen
    at = on_screen(crop, room[0])
    for band in (at(0.5, 0)[1], 1 - at(0.5, 1)[1]):
        assert band <= 1e-6 or band >= timeline.THIN - 1e-6


def test_a_thread_of_ground_is_better_than_a_line_under_the_tabs():
    rows = [line(0.4, 0.15, 0.6, 0.2), line(0.4, 0.9, 0.6, 0.95)]
    assert read(timeline.legible(rows, *FULL), rows, *FULL) == (rows, [])


def test_the_frame_steps_back_no_further_than_the_lines_ask():
    wide = [line(0.25, 0.45, 0.75, 0.55)]
    crop = timeline.legible(wide, *FULL)
    assert crop.zoom == pytest.approx(timeline.AIR * FRAME / 0.5)
    assert read((*crop[:2], crop.zoom * 1.02), wide, *FULL)[1], "any closer and the line is cut"


def test_a_page_or_a_line_as_wide_as_the_picture_is_shown_whole():
    page = [line(0.02, 0.1 * n, 0.3, 0.1 * n + 0.05) for n in range(1, 5)]
    for rows in (page, [line(0.0, 0.4, 1.0, 0.5)]):
        crop = timeline.legible(rows, *FULL)
        assert crop == (0.5, 0.5, timeline.WHOLE, timeline.WHOLE, timeline.WHOLE)
    almost = [line(0.02, 0.4, 0.3, 0.5, letters=timeline.PAGE - 1)]
    assert timeline.legible(almost, *FULL).zoom == 1


def slide(*texts, **more):
    """An episode whose cameras are on a slide until the tenth second: nobody there has a face."""
    cameras = {"slide": {"what": "un écran"}, "odile": {"who": "Odile", "crops": {"close": CLOSE}}}
    rows = [{"texte": t, "genre": "décor", "ou": ou, "de": a, "a": b} for t, ou, a, b in texts]
    return replace(M, shots=[
        shot_from({"from": 0.0, "to": 10.0, "camera": "slide", "ecritures": rows, **more}, cameras),
        shot_from({"from": 10.0, "to": 60.0, "camera": "odile"}, cameras),
    ])


CLOSE = [0.5, 0.45, 2.0]
WIDE = ("Chiffre d'affaires", [0.2, 0.45, 0.8, 0.55], 0.0, 10.0)


@pytest.mark.parametrize("move", ["still", "push", "pull"])
def test_a_slide_is_read_whole_from_the_first_frame_to_the_last(move):
    cut = clip(Piece(0, 23))
    shown = one_picture(slide(WIDE), cut, move=move)[0]
    rows, zoom = [line(*WIDE[1])], shown["crop"][2]
    assert shown["writing"] and zoom < 1
    for end in (zoom, zoom * shown["zoom_to"]):
        assert read((*shown["crop"][:2], end), rows, *FULL)[1] == []


def test_a_slide_in_half_a_screen_has_twice_the_width():
    wide = ("Bénéfice", [0.3, 0.45, 0.7, 0.55], 0.0, 10.0)
    cut, m = clip(Piece(0, 5)), slide(wide)
    up, down = dressing.View("live", "Odile", "close"), dressing.View("R1", "Bastien", "close")
    dress = dressing.Dress([dressing.Picture(0.0, cut.voice.duration, up, below=down)], 0.0)
    above, below = timeline.build(m, cut, dress, M.faces, {})["pictures"][0]["stack"]
    assert above["crop"][2] > 1 and above["writing"] and "writing" not in below
    rows = [line(*wide[1])]
    assert read(above["crop"], rows, *HALF) == (rows, [])
    assert one_picture(m, cut)[0]["crop"][2] < 1, "alone on the screen, the same line is cut"


def test_a_slide_makes_room_for_the_title_and_for_the_counter():
    low = ("Total", [0.42, 0.2, 0.58, 0.28], 0.0, 10.0)
    cut = clip(Piece(0, 23))
    view = dressing.View("live", "Odile", "close")
    alone = dressing.Picture(0.0, cut.voice.duration, view)
    def zoom(until=0.0, counter=()):
        dress = dressing.Dress([alone], until, counter=list(counter))
        return timeline.build(slide(low), cut, dress, [], {})["pictures"][0]["crop"][2]

    assert zoom() == 1
    assert zoom(until=1.0) < 1
    assert zoom(counter=[(0.5, "3 000")]) < 1


def test_what_is_written_before_or_after_the_picture_does_not_decide_of_its_frame():
    later = (WIDE[0], WIDE[1], 9.0, 10.0)
    assert one_picture(slide(later), clip(Piece(0, 5)))[0]["crop"] == [0.5, 0.5, 1.0]


def test_a_face_decides_of_its_frame_whatever_is_written_beside_it():
    crops = {"medium": [0.6, 0.45, 1.5], "close": [0.6, 0.45, 2.0]}
    shown = one_picture(slide(WIDE, crops=crops), clip(Piece(0, 5)))[0]
    assert shown["crop"] == [0.6, 0.45, 2.0] and "writing" not in shown


def test_a_shot_keeps_what_is_written_in_it_when_neither_it_nor_its_camera_has_a_face():
    text = {"texte": "12 345 €, net !", "genre": "décor", "ou": [0.1, 0.2, 0.3, 0.4]}
    raw = {"from": 0.0, "to": 5.0, "camera": "A", "ecritures": [{**text, "de": 1.0, "a": 4.0}]}
    face = {"crops": {"close": CLOSE}, "eyes_y": {"close": 0.3}}
    assert shot_from(raw, {"A": {}}).rows == (Row(1.0, 4.0, 0.1, 0.2, 0.3, 0.4, letters=8),)
    assert shot_from({**raw, **face}, {"A": {}}).rows == shot_from(raw, {"A": face}).rows == ()


def test_a_sentence_alone_on_the_screen_is_never_written_over_a_slide():
    cut = clip(Piece(0, 23))
    dress = dressing.plain(slide(WIDE), cut)
    card = dressing.Card(8, 12, "picture")
    for m, on in ((slide(WIDE), "black"), (slide(), "picture")):
        assert timeline.build(m, cut, replace(dress, cards=[card]), [], {})["cards"][0]["on"] == on


def test_a_picture_that_begins_on_the_first_word_after_a_cut_begins_on_the_cut():
    """Two or three frames of the old picture on the new sound read as a mistake."""
    line = built(plain())
    for a, b in pairwise(line["pictures"]):
        jumped = abs(a["from"] + a["until"] - a["at"] - b["from"]) <= 40
        assert not (a["until"] - a["at"] <= 200 and jumped and a["crop"] != b["crop"]), a


def test_a_face_that_people_recognise_is_seen_before_the_third_second():
    def late(payload, stars=("Bastien",), faces=None):
        shown = dressing.parse(payload, M, CUT, M.faces if faces is None else faces, stars=stars)
        return [problem for problem in shown.problems if "reconnaissent" in problem]

    payload = plain()
    assert late(payload) and not late(payload, stars=()) and not late(payload, stars=("Odile",))
    assert not late(payload, faces=[])  # nobody is asked for a picture that does not exist
    under = plain()
    under["pictures"][0]["with"] = picture(1, "R1", who="Bastien")
    assert not late(under)
    answer = plain()
    answer["pictures"][1] = picture(4, "R1", who="Bastien")
    assert not late(answer)
    answer["pictures"][1] = picture(8, "R1", who="Bastien")
    assert late(answer)
