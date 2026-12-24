"""The time of each word, found again in the sound. The sentences are invented."""

import asyncio
import json
import shutil
import wave
from dataclasses import replace
from itertools import pairwise
from types import SimpleNamespace

import pytest
from structlog.testing import capture_logs

from app.models import Transcript, TranscriptSentence, TranscriptWord
from app.pipeline import sound_marks, word_clock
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


def times(words, loud, *hearings):
    """The times chosen when these ears heard the words too, dictation first."""
    ears = zip(word_clock._EARS.items(), hearings, strict=False)
    heard = {name: word_clock._recognised(words, other, doubt) for (name, doubt), other in ears}
    return word_clock.set_times(words, heard, loud)


# --- the words of one ear, found among the words of the other ---------------------


def places(words, heard):
    return {i: (t.start, t.end) for i, t in word_clock._recognised(words, heard, 0).items()}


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
    words = said(("on", 1, 1.2), ("recommence", 1.2, 1.8))
    heard = said(("on ", 60, 60.2), ("recommence", 60.2, 60.8))
    assert places(words, heard) == {}


def test_a_word_understood_in_part_has_no_time():
    words = said(("l'atelier", 1, 1.6), ("ferme", 1.6, 2))
    heard = said(("atelier ", 1.1, 1.6), ("ferme", 1.6, 2))
    assert set(places(words, heard)) == {1}


def test_the_less_two_ears_agree_on_a_word_the_less_its_time_is_worth():
    words = said(("trois", 1, 1.4), ("bateaux", 1.4, 2), ("rentrent", 2, 2.6))
    heard = said(("trois ", 1, 1.4), ("gâteaux ", 1.4, 2), ("rentrent", 2, 2.6))
    found = word_clock._recognised(words, heard, 0.07)
    assert found[0].doubt == found[2].doubt == 0.07 < found[1].doubt < 0.3


# --- the time that suits the sound ------------------------------------------------


def test_a_word_on_the_wrong_side_of_a_pause_goes_back_where_it_is_heard():
    # "demain" ends the sentence, one second before "alors"; the transcription put it after
    words = said(("on", 1, 1.2), ("part", 1.2, 1.5), ("demain", 2.6, 2.95), ("alors", 2.95, 3.4))
    loud = sound(5, (1, 1.9), (2.95, 3.4))
    heard = said(("on ", 1, 1.2), ("part ", 1.2, 1.5), ("demain ", 1.5, 1.92), ("alors", 2.9, 3.4))
    assert times(words, loud)[2][0] > 2.5, "the sound alone cannot know"
    assert times(words, loud, heard)[2] == pytest.approx((1.5, 1.9))


def test_a_word_stretched_over_a_pause_was_said_on_one_side_of_it():
    # 1.2 s for "donc", with a silence in the middle: nobody says it that slowly
    words = said(("voilà", 1, 1.4), ("donc", 1.4, 3), ("ensuite", 3, 3.5))
    loud = sound(5, (1, 1.4), (2.7, 3.5))
    assert times(words, loud)[1] == pytest.approx((2.7, 3))


def test_a_voice_that_no_word_explains_draws_the_word_that_was_heard_there():
    # both places are a voice; if "oui" is on the second, nothing says what the first one was
    words = said(("alors", 1, 1.4), ("oui", 3, 3.3), ("bien", 3.3, 3.6))
    loud = sound(5, (1, 1.4), (2, 2.3), (3, 3.6))
    heard = said(("alors ", 1, 1.4), ("oui ", 2, 2.3), ("bien", 3, 3.6))
    assert times(words, loud, heard)[1:] == [pytest.approx((2, 2.3)), pytest.approx((3, 3.6))]


def test_two_ears_against_the_transcription_win_over_one_that_is_alone():
    words = said(("le", 1, 1.2), ("premier", 1.2, 1.7), ("soir", 1.7, 2.1))
    loud = sound(4, (1, 3))
    right = said(("le ", 1, 1.2), ("premier ", 1.2, 1.7), ("soir", 1.7, 2.1))
    lost = said(("le ", 1, 1.2), ("premier ", 1.9, 2.4), ("soir", 2.4, 2.8))
    assert times(words, loud, right, lost)[1] == pytest.approx((1.2, 1.7))


def test_words_never_overlap_and_none_is_empty():
    words = said(("un", 1, 1.6), ("deux", 1.2, 1.5), ("trois", 1.3, 1.4), ("quatre", 1.35, 2))
    found = times(words, sound(3, (1, 2)))
    assert all(end - start >= 0.01 for start, end in found)
    assert all(a[1] <= b[0] for a, b in pairwise(found))


def test_after_the_end_of_the_sound_words_stay_where_they_were():
    words = said(("avant", 1, 1.4), ("après", 7, 7.4), ("fin", 7.4, 7.8))
    assert times(words, sound(3, (1, 1.4)))[1:] == [(7, 7.4), (7.4, 7.8)]


# --- the whole of it, with a tool that says what it is told -----------------------


SPOKEN = [(1.0, 1.9), (2.95, 3.4)]
WORDS = [("on", 1.0, 1.2), ("part", 1.2, 1.5), ("demain", 2.6, 2.95), ("alors", 2.95, 3.4)]
HEARD = [(" on", 1.0, 1.2), (" part", 1.2, 1.5), (" demain.", 1.5, 1.92), (" Alors", 2.9, 3.4)]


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
        here.log, = [line for line in logs if line["event"].startswith("word_clock.")]
        assert not (tmp_path / "sound.wav").exists(), "160 MB an hour: it does not stay"
        return found

    monkeypatch.setattr(word_clock, "decode_sound", decode)
    monkeypatch.setattr(word_clock, "envelope_of", lambda path: here.loud.data)
    here.answers, here.run = answers, run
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
    assert (found.words[2].start, found.words[2].end) == pytest.approx((1.5, 1.9))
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
    # another video in the same folder: it has another length
    episode.loud = sound(9, *SPOKEN)
    episode.run()
    assert len(episode.calls()) == 4


