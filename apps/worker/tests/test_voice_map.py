"""Known acoustic events on a deliberately unreliable word clock."""

import asyncio
import math
import shutil
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.models import Transcript, TranscriptWord
from app.pipeline import ffmpeg, onset, voice_map


def _transcript(bounds):
    return Transcript("", [TranscriptWord("test", start, end) for start, end in bounds])


def _samples(duration, spans, *, floor=-70, rate=16_000):
    """Add tones or unpitched events at known RMS levels to seeded room noise."""
    np = pytest.importorskip("numpy")
    rng = np.random.default_rng(42)
    audio = rng.normal(0, 10 ** (floor / 20), round(duration * rate))
    for start, end, db, hz in spans:
        region = audio[round(start * rate) : round(end * rate)]
        if hz:
            sound = np.sqrt(2) * np.sin(2 * np.pi * hz * np.arange(len(region)) / rate)
        else:
            sound = rng.normal(size=len(region))
        region += sound * 10 ** (db / 20)
    return np.clip(np.rint(audio * 32768), -32768, 32767).astype("<i2")


def _map(tmp_path, bounds, duration, spans, *, floor=-70):
    path = tmp_path / "test.s16"
    _samples(duration, spans, floor=floor).tofile(path)
    result = voice_map._analyze(path, _transcript(bounds))
    assert result is not None
    assert 0 <= result.confidence <= 1
    previous = 0
    for i in range(len(bounds)):
        left, right = result.word_bounds(i)
        assert previous <= left <= right <= duration
        assert math.isfinite(result.emphasis(i, i))
        if i and result.pause_after(i - 1):
            assert result.pause_after(i - 1) == pytest.approx(left - previous)
        previous = right
    assert result.pause_after(len(bounds) - 1) == 0
    return result


@pytest.mark.parametrize("join", [0.4, 0.9, 1.7])
def test_one_pause_hidden_in_next_word_previous_word_or_both(tmp_path, join):
    result = _map(
        tmp_path, [(0, join), (join, 2.2)], 2.2,
        [(0.1, 0.4, -17, 175), (1.7, 2.1, -17, 175)],
    )
    assert result.word_bounds(0) == pytest.approx((0.1, 0.4), abs=0.01)
    assert result.word_bounds(1) == pytest.approx((1.7, 2.1), abs=0.01)
    assert result.pause_after(0) == pytest.approx(1.3, abs=0.01)
    cue, = result.cues()
    assert (cue.kind, cue.first, cue.last) == ("long_silence", 0, 1)
    assert (cue.start, cue.end) == pytest.approx((0.4, 1.7), abs=0.01)
    assert "1,3 seconde" in cue.sentence


def test_hidden_pause_is_not_charged_to_the_word_after_it(tmp_path):
    # The second word has already "ended" 60 ms before its real attack.
    # A nearest-onset match would put the pause after that word.
    bounds = [(0, 0.34), (0.34, 0.78), (0.78, 0.90), (0.90, 1.3)]
    spans = [(0, 0.40, -15, 150), (0.84, 1.30, -18, 210)]
    result = _map(tmp_path, bounds, 1.3, spans)
    assert result.pause_after(0) == pytest.approx(0.44, abs=0.01)
    assert result.pause_after(1) == 0
    assert result.word_bounds(1)[0] == pytest.approx(0.84)
    assert all(result.word_bounds(i)[1] > result.word_bounds(i)[0] for i in range(4))


def test_never_borrow_time_from_a_zero_duration_word(tmp_path):
    bounds = [(0, 0.34), (0.34, 0.78), (0.78, 0.78), (0.78, 1.3)]
    spans = [(0, 0.40, -15, 150), (0.84, 1.30, -18, 210)]
    result = _map(tmp_path, bounds, 1.3, spans)
    assert result.word_bounds(2) == (0.78, 0.78)
    assert result.emphasis(2, 2) == 0


@pytest.mark.parametrize("pause", [0.12, 0.35, 1.3, 7.0])
def test_noise_changes_confidence_without_hiding_the_pause(tmp_path, pause):
    end = pause + 0.7
    spans = [(0, 0.3, -17, 150), (pause + 0.3, end, -17, 150)]
    bounds = [(0, 0.3), (0.3, end)]
    clean = _map(tmp_path, bounds, end, spans)
    noisy = _map(tmp_path, bounds, end, spans, floor=-30)
    assert noisy.pause_after(0) == pytest.approx(pause, abs=0.02)
    assert clean.pause_after(0) == pytest.approx(pause, abs=0.01)
    assert noisy.confidence < clean.confidence


def test_a_changing_bed_does_not_make_an_entire_scene_a_pause(tmp_path):
    bounds = [(i / 2, (i + 1) / 2) for i in range(60)]
    spans = [(15, 30, -32, 0), (15, 30, -36, 100)]
    for i, (start, end) in enumerate(bounds):
        spans.append((start + (0.38 if i in (8, 48) else 0), end, -16, 200))
    result = _map(tmp_path, bounds, 30, spans)
    assert [i for i in range(60) if result.pause_after(i) >= 0.35] == [7, 47]


