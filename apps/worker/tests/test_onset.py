"""First-syllable leads: silence when the ASR leaves room, the audio's own
attack when it does not, the ASR start when the audio cannot decide."""

import math
import random
import shutil
import wave
from array import array
from dataclasses import replace
from pathlib import Path

import pytest

from app.models import MontageCandidate, MontageSegment, Transcript, TranscriptWord
from app.pipeline import onset
from app.pipeline.clip_render import ClipRejected, prepare_candidate_edit
from app.pipeline.edl import (
    EditIntentPlan,
    EditShotIntent,
    EDLValidationError,
    compile_edit_intent,
)
from app.pipeline.edl_render import EDLRenderError, compile_ffmpeg_render_plan

SR = onset.SAMPLE_RATE


def _signal(spans, *, seconds, noise_db=-70.0, seed=7):
    """PCM with tones over (start, end, dBFS) spans and a quiet noise floor."""
    rng = random.Random(seed)
    noise = 32767 * 10 ** (noise_db / 20)
    samples = []
    for n in range(round(seconds * SR)):
        t = n / SR
        value = rng.uniform(-noise, noise)
        for start, end, level_db in spans:
            if start <= t < end:
                value += 32767 * 10 ** (level_db / 20) * math.sin(2 * math.pi * 220 * t)
        samples.append(max(-32768, min(32767, round(value))))
    return samples


def test_levels_of_silence_and_of_a_full_scale_tone():
    quiet = onset.frame_levels_db([0] * 800)
    assert quiet and all(db == pytest.approx(-120.0) for _t, db in quiet)
    tone = [round(32767 * math.sin(2 * math.pi * 400 * n / SR)) for n in range(1600)]
    levels = onset.frame_levels_db(tone)
    assert all(db == pytest.approx(-3.0, abs=0.3) for _t, db in levels)


def test_late_asr_start_moves_back_to_the_measured_attack():
    # previous word until 0.10 s, a 60 ms pause, the next word from 0.16 s; the
    # ASR claims the next word starts at 0.22 s (60 ms late).
    levels = onset.frame_levels_db(
        _signal([(0.0, 0.10, -12.0), (0.16, 0.45, -12.0)], seconds=0.45)
    )
    found, reason = onset.find_acoustic_onset(levels, asr_start_s=0.22, lower_bound_s=0.10)
    assert reason == "valley"
    assert 0.145 <= found <= 0.162  # at the attack, never before the pause ends


def test_coarticulated_join_without_valley_keeps_the_asr_start():
    levels = onset.frame_levels_db(_signal([(0.0, 0.45, -12.0)], seconds=0.45))
    assert onset.find_acoustic_onset(levels, asr_start_s=0.22, lower_bound_s=0.10) == (
        None, "no_clear_valley",
    )


def test_quiet_asr_start_means_nothing_of_the_word_is_lost():
    levels = onset.frame_levels_db(
        _signal([(0.0, 0.10, -12.0), (0.26, 0.45, -12.0)], seconds=0.45)
    )
    assert onset.find_acoustic_onset(levels, asr_start_s=0.22, lower_bound_s=0.10)[1] == (
        "asr_start_already_quiet"
    )


def test_a_dip_inside_the_previous_word_is_out_of_reach():
    # The only valley (0.04-0.07) lies before the search bound: the previous
    # word's body is never reopened to rescue the next word's attack.
    levels = onset.frame_levels_db(
        _signal([(0.0, 0.04, -12.0), (0.07, 0.45, -12.0)], seconds=0.45)
    )
    assert onset.find_acoustic_onset(levels, asr_start_s=0.22, lower_bound_s=0.12)[0] is None


def test_the_latest_point_of_a_pause_is_the_onset():
    levels = onset.frame_levels_db(
        _signal([(0.0, 0.08, -12.0), (0.20, 0.45, -12.0)], seconds=0.45)
    )
    found, _reason = onset.find_acoustic_onset(levels, asr_start_s=0.24, lower_bound_s=0.08)
    assert 0.185 <= found <= 0.202


def test_a_flat_quiet_word_cannot_anchor_an_onset():
    levels = onset.frame_levels_db(_signal([], seconds=0.45))
    assert onset.find_acoustic_onset(levels, asr_start_s=0.22, lower_bound_s=0.10)[1] == (
        "first_word_too_quiet"
    )


def _write_wav(path: Path, samples) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SR)
        handle.writeframes(array("h", samples).tobytes())


def _words(*spans):
    return [TranscriptWord(f"w{i}", start, end) for i, (start, end) in enumerate(spans)]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")
@pytest.mark.asyncio
async def test_decide_leads_on_real_audio(tmp_path):
    # Audio: word 0 sounds 0.20-0.94 s, word 1 really starts at 1.00 s. The ASR
    # packs them at 1.06 s (word 1 is 60 ms late, gap 0). Word 2 follows a real
    # 400 ms pause.
    audio = _signal(
        [(0.20, 0.94, -12.0), (1.00, 1.60, -12.0), (2.00, 2.50, -12.0)], seconds=3.0
    )
    source = tmp_path / "source.wav"
    _write_wav(source, audio)
    transcript = Transcript("w0 w1 w2", _words((0.20, 1.06), (1.06, 1.60), (2.00, 2.50)))
    segments = [
        MontageSegment("single", 1.06, 1.80),  # gap 0 ms: onset needed
        MontageSegment("single", 1.95, 2.70),  # gap 400 ms, window lead 50 ms
    ]
    leads = await onset.decide_leads(
        source=str(source), transcript=transcript, segments=segments, workdir=str(tmp_path)
    )
    assert leads[0].method == "acoustic_onset"
    assert 985 <= leads[0].onset_ms <= 1002 and leads[0].pre_roll_ms == 0
    assert 58 <= leads[0].lead_ms <= 75
    assert leads[1] == onset.LeadDecision("silence", 80, None, 400, 80)
    assert not list(tmp_path.glob("onset_*"))  # decode scratch files removed


