"""Lab settings, independent from credentials and production .env files."""

from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_font_path() -> Path:
    candidates = (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    )
    for candidate in candidates:
        if Path(candidate).is_file():
            return Path(candidate)
    raise ValueError("Set EFFECTS_FONT_PATH to an installed bold TrueType font")


class EffectsSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EFFECTS_", env_file=None, extra="forbid")

    detector: Literal["yunet", "mediapipe", "vision"] = "yunet"
    fallback: Literal["yunet", "mediapipe", "vision"] | None = "mediapipe"
    yunet_model: Path | None = None
    mediapipe_model: Path | None = None
    detection_width: int = Field(default=640, ge=128, le=1920)
    detection_confidence: float = Field(default=0.6, gt=0, lt=1)
    sample_period_s: float = Field(default=0.5, ge=0.1, le=2)
    smoothing_alpha: float = Field(default=0.65, gt=0, le=1)
    smoothing_min_iou: float = Field(default=0.2, ge=0, le=1)
    smoothing_reset_s: float = Field(default=1.1, gt=0)
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    subprocess_timeout_s: float = Field(default=900, gt=0)

    width: Literal[1080] = 1080
    height: Literal[1920] = 1920
    fps: Literal[30] = 30
    punch_scale: float = Field(default=1.10, gt=1, le=1.10)
    punch_gap_s: float = Field(default=6, ge=6)
    punch_open_guard_s: float = Field(default=1.5, ge=1.5)
    punch_end_guard_s: float = Field(default=1, ge=1)
    punch_duration_s: float = Field(default=1.5, ge=0.4, le=1.5)
    punch_ramp_s: float = Field(default=0.2, ge=0.15, le=0.3)
    punch_max_per_minute: int = Field(default=3, ge=1, le=3)
    punch_supersample: int = Field(default=2, ge=1, le=3)

    font_path: Path = Field(default_factory=_default_font_path)
    font_family: str = Field(default="", pattern=r"^[A-Za-z0-9 _-]{0,60}$")
    caption_size: int = Field(default=100, ge=44, le=110)
    caption_min_size: int = Field(default=44, ge=32, le=100)
    caption_y: int = Field(default=1480, ge=450, le=1520)
    caption_outline: int = Field(default=6, ge=6, le=10)
    caption_pause_s: float = Field(default=0.3, ge=0.15)
    caption_active: str = Field(default="#00E676", pattern=r"^#[0-9A-Fa-f]{6}$")
    caption_keyword: str = Field(default="#FFD60A", pattern=r"^#[0-9A-Fa-f]{6}$")
    keyword_every_groups: int = Field(default=3, ge=3)

    pace: Literal["natural", "tight", "aggressive"] = "natural"
    retained_pause_s: float = Field(default=0.18, ge=0.12, le=0.3)
    filler_isolation_s: float = Field(default=0.12, ge=0.12)
    max_removed_fraction: float = Field(default=0.15, ge=0, le=0.15)
    min_cut_gap_s: float = Field(default=0.8, ge=0.8)
    max_unverified_gap_s: float = Field(default=1.5, ge=0.6)
    joint_fade_s: float = Field(default=0.025, ge=0.02, le=0.03)

    hook_enabled: bool = True
    hook_start_s: float = Field(default=0.2, ge=0.2, le=0.2)
    hook_end_s: float = Field(default=2.8, ge=2.8, le=2.8)
    hook_fade_s: float = Field(default=0.15, ge=0.1, le=0.2)
    hook_min_clip_s: float = Field(default=8, ge=8)
    hook_y: int = Field(default=410, ge=260, le=900)
    hook_size: int = Field(default=56, ge=36, le=76)
    hook_max_words: int = Field(default=8, ge=1, le=8)
    hook_background: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    hook_foreground: str = Field(default="#111111", pattern=r"^#[0-9A-Fa-f]{6}$")

    logo_corner: Literal["top_left", "top_right", "bottom_left", "bottom_right"] = "top_left"
    logo_width_pct: float = Field(default=9, ge=4, le=10)
    logo_opacity: float = Field(default=0.8, gt=0, le=1)
    logo_margin: int = Field(default=24, ge=12, le=60)
    logo_max_height: int = Field(default=100, ge=32, le=160)

    # Frozen to this clone's current render_compiled_edl defaults. Both arms share these.
    video_preset: str = "veryfast"
    video_crf: int = Field(default=20, ge=0, le=51)
    video_profile: Literal["main", "high"] = "main"
    audio_bitrate: str = "128k"
    loudness_lufs: float = -14
    true_peak_db: float = -1.5
    render_threads: int = Field(default=4, ge=1, le=16)

    pause_natural_s: float = Field(default=0.6, ge=0.3)
    pause_tight_s: float = Field(default=0.45, ge=0.3)
    pause_aggressive_s: float = Field(default=0.3, ge=0.3)

    @model_validator(mode="after")
    def validate_readability(self):
        if not self.font_family:
            from PIL import ImageFont

            self.font_family = ImageFont.truetype(str(self.font_path), self.caption_size).getname()[
                0
            ]

        def luminance(color):
            channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
            linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in channels]
            return sum(a * b for a, b in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))

        if self.caption_min_size > self.caption_size:
            raise ValueError("caption_min_size_exceeds_size")
        if any(
            (luminance(c) + 0.05) / 0.05 < 4.5 for c in (self.caption_active, self.caption_keyword)
        ):
            raise ValueError("caption_color_needs_contrast_4_5_against_black_outline")
        a, b = sorted((luminance(self.hook_background), luminance(self.hook_foreground)))
        if (b + 0.05) / (a + 0.05) < 4.5:
            raise ValueError("hook_colors_need_contrast_4_5")
        return self
