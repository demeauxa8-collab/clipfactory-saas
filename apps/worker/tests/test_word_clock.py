"""The time of each word, found again in the sound. The sentences are invented."""

import asyncio
import json
import os
import shutil
import wave
from dataclasses import replace
from itertools import pairwise
from types import SimpleNamespace

import pytest
from structlog.testing import capture_logs

from app.models import Transcript, TranscriptSentence, TranscriptWord
from app.pipeline import asr_chunks, sound_marks, word_clock
from app.pipeline.phrases import punctuation_marks
from app.pipeline.v4.loudness import Loudness
from app.pipeline.word_clock import Time, Word

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="reads a real sound")


def said(*spoken: tuple[str, float, float]) -> list[Word]:
    return [Word(*word) for word in spoken]


def sound(seconds: float, *spoken: tuple[float, float]) -> Loudness:
    """An episode where a voice is heard during these times, and a quiet room the rest of it."""
    data = bytearray([40]) * round(seconds * 100)
    for start, end in spoken:
        data[round(start * 100):round(end * 100)] = bytes([160]) * round((end - start) * 100)
    return Loudness(bytes(data))


def late(words: list[Word], seconds: float) -> list[Word]:
    return [Word(text, start + seconds, end + seconds) for text, start, end in words]


def times(words, loud, **hearings):
    """The times chosen when these ears heard the words too. Without any: those of words that
    only the transcription heard."""
    heard = {name: word_clock._recognised(words, hearings[name])
             for name in word_clock._EARS if name in hearings}
    return word_clock.set_times(words, heard, loud)


def near(*expected):
    return pytest.approx(expected, abs=0.02)


# What each ear adds to the times of a word, as measured.
DICTATION, TRANSCRIBER = 0.015, 0.1


# --- the words of one ear, found among the words of the other ---------------------


def places(words, heard):
    return {i: (t.start, t.end) for i, t in word_clock._recognised(words, heard).items()}


def test_ears_that_do_not_cut_words_alike_still_meet():
    words = said(("C'est", 1, 1.4), ("aujourd'hui", 1.4, 2), ("à", 2, 2.1), ("70%,", 2.1, 3))
    heard = said(("c'", 1.1, 1.2), ("est ", 1.2, 1.4), ("aujourd\u2019hui à ", 1.4, 2.2),
                 ("70 ", 2.2, 2.6), ("% ", 2.6, 3.1))
    found = places(words, heard)
    assert found[0] == (1.1, 1.4), "from the first of its pieces to the last"
    assert found[1][0] == 1.4 and found[1][1] == pytest.approx(found[2][0])
    assert found[2][1] == pytest.approx(2.2), "two words in one piece share its time"
    assert found[3] == (2.2, 3.1), "a sign is said aloud: the word lasts as long as it does"


def test_a_number_cut_in_two_by_macos_is_one_word_again():
    pieces = said(("les ", 0, 0.2), ("5", 0.2, 0.4), ("00 ", 0.4, 0.6), ("000 ", 0.6, 0.9),
                  ("euros", 0.9, 1.2), (", ", 1.5, 1.5), ("là", 2, 2.2))
    assert [w.text.strip() for w in word_clock._whole(pieces)] == [
        "les", "500", "000", "euros", ",", "là"]
    found = places(said(("euros,", 0.8, 1.6)), word_clock._whole(pieces))
    assert found == {0: (0.9, 1.2)}, "a comma has a time and no sound"


def test_a_word_said_three_times_is_found_three_times_in_order():
    words = said(("non", 1, 1.3), ("non", 1.3, 1.6), ("non", 1.6, 1.9), ("jamais", 1.9, 2.4))
    heard = said(("non ", 1.05, 1.3), ("non ", 1.35, 1.6), ("non ", 1.65, 1.9), ("jamais", 2, 2.4))
    assert [places(words, heard)[i][0] for i in range(4)] == [1.05, 1.35, 1.65, 2]
    # one of the three went unheard: each of the two others keeps the closest one
    assert places(words, [heard[0], *heard[2:]]) == {
        0: (1.05, 1.3), 2: (1.65, 1.9), 3: (2, 2.4)}


def test_the_same_words_said_much_later_are_others():
    words = said(("on", 1, 1.2), ("recommence", 1.2, 1.8), ("demain", 9.8, 10.2))
    heard = said(("on ", 9, 9.2), ("recommence ", 9.2, 9.8), ("demain", 9.8, 10.2))
    assert set(places(words, heard)) == {2}


