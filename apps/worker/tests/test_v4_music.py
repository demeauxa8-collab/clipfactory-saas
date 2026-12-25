"""Where the beat of a clip falls, and when there is none."""

import json
from itertools import pairwise

import pytest
from v4_story import material

from app.pipeline.v4 import music, timeline
from app.pipeline.v4.cut import Cut
from app.pipeline.v4.ideas import Idea
from app.pipeline.v4.opening import Marks, said_at
from app.pipeline.v4.voice import Piece, lay

M = material()
ALL = ((0, 71),)
MARKS = Marks(answer=(48, 53), strongest=((24, 29),))
# A bar lasts two seconds. Twelve bars of melody, then the drop, then a long body.
LONG = music.Beat("long", "/m/long.mp3", "ose", 120.0, (24.0,))
SHORT = music.Beat("court", "/m/court.mp3", "ose", 120.0, (8.5, 40.5), begins=0.5)


def clip(*pieces):
    pieces = list(pieces) or [Piece(24, 29), Piece(0, 17, wait=0.6), Piece(48, 59)]
    voice = lay(M, pieces)
    return Cut(Idea(0, "droit", "La boutique", pieces, voice, ALL), pieces, voice)


def laid(cut, beat, **more):
    pieces = music.under(cut, MARKS, beat, **more)["pieces"]
    for one, after in pairwise(pieces):
        assert one["at"] + one["to"] - one["from"] <= after["at"]
    return pieces


def ends(piece):
    return piece["at"] + piece["to"] - piece["from"]


def test_the_beat_falls_on_the_first_word_of_a_long_answer_and_is_silent_just_before():
    cut = clip()
    hit = said_at(cut.voice, MARKS.answer)
    silence = cut.voice.silences[0]
    assert silence.until == pytest.approx(hit, abs=0.1)
    waits, falls = laid(cut, LONG)
    assert waits["at"] == 0 and waits["thin"] is True
    assert ends(waits) == pytest.approx(1000 * silence.at, abs=1)
    assert (falls["at"], falls["from"]) == (pytest.approx(1000 * hit, abs=1), 24_000)
    assert "thin" not in falls
    # Without a silence before the answer it runs into the drop, in step: nothing is missing.
    waits, falls = laid(clip(Piece(24, 29), Piece(0, 17), Piece(48, 59)), LONG)
    assert ends(waits) == falls["at"] and waits["to"] == falls["from"]


def test_an_answer_said_in_one_breath_is_heard_bare_and_the_beat_falls_after_it():
    short = Marks(answer=(54, 56), strongest=MARKS.strongest)
    cut = clip(Piece(24, 29), Piece(0, 17, wait=0.4), Piece(54, 56))
    begins, after = music.falls_at(cut.voice, short)
    last = cut.voice.spoken[-1]
    assert after - begins < music.ONE_BREATH and after == last.until
    roomy = music.with_room(M, cut, short, LONG)
    waits, falls = music.under(roomy, short, LONG)["pieces"]
    assert ends(waits) == pytest.approx(1000 * cut.voice.silences[0].at, abs=1)
    assert falls["at"] == timeline.ms(roomy.voice.silences[-1].at)  # where the last picture begins
    # It has kept counting while it was silent: it comes back in time.
    assert falls["from"] - waits["to"] == pytest.approx(falls["at"] - ends(waits), abs=2)


def test_a_melody_too_short_goes_round_by_whole_bars_and_still_leads_to_the_drop():
    cut = clip(Piece(24, 29), Piece(0, 23), Piece(30, 47), Piece(48, 59))
    hit = said_at(cut.voice, MARKS.answer)
    assert hit > 8  # longer than the melody of this file
    *waits, falls = laid(cut, SHORT)
    assert waits[0]["at"] == 0 and falls["from"] == 8500
    for one, after in zip(waits, [*waits[1:], falls], strict=True):
        assert one["at"] + one["to"] - one["from"] == pytest.approx(after["at"], abs=1)
        assert one["to"] == pytest.approx(8500, abs=1)
    assert all(one["from"] >= 499 for one in waits)


def test_a_file_that_begins_with_its_beat_is_entered_further_on():
    """Its first drop has no music before it: a later one has."""
    beat = music.Beat("direct", "/m/direct.mp3", "se vante", 120.0, (0.0, 16.0, 64.0))
    waits, falls = laid(clip(), beat)
    assert falls["from"] == 16_000 and waits["thin"] is True


def test_after_the_last_word_it_is_heard_alone_and_the_clip_ends_on_a_beat():
    cut = clip()
    roomy = music.with_room(M, cut, MARKS, LONG)
    last = roomy.voice.spoken[-1].until
    assert [w.word for w in roomy.voice.spoken] == [w.word for w in cut.voice.spoken]
    assert music.TAIL - 0.05 <= roomy.voice.duration - last <= music.TAIL + 0.55
    beats = (roomy.voice.duration - said_at(roomy.voice, MARKS.answer)) / 0.5
    assert beats == pytest.approx(round(beats), abs=0.1)
    assert roomy.voice.silences[-1].until == pytest.approx(roomy.voice.duration)
    falls = laid(roomy, LONG)[-1]
    assert falls["at"] + falls["to"] - falls["from"] == round(1000 * roomy.voice.duration)


def test_it_is_louder_when_nobody_speaks_and_far_under_while_it_waits():
    waits, falls = laid(clip(), LONG)
    assert waits["under_db"] > falls["under_db"] > falls["alone_db"]
    assert waits["alone_db"] < waits["under_db"]
    soft = laid(clip(), LONG, balance=music.Balance(16, 11, 7))
    assert [p["under_db"] for p in soft] == [16, 11] and soft[1]["alone_db"] == 7


def test_an_answer_that_is_not_in_the_clip_gives_no_music():
    cut = clip(Piece(24, 29), Piece(0, 17))
    assert music.under(cut, MARKS, LONG) is None
    assert music.with_room(M, cut, MARKS, LONG) is cut


def test_only_a_beat_that_exists_is_given_and_silence_is_an_answer():
    clips = [music.Clip(name, "on entend", "la réponse") for name in ("a", "b", "c", "d")]
    beats = {"long": LONG}
    rows = [{"id": "a", "beat": "long"}, {"id": "b", "beat": None},
            {"id": "c", "beat": "tube de l'été"}, {"id": "z", "beat": "long"}]
    assert music.parse({"clips": rows}, clips, beats) == {"a": LONG}
    assert music.parse(None, clips, beats) == {}
    asked = music.system_prompt(beats)
    assert "« long », ose" in asked and "tube" not in asked


def test_the_catalogue_is_read_beside_its_files(tmp_path):
    assert music.read("") == {} and music.read(str(tmp_path)) == {}
    row = {"name": "long", "file": "long.mp3", "feels": "ose", "bpm": 120, "falls": [24],
           "source": "where it comes from"}
    (tmp_path / music.CATALOGUE).write_text(json.dumps({"beats": [row]}))
    (beat,) = music.read(str(tmp_path)).values()
    assert beat == music.Beat("long", str(tmp_path / "long.mp3"), "ose", 120.0, (24.0,))
