"""Measured Pillow hook pill; output asset contains no executable filter text."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .captions import lexical
from .settings import EffectsSettings


@dataclass(frozen=True)
class OverlayAsset:
    path: Path
    x: int
    y: int
    width: int
    height: int
    start_s: float
    end_s: float
    fade_s: float = 0

    def __post_init__(self) -> None:
        if (
            self.x < 90
            or self.y < 260
            or self.width <= 0
            or self.height <= 0
            or self.x + self.width > 990
            or self.y + self.height > 1660
            or not math.isfinite(self.start_s)
            or not math.isfinite(self.end_s)
            or not 0 <= self.start_s < self.end_s
            or self.fade_s < 0
        ):
            raise ValueError("overlay_outside_safe_zone_or_invalid_clock")


def make_hook_pill(
    hook_text: str, opening_text: str, duration_s: float, output: Path, settings: EffectsSettings
) -> OverlayAsset | None:
    if not math.isfinite(duration_s) or duration_s <= 0:
        raise ValueError("invalid_duration")
    text = " ".join(hook_text.split())
    if (
        not settings.hook_enabled
        or not text
        or duration_s < settings.hook_min_clip_s
        or lexical(text) == lexical(opening_text)
    ):
        return None
    font = ImageFont.truetype(str(settings.font_path), settings.hook_size)
    max_width = 812
    words = text.split()
    truncated = len(words) > settings.hook_max_words
    words = words[: settings.hook_max_words]
    lines = [""]
    for word in words:
        candidate = (lines[-1] + " " + word).strip()
        if font.getlength(candidate) <= max_width:
            lines[-1] = candidate
        elif len(lines) == 1:
            lines.append(word)
        else:
            truncated = True
            break
    while lines and not lines[-1]:
        lines.pop()
    if not lines:
        return None
    if truncated or font.getlength(lines[-1]) > max_width:
        tail = lines[-1]
        while tail and font.getlength(tail + "…") > max_width:
            tail = tail[:-1].rstrip()
        # Prefer truncation on a word boundary unless the first word itself is oversized.
        if " " in tail and len(tail) < len(lines[-1]):
            tail = tail.rsplit(" ", 1)[0]
        lines[-1] = tail + "…"
    # A huge first token may have occupied line 2. Fit every line explicitly.
    for i, line in enumerate(lines):
        while font.getlength(line) > max_width:
            line = line[:-2] + "…"
        lines[i] = line
    line_height = math.ceil(settings.hook_size * 1.35)
    width = math.ceil(max(font.getlength(line) for line in lines)) + 52
    height = line_height * len(lines) + 40
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((2, 4, width - 1, height - 1), radius=28, fill=(0, 0, 0, 65))
    draw.rounded_rectangle((0, 0, width - 4, height - 5), radius=28, fill=settings.hook_background)
    for i, line in enumerate(lines):
        draw.text(
            (width / 2, 18 + i * line_height),
            line,
            font=font,
            anchor="mt",
            fill=settings.hook_foreground,
            stroke_width=0,
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    img.save(output)
    return OverlayAsset(
        output,
        (settings.width - width) // 2,
        settings.hook_y,
        width,
        height,
        settings.hook_start_s,
        min(duration_s, settings.hook_end_s),
        settings.hook_fade_s,
    )


def make_hook_title(
    lines: tuple[str, ...],
    start_s: float,
    end_s: float,
    output: Path,
    *,
    font_path: Path,
    size: int,
    min_size: int,
    y: int,
    max_width: int = 830,
    band_opacity: float = 0.62,
    fade_s: float = 0.15,
) -> OverlayAsset:
    """Hook title on a translucent band, shown from the first frame.

    The text arrives already laid out (two lines of 38 characters at most). It is never
    truncated here: if it cannot fit at ``min_size`` the call fails, the writer's job.
    """
    if not 1 <= len(lines) <= 2 or any(not line.strip() for line in lines):
        raise ValueError("hook_title_needs_one_or_two_lines")
    if any("\u2026" in line or "..." in line for line in lines):
        raise ValueError("hook_title_must_not_be_truncated")
    chosen = None
    for candidate in range(size, min_size - 1, -2):
        font = ImageFont.truetype(str(font_path), candidate)
        if max(font.getlength(line) for line in lines) <= max_width:
            chosen = (candidate, font)
            break
    if chosen is None:
        raise ValueError("hook_title_does_not_fit")
    size, font = chosen
    line_height = math.ceil(size * 1.28)
    # Band = text + padding; 830 + 2 x 34 keeps it inside the 900 px safe width.
    pad_x, pad_y = 34, 22
    text_width = math.ceil(max(font.getlength(line) for line in lines))
    width = text_width + 2 * pad_x
    height = line_height * len(lines) + 2 * pad_y
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        (0, 0, width - 1, height - 1), radius=22, fill=(8, 8, 10, round(255 * band_opacity))
    )
    for i, line in enumerate(lines):
        draw.text(
            (width / 2, pad_y + i * line_height + (line_height - size) / 2),
            line,
            font=font,
            anchor="mt",
            fill=(255, 255, 255, 255),
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    img.save(output)
    return OverlayAsset(output, (1080 - width) // 2, y, width, height, start_s, end_s, fade_s)
