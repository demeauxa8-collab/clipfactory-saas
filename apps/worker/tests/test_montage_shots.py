"""From the story to the shots: dead air, picture sizes, rhythm, windows. No model call."""

from itertools import pairwise

import pytest
from montage_story import EPISODE, example_transcript, silences, talk

from app.models import Transcript, TranscriptWord
from app.pipeline import montage_shots as ms
from app.pipeline.montage_shots import Plan
from app.pipeline.phrases import punctuation_marks
from app.pipeline.treatments import ShotLabel, ShotSound, ZoomKey

SHOP = talk(EPISODE)


def speech(*lengths, silence=0.6):
    """Runs of half-second words with the same silence between two runs."""
    words, t = [], 0.0
    for length in lengths:
        for _ in range(length):
            words.append(TranscriptWord(f"mot{len(words)}", t, t + 0.5))
            t += 0.5
        t += silence
    return Transcript("x", words, language="fr")


def shots_of(plans, transcript, *, pauses=None, **options):
    pauses = silences(transcript) if pauses is None else pauses
    return ms.lay_out(plans, transcript, punctuation_marks(transcript), pauses, **options)


def bounds(shots):
    return [(shot.first, shot.last) for shot in shots]


# --- dead air ---------------------------------------------------------------------


def test_dead_air_is_cut_and_nothing_that_is_said_leaves():
    voice = speech(6, 6, 6)
    shots = shots_of([Plan(0, 17, "setup")], voice)
    assert bounds(shots) == [(0, 5), (6, 11), (12, 17)] and {s.part for s in shots} == {0}
    windows = ms.shot_windows(shots, voice, silences(voice))
    # Of the 0.6 s between two runs, a tenth or two is left.
    kept = [0.6 - (after - before) for (_, before), (after, _) in pairwise(windows)]
    assert all(0.1 <= silence <= 0.2 for silence in kept)
    assert ms.timeline_seconds(shots, windows) < 9.0 + 0.7


def test_a_pause_is_kept_where_it_works():
    voice = speech(6, 6, 6)
    # In a plan that breathes, before the answer, next to a bleep, under a label.
    assert bounds(shots_of([Plan(0, 17, "aveu", breathe=True)], voice)) == [(0, 17)]
    assert bounds(shots_of([Plan(0, 17, "reveal")], voice, answer=12)) == [(0, 5), (6, 17)]
    assert bounds(shots_of([Plan(0, 17, "teaser", hidden=[6])], voice)) == [(0, 11), (12, 17)]
    label = ShotLabel("Lyon, il y a dix ans, un", 4)
    labelled = shots_of([Plan(0, 17, "setup", label=label)], voice)
    assert bounds(labelled) == [(0, 11), (12, 17)] and labelled[0].label == label
    # A silence nobody would sit through is cut even in a plan that breathes.
    empty = speech(6, 6, silence=1.6)
    assert bounds(shots_of([Plan(0, 11, "aveu", breathe=True)], empty)) == [(0, 5), (6, 11)]


def test_the_silence_before_the_answer_is_shortened_when_it_is_endless():
    voice = speech(6, 6, silence=2.5)
    pauses = silences(voice)
    shots = shots_of([Plan(0, 11, "reveal")], voice, answer=6)
    (_, waits), (lands, _) = ms.shot_windows(shots, voice, pauses, answer=6)
    assert waits - 3.0 == pytest.approx(ms.MAX_POST_SECONDS)
    assert 5.5 - lands == pytest.approx(ms.MAX_PRE_SECONDS)     # 0.65 s of suspense in all


def test_no_shot_is_a_glitch():
    # One word alone between two silences goes with the closer neighbour.
    words = [*speech(6).words, TranscriptWord("oui", 3.4, 3.7), *(
        TranscriptWord(f"fin{i}", 4.4 + i * 0.5, 4.9 + i * 0.5) for i in range(6))]
    voice = Transcript("x", words, language="fr")
    assert bounds(shots_of([Plan(0, 12, "setup")], voice)) == [(0, 6), (7, 12)]


def test_a_halting_speaker_keeps_the_shorter_pauses_rather_than_too_many_shots():
    halting = speech(*[2] * 40, silence=0.5)
    shots = shots_of([Plan(0, 79, "setup")], halting)
    assert len(shots) <= ms.MAX_SHOTS
    assert [i for shot in shots for i in range(shot.first, shot.last + 1)] == list(range(80))


# --- what the picture does ---------------------------------------------------------


def test_every_jump_cut_changes_the_size_of_the_picture():
    voice = speech(6, 6, 6, 6)
    shots = shots_of([Plan(0, 23, "setup")], voice)
    assert [shot.zooms for shot in shots] == [
        [], [ZoomKey(6, ms.STEP_SCALE)], [], [ZoomKey(18, ms.STEP_SCALE)]]


