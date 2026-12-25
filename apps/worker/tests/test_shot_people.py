"""The people of a source and their pictures (pipeline/shot_people.py and shot_picks.py).

The made-up interview says at any time who speaks and whose lips move: what is answered is held
against it. Under somebody else's words, a picture of somebody whose lips say something is a lie.
"""

import random
from collections import Counter
from itertools import pairwise
from types import SimpleNamespace

import pytest
from interview_story import CAMERAS, CLOTHES, GUEST, HOST, Interview, made, talk

from app.pipeline import shot_plans, shot_voices
from app.pipeline.shot_names import name_them
from app.pipeline.shot_people import Look, _Voices, described, mood
from app.pipeline.shot_picks import bank, best_shot, shots_for
from app.pipeline.shot_voices import Heard
from app.pipeline.shot_writing import LAID, Writing

IDS = {GUEST: "personne 1", HOST: "personne 2"}
GUEST_ELSEWHERE, PASSER_BY = 5, 6  # the guest in another light, and somebody behind


@pytest.fixture(scope="module")
def show():
    """Both of them are also filmed while the other one speaks."""
    made_up = Interview([
        ("guest", 30, GUEST), ("host", 7, GUEST), ("guest", 20, GUEST), ("host", 9, HOST),
        ("guest", 6, HOST), ("wide", 8, GUEST), ("guest", 25, GUEST), ("host", 7, GUEST),
        ("host", 12, HOST), ("guest", 20, GUEST), ("wide", 7, HOST), ("archive", 1.8, HOST),
        ("guest", 25, GUEST), ("host", 6, GUEST), ("guest", 18, GUEST),
    ])
    made_up.smiles = ((HOST, 32.0, 34.5), (HOST, 178.6, 182.6))
    made_up.aside = ((GUEST, 0.0, 30.0),)
    made_up.closed = ((67.0, 67.6),)
    made_up.mouthing = ((HOST, 107.0, 109.5), (HOST, 180.0, 181.2))
    return made_up


@pytest.fixture(scope="module")
def plans(show, tmp_path_factory):
    return made(show, tmp_path_factory.mktemp("map"))


def person(plans, who):
    return next(row for row in plans["persons"] if row["id"] == IDS[who])


# --- who is there ---------------------------------------------------------------


def test_the_people_stay_the_same_from_one_camera_to_the_other(show, plans):
    assert [row["id"] for row in plans["persons"]] == ["personne 1", "personne 2"]
    for who in (GUEST, HOST):
        row = person(plans, who)
        shots = [shot for shot in show.shots if who in CAMERAS[shot[2]]]
        assert row["seen"] == pytest.approx(sum(b - a for a, b, *_ in shots), abs=0.5)
        assert row["speaks"] == pytest.approx(show.heard(who, 0, show.lasts), abs=2)
        assert [shot["alone"] for shot in row["shots"]] == [
            len(CAMERAS[camera]) == 1 for _, _, camera, _ in shots]
        # Everything happens in the same room on the same day.
        assert {shot["scene"] for shot in row["shots"]} == {plans["shots"][0]["scene"]}


def test_the_shots_they_share_have_a_frame_for_each(show, plans):
    wide = [(a, b) for a, b, camera, _ in show.shots if camera == "wide"]
    for who, other in ((GUEST, HOST), (HOST, GUEST)):
        rows = person(plans, who)["together"]
        assert [(row["from"], row["to"]) for row in rows] == [pytest.approx(s) for s in wide]
        assert all(row["with"] == [IDS[other]] for row in rows)
        left, right = (rows[0]["crops"][IDS[k]][0] for k in (HOST, GUEST))
        assert left == pytest.approx(0.25, abs=0.03) and right == pytest.approx(0.75, abs=0.03)
        assert rows[0]["crop"] is None  # too far apart for one vertical frame


def test_an_archive_picture_is_nobody_of_the_talk(show, plans):
    start, end = next((a, b) for a, b, camera, _ in show.shots if camera == "archive")
    shot = next(shot for shot in plans["shots"] if shot["from"] == pytest.approx(start))
    camera = plans["cameras"][shot["camera"]]
    assert camera["who"] == "?" and "non reconnu" in camera["what"]
    assert shot["note"] == ""  # it does not say that somebody is out of the picture
    for row in plans["persons"]:
        assert not any(a["from"] < end - 0.1 and a["to"] > start + 0.1 for a in row["shots"])


def brighter(who, more):
    """Their clothes on a camera that sees more light."""
    return tuple((light + more, *tints) for light, *tints in CLOTHES[who])