def test_an_accent_left_out_is_not_another_word():
    assert places(said(("À", 1, 1.1), ("bientôt", 1.1, 1.6)),
                  said(("a ", 1, 1.1), ("bientot", 1.1, 1.6))) == {0: (1, 1.1), 1: (1.1, 1.6)}


@pytest.mark.parametrize(("understood", "used"), [(12, True), (3, False)])
def test_an_ear_helps_in_a_noisy_street_and_not_when_it_heard_another_video(understood, used):
    words = [Word(f"{n}", n, n + 0.4) for n in range(40)]
    heard = [Word(text if n < understood else "xyz", a, b) for n, (text, a, b) in enumerate(words)]
    if used:
        assert set(range(understood)) <= set(places(words, heard))
    else:
        with pytest.raises(word_clock._Unheard, match="only 3 of 40 words"):
            places(words, heard)


def test_a_word_understood_in_part_has_no_time():
    words = said(("l'atelier", 1, 1.6), ("ferme", 1.6, 2))
    heard = said(("atelier ", 1.1, 1.6), ("ferme", 1.6, 2))
    assert set(places(words, heard)) == {1}


# --- the time that suits what every ear heard ---------------------------------------


# Seven words in one breath: the sound says nothing about where one ends and the next begins.
BREATH = said(("nous", 1, 1.2), ("partons", 1.2, 1.6), ("tous", 1.6, 1.85), ("demain", 1.85, 2.25),
              ("matin", 2.25, 2.6), ("en", 2.6, 2.7), ("bateau", 2.7, 3.1))


@pytest.mark.parametrize("lost", ["transcription", "dictation", "transcriber"])
def test_two_ears_that_agree_win_over_the_third(lost):
    ears = {"transcription": BREATH, "dictation": late(BREATH, DICTATION),
            "transcriber": late(BREATH, TRANSCRIBER)}
    ears[lost] = [*ears[lost][:3], *late(ears[lost][3:5], 0.8), *ears[lost][5:]]
    found = times(ears.pop("transcription"), sound(5, (1, 3.8)), **ears)
    assert found[3] == near(1.85, 2.25) and found[4] == near(2.25, 2.6)


def test_what_it_costs_to_believe_that_an_ear_is_wrong():
    ear = word_clock._Ear(late=0, blur=0.02, starts_early=11, starts_late=12, ends_early=13,
                          ends_late=14, elsewhere=15)

    def doubts(start, end):
        return pytest.approx(ear.doubts((10, 11), start, end))

    assert doubts(10, 11) == 0
    assert doubts(10.01, 10.99) == 1, "nobody is right to the hundredth"
    assert doubts(10.1, 11) == 5, "a little wrong costs less than wrong for good"
    assert doubts(10.5, 11) == 11 and doubts(9.5, 11) == 12
    assert doubts(10, 11.5) == 13 and doubts(10, 10.5) == 14
    assert doubts(9.5, 11.01) == 12.5, "wrong on one side, it is still believed on the other"
    assert doubts(20, 21) == 15


@pytest.mark.parametrize(("stretched_by", "short"), [
    ("transcription", (2.55, 2.9)), ("dictation", (2.55, 2.9)), ("dictation", (2, 2.35))])
def test_an_ear_that_stretches_a_word_is_wrong_more_often_than_one_that_cuts_it(
    stretched_by, short
):
    # one length is as unusual as the other for this word, and the voice never stops
    def heard(span):
        return said(("rien", 1, 1.3), ("extraordinairement", *span), ("bien", 2.9, 3.2))

    ears = {"transcription": heard(short), "dictation": heard(short), stretched_by: heard((2, 2.9))}
    found = times(ears["transcription"], sound(5, (1, 3.2)),
                  dictation=late(ears["dictation"], DICTATION))
    assert found[1] == near(*short)


def test_a_long_word_is_not_said_in_no_time():
    words = [*BREATH[:3], Word("administrativement", 1.85, 1.95), Word("fini", 2.95, 3.2)]
    whole = [*BREATH[:3], Word("administrativement", 1.85, 2.9), Word("fini", 2.95, 3.2)]
    found = times(words, sound(5, (1, 3.2)), dictation=late(whole, DICTATION))
    assert found[3] == near(1.85, 2.9)


