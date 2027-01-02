"""Sparse payoff-only punch-ins, fixed output geometry and bounded face anchors."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .faces import FaceBox
from .settings import EffectsSettings


@dataclass(frozen=True)
class PayoffWindow:
    """Output-clock word interval, resolved from source word IDs by the caller."""

    start_s: float
    end_s: float
    face: FaceBox | None
    framing: str = "locked_face"

    def __post_init__(self) -> None:
        if not (
            math.isfinite(self.start_s)
            and math.isfinite(self.end_s)
            and 0 <= self.start_s < self.end_s
        ):
            raise ValueError("invalid_payoff_window")


@dataclass(frozen=True)
class Punch:
    start_s: float
    end_s: float
    face: FaceBox
    scale: float


def plan_punches(
    windows: tuple[PayoffWindow, ...], duration_s: float, settings: EffectsSettings
) -> tuple[Punch, ...]:
    if not math.isfinite(duration_s) or duration_s <= 0:
        raise ValueError("invalid_clip_duration")
    result = []
    for window in sorted(windows, key=lambda w: w.start_s):
        if window.framing != "locked_face" or window.face is None:
            continue
        start = max(settings.punch_open_guard_s, window.start_s)
        end = min(
            window.end_s, start + settings.punch_duration_s, duration_s - settings.punch_end_guard_s
        )
        if end - start < 2 * settings.punch_ramp_s:
            continue
        if result and start - result[-1].start_s < settings.punch_gap_s:
            continue
        # Crop at maximum zoom must contain the entire detected face. Since
        # the zoom is monotone on each ramp, its endpoints prove the bound.
        cx, cy = window.face.center
        left, top = cx * (1 - 1 / settings.punch_scale), cy * (1 - 1 / settings.punch_scale)
        if (
            window.face.x < left
            or window.face.y < top
            or window.face.x + window.face.width > left + 1 / settings.punch_scale
            or window.face.y + window.face.height > top + 1 / settings.punch_scale
        ):
            continue
        result.append(Punch(start, end, window.face, settings.punch_scale))
        if len(result) >= math.ceil(duration_s / 60 * settings.punch_max_per_minute):
            break
    return tuple(result)


def punch_filter(punches: tuple[Punch, ...], settings: EffectsSettings) -> str:
    """Fixed size zoompan; smoothstep ramps, zero zoom outside the payoff.

    The anchor stays at its original screen position, avoiding an extra pan.
    Oversampling reduces zoompan's integer-coordinate quantization.
    """
    if not punches:
        return "null"
    if any(p.scale > 1.10 or p.scale <= 1 or p.end_s <= p.start_s for p in punches):
        raise ValueError("invalid_punch")
    zoom, xs, ys = "1", "0", "0"
    for p in punches:
        start, end = p.start_s * settings.fps, p.end_s * settings.fps
        ramp = min(settings.punch_ramp_s * settings.fps, (end - start) / 2)
        up = f"min(1,max(0,(on-{start:.6f})/{ramp:.6f}))"
        down = f"min(1,max(0,({end:.6f}-on)/{ramp:.6f}))"
        phase = f"min({up},{down})"
        ease = f"({phase})*({phase})*(3-2*({phase}))"
        zoom += f"+{p.scale - 1:.8f}*({ease})"
        enabled = f"between(on,{start:.6f},{end:.6f})"
        cx, cy = p.face.center
        xs += f"+{enabled}*{cx:.8f}*iw*(1-1/zoom)"
        ys += f"+{enabled}*{cy:.8f}*ih*(1-1/zoom)"
    return (
        f"scale={settings.width * settings.punch_supersample}:"
        f"{settings.height * settings.punch_supersample}:flags=lanczos,"
        f"zoompan=z='{zoom}':x='min(iw-iw/zoom,max(0,{xs}))':"
        f"y='min(ih-ih/zoom,max(0,{ys}))':d=1:"
        f"s={settings.width}x{settings.height}:fps={settings.fps}"
    )