@pytest.mark.parametrize(("shots", "more"), [
    # A close camera that came back twice only, and sees more light: still the guest.
    ([("guest", 30.1, GUEST), ("host", 8, HOST), ("close", 6, HOST), ("guest", 20, GUEST),
      ("wide", 7, HOST), ("host", 6, HOST), ("close", 5, HOST), ("guest", 15, GUEST)],
     {"clothes": {GUEST_ELSEWHERE: brighter(GUEST, 40)},
      "cameras": {"close": {GUEST_ELSEWHERE: (0.48, 0.42)}}}),
    # A camera seen once: the host is the same in it, so it is of the talk, and the other one is
    # the guest.
    ([("guest", 30.1, GUEST), ("host", 12, HOST), ("guest", 20, GUEST), ("wide", 7, HOST),
      ("guest", 15, GUEST), ("host", 9, HOST), ("second", 8, HOST), ("guest", 10, GUEST)],
     {"clothes": {GUEST_ELSEWHERE: brighter(GUEST, 40)},
      "cameras": {"second": {HOST: (0.3, 0.2), GUEST_ELSEWHERE: (0.72, 0.2)}}}),
    # Both in black, for less than a minute: too short to know their voices.
    ([("guest", 17.1, GUEST), ("wide", 5, HOST), ("host", 11, HOST), ("guest", 8, GUEST),
      ("host", 7, HOST), ("guest", 6, GUEST)],
     {"clothes": {GUEST: ((60, 128, 128), (140, 118, 146), (40, 126, 130)),
                  HOST: ((25, 128, 128), (118, 120, 141), (24, 130, 126))}}),
    # Somebody far behind the guest, dressed nearly like them, says nothing of how much two people
    # differ here.
    ([("guest", 12.1, GUEST), ("guest, passer-by", 6, GUEST), ("guest", 20, GUEST),
      ("host", 8, HOST), ("wide", 7, HOST), ("close", 9, HOST), ("guest", 12, GUEST),
      ("close", 9, HOST), ("host", 6, HOST), ("close", 8, HOST)],
     {"clothes": {PASSER_BY: brighter(GUEST, 22), GUEST_ELSEWHERE: brighter(GUEST, 32)},
      "cameras": {"guest, passer-by": {GUEST: (0.55, 0.30), PASSER_BY: (0.15, 0.15)},
                  "close": {GUEST_ELSEWHERE: (0.48, 0.42)}}}),
    # Somebody dressed the same sits next to the guest: they stay two, however alike they are.
    ([("guest", 30.1, GUEST), ("host", 8, HOST), ("second", 9, HOST), ("guest", 20, GUEST),
      ("host", 7, HOST), ("second", 8, HOST), ("guest", 10, GUEST)],
     {"clothes": {GUEST_ELSEWHERE: brighter(GUEST, 8), PASSER_BY: brighter(GUEST, 24)},
      "cameras": {"second": {GUEST_ELSEWHERE: (0.3, 0.2), PASSER_BY: (0.72, 0.2)}}}),
], ids=["a camera seen twice", "a camera seen once", "both in black", "somebody behind", "twins"])
def test_a_short_video_has_the_people_it_shows(tmp_path, shots, more):
    show = Interview(shots, **more)
    seen = Counter()
    for start, end, camera, _ in show.shots:
        for who in show.cameras[camera]:
            seen[{**IDS, GUEST_ELSEWHERE: IDS[GUEST], PASSER_BY: "personne 3"}[who]] += end - start
    found = {row["id"]: row["seen"] for row in made(show, tmp_path)["persons"]}
    assert found == pytest.approx(dict(seen), abs=0.2)


