import pytest
from PIL import Image
from pydantic import ValidationError

from app.pipeline.effects.brand import make_brand_logo
from app.pipeline.effects.settings import EffectsSettings


@pytest.mark.parametrize("corner", ["top_left", "top_right", "bottom_left", "bottom_right"])
def test_logo_size_opacity_position_and_source_preserved(tmp_path, corner):
    source = tmp_path / "input.png"
    Image.new("RGBA", (400, 100), (230, 180, 30, 200)).save(source)
    before = source.read_bytes()
    asset = make_brand_logo(source, tmp_path / "logo.png", 20, EffectsSettings(logo_corner=corner))
    image = Image.open(asset.path)
    assert image.width <= 108 and image.height <= 100
    assert image.getpixel((0, 0))[3] == 160
    assert (
        asset.x >= 90
        and asset.y >= 260
        and asset.x + image.width <= 990
        and asset.y + image.height <= 1660
    )
    assert source.read_bytes() == before


def test_bad_assets_and_settings_fail_explicitly(tmp_path):
    source = tmp_path / "empty.png"
    Image.new("RGBA", (100, 100)).save(source)
    with pytest.raises(ValueError, match="empty_logo"):
        make_brand_logo(source, tmp_path / "out.png", 2, EffectsSettings())
    with pytest.raises(ValueError, match="preserved"):
        make_brand_logo(source, source, 2, EffectsSettings())
    with pytest.raises(FileNotFoundError):
        make_brand_logo(tmp_path / "missing.png", tmp_path / "out.png", 2, EffectsSettings())
    with pytest.raises(ValidationError):
        EffectsSettings(logo_opacity=1.1)