def test_a_word_on_the_wrong_side_of_a_pause_goes_back_where_it_is_heard():
    # "demain" ends the sentence, one second before "alors"; the transcription put it after
    words = said(("on", 1, 1.2), ("part", 1.2, 1.5), ("demain", 2.6, 2.95), ("alors", 2.95, 3.4))
    loud = sound(5, (1, 1.9), (2.95, 3.4))
    heard = said(("on ", 1, 1.2), ("part ", 1.2, 1.5), ("demain ", 1.5, 1.92), ("alors", 2.9, 3.4))
    assert times(words, loud)[2][0] > 2.5, "the sound alone cannot know"
    assert times(words, loud, dictation=late(heard, DICTATION))[2] == near(1.5, 1.9)


def test_a_word_stretched_over_a_silence_does_not_last_through_it():
    words = said(("voilà", 1, 1.4), ("donc", 1.4, 3), ("ensuite", 3, 3.5))
    assert times(words, sound(5, (1, 1.4), (2.7, 3.6)))[1][0] == pytest.approx(2.7)


def test_the_end_of_another_word_and_a_pause_are_not_the_start_of_this_one():
    # it began on the tail of "alors", and counted the pause: a long word could last that long
    words = said(("alors", 1, 1.25), ("extraordinairement", 1.2, 2.5), ("bon", 2.5, 2.8))
    loud = sound(5, (1, 1.4), (1.7, 2.9))
    assert times(words, loud)[1][0] == pytest.approx(1.7)
    # a word that every ear heard whole has a hole in it, and keeps it
    whole = said(("alors", 1, 1.2), ("extraordinairement", 1.2, 2.5), ("bon", 2.5, 2.8))
    ears = {"dictation": late(whole, DICTATION), "transcriber": late(whole, TRANSCRIBER)}
    assert times(whole, loud, **ears)[1] == near(1.2, 2.5)


def test_a_hesitation_nobody_wrote_down_stays_out_of_the_next_word():
    # "euh" is heard at 2 s; the transcription counts it with "oui"
    words = said(("alors", 1, 1.4), ("oui", 2, 3.3), ("bien", 3.3, 3.6))
    heard = said(("alors ", 1, 1.4), ("oui ", 3, 3.3), ("bien", 3.3, 3.6))
    loud = sound(5, (1, 1.4), (2, 2.3), (3, 3.6))
    assert times(words, loud, dictation=late(heard, DICTATION))[1] == near(3, 3.3)


def speech(count: int, first: float = 1.0) -> list[Word]:
    """Words of 0.3 s, each its own number, in one breath."""
    return [Word(str(1000 + n), first + 0.3 * n, first + 0.3 * (n + 1)) for n in range(count)]


@pytest.mark.parametrize("own", [-0.12, 0.0, 0.05])
@pytest.mark.parametrize("ear", [("dictation", DICTATION), ("transcriber", TRANSCRIBER)])
def test_how_late_the_transcription_runs_is_read_in_the_video(own, ear):
    true, (name, lateness) = speech(40), ear
    heard = [word for word in late(true, lateness) if word.text != "1020"]
    found = times(late(true, own), sound(20, (0.5, 18)), **{name: heard})
    assert found[20] == near(*true[20][1:]), "even for a word that no other ear heard"


def test_an_ear_lost_from_end_to_end_says_nothing_of_the_transcription():
    true = speech(40)
    found = times(late(true, -0.12), sound(20, (0.5, 18)),
                  dictation=late(true, -2.5), transcriber=late(true, TRANSCRIBER))
    assert found[20] == near(*true[20][1:])


def test_the_words_on_each_side_of_a_joint_are_put_right():
    """A long sound is transcribed in chunks (asr_chunks.py), by providers whose times do not run
    alike: here one is early and the other late, and both heard the twelve seconds they share."""
    true, cut = speech(600), 91.0

    def chunk(words, own):
        found = [TranscriptWord(*word) for word in late(words, own)]
        return Transcript("", found, language="fr", sentences=[
            TranscriptSentence(" ".join(w.word for w in found), found[0].start, found[-1].end)])

    joined, _ = asr_chunks.join(chunk(true[:320], -0.12), chunk(true[280:], 0.05), cut)
    words = [Word(word.word, word.start, word.end) for word in joined.words]
    assert [word.text for word in words] == [word.text for word in true]
    alone = {"1200", "1290", "1310", "1400"}  # only the transcription heard these
    heard = [word for word in late(true, DICTATION) if word.text not in alone]
    found = times(words, sound(200, (0.5, 190)), dictation=heard)
    assert all(time == near(word.start, word.end) for word, time in zip(true, found, strict=True))