def test_a_host_who_is_never_filmed_is_a_voice_and_nobody_gets_their_name(tmp_path):
    show = Interview([
        ("guest", 30, GUEST), ("guest", 7, HOST), ("close", 40, GUEST), ("guest", 8, HOST),
        ("guest", 25, GUEST), ("close", 6, HOST), ("guest", 30, GUEST), ("guest", 9, HOST),
        ("guest", 20, GUEST),
    ])
    plans = made(show, tmp_path)
    assert [row["id"] for row in plans["persons"]] == ["personne 1"]
    # What the host says belongs to nobody of the picture, whose lips are still.
    for start, end, _, who in show.shots:
        heard = next(name for a, b, name in plans["turns"] if a <= (start + end) / 2 < b)
        assert heard == ("personne 1" if who == GUEST else "?")
    assert best_shot(plans, "personne 1", 32.0, kind="listening")["sync"]
    said = {
        0.0: "Je dormais sur place, entre deux cartons.",
        30.0: "Idriss, tu mangeais quoi pendant ces trois années ?", 37.0: "Des pâtes, surtout.",
        77.0: "Alors Idriss, qui a acheté la première lampe ?", 85.0: "Une voisine, pour rire.",
        110.0: "Et la deuxième ?", 116.0: "Un hôtel, le même jour.",
        146.0: "Merci Idriss, on se retrouve la semaine prochaine.", 155.0: "Merci à vous.",
    }
    words = [{"word": word, "start": at + 0.5 + k * 0.4, "end": at + 0.8 + k * 0.4}
             for at, text in said.items() for k, word in enumerate(text.split())]
    host, guest = {"name": "Solenne Kermadec", "role": "host"}, {
        "name": "Idriss Valcourt", "role": "guest"}
    link = name_them(plans["persons"], [host, guest], words)["personne 1"]
    assert (link["name"], link["role"]) == ("Idriss Valcourt", "guest")
    assert name_them(plans["persons"], [host], words)["personne 1"]["name"] == ""


# --- their pictures -------------------------------------------------------------


def test_a_silence_is_never_a_moment_when_they_speak(show, plans):
    for who in (GUEST, HOST):
        quiet = person(plans, who)["quiet"]
        assert len(quiet) >= 2
        for row in quiet:
            assert show.heard(who, row["from"], row["to"]) == 0, row
            assert sum(row["from"] >= a and row["to"] <= b for a, b, *_ in show.shots) == 1
            assert row["listens"]
    # Lips that move are no silence either, even when somebody else is heard, even in a smile.
    for start, end, since, until in ((105, 112, 107.0, 109.5), (177, 184, 180.0, 181.2)):
        around = [row for row in person(plans, HOST)["quiet"] if start <= row["from"] < end]
        assert around and all(
            row["to"] <= since + 0.2 or row["from"] >= until - 0.2 for row in around)


def test_a_doubt_about_the_voice_asks_for_lips_that_are_stiller(tmp_path, monkeypatch):
    doubt = [(38000.0, 47000.0)]

    def silence(doubts, *, laughs=(), trembles=0.012):
        show = Interview([("guest", 30, GUEST), ("host", 8, HOST), ("host", 9, GUEST),
                          ("guest", 20, GUEST), ("host", 12, HOST), ("guest", 20, GUEST)])
        show.restless, show.laughs = ((HOST, 38.0, 47.0),), laughs
        show.trembles = trembles
        monkeypatch.setattr(shot_voices, "_doubts", lambda *_: doubts)
        rows = person(made(show, tmp_path), HOST)["quiet"]
        return sum(row["to"] - row["from"] for row in rows if 38 <= row["from"] < 47)

    # The voice was given to the guest: the doubt is one for the host too, who is on screen.
    assert silence([]) > 7
    assert silence(doubt) < 1
    # A mouth that stays open laughs, whoever speaks, unless it moves as much as for a word.
    laughs = ((HOST, 38.0, 47.0),)
    assert silence(doubt, laughs=laughs) > 7 and silence([], laughs=laughs, trembles=0.02) > 7
    assert silence([], laughs=laughs, trembles=0.05) < 1


def test_a_voice_in_doubt_stays_the_one_of_the_person_it_was_given_to():
    voices = _Voices(SimpleNamespace(
        heard=Heard([(0.0, [[10.0]] * 60)]), turns=[(0.0, 3000.0, GUEST)],
        doubts=[(1000.0, 2000.0)]))
    assert voices.says(GUEST, 500) is True and voices.says(HOST, 500) is False
    # In a doubt it may be anybody's: their lips decide, except for the one it was given to.
    assert voices.says(GUEST, 1500) is True and voices.says(HOST, 1500) is None
    assert voices.others(HOST, 500) and not voices.others(GUEST, 500)


@pytest.mark.parametrize(("opened", "silences"), [(0.02, 1), (0.07, 0), (0.12, 1)])
def test_a_pause_between_two_of_their_words_is_a_silence_if_the_mouth_closes(
        opened, silences, tmp_path):
    show = talk()
    show.pauses = ((10.0, 12.5, opened),)  # stopped on a word, a mouth is half open
    rows = [row for row in person(made(show, tmp_path), GUEST)["quiet"] if row["from"] < 13]
    assert len(rows) == silences
    assert all(9.9 <= row["from"] < row["to"] <= 12.6 and not row["listens"] for row in rows)


