"""Hooks and editing lab (v2) settings. Same finishing as v1; rhythm, captions,
hook title, ruptures and openings are tuned for the v2 comparison."""

from typing import Literal

from pydantic import Field
from pydantic_settings import SettingsConfigDict

from .settings import EffectsSettings


class HooksLabSettings(EffectsSettings):
    model_config = SettingsConfigDict(env_prefix="HOOKSLAB_", env_file=None, extra="forbid")

    # Rhythm: pauses over 250 ms tightened to 120 ms; transcribed fillers removed.
    pace: Literal["natural", "tight", "aggressive"] = "aggressive"
    pause_aggressive_s: float = Field(default=0.25, ge=0.2)
    retained_pause_s: float = Field(default=0.12, ge=0.08, le=0.3)
    max_removed_fraction: float = Field(default=0.3, ge=0, le=0.4)
    min_cut_gap_s: float = Field(default=0.3, ge=0.2)
    # Long gaps are tightened only when the audio proves they are silent (see acoustic.py).
    max_unverified_gap_s: float = Field(default=8.0, ge=0.6)
    filler_isolation_s: float = Field(default=0.04, ge=0.02)

    # Captions. On a locked face the chest sits under the chin: captions go there, clear
    # of the face and of prints on clothing; on a wide shot they stay under the picture.
    caption_words_max: int = Field(default=3, ge=1, le=4)
    caption_uppercase: bool = True
    caption_y_face: int = Field(default=1150, ge=900, le=1520)

    # Hook title: from the first frame, on a translucent band.
    hook_title_end_s: float = Field(default=3.0, ge=1.5, le=60)
    hook_title_y: int = Field(default=300, ge=260, le=700)
    hook_title_size: int = Field(default=68, ge=40, le=80)
    hook_title_min_size: int = Field(default=50, ge=36, le=80)
    hook_band_opacity: float = Field(default=0.7, gt=0, le=1)

    # Ruptures: cut-zooms at word boundaries.
    rupture_first_before_s: float = Field(default=1.5, gt=0.5, le=3)
    rupture_interval_min_s: float = Field(default=3.0, ge=1.5)
    rupture_interval_max_s: float = Field(default=5.0, le=8)
    rupture_target_s: float = Field(default=4.0, ge=2, le=6)
    rupture_scales_face: tuple[float, ...] = (1.10, 1.06)
    rupture_scales_wide: tuple[float, ...] = (1.25, 1.15)

    # Openings and moments.
    teaser_min_s: float = Field(default=1.2, ge=0.8)
    teaser_max_s: float = Field(default=2.5, le=4)
    moment_min_s: float = 22
    moment_max_s: float = 58
    start_min_remaining_s: float = 25
    hook_score_threshold: int = Field(default=3, ge=1, le=4)