def test_an_ear_that_loses_the_time_for_a_while_takes_no_word_along():
    true = speech(600)
    heard = late(true, DICTATION)
    heard[100:400] = late(heard[100:400], -2.5)
    found = times(true, sound(200, (0.5, 190)), dictation=heard)
    assert all(time == near(word.start, word.end)
               for word, time in zip(true, found, strict=True))


def test_what_two_words_share_is_cut_in_the_middle():
    words = said(("un", 1, 1.6), ("deux", 1.2, 2))
    (_, end), (start, _) = times(words, sound(3, (0.5, 2.5)))
    assert start == end == pytest.approx(1.4)


def test_words_never_overlap_and_none_is_empty():
    words = said(("un", 1, 1.6), ("deux", 1.2, 1.5), ("trois", 1.3, 1.4), ("quatre", 1.35, 2))
    found = times(words, sound(3, (1, 2)))
    assert all(end - start >= 0.01 for start, end in found)
    assert all(a[1] <= b[0] for a, b in pairwise(found))


def test_the_least_doubtful_time_gives_way_to_the_words_around():
    first = [Time(2, 2.3, 0)]
    assert word_clock._follow([first, [Time(2.1, 2.5, 0), Time(2.3, 2.5, 3)]])[1].start == 2.3
    assert word_clock._follow([first, [Time(2.25, 2.5, 0), Time(2.3, 2.5, 3)]])[1].start == 2.25
    # a word is not said before the one it follows, whatever the price
    before = [Time(1.95, 2.35, 0), Time(2.3, 2.6, 20)]
    assert word_clock._follow([first, before])[1].start == 2.3
    # and what comes later may change what came first
    late_or_early = [Time(2, 2.6, 0), Time(1.5, 2, 1)]
    assert word_clock._follow([late_or_early, [Time(2, 2.3, 0)]]) == [Time(1.5, 2, 1),
                                                                    Time(2, 2.3, 0)]


def test_a_sound_that_stops_before_the_words_do():
    words = said(("avant", 1, 1.4), ("coupé", 2.6, 3.5), ("après", 7, 7.4), ("fin", 7.4, 7.8))
    found = times(words, sound(3, (1, 1.4), (2.6, 3)))
    assert found[1][1] == pytest.approx(3), "a word does not last longer than the sound"
    assert found[2][1] - found[2][0] == pytest.approx(0.4), "nothing is known about the others"
    assert found[2] == pytest.approx((7, 7.4), abs=0.15)


# --- the whole of it, with a tool that says what it is told -----------------------


SPOKEN = [(1.0, 1.9), (2.95, 3.4)]
WORDS = [("on", 1.0, 1.2), ("part", 1.2, 1.5), ("demain", 2.6, 2.95), ("alors", 2.95, 3.4)]
SAID_AT_THE_END = ("word_clock.set", "word_clock.not_set")
HEARD = [(" on", 1.0, 1.2), (" part", 1.2, 1.5), (" demain.", 1.52, 1.92), (" Alors", 2.9, 3.4)]


@pytest.fixture
def episode(tmp_path, monkeypatch):
    """A video, its transcript, and a speech tool that is a shell script writing down its calls."""
    calls, tool = tmp_path / "calls", tmp_path / "wordmap"
    monkeypatch.setattr(word_clock, "get_settings", lambda: SimpleNamespace(wordmap_bin=str(tool)))

    async def decode(source, workdir):
        if source == "broken.mp4":
            raise sound_marks.FFmpegError("the sound cannot be read: Invalid data")
        path = tmp_path / "sound.wav"
        path.write_bytes(b"decoded")
        return str(path)

    here = SimpleNamespace(
        source="video.mp4", workdir=str(tmp_path / "work"), loud=sound(5, *SPOKEN),
        transcript=Transcript(
            "On part demain. Alors", [TranscriptWord(*word, probability=0.9) for word in WORDS],
            language="french",
            sentences=[TranscriptSentence("On part demain.", 1.0, 2.95),
                       TranscriptSentence("Alors", 2.95, 3.4)],
        ),
    )

    def answers(script: str) -> None:
        tool.write_text(f"#!/bin/sh\necho \"$@\" >> {calls}\n{script}\n")
        tool.chmod(0o755)

    def run():
        with capture_logs() as logs:
            found = asyncio.run(
                word_clock.true_clock(here.source, here.transcript, workdir=here.workdir))
        here.log, = [line for line in logs if line["event"] in SAID_AT_THE_END]
        assert not (tmp_path / "sound.wav").exists(), "160 MB an hour: it does not stay"
        return found

    monkeypatch.setattr(word_clock, "decode_sound", decode)
    monkeypatch.setattr(word_clock, "envelope_of", lambda path: here.loud.data)
    here.answers, here.run, here.tool = answers, run, tool
    here.calls = lambda: calls.read_text().splitlines() if calls.exists() else []
    pieces = [{"text": text, "start": start, "end": end} for text, start, end in HEARD]
    here.heard = f"echo '{json.dumps({'locale': 'fr_FR', 'pieces': pieces})}'"
    answers(here.heard)
    return here