def test_each_word_finds_its_punctuation_again(episode):
    # seven seconds of silence went to one word: its sentence has to follow it
    episode.transcript.words[2:] = [TranscriptWord("demain", 9.0, 9.3),
                                    TranscriptWord("alors", 9.3, 9.8)]
    episode.transcript.sentences = [TranscriptSentence("On part demain.", 1.0, 9.3),
                                    TranscriptSentence("Alors ?", 9.3, 9.8)]
    episode.loud = sound(12, (1, 1.9), (9.3, 9.8))
    moved = {2: (6.4, 6.8), 3: (9.3, 9.8)}
    pieces = [(w.word, *moved.get(i, (w.start, w.end)))
              for i, w in enumerate(episode.transcript.words)]
    episode.answers("echo '" + json.dumps({"pieces": [
        {"text": f" {text}", "start": a, "end": b} for text, a, b in pieces]}) + "'")
    found = episode.run()
    assert punctuation_marks(found) == punctuation_marks(episode.transcript) == {2: ".", 3: "?"}


@pytest.mark.parametrize(("script", "reason"), [
    ("echo 'wordmap: the model of \"fr\" is not installed on this Mac' >&2; exit 3",
     "not installed"),
    ("exit 1", "exit 1"),
    ("echo 'not json'", "Expecting value"),
    ("echo '{}'", "pieces"),
    ("""echo '{"pieces": [{"text": "Bienvenue", "start": 0, "end": 1}]}'""", "0 of 4 words"),
    ("sleep 5", "timed out"),
])
def test_an_ear_that_fails_leaves_the_sound_and_says_why(episode, monkeypatch, script, reason):
    monkeypatch.setattr(word_clock, "_PATIENCE", (0.5, 0))
    episode.answers(script)
    found = episode.run()
    assert found.words[2].end == pytest.approx(2.99, abs=0.05), "nobody heard it elsewhere"
    assert found.words[1].start == pytest.approx(1.2) and len(found.words) == 4
    assert episode.log["log_level"] == "warning" and episode.log["heard"] == []
    assert set(episode.log["missing"]) == {"dictation", "transcriber"}
    assert all(reason in said for said in episode.log["missing"].values())


def test_one_ear_out_of_two_is_enough(episode):
    episode.answers(f"case \"$*\" in *transcriber*) exit 3;; esac\n{episode.heard}")
    assert episode.run().words[2].start == pytest.approx(1.5)
    assert episode.log["log_level"] == "info", "in English this is every video"
    assert episode.log["heard"] == ["dictation"] and set(episode.log["missing"]) == {"transcriber"}


def test_without_the_tool_or_the_language_the_sound_is_still_used(episode):
    episode.transcript.words[1] = replace(episode.transcript.words[1], end=2.6)
    episode.transcript.language = None
    found = episode.run()
    assert found.words[1].end == pytest.approx(1.9), "a word does not last through a silence"
    assert episode.calls() == [] and "language" in episode.log["missing"]["dictation"]


def test_a_sound_nobody_can_read_leaves_the_transcript_as_it_was(episode, tmp_path):
    episode.source = "broken.mp4"
    assert episode.run() is episode.transcript
    assert episode.log["log_level"] == "warning" and "Invalid data" in episode.log["reason"]


def test_a_clock_that_breaks_never_costs_a_video(episode, monkeypatch):
    monkeypatch.setattr(word_clock, "set_times", lambda *_: 1 / 0)
    assert episode.run() is episode.transcript
    assert "division by zero" in episode.log["reason"]


def test_nothing_said_nothing_heard(episode):
    empty = Transcript("", [])
    assert asyncio.run(word_clock.true_clock("video.mp4", empty, workdir=episode.workdir)) is empty
    assert episode.calls() == []


@needs_ffmpeg
def test_from_a_real_file(tmp_path, monkeypatch):
    monkeypatch.setattr(
        word_clock, "get_settings", lambda: SimpleNamespace(wordmap_bin=str(tmp_path / "none")))
    source, work = tmp_path / "e.wav", tmp_path / "work"
    work.mkdir()
    with wave.open(str(source), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        for loud in (0, 1, 0, 1, 0):
            out.writeframes((b"\x00\x20" * 8 + b"\x00\xe0" * 8) * 1000 * loud or bytes(32000))
    transcript = Transcript("oui non", [
        TranscriptWord("oui", 0.8, 2.6), TranscriptWord("non", 2.6, 4.2)], language="fr")
    found = asyncio.run(word_clock.true_clock(str(source), transcript, workdir=str(work)))
    assert [w.start for w in found.words] == pytest.approx([1, 3], abs=0.03)
    assert [w.end for w in found.words] == pytest.approx([2, 4], abs=0.03)
    assert list(work.iterdir()) == []


def test_the_doubts_are_ordered_as_they_were_measured():
    ears = word_clock._EARS
    assert ears["dictation"] < word_clock._OWN_DOUBT < ears["transcriber"]
    assert Time(0, 1, 0).doubt == 0
