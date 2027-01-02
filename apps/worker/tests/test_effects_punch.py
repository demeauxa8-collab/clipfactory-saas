import pytest
from pydantic import ValidationError

from app.pipeline.effects.faces import FaceBox
from app.pipeline.effects.punch import PayoffWindow, Punch, plan_punches, punch_filter
from app.pipeline.effects.settings import EffectsSettings


def test_payoff_and_rate_safety():
    settings = EffectsSettings()
    face = FaceBox(0.3, 0.15, 0.3, 0.3)
    windows = tuple(PayoffWindow(t, t + 3, face) for t in (0, 3, 5, 8, 15, 25))
    punches = plan_punches(windows, 30, settings)
    assert len(punches) == 2
    assert punches[0].start_s == 1.5
    assert all(p.end_s <= 29 and p.scale <= 1.1 for p in punches)
    assert punches[1].start_s - punches[0].start_s >= 6
    assert plan_punches((PayoffWindow(29, 30, face),), 30, settings) == ()
    assert plan_punches((PayoffWindow(2, 3, None),), 30, settings) == ()
    assert plan_punches((PayoffWindow(2, 3, face, "fit_blur"),), 30, settings) == ()
    assert plan_punches((PayoffWindow(2, 3, FaceBox(0, 0, 0.2, 0.3)),), 30, settings) == ()


def test_filter_is_continuous_bounded_and_fixed_size():
    settings = EffectsSettings()
    p = plan_punches((PayoffWindow(3, 5, FaceBox(0.3, 0.2, 0.3, 0.3)),), 20, settings)
    graph = punch_filter(p, settings)
    assert "zoompan" in graph and "d=1:s=1080x1920:fps=30" in graph
    assert "min(iw-iw/zoom,max(0," in graph
    assert "3-2*" in graph
    assert punch_filter((), settings) == "null"
    with pytest.raises(ValueError):
        punch_filter((Punch(1, 2, p[0].face, 1.3),), settings)
    with pytest.raises(ValueError):
        PayoffWindow(2, 1, None)
    with pytest.raises(ValueError):
        plan_punches((), float("nan"), settings)
    with pytest.raises(ValidationError):
        EffectsSettings(punch_scale=1.11)
