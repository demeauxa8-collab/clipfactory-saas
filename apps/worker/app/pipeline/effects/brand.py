"""Caller-supplied brand logo. No database or built-in example asset."""

from pathlib import Path

from PIL import Image, ImageOps

from .overlays import OverlayAsset
from .settings import EffectsSettings


def make_brand_logo(
    source: Path, output: Path, duration_s: float, settings: EffectsSettings
) -> OverlayAsset:
    if source.resolve() == output.resolve():
        raise ValueError("logo_source_must_be_preserved")
    with Image.open(source) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGBA")
    alpha = image.getchannel("A")
    if alpha.getbbox() is None:
        raise ValueError("empty_logo")
    image = image.crop(alpha.getbbox())
    width = round(settings.width * settings.logo_width_pct / 100)
    image.thumbnail((width, settings.logo_max_height), Image.Resampling.LANCZOS)
    image.putalpha(image.getchannel("A").point(lambda a: round(a * settings.logo_opacity)))
    width, height = image.size
    x = (
        90 + settings.logo_margin
        if settings.logo_corner.endswith("left")
        else 990 - settings.logo_margin - width
    )
    y = (
        260 + settings.logo_margin
        if settings.logo_corner.startswith("top")
        else 1660 - settings.logo_margin - height
    )
    asset = OverlayAsset(output, x, y, width, height, 0, duration_s)
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output)
    return asset