def test_only_the_times_change(episode):
    found = episode.run()
    assert [replace(w, start=0, end=0) for w in found.words] == [
        replace(w, start=0, end=0) for w in episode.transcript.words]
    assert (found.text, found.language) == (episode.transcript.text, "french")
    assert (found.words[2].start, found.words[2].end) == near(1.5, 1.9)
    assert episode.transcript.words[2].start == 2.6, "the transcript it was given is not touched"
    assert (episode.log["log_level"], episode.log["moved"]) == ("info", 1)


def test_both_ears_are_asked_in_the_language_of_the_transcript(episode):
    episode.run()
    asked = [call.rsplit(" ", 1)[0] for call in episode.calls()]
    assert asked == [f"--language french --model {model}" for model in ("dictation", "transcriber")]


def test_what_was_heard_is_not_listened_to_again(episode):
    first = episode.run()
    episode.answers("exit 1")
    assert episode.run() == first
    assert len(episode.calls()) == 2, "once for each ear"


def test_another_video_or_another_language_is_listened_to(episode):
    episode.run()
    episode.loud = sound(9, *SPOKEN)
    episode.run()
    assert len(episode.calls()) == 4
    episode.transcript.language = "english"
    episode.run()
    assert len(episode.calls()) == 6 and "--language english" in episode.calls()[-1]


def test_only_an_answer_that_can_be_read_is_kept(episode, tmp_path):
    episode.answers("echo '{}'")
    episode.run()
    episode.answers(episode.heard)
    first = episode.run()
    assert episode.log["heard"] == {"dictation": 1.0, "transcriber": 1.0}
    # what an older version kept is not worth a video without its clock
    for kept in (tmp_path / "work").glob("heard_*.json"):
        kept.write_text(json.dumps({"seconds": 5.0, "language": "french", "pieces": [[1, 2]]}))
    assert episode.run() == first and set(episode.log["heard"]) == {"dictation", "transcriber"}
    assert len(episode.calls()) == 6


def test_each_word_finds_its_punctuation_again(episode):
    # a sentence of one word was put two seconds too early: it has to follow its word
    episode.transcript.words[2:] = [TranscriptWord("demain", 1.5, 1.9),
                                    TranscriptWord("alors", 2.4, 2.8)]
    episode.transcript.sentences = [TranscriptSentence("On part demain.", 1.0, 1.9),
                                    TranscriptSentence("Alors ?", 2.4, 2.8)]
    episode.loud = sound(6, (1, 1.9), (4.4, 4.8))
    moved = {3: (4.415, 4.815)}
    pieces = [(w.word, *moved.get(i, (w.start, w.end)))
              for i, w in enumerate(episode.transcript.words)]
    episode.answers("echo '" + json.dumps({"pieces": [
        {"text": f" {text}", "start": a, "end": b} for text, a, b in pieces]}) + "'")
    found = episode.run()
    assert punctuation_marks(found) == punctuation_marks(episode.transcript) == {2: ".", 3: "?"}
    assert [s.start for s in found.sentences] == pytest.approx([1, 4.4], abs=0.03)
    assert [s.end for s in found.sentences] == pytest.approx([1.9, 4.8], abs=0.03)