def test_a_silence_stops_when_the_mouth_opens_to_speak(tmp_path):
    show = Interview([("guest", 30, GUEST), ("host", 6, GUEST), ("host", 9, HOST),
                      ("guest", 30, GUEST), ("host", 12, HOST), ("guest", 20, GUEST)])
    show.pauses = ((35.36, 36.0, 0.07),)  # a breath before the first word
    rows = [row for row in person(made(show, tmp_path), HOST)["quiet"] if row["from"] < 36]
    assert rows and 34.5 < max(row["to"] for row in rows) <= 35.4


def test_a_smile_is_found_where_it_is_and_says_where_it_never_goes(show, plans):
    smiles = [row for row in bank(plans) if row.get("mood") == "sourit"]
    assert smiles and all(
        row["who"] == IDS[HOST] and row["never_on"]
        and any(start - 0.3 <= row["peak"] <= end + 0.3 for _, start, end in show.smiles)
        for row in smiles)
    assert smiles[0]["id"] == "P2E01"  # the strongest face of the second person


def test_a_mouth_a_little_open_is_no_smile_and_wide_open_a_laugh():
    usual = ((0.03, 0.01),) * 5

    def face(*spreads):  # width, lift, opening, lids, brows
        return [Look(0.0, 0.0, None, tuple(0.03 + 0.01 * value for value in spreads))]

    assert mood(face(2, 1, 0, -1, 0), usual) == "sourit"
    assert mood(face(0, 0, 3, -2, 0), usual) == ""
    assert mood(face(-1, -1, 0, 0, 0), usual) == "sans sourire"
    # With the head thrown back the corners seem to fall: the open mouth says what it is.
    assert mood(face(-2, -3, 8, 0, 0), usual) == "sourit"
    assert mood(face(-2, -3, 4, 0, 0), usual) == ""


def test_a_smile_that_is_not_recognised_is_never_said_to_be_none():
    usual = ((0.25, 0.04), (0.04, 0.03), (0.03, 0.01), (0.035, 0.007), (0.10, 0.01))
    laughs = (*usual[:2], (0.08, 0.05), *usual[3:])  # they laugh in this camera all the time

    def face(wide, lift, opened, lids=0.042):
        return [Look(0.0, 0.0, None, (wide, lift, opened, lids, 0.10))]

    # Their ordinary smile: the mouth less open than usual, its corners as high as ever.
    assert mood(face(0.247, 0.05, 0.01), usual) == ""
    assert mood(face(0.20, 0.00, 0.01), usual) == "sans sourire"
    assert mood(face(0.20, 0.00, 0.01), laughs) == ""
    row = {"force": 1.0, "mood": ""}
    assert described(dict(row), listens=True)["feels"] == "écoute"
    assert "peut-être un sourire" in described(dict(row), listens=True)["never_on"]
    assert "à vérifier" in described(row | {"force": 2.0}, listens=False)["feels"]
    assert "never_on" not in described(row | {"mood": "sans sourire"}, listens=True)


def test_the_facing_shots_are_alone_turned_to_the_camera_and_awake(show, plans):
    for who in (GUEST, HOST):
        rows = person(plans, who)["facing"]
        assert rows and all(row["view"] == "front" and row["who"] == IDS[who] for row in rows)
        for row in rows:
            _, _, camera, says = next(s for s in show.shots if s[0] <= row["peak"] < s[1])
            assert set(CAMERAS[camera]) == {who} and row["talks"] is (says == who)
            assert who != GUEST or (row["peak"] >= 30 and not 66.9 <= row["peak"] <= 67.7)


def test_somebody_who_looks_at_us_comes_before_eyes_that_look_down(tmp_path):
    show = Interview([("guest", 40, GUEST), ("host", 20, HOST), ("close", 20, GUEST),
                      ("host", 20, HOST), ("guest", 30, GUEST)])
    # In the close camera, where the face is larger, they read their notes all along.
    show.lowered = ((GUEST, 0.0, 15.0), (GUEST, 60.0, 80.0))
    show.glances = ((GUEST, 15.0, 30.0), (GUEST, 100.0, 130.0))
    first, second, last = person(made(show, tmp_path), GUEST)["facing"]
    assert 30 <= first["peak"] < 40 and first["lens"] is True
    assert 100 <= second["peak"] < 130 and second["lens"] is False
    assert 60 <= last["peak"] < 80