def test_continuous_voice_in_a_transcript_hole_is_not_a_pause(tmp_path):
    result = _map(tmp_path, [(0, 0.3), (2, 2.4)], 2.4, [(0, 2.4, -20, 180)])
    assert result.pause_after(0) == 0
    assert not result.cues()


def test_burst_needs_a_real_hole_and_cannot_join_two_silences(tmp_path):
    spans = [(0, 0.3, -18, 160), (0.6, 1, -17, 0), (1.4, 1.7, -18, 160)]
    result = _map(tmp_path, [(0, 0.3), (1.4, 1.7)], 1.7, spans, floor=-45)
    assert result.pause_after(0) == 0
    cue, = result.cues()
    assert (cue.kind, cue.first, cue.last) == ("burst_without_words", 0, 1)
    assert (cue.start, cue.end) == pytest.approx((0.6, 1), abs=0.02)
    covered = _map(tmp_path, [(0, 0.3), (0.3, 1.4), (1.4, 1.7)], 1.7, spans)
    assert not covered.cues()
    extra = [*spans, (1.17, 1.32, -15, 160)]
    assert not _map(tmp_path, [(0, 0.3), (1.4, 1.7)], 1.7, extra).cues()


def test_level_pitch_soft_voice_and_inclusive_range_weighting(tmp_path):
    bounds = [(i / 4, (i + 1) / 4) for i in range(120)]
    spans = [
        (0, 5, -20, 160), (5, 6.5, -32, 160), (6.5, 10, -20, 160),
        (10, 11, -20, 250), (11, 15, -20, 160), (15, 16, -10, 160),
        (16, 23, -20, 160), (23, 24.5, -10, 250), (24.5, 30, -20, 160),
    ]
    result = _map(tmp_path, bounds, 30, spans)
    assert abs(result.emphasis(0, 10)) < 0.1
    assert result.emphasis(20, 25) < -2
    high = result.emphasis(40, 43)
    loud = result.emphasis(60, 63)
    assert min(high, loud) > 0.8
    assert result.emphasis(92, 97) > max(high, loud)
    assert result.emphasis(39, 43) == pytest.approx(0.8 * high, abs=0.1)
    cues = result.cues()
    assert cues[0].kind == "raised_voice" and 23 <= cues[0].start < 24.5
    assert any(c.kind == "whisper" and 5 <= c.start < 6.5 for c in cues)
    assert all(c.strength > 0 and c.sentence.endswith(".") for c in cues)
    assert cues == sorted(cues, key=lambda c: -c.strength)
    assert all(b.start > a.end + 4 for a in cues for b in cues if a.start < b.start)
    cues.clear()
    assert result.cues()


def test_normalization_is_local_and_silent_words_have_no_weight(tmp_path):
    bounds = [(i, i + 1) for i in range(150)]
    result = _map(
        tmp_path, bounds, 150,
        [(0, 70, -30, 130), (70, 120, -12, 240), (121, 150, -12, 240)],
    )
    assert abs(result.emphasis(5, 20)) < 0.1
    assert abs(result.emphasis(110, 115)) < 0.1
    assert result.emphasis(120, 120) == 0
    assert result.emphasis(119, 120) == result.emphasis(119, 119)


def test_sustained_unpitched_drop_above_the_floor_can_signal_a_whisper(tmp_path):
    bounds = [(i / 4, (i + 1) / 4) for i in range(120)]
    spans = []
    for i, (start, end) in enumerate(bounds):
        db, hz = (-32, 0) if 32 <= i < 38 else (-17, 180)
        spans.append((start, end - 0.05, db, hz))
    result = _map(tmp_path, bounds, 30, spans, floor=-60)
    cue, = result.cues()
    assert cue.kind == "whisper" and 32 <= cue.first <= cue.last < 38
    assert result.emphasis(32, 37) < -2


def test_no_spurious_delivery_cues_on_a_constant_or_noisy_recording(tmp_path):
    bounds = [(i / 4, (i + 1) / 4) for i in range(120)]
    for spans, floor in [([(0, 30, -8, 200)], -50), ([], -30)]:
        result = _map(tmp_path, bounds, 30, spans, floor=floor)
        assert not result.cues()
        assert abs(result.emphasis(10, 90)) < 0.1
        assert result.confidence < 0.1


def test_pace_needs_sounding_words_and_distinguishes_both_directions(tmp_path):
    lengths = [0.3] * 90 + [0.15] * 12 + [0.3] * 45 + [0.55] * 12 + [0.3] * 90
    bounds = []
    end = 0
    for duration in lengths:
        bounds.append((end, round(end + duration, 2)))
        end = bounds[-1][1]
    result = _map(tmp_path, bounds, end, [(0, end, -20, 160)])
    fast, slow = result.cues()
    assert fast.kind == "fast" and 90 <= fast.first <= fast.last < 102
    assert slow.kind == "slow" and 147 <= slow.first <= slow.last < 159
    assert not _map(tmp_path, bounds, end, []).cues()