@pytest.mark.parametrize(("script", "reason"), [
    (None, "cannot start wordmap"),
    ("echo 'wordmap: the model of \"fr\" is not installed on this Mac' >&2; exit 3",
     "not installed"),
    ("exit 1", "exit 1"),
    ("echo 'not json'", "Expecting value"),
    ("echo '{}'", "pieces"),
    ("""echo '{"pieces": [{"text": "Bienvenue", "start": 0, "end": 1}]}'""", "0 of 4 words"),
    ("sleep 5", "timed out"),
])
def test_when_macos_hears_nothing_the_words_stay_where_they_were(
    episode, monkeypatch, script, reason
):
    monkeypatch.setattr(word_clock, "_PATIENCE", (0.5, 0))
    if script:
        episode.answers(script)
    else:
        episode.tool.unlink()
    assert episode.run() is episode.transcript, "the sound alone does no better"
    assert (episode.log["log_level"], episode.log["event"]) == ("warning", "word_clock.not_set")
    assert set(episode.log["missing"]) == {"dictation", "transcriber"}
    assert all(reason in said for said in episode.log["missing"].values())


@pytest.mark.parametrize(("missing", "level"), [("transcriber", "info"), ("dictation", "warning")])
def test_one_ear_out_of_two_is_enough(episode, missing, level):
    episode.answers(f"case \"$*\" in *{missing}*) exit 3;; esac\n{episode.heard}")
    assert episode.run().words[2].start == pytest.approx(1.5, abs=0.1)
    assert set(episode.log["missing"]) == {missing} and missing not in episode.log["heard"]
    assert episode.log["log_level"] == level, "in English every video goes without the second one"


def test_nobody_is_asked_to_hear_a_language_the_transcription_does_not_say(episode):
    episode.transcript.language = None
    assert episode.run() is episode.transcript
    assert episode.calls() == [] and "language" in episode.log["missing"]["dictation"]


def test_a_sound_nobody_can_read_leaves_the_transcript_as_it_was(episode, tmp_path):
    episode.source = "broken.mp4"
    assert episode.run() is episode.transcript
    assert episode.log["log_level"] == "warning" and "Invalid data" in episode.log["reason"]


def test_a_worker_that_stops_leaves_neither_the_sound_nor_the_tool(episode, tmp_path):
    episode.answers(f"echo $$ > {tmp_path}/tool; exec sleep 30")

    async def stopped_half_way():
        clock = asyncio.create_task(
            word_clock.true_clock(episode.source, episode.transcript, workdir=episode.workdir))
        while not (tmp_path / "tool").exists() or not (tmp_path / "tool").read_text():
            await asyncio.sleep(0.01)
        clock.cancel()
        with pytest.raises(asyncio.CancelledError):
            await clock

    asyncio.run(stopped_half_way())
    assert not (tmp_path / "sound.wav").exists()
    with pytest.raises(ProcessLookupError):
        os.kill(int((tmp_path / "tool").read_text()), 0)


def test_a_clock_that_breaks_never_costs_a_video(episode, monkeypatch):
    monkeypatch.setattr(word_clock, "set_times", lambda *_: 1 / 0)
    assert episode.run() is episode.transcript
    assert "division by zero" in episode.log["reason"]


def test_nothing_said_nothing_heard(episode):
    empty = Transcript("", [], language="french")
    assert asyncio.run(word_clock.true_clock("video.mp4", empty, workdir=episode.workdir)) is empty
    assert episode.calls() == []


@needs_ffmpeg
def test_from_a_real_file(tmp_path, monkeypatch):
    source, work, tool = tmp_path / "e.wav", tmp_path / "work", tmp_path / "wordmap"
    monkeypatch.setattr(word_clock, "get_settings", lambda: SimpleNamespace(wordmap_bin=str(tool)))
    heard = {"pieces": [{"text": "Oui ", "start": 0.7, "end": 2.3},
                        {"text": "non.", "start": 2.8, "end": 4.4}]}
    tool.write_text(f"#!/bin/sh\necho '{json.dumps(heard)}'\n")
    tool.chmod(0o755)
    with wave.open(str(source), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        for loud in (0, 1, 0, 1, 0):
            out.writeframes((b"\x00\x20" * 8 + b"\x00\xe0" * 8) * 1000 * loud or bytes(32000))
    transcript = Transcript("oui non", [
        TranscriptWord("oui", 0.8, 2.6), TranscriptWord("non", 2.6, 4.2)], language="fr")
    found = asyncio.run(word_clock.true_clock(str(source), transcript, workdir=str(work)))
    assert [w.start for w in found.words] == pytest.approx([1, 3], abs=0.03)
    assert [w.end for w in found.words] == pytest.approx([2, 4], abs=0.03)
    assert {path.suffix for path in work.iterdir()} == {".json"}, "the decoded sound is gone"
