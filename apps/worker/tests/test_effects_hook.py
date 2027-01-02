import pytest
from PIL import Image

from app.pipeline.effects.overlays import OverlayAsset, make_hook_pill
from app.pipeline.effects.settings import EffectsSettings


def test_hook_pill_real_pixels_fit_safe_zone_and_truncate(tmp_path):
    settings = EffectsSettings()
    for i, text in enumerate(
        ["Une idée importante", "Extraordinairement " * 20, "W" * 600, "é à ç — réussite"]
    ):
        asset = make_hook_pill(text, "autre phrase", 20, tmp_path / f"{i}.png", settings)
        assert asset and asset.start_s == 0.2 and asset.end_s == 2.8
        assert asset.x >= 90 and asset.x + asset.width <= 990 and asset.y >= 260
        img = Image.open(asset.path)
        assert img.mode == "RGBA" and img.size == (asset.width, asset.height)
        assert img.getpixel((0, 0))[3] == 0


def test_hook_disabled_duplicate_empty_short_and_bad_input(tmp_path):
    settings = EffectsSettings()
    for hook, opening, duration in [
        ("", "words", 20),
        ("Même idée!", "même idée", 20),
        ("titre", "parole", 7),
    ]:
        assert make_hook_pill(hook, opening, duration, tmp_path / "hook.png", settings) is None
    assert (
        make_hook_pill(
            "titre", "phrase", 20, tmp_path / "hook.png", EffectsSettings(hook_enabled=False)
        )
        is None
    )
    with pytest.raises(ValueError):
        make_hook_pill("titre", "phrase", float("nan"), tmp_path / "hook.png", settings)
    with pytest.raises(ValueError):
        OverlayAsset(tmp_path / "x", 0, 0, 900, 900, 0, 2)
