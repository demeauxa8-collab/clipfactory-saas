import pytest

from app.models import Transcript, TranscriptWord
from app.pipeline.effects.settings import EffectsSettings
from app.pipeline.effects.timing import KeepSpan, WordSelection, assert_word_safe, plan_timing


def transcript(tokens, language="fr"):
    return Transcript("", [TranscriptWord(*t) for t in tokens], language=language)


def test_silence_tics_payoff_and_clock_mapping():
    t = transcript(
        [
            ("Bonjour", 0, 1),
            ("euh", 1.2, 1.4),
            ("monde", 1.6, 3),
            ("voici", 3.9, 5),
            ("payoff", 6, 10),
            ("fin", 10, 11),
        ]
    )
    p = plan_timing(t, (WordSelection(0, 5, (4,)),), EffectsSettings())
    assert [r.reason for r in p.removals] == ["filler", "silence"]
    assert [w.word_id for w in p.words] == [0, 2, 3, 4, 5]
    assert 0 < 11 - p.duration_s <= 11 * 0.15
    assert all(not 5 < r.start_s < 6 for r in p.removals)
    assert_word_safe(p.spans, t)
    assert plan_timing(t, (WordSelection(0, 5),), EffectsSettings(), tighten=False).duration_s == 11


@pytest.mark.parametrize(
    "language,filler", [("en", "um"), ("en", "uh"), ("fr", "hum"), ("fr", "genre")]
)
def test_filler_only_when_isolated_and_not_payoff(language, filler):
    t = transcript([("hello", 0, 2), (filler, 2.2, 2.4), ("world", 2.6, 6)], language)
    assert plan_timing(t, (WordSelection(0, 2),), EffectsSettings()).removals[0].reason == "filler"
    assert not plan_timing(t, (WordSelection(0, 2, (1,)),), EffectsSettings()).removals
    t.words[1].start = 2
    assert not plan_timing(t, (WordSelection(0, 2),), EffectsSettings()).removals


def test_corrupt_clocks_boundaries_and_long_asr_holes():
    t = transcript([("a", 0, 1), ("b", 8, 9)])
    p = plan_timing(t, (WordSelection(0, 1),), EffectsSettings())
    assert not p.removals and p.warnings
    with pytest.raises(ValueError, match="cut_inside_word"):
        assert_word_safe((KeepSpan(0, 0.1, 0.9),), t)
    with pytest.raises(ValueError):
        plan_timing(t, (WordSelection(0, 3),), EffectsSettings())
    with pytest.raises(ValueError, match="payoff_outside"):
        plan_timing(t, (WordSelection(0, 1, (4,)),), EffectsSettings())
    with pytest.raises(ValueError):
        plan_timing(t, (), EffectsSettings())
    t.words[1].end = 8
    with pytest.raises(ValueError, match="zero_duration"):
        plan_timing(t, (WordSelection(0, 1),), EffectsSettings())