def test_pictures_with_words_over_them_come_last(show, plans, tmp_path, monkeypatch):
    def written(*spans):
        words = [Writing("Abonne-toi", LAID, (0.2, 0.7, 0.8, 0.8), a * 1000, b * 1000)
                 for a, b, *_ in spans]
        monkeypatch.setattr(shot_plans, "read_writing", lambda *_: {
            index: words for index in range(len(plans["shots"]))})
        return made(show, tmp_path)

    # Over the whole shots where the best pictures were.
    best = [person(plans, HOST)[key][0]["peak"] for key in ("facing", "expressions")]
    now = written(*(shot for shot in show.shots if any(shot[0] <= at < shot[1] for at in best)))
    for rows in (person(now, HOST)["facing"], person(now, HOST)["expressions"]):
        marks = [row["overlay"] for row in rows]
        assert True in marks and False in marks and marks == sorted(marks)
    assert not any(row["overlay"] for row in bank(now))
    # Subtitles burned into the whole video hide nobody.
    everywhere = written((0.0, show.lasts))
    assert {row["who"] for row in bank(everywhere)} == {row["who"] for row in bank(plans)}


# --- a picture for a moment -----------------------------------------------------


@pytest.mark.parametrize("kind", [None, "listening", "camera", "both"])
@pytest.mark.parametrize("who", [GUEST, HOST])
def test_a_picture_never_shows_lips_that_say_something_else(show, plans, who, kind):
    draw, found = random.Random(3), 0
    for _ in range(150):
        at = draw.uniform(1, show.lasts - 3)
        row = best_shot(plans, IDS[who], at, kind=kind)
        if row is None:
            continue
        found += 1
        start, end = row["from"], row["to"]
        assert kind is None or row["kind"] == kind
        assert 0.6 <= end - start <= 1.61
        # Inside one shot where they are.
        assert sum(start >= a - 0.01 and end <= b + 0.01 and who in CAMERAS[camera]
                   for a, b, camera, _ in show.shots) == 1
        if row["sync"]:
            assert start == pytest.approx(at, abs=0.05)
        else:
            assert show.heard(who, at, at + 1.6) < 0.4 and show.heard(who, start, end) == 0
            if row["kind"] == "both":
                assert show.heard(1 - who, start, end) == 0
    assert found > 20 or kind in ("camera", "both")


def test_somebody_heard_out_of_the_picture_cannot_be_shown(show, plans):
    # The guest speaks while the host is filmed: no picture of the guest says these words.
    assert best_shot(plans, IDS[GUEST], 32.0) is None
    live = best_shot(plans, IDS[GUEST], 40.0)
    assert live["sync"] and live["kind"] == "speaking" and live["talks"]
    listens = best_shot(plans, IDS[HOST], 32.0)
    assert listens["sync"] and listens["kind"] == "listening" and not listens["talks"]
    assert listens["mood"] == "sourit" and listens["never_on"]  # the smile that is coming


def plain_map():
    """A map written by hand: two scenes, one person who listens four times."""
    def quiet(start, end, *, scene=0, force=1.0, **more):
        return {"from": start, "to": end, "camera": "B", "scene": scene, "crop": [0.4, 0.5, 1.2],
                "eyes_y": 0.36, "face_y": [0.2, 0.6], "zoom_max": 1.5, "turned": 0.0,
                "alone": True, "listens": True,
                "moments": [{"at": (start + end) / 2, "force": force}], **more}

    listener = {
        "id": "personne 2", "turns": [[200.0, 210.0]], "together": [
            {"from": 40.0, "to": 50.0, "camera": "C", "scene": 0, "with": ["personne 1"],
             "crop": None, "crops": {"personne 1": [0.7, 0.4, 2.0], "personne 2": [0.3, 0.4, 2.0]},
             "still": [[45.0, 46.0]]}],
        "shots": [], "quiet": [quiet(60, 64), quiet(90, 93, lens=True), quiet(110, 112),
                               quiet(101, 104, scene=1), quiet(400, 404)]}
    talker = {"id": "personne 1", "turns": [[0.0, 200.0]], "together": [], "shots": [], "quiet": []}
    return {"persons": [talker, listener], "closed": {}, "shots": [
        {"from": 0.0, "to": 99.0, "camera": "A", "scene": 0, "crops": None},
        {"from": 99.0, "to": 99.4, "camera": "T", "crops": None},
        {"from": 99.4, "to": 300.0, "camera": "A", "scene": 0, "crops": None},
        {"from": 300.0, "to": 500.0, "camera": "D", "scene": 1, "crops": None}]}