def test_silence_zero_width_overlaps_truncation_and_invalid_indices(tmp_path):
    bounds = [(-0.2, 0), (0, 0.3), (0.2, 0.6), (0.6, 0.6), (1, 20)]
    result = _map(tmp_path, bounds, 0.515, [], floor=-120)
    assert result.confidence == 0
    assert not result.cues()
    assert result.emphasis(0, 4) == 0
    assert all(result.pause_after(i) == 0 for i in range(5))
    assert result.word_bounds(0) == (0, 0)
    assert result.word_bounds(4) == (0.515, 0.515)
    for index in (-1, 5):
        with pytest.raises(IndexError):
            result.pause_after(index)
        with pytest.raises(IndexError):
            result.word_bounds(index)
    with pytest.raises(IndexError):
        result.emphasis(2, 1)
    with pytest.raises(IndexError):
        result.emphasis(0, 5)
    partial = _map(tmp_path, bounds, 0.515, [(0, 0.4, -14, 200)])
    assert partial.word_bounds(2) == pytest.approx((0.3, 0.4))
    assert partial.emphasis(3, 4) == 0


def test_level_matches_onset_and_partial_pitch_block_is_safe(tmp_path):
    samples = _samples(0.097, [(0, 0.097, -17, 200)])
    levels, pitch = voice_map._features(samples)
    reference = onset.frame_levels_db(samples.tolist(), hop_ms=onset.FRAME_MS)
    assert levels == pytest.approx([db for _, db in reference], abs=0.001)
    assert len(pitch) == 9
    assert pitch[0] == pytest.approx(12, abs=0.5)
    assert math.isnan(pitch[-1])
    assert _map(tmp_path, [(0, 0.01)], 0.01, []).emphasis(0, 0) == 0


async def test_empty_transcript_or_missing_numpy_skips_decode(tmp_path, monkeypatch):
    run = AsyncMock()
    monkeypatch.setattr(voice_map, "_run", run)
    assert await voice_map.map_voice("input", _transcript([]), workdir=tmp_path) is None
    monkeypatch.setattr(voice_map, "np", None)
    tr = _transcript([(0, 0.3)])
    assert await voice_map.map_voice("input", tr, workdir=tmp_path) is None
    run.assert_not_called()


async def test_failed_or_empty_decode_falls_back_and_cleans_up(tmp_path, monkeypatch):
    pytest.importorskip("numpy")
    monkeypatch.setattr(voice_map, "get_settings", lambda: SimpleNamespace(ffmpeg_bin="ffmpeg"))
    run = AsyncMock(side_effect=[
        (1, "", ""), ffmpeg.FFmpegError("timeout"), (0, "", ""), asyncio.CancelledError(),
    ])
    monkeypatch.setattr(voice_map, "_run", run)
    tr = _transcript([(0, 0.3)])
    for _ in range(3):
        assert await voice_map.map_voice("input", tr, workdir=tmp_path) is None
    with pytest.raises(asyncio.CancelledError):
        await voice_map.map_voice("input", tr, workdir=tmp_path)
    assert not list(tmp_path.iterdir())


async def test_invalid_asr_clock_does_not_escape_into_a_map(tmp_path, monkeypatch):
    samples = _samples(0.5, [(0, 0.5, -15, 200)])
    monkeypatch.setattr(voice_map, "get_settings", lambda: SimpleNamespace(ffmpeg_bin="ffmpeg"))

    async def decode(command):
        samples.tofile(command[-1])
        return 0, "", ""

    monkeypatch.setattr(voice_map, "_run", decode)
    tr = _transcript([(0, math.nan)])
    assert await voice_map.map_voice("input", tr, workdir=tmp_path) is None
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
async def test_one_real_stereo_decode_and_no_transcript_mutation(tmp_path, monkeypatch):
    samples = _samples(2, [(0, 0.4, -18, 200), (1.7, 2, -16, 160)], rate=44_100)
    source = tmp_path / "input audio.wav"
    with wave.open(str(source), "wb") as stream:
        stream.setparams((2, 2, 44_100, 0, "NONE", "NONE"))
        stream.writeframes(samples.repeat(2).tobytes())
    settings = SimpleNamespace(ffmpeg_bin="ffmpeg", subprocess_timeout_seconds=10)
    monkeypatch.setattr(voice_map, "get_settings", lambda: settings)
    monkeypatch.setattr(ffmpeg, "get_settings", lambda: settings)
    run = AsyncMock(wraps=ffmpeg._run)
    monkeypatch.setattr(voice_map, "_run", run)
    bounds = [(0, 0.4), (0.4, 2)]
    tr = _transcript(bounds)
    result = await voice_map.map_voice(source, tr, workdir=tmp_path)
    assert result is not None
    assert result.pause_after(0) == pytest.approx(1.3, abs=0.02)
    assert tr == _transcript(bounds)
    run.assert_awaited_once()
    assert not Path(run.call_args.args[0][-1]).exists()
    assert list(tmp_path.iterdir()) == [source]
