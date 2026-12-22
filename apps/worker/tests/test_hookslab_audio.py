"""Audio-measured word clock of the hooks lab. NumPy ships with the lab extras only."""

import pytest

from app.models import Transcript, TranscriptWord
from app.pipeline.effects.settings_v2 import HooksLabSettings

np = pytest.importorskip("numpy")

from app.pipeline.effects.acoustic import (  # noqa: E402
    Envelope,
    SilenceRules,
    envelope,
    extend_over_sound,
    find_silences,
    refine_word_clock,
    removed_energy_ok,
    threshold_db,
)


def test_silences_refine_the_clock_only_inside_measured_quiet():
    rate = 16_000
    rng = np.random.default_rng(0)
    speech = 0.3 * rng.standard_normal(rate)  # 1 s of "speech"
    quiet = 0.0005 * rng.standard_normal(rate // 2)  # 0.5 s of near silence
    samples = np.concatenate([speech, quiet, speech]).astype(np.float32)
    rules = SilenceRules()
    env = envelope(samples, 10.0, rules)
    limit, _floor, _loud = threshold_db(env, rules)
    silences = find_silences(env, limit, rules)
    assert len(silences) == 1
    start, end = silences[0]
    assert start == pytest.approx(11.0, abs=0.05) and end == pytest.approx(11.5, abs=0.05)
    # Contiguous ASR words hide the pause inside "a".
    words = [TranscriptWord("a", 10.0, 11.4), TranscriptWord("b", 11.4, 12.5)]
    refined, changes = refine_word_clock(words, 0, 1, silences, rules)
    assert len(changes) == 1
    assert refined[0].end < 11.1 and refined[1].start > 11.4
    assert refined[0].start == 10.0 and refined[1].end == 12.5
    assert removed_energy_ok(env, [(refined[0].end + 0.05, refined[1].start - 0.05)], limit) == []
    assert removed_energy_ok(env, [(10.2, 10.6)], limit)


def test_only_audio_silent_gaps_can_be_tightened(tmp_path):
    import importlib.util
    import sys

    from app.pipeline.effects.render import run_media

    spec = importlib.util.spec_from_file_location(
        "hooks_lab_script", "apps/worker/scripts/hooks_lab.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["hooks_lab_script"] = module
    spec.loader.exec_module(module)
    settings = HooksLabSettings()
    source = tmp_path / "tone.mp4"
    # Tone everywhere except 1.0-1.5 s: the first gap is silent, the second is not.
    run_media(
        [
            settings.ffmpeg_bin,
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "aevalsrc='if(between(t,1,1.5),0,0.4*sin(2*PI*220*t))':s=16000:d=4",
            "-c:a",
            "aac",
            str(source),
        ],
        settings,
    )
    words = [
        TranscriptWord("a", 0.1, 1.0),
        TranscriptWord("b", 1.5, 2.5),
        TranscriptWord("c", 3.0, 3.6),
    ]
    t = Transcript("", words, "fr")
    refinement = module.refine_clock({"source": str(source)}, t, 0, 2, settings)
    refined = module.apply_refinement(t, refinement)
    # The 2.5-3.0 s "gap" is sound all the way: the words grow over it, nothing to cut.
    assert refined.words[1].end == refined.words[2].start
    # The silent 1.0-1.5 s gap stays a pause that may be tightened.
    assert refined.words[1].start - refined.words[0].end > 0.3
    assert 1 not in refinement["unverified_boundaries"]


def test_a_second_transcription_vetoes_cuts_where_it_hears_words(tmp_path):
    import importlib.util
    import sys

    from app.pipeline.effects.render import run_media

    spec = importlib.util.spec_from_file_location(
        "hooks_lab_script_v", "apps/worker/scripts/hooks_lab.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["hooks_lab_script_v"] = module
    spec.loader.exec_module(module)
    settings = HooksLabSettings()
    source = tmp_path / "tone.mp4"
    run_media(
        [
            settings.ffmpeg_bin,
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            # A loud burst in the middle of each gap (quiet edges), a low hum elsewhere.
            "aevalsrc='if(between(t,1.2,1.4)+between(t,2.7,2.9),0.5,0.01)"
            "*sin(2*PI*220*t)':s=16000:d=5",
            "-c:a",
            "aac",
            str(source),
        ],
        settings,
    )
    words = [
        TranscriptWord("a", 0.1, 1.0),
        TranscriptWord("b", 1.6, 2.5),
        TranscriptWord("c", 3.1, 3.6),
    ]

    class Fake:
        def words_inside(self, source, start, end):
            return ["euh"] if start < 1.5 else ["il", "faut", "partir"]

    t = Transcript("", words, "fr")
    refinement = module.refine_clock({"source": str(source)}, t, 0, 2, settings, Fake())
    # Both gaps hold sound; the first only a verbal tic, the second real words.
    assert refinement["unverified_boundaries"] == [2]
    assert refinement["filler_or_breath_gaps"] == [{"before_word": 1, "heard": ["euh"]}]


def test_word_edges_grow_over_sound_left_outside_them():
    # 10 ms frames from 1.0 s: loud until 1.10, quiet until 1.40, loud again.
    db = np.array([-10.0] * 10 + [-50.0] * 30 + [-10.0] * 20)
    env = Envelope(1.0, 0.01, db)
    words = [TranscriptWord("a", 0.5, 1.0), TranscriptWord("b", 1.6, 2.0)]
    grown, edits = extend_over_sound(words, 0, 1, env, -30.0)
    assert edits == 1
    assert grown[0].end == pytest.approx(1.10)
    assert grown[1].start == pytest.approx(1.40)
    # Sound all the way through: the gap closes, nothing left to cut.
    loud = Envelope(1.0, 0.01, np.array([-10.0] * 60))
    closed, _ = extend_over_sound(words, 0, 1, loud, -30.0)
    assert closed[0].end == closed[1].start