def test_the_nearest_silence_of_the_same_scene_wins():
    plans = plain_map()
    pick = best_shot(plans, "personne 2", 100.0)
    assert 90 <= pick["from"] < pick["to"] <= 93 or 110 <= pick["from"] < pick["to"] <= 112
    # The one of 101 s is nearer, but it is another day, and the lips of the wide shot are far.
    assert all(row["scene"] == 0 for row in shots_for(plans, "personne 2", 100.0))
    assert best_shot(plans, "personne 2", 350.0)["scene"] == 1
    assert best_shot(plans, "personne 2", 99.2)["scene"] == 0  # inside a transition
    assert best_shot(plans, "personne 2", 205.0) is None  # they speak
    assert best_shot(plans, "personne 9", 100.0) is None


def test_a_picture_is_not_shown_twice_and_not_fetched_too_far():
    plans, used = plain_map(), []
    while pick := best_shot(plans, "personne 2", 100.0, used=used):
        used.append((pick["from"], pick["to"]))
    assert len(used) == 5  # four silences of the scene, and the shot they share
    assert all(a[1] <= b[0] for a, b in pairwise(sorted(used)))
    assert best_shot(plans, "personne 2", 100.0, reach=5) is None
    far = best_shot(plans, "personne 2", 280.0, reach=1000)
    assert far is not None and best_shot(plans, "personne 2", 280.0, reach=100) is None


def test_the_kind_that_was_asked_is_the_one_that_comes():
    plans = plain_map()
    lens = best_shot(plans, "personne 2", 60.0, kind="camera")
    assert lens["kind"] == "camera" and 90 <= lens["from"] < 93
    both = best_shot(plans, "personne 2", 60.0, kind="both")
    assert (both["from"], both["to"]) == (45.0, 46.0) and both["crop"] is None
    assert set(both["crops"]) == {"personne 1", "personne 2"}
    with pytest.raises(ValueError, match="unknown kind"):
        best_shot(plans, "personne 2", 60.0, kind="reaction")  # None would look like an answer


def test_when_nobody_knows_who_speaks_no_silence_is_shown():
    plans = plain_map() | {"doubts": [[99.8, 101.0]]}
    assert best_shot(plans, "personne 2", 100.0) is None
    assert best_shot(plans, "personne 2", 102.0) is not None


def test_the_live_picture_follows_somebody_who_moves():
    plans = plain_map()
    sizes = {"wide": [0.5, 0.5, 1.0], "medium": [0.4, 0.5, 1.3], "close": [0.4, 0.5, 1.6]}
    level = {"eyes_y": dict.fromkeys(sizes, 0.36), "face_y": dict.fromkeys(sizes, (0.2, 0.6)),
             "zoom_max": dict.fromkeys(sizes, 1.8)}
    there = {size: [x + 0.2, y, zoom] for size, (x, y, zoom) in sizes.items()}
    shot = plans["shots"][0]
    shot |= {"crops": sizes, **level, "parts": [
        {"from": 0.0, "to": 50.0, "crops": sizes, **level, "sort": {"close": [[20.0, 21.0]]}},
        {"from": 50.0, "to": 99.0, "crops": there, **level}]}
    talker = plans["persons"][0]
    talker["shots"] = [{"from": 0.0, "to": 99.0, "camera": "A", "scene": 0, "alone": True}]
    crops = [best_shot(plans, "personne 1", at)["crop"] for at in (10.0, 20.2, 60.0)]
    # The face goes out of the closest frame for a second: the next one keeps it whole.
    assert crops == [sizes["close"], sizes["medium"], there["close"]]
    # They leave their place at 50 s: the picture stops there, or begins with the next frame.
    before, after = (best_shot(plans, "personne 1", at) for at in (49.0, 49.8))
    assert (before["to"], before["crop"]) == (50.0, sizes["close"])
    assert (after["to"], after["crop"]) == (51.4, there["close"])
    plans["closed"] = {"personne 1": [[29.9, 30.4]]}
    assert best_shot(plans, "personne 1", 30.0) is None  # it would open on closed eyes


def test_words_laid_over_the_picture_come_last():
    plans = plain_map()
    first = best_shot(plans, "personne 2", 62.0)
    assert 60 <= first["from"] < 64
    plans["persons"][1]["quiet"][0]["overlay"] = True
    assert not 60 <= best_shot(plans, "personne 2", 62.0)["from"] < 64