def test_a_zoom_near_a_cut_lands_on_it_and_one_after_it_is_seen():
    voice = speech(6, 6, 6)
    punch = [ZoomKey(7, 1.2, ms.PUNCH_MS), ZoomKey(16, 1.15, ms.PUNCH_MS)]
    shots = shots_of([Plan(0, 17, "setup", zooms=punch)], voice)
    assert shots[1].zooms == [ZoomKey(6, 1.2, ms.PUNCH_MS)]
    assert shots[2].zooms == [ZoomKey(16, 1.15, ms.PUNCH_MS)]     # from full size
    # From full size the cut alone goes closer: a zoom to that size would not be seen.
    late = shots_of([Plan(0, 11, "setup", zooms=[ZoomKey(9, 1.15, ms.PUNCH_MS)])], voice)
    assert late[1].zooms == [ZoomKey(9, 1.15, ms.PUNCH_MS)]


def test_a_slow_zoom_goes_on_across_the_cuts():
    voice = speech(4, 4, 4)
    shots = shots_of([Plan(0, 11, "tension", zooms=[ZoomKey(0, 1.3, 4_000)])], voice)
    assert shots[0].zooms == [ZoomKey(0, 1.3, 4_000)]             # half of it is seen
    closer, goes_on = shots[1].zooms
    assert closer.at_word_id == 4 and 1.15 < closer.scale < 1.25 and closer.ease_ms == 0
    assert (goes_on.at_word_id, goes_on.scale) == (5, 1.3) and 1_900 <= goes_on.ease_ms <= 2_100
    # Once there, the next cut steps back: a picture at the same size would jump.
    assert shots[2].zooms == []


def test_nothing_is_compared_across_a_transition():
    voice = speech(6, 6)
    plain = shots_of([Plan(0, 5, "teaser"), Plan(6, 11, "setup")], voice)
    assert plain[1].zooms == [ZoomKey(6, ms.STEP_SCALE)]
    for tools in ({"out": "rewind"}, {"hold_ms": 400}):
        moved = shots_of([Plan(0, 5, "teaser", **tools), Plan(6, 11, "setup")], voice)
        assert moved[1].zooms == []


def test_a_picture_never_stays_still_for_long():
    still, = shots_of([Plan(0, 23, "aveu")], SHOP, pauses={})      # 11.9 s without a zoom
    assert [k.scale for k in still.zooms] == [ms.STEP_SCALE, 1.0, ms.STEP_SCALE]  # in, out, in
    assert all(k.at_word_id % 6 == 0 and k.ease_ms == 0 for k in still.zooms)  # on a clause
    closer = ms.lay_out([Plan(0, 5, "a"), Plan(12, 35, "b")], SHOP, punctuation_marks(SHOP), {})
    assert [k.scale for k in closer[1].zooms][:3] == [ms.STEP_SCALE, 1.0, ms.STEP_SCALE]


# --- tools follow their words --------------------------------------------------------


def test_each_tool_goes_to_the_shot_that_says_its_word():
    voice = speech(6, 6, 6)
    whole = Plan(0, 17, "reveal", look="mono", hold_ms=400, out="flash", speed=1.1, big=[14],
                 sounds=[ShotSound("impact", 15)], label=ShotLabel("Lyon", 7), hidden=[2])
    first, second, last = shots_of([whole], voice)
    assert (first.hidden, second.label.text, last.big) == ([2], "Lyon", [14])
    assert last.sounds == [ShotSound("impact", 15)] and not first.sounds
    # The freeze and the way out are the end of the plan, the look and speed all of it.
    assert [(s.hold_ms, s.out) for s in (first, second, last)] == [
        (0, "hard_cut"), (0, "hard_cut"), (400, "flash")]
    assert {(s.look, s.speed, s.role) for s in (first, second, last)} == {("mono", 1.1, "reveal")}


# --- windows ----------------------------------------------------------------------


def test_windows_stay_in_the_silence_around_their_words():
    transcript = example_transcript()
    words, pauses = transcript.words, silences(transcript)
    story = [Plan(166, 173, "teaser", out="rewind"), Plan(100, 139, "setup", skips=[(117, 123)]),
             Plan(140, 207, "reveal")]
    shots = shots_of(story, transcript, answer=204)
    for shot, (start, end) in zip(
        shots, ms.shot_windows(shots, transcript, pauses, answer=204), strict=True
    ):
        first, last = words[shot.first], words[shot.last]
        assert words[shot.first - 1].end - 0.001 <= start <= first.start + 0.001
        assert first.start - start <= ms.MAX_PRE_SECONDS + 0.001
        assert last.end - 0.001 <= end <= last.end + ms.MAX_POST_SECONDS + 0.001
        if shot.last + 1 < len(words):
            assert end <= words[shot.last + 1].start + 0.001


def test_without_a_measured_silence_the_word_clock_decides():
    tight = Transcript("x", [TranscriptWord(f"m{i}", i * 0.5, i * 0.5 + 0.4) for i in range(20)])
    (start, end), = ms.shot_windows([Plan(4, 9, "a")], tight, {})
    assert (start, end) == (pytest.approx(1.9), pytest.approx(4.95))   # half of the next gap
    (_, end), = ms.shot_windows([Plan(4, 9, "a")], tight, {}, end_pause_ms=20)
    assert end == pytest.approx(4.98)                                  # the pause, measured
    (_, end), = ms.shot_windows([Plan(4, 19, "a")], tight, {})
    assert end == pytest.approx(9.9 + ms.BLIND_POST_SECONDS)           # nothing after it
