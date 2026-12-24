"""Where the voice stops: levels, silences, words that swallowed one."""

import math
from array import array

import pytest

from app.models import Transcript, TranscriptWord
from app.pipeline import voice_clock as vc


def sound(*parts, rate=vc.SAMPLE_RATE):
    """(seconds, amplitude) runs of a 220 Hz tone."""
    samples = array("h")
    for seconds, amplitude in parts:
        for n in range(round(seconds * rate)):
            samples.append(round(amplitude * math.sin(2 * math.pi * 220 * n / rate)))
    return samples


def test_silences_are_judged_against_the_voice_around_them():
    loud = vc.quiet_runs(vc.frame_levels(sound((2, 9000), (0.5, 20), (2, 9000))))
    assert loud == [(2.0, 2.5)]
    # A quiet speaker is not a silence, and room tone under him still is one.
    soft = vc.quiet_runs(vc.frame_levels(sound((2, 500), (0.5, 10), (2, 500))))
    assert soft == [(2.0, 2.5)]
    # Music at the level of a murmur: nothing is quiet.
    assert vc.quiet_runs(vc.frame_levels(sound((2, 9000), (0.5, 3000), (2, 9000)))) == []


def test_a_click_does_not_end_a_silence_and_a_blink_is_not_one():
    clicked = vc.frame_levels(sound((1, 9000), (0.3, 5), (0.02, 9000), (0.3, 5), (1, 9000)))
    assert vc.quiet_runs(clicked) == [(1.0, 1.62)]
    assert vc.quiet_runs(vc.frame_levels(sound((1, 9000), (0.1, 5), (1, 9000)))) == []
    assert vc.quiet_runs(vc.frame_levels(sound((1, 9000), (0.4, 0)))) == [(1.0, 1.4)]


def said(*times):
    return Transcript("x", [TranscriptWord(f"m{i}", a, b) for i, (a, b) in enumerate(times)])


def test_a_word_gives_back_the_silence_it_swallowed():
    glued = said((0.0, 0.5), (0.5, 1.6), (1.6, 2.0))
    before = vc.settle_words(glued, [(0.5, 1.3)])
    assert [(w.start, w.end) for w in before.words] == [(0.0, 0.5), (1.3, 1.6), (1.6, 2.0)]
    after = vc.settle_words(glued, [(0.8, 1.6)])
    assert (after.words[1].start, after.words[1].end) == (0.5, 0.8)
    # A word that is all silence, or barely touched by one, stays as it was.
    for quiet in ([(0.45, 1.65)], [(1.5, 1.6)]):
        assert vc.settle_words(glued, quiet).words == glued.words


def test_a_word_timed_at_zero_can_be_told_from_its_neighbours():
    def spans(*times):
        words = vc.settle_words(said(*times), []).words
        return [(round(w.start, 3), round(w.end, 3)) for w in words]

    # The next word is the longer one, then the previous one, then there is a gap.
    assert spans((0.0, 0.1), (0.1, 0.1), (0.1, 0.5)) == [(0.0, 0.1), (0.1, 0.14), (0.14, 0.5)]
    assert spans((0.0, 0.4), (0.4, 0.4), (0.4, 0.5)) == [(0.0, 0.36), (0.36, 0.4), (0.4, 0.5)]
    assert spans((0.0, 0.4), (0.6, 0.6), (0.9, 1.0)) == [(0.0, 0.4), (0.6, 0.64), (0.9, 1.0)]
    assert spans((0.0, 0.0),) == [(0.0, 0.04)]


def test_a_word_stretched_over_speech_nobody_transcribed_is_cut_short():
    def spans(*words):
        transcript = Transcript("x", [TranscriptWord(*word) for word in words])
        return [(round(w.start, 2), round(w.end, 2))
                for w in vc.settle_words(transcript, []).words]

    # It closes a sentence: what follows is the hole.
    assert spans(("de", 0.0, 0.2), ("revenus.", 0.3, 13.0), ("C'est", 13.0, 13.4)) == [
        (0.0, 0.2), (0.3, 2.1), (13.0, 13.4)]
    # It opens one: the hole is before it.
    assert spans(("oui.", 0.0, 0.2), ("Mais", 2.0, 12.0), ("alors", 12.1, 12.5)) == [
        (0.0, 0.2), (10.6, 12.0), (12.1, 12.5)]
    # A long word said slowly stays whole.
    assert spans(("complètement.", 0.0, 1.9)) == [(0.0, 1.9)]


def test_a_pause_leaves_room_for_the_voice_to_die_out():
    # The ASR ends the word at 1.0; the voice is really gone at 1.3.
    pauses = vc.removable_pauses(said((0.0, 1.0), (2.0, 2.5)), [(1.3, 1.95)])
    start, end = pauses[0]
    assert start == pytest.approx(1.3 + vc.KEEP_AFTER_SECONDS)
    assert end == pytest.approx(1.95 - vc.KEEP_BEFORE_SECONDS)


def test_a_cut_never_leaves_more_than_the_edit_can_hold():
    # A breath then a silence far from the words: what is between them goes too.
    (start, end), = vc.removable_pauses(said((0.0, 1.0), (4.0, 4.5)), [(2.0, 3.0)]).values()
    assert 1.0 <= start <= 1.0 + vc.MAX_KEPT_AFTER_SECONDS
    assert 4.0 - vc.MAX_KEPT_BEFORE_SECONDS <= end <= 4.0


def test_under_music_only_a_long_gap_of_the_word_clock_is_cut():
    words = said((0.0, 1.0), (1.7, 2.0), (3.2, 3.5))
    for quiet in ([], None):
        assert list(vc.removable_pauses(words, quiet)) == [1]
    # Nor is a real but tiny silence worth a cut.
    assert vc.removable_pauses(said((0.0, 1.0), (1.2, 1.5)), [(1.0, 1.2)]) == {}


async def test_a_source_without_sound_is_not_an_error(tmp_path):
    silent = tmp_path / "nothing.mp4"
    silent.write_bytes(b"not a video")
    assert await vc.sound_levels(str(silent), workdir=str(tmp_path)) is None
    assert list(tmp_path.iterdir()) == [silent]