@pytest.mark.asyncio
async def test_unreadable_audio_keeps_the_asr_start_and_says_why(tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"not media")
    transcript = Transcript("w0 w1", _words((0.0, 1.0), (1.0, 2.0)))
    leads = await onset.decide_leads(
        source=str(source), transcript=transcript,
        segments=[MontageSegment("single", 1.0, 2.0)], workdir=str(tmp_path),
    )
    assert leads[0].method == "asr" and leads[0].onset_ms is None
    assert leads[0].reason.startswith("audio_unreadable")


@pytest.mark.asyncio
async def test_black_guarded_start_and_first_word_are_left_alone(tmp_path):
    transcript = Transcript("w0 w1", _words((0.5, 1.0), (1.0, 2.0)))
    leads = await onset.decide_leads(
        source="unused", transcript=transcript,
        segments=[MontageSegment("single", 0.45, 1.0), MontageSegment("single", 0.98, 2.0)],
        guarded_segments=frozenset({1}), workdir=str(tmp_path),
    )
    assert leads[0] == onset.LeadDecision("silence", 80, None, 500, 80)
    assert leads[1].method == "black_guard" and leads[1].pre_roll_ms == 20


def _transcript():
    return Transcript(
        "alpha bravo charlie delta",
        _words((0.00, 0.50), (0.50, 1.00), (1.00, 4.00), (4.00, 5.00)),
    )


def _plan(**shot):
    return EditIntentPlan(
        "2.0", "thesis", (EditShotIntent(shot_id="s", role="hook", **shot),)
    )


def test_edl_starts_exactly_at_a_valid_onset():
    edl = compile_edit_intent(
        _plan(from_word_id=1, to_word_id=2, onset_ms=440), _transcript(),
        source_duration_ms=10_000,
    )
    assert edl.shots[0].source_in_ms == 440 and edl.shots[0].onset_ms == 440
    # Captions keep the ASR word clock; only the audio/video start moves.
    assert edl.shots[0].word_occurrences[0].source_in_ms == 500
    compile_ffmpeg_render_plan(edl, _transcript())


@pytest.mark.parametrize(
    ("shot", "message"),
    [
        ({"onset_ms": 520}, "within 150ms before"),
        ({"onset_ms": 340}, "within 150ms before"),
        ({"onset_ms": 360, "from_word_id": 1}, "previous word"),
        ({"onset_ms": 460, "pre_roll_ms": 40}, "replaces pre_roll_ms"),
    ],
)
def test_edl_rejects_an_onset_outside_its_bounds(shot, message):
    fields = {"from_word_id": 1, "to_word_id": 2, **shot}
    transcript = _transcript()
    if message == "previous word":
        # A short previous word: its midpoint (0.42 s) lies after the onset.
        transcript = Transcript("a b c d", _words((0.34, 0.50), (0.50, 1.0), (1.0, 4.0),
                                                   (4.0, 5.0)))
    with pytest.raises(EDLValidationError, match=message):
        compile_edit_intent(_plan(**fields), transcript, source_duration_ms=10_000)


def test_render_plan_rejects_a_persisted_shot_moved_off_its_onset():
    edl = compile_edit_intent(
        _plan(from_word_id=1, to_word_id=2, onset_ms=440), _transcript(),
        source_duration_ms=10_000,
    )
    forged = replace(edl, shots=(replace(edl.shots[0], onset_ms=450),))
    with pytest.raises(EDLRenderError, match="acoustic onset"):
        compile_ffmpeg_render_plan(forged, _transcript())


def _candidate(start, end):
    return MontageCandidate(
        title="t", hook=None, segments=[MontageSegment("single", start, end)],
        rationale="r", score_total=50, score_breakdown={},
    )


def test_prepared_edit_takes_its_lead_from_the_decision():
    transcript = Transcript(
        "a b c d e f",
        _words((0.0, 0.5), (0.5, 1.0), (1.0, 4.0), (4.0, 9.0), (9.0, 15.0), (15.0, 20.0)),
    )
    prepared = prepare_candidate_edit(
        _candidate(1.0, 15.0), transcript, source_duration_seconds=30.0,
        framings=[("fit_blur", 0.5)],
        leads=[onset.LeadDecision("acoustic_onset", 0, 930, 0, 70)],
    )
    assert prepared.edl.shots[0].source_in_ms == 930
    with pytest.raises(ClipRejected, match="lead_count_mismatch"):
        prepare_candidate_edit(
            _candidate(1.0, 15.0), transcript, source_duration_seconds=30.0,
            framings=[("fit_blur", 0.5)], leads=[],
        )


def test_a_real_pause_after_the_last_word_is_found_and_flowing_speech_is_not():
    # Last word 0.00-0.40 s, then 160 ms of quiet, then the next sentence.
    paused = onset.frame_levels_db(
        _signal([(0.0, 0.40, -12.0), (0.56, 0.90, -12.0)], seconds=0.9)
    )
    found = onset.find_end_pause(paused, word_start_s=0.0, word_end_s=0.40)
    assert found is not None and 0 <= found <= 15
    flowing = onset.frame_levels_db(
        _signal([(0.0, 0.40, -12.0), (0.43, 0.90, -12.0)], seconds=0.9)
    )
    assert onset.find_end_pause(flowing, word_start_s=0.0, word_end_s=0.40) is None
