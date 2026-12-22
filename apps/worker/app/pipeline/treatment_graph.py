"""FFmpeg text for the editing tools of ``treatments.py``.

Pure lowering, like ``edl_render.py``: compiled numbers in, closed filter syntax
out. Every filter works on the frames of one shot, so no tool can move a cut.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from .treatments import (
    WHIP_FRAMES,
    CompiledTreatment,
    CompiledZoom,
    MuteWindow,
    punch_frames,
    push_ramp,
)

# The point that stays put while the camera moves: the face, never the centre of
# the frame. In a vertical crop it sits at about 40 % of the height; a wide shot
# starts lower in the frame.
ANCHOR_Y_FACE = 0.40
ANCHOR_Y_WIDE = 0.45

# Voice off and on around a bleeped word: long enough not to click, too short to
# hear a consonant go by.
MUTE_FADE_SECONDS = 0.006

# The light goes down while a held picture waits for its answer.
HOLD_DIM = 0.30

# A camera thrown sideways: share of the width covered at each frame before the
# cut, and the same landing after it. The blur is what the shutter would record.
WHIP_TRAVEL = (0.04, 0.16, 0.40, 0.78)
# A camera flash: white at once on both sides of the cut, then the picture comes back.
FLASH_DECAY = (1.0, 0.55, 0.20)

_BLUR = "avgblur=sizeX={radius}:sizeY=1"


@dataclass(frozen=True)
class ShotLight:
    """How bright a framed shot is: 10th percentile, mean and 90th percentile of
    its luma, and the mean around the eyes when they were found. A look starts from
    there: one fixed curve would crush a face filmed at dusk and wash out a face
    filmed at noon."""

    low: int
    mean: int
    high: int
    face: int | None = None


NEUTRAL_LIGHT = ShotLight(40, 95, 180)

# Episodes are edited videos: they cut where a sentence ends, right where our shots
# do. Left alone, one frame of the next picture flickers at the end of the shot.
SOURCE_CUT_SCORE = 8.0  # of ``scdet``: hand-held moves stay under 7, cuts start at 11
LEFTOVER_MS = 250  # longer than this, it is a picture the viewer has time to see


@dataclass(frozen=True)
class ShotPictures:
    """What was measured on the frames of a shot, before the render.

    ``first`` and ``end`` bound the frames that belong to it: the source had not
    cut yet before them, or had already cut after them.
    """

    light: ShotLight = NEUTRAL_LIGHT
    first: int = 0
    end: int | None = None

    def own_anchors(self, anchors: Sequence[ZoomAnchor]) -> tuple[ZoomAnchor, ...]:
        """The points a zoom turns around, without the ones of the leftovers: the
        picture that covers them brings its own."""
        opening = [anchor for anchor in anchors if anchor.from_frame <= self.first][-1:]
        later = [
            anchor for anchor in anchors
            if anchor.from_frame > self.first
            and (self.end is None or anchor.from_frame < self.end)
        ]
        return (*(replace(anchor, from_frame=0) for anchor in opening), *later)


def own_frames(scores: Sequence[float], *, fps: int) -> tuple[int, int | None]:
    """The frames of a shot between two leftovers of its neighbours in the source,
    from how much each frame differs from the one before it.

    One frame more is taken off each side: the cut may be blended.
    """
    limit, count = round(LEFTOVER_MS * fps / 1000), len(scores)
    cuts = [index for index, score in enumerate(scores) if index and score >= SOURCE_CUT_SCORE]
    first = max((cut + 1 for cut in cuts if cut <= limit), default=0)
    end = min((cut - 1 for cut in cuts if count - cut <= limit and cut - 1 > first), default=None)
    return (first, end) if first < count else (0, None)


@dataclass(frozen=True)
class ZoomAnchor:
    """The point of the picture that stays put while the camera zooms, as shares of it,
    from this frame of the shot on: it changes with the picture, on a cut of the source."""

    from_frame: int
    x: float
    y: float


def number(value: float) -> str:
    if not math.isfinite(value):
        raise ValueError("filter numbers must be finite")
    return f"{value:.6f}".rstrip("0").rstrip(".")


def piecewise(values: Sequence[str], before: Sequence[str]) -> str:
    """The value in force: ``before[i]`` is true until ``values[i + 1]`` takes over.

    Halved at each step, because FFmpeg refuses an expression nested a hundred times.
    """
    if len(values) == 1:
        return values[0]
    half = len(values) // 2
    return (f"if({before[half - 1]},{piecewise(values[:half], before[:half - 1])},"
            f"{piecewise(values[half:], before[half:])})")


def _retime(fps: int) -> str:
    return f"setpts=N/({fps}*TB)"


def without_leftovers(pictures: ShotPictures, *, frames: int, fps: int) -> str:
    """The first and the last frame of the shot held over the leftovers around it."""
    end = frames if pictures.end is None else min(pictures.end, frames)
    if pictures.first == 0 and end == frames:
        return ""
    return (
        f",trim=start_frame={pictures.first}:end_frame={end},{_retime(fps)},"
        f"tpad=start_mode=clone:start={pictures.first}:stop_mode=clone:stop={frames - end}"
    )


# --- camera ---------------------------------------------------------------------


def _zoom_segment(zoom: CompiledZoom, *, fps: int) -> str:
    """The scale while ``zoom`` leads; ``on`` is 1 on the first frame of the shot."""
    if zoom.ease_frames == 0:
        return number(zoom.target)
    done = f"min(1,(on-{zoom.at_frame})/{zoom.ease_frames})"
    if zoom.ease_frames <= punch_frames(fps):
        progress = f"1-pow(1-{done},3)"
    else:
        ramp = push_ramp(zoom.ease_frames, punch_frames=punch_frames(fps))
        curve = number(2 * ramp * (1 - ramp))
        progress = (
            f"st(0,{done});if(lt(ld(0),{number(ramp)}),ld(0)*ld(0)/{curve},"
            f"if(lte(ld(0),{number(1 - ramp)}),(ld(0)-{number(ramp / 2)})/{number(1 - ramp)},"
            f"1-(1-ld(0))*(1-ld(0))/{curve}))"
        )
    return f"{number(zoom.start)}+({number(zoom.target - zoom.start)})*({progress})"


def zoom_expression(zooms: Sequence[CompiledZoom], *, fps: int) -> str:
    """``treatments.scale_at`` written for FFmpeg."""
    expression = "1"
    for zoom in zooms:
        segment = _zoom_segment(zoom, fps=fps)
        expression = (
            segment if zoom.at_frame == 0
            else f"if(lte(on,{zoom.at_frame}),{expression},{segment})"
        )
    return expression


def zoom_filter(
    zooms: Sequence[CompiledZoom], *, fps: int, width: int, height: int,
    anchors: Sequence[ZoomAnchor],
) -> str:
    """A camera move by sub-pixel resampling around a fixed point.

    ``zoompan`` rounds its window to whole pixels and shakes on slow moves;
    ``perspective`` samples at 1/256 of a pixel.
    """
    scale = zoom_expression(zooms, fps=fps)

    before = [f"lte(on,{anchor.from_frame})" for anchor in anchors[1:]]

    def edge(points: Sequence[float], side: float) -> str:
        fixed = piecewise([number(point) for point in points], before)
        reach = piecewise([number(side - point) for point in points], before)
        return f"'st(1,{scale});{fixed}+({reach})/ld(1)'"

    x = [anchor.x * width for anchor in anchors]
    y = [anchor.y * height for anchor in anchors]
    left, right = edge(x, 0), edge(x, width)
    top, bottom = edge(y, 0), edge(y, height)
    return (
        f"perspective=x0={left}:y0={top}:x1={right}:y1={top}:"
        f"x2={left}:y2={bottom}:x3={right}:y3={bottom}:"
        "sense=source:interpolation=cubic:eval=frame"
    )


# --- looks ----------------------------------------------------------------------


# How far the light of a face goes above and below its mean. A curve that ends inside
# those bounds burns the forehead, or drowns the eyes.
_FACE_HIGHLIGHTS, _FACE_SHADOWS = 60, 45


def _graded_luma(
    light: ShotLight, *, black: float, headroom: int, middle: float,
    gamma: tuple[float, float], face: tuple[float, float], contrast: float,
    floor: int, reach: int,
) -> str:
    """A tone curve placed on the light of the shot, as an FFmpeg expression.

    The shadows of the shot go to ``floor``, its mean to ``middle`` of the range,
    then a sine S-curve of strength ``contrast`` spreads what is around it. The face
    comes first: whatever is behind it, it stays between the two places of ``face``.
    Never one place for all: a dark skin stays dark, with all its detail.
    """
    dark = min(48.0, 16 + black * (light.low - 16))
    bright = max(light.high + headroom, dark + 60)
    if light.face is not None:
        dark = max(16.0, min(dark, light.face - _FACE_SHADOWS))
        bright = max(bright, light.face + _FACE_HIGHLIGHTS)
    bright = min(235.0, bright)

    def power_to(place: float, value: float) -> float:
        return math.log(place) / math.log(
            min(0.95, max(0.05, (value - dark) / (bright - dark))))

    power = min(gamma[1], max(gamma[0], power_to(middle, light.mean)))
    if light.face is not None:
        lowest, highest = face
        power = min(max(power, power_to(highest, light.face)), power_to(lowest, light.face))
        power = min(1.6, max(0.5, power))
    x = f"pow(clip((val-{number(dark)})/{number(bright - dark)},0,1),{power:.3f})"
    return f"{floor}+{reach}*({x}-{contrast}*sin(2*PI*{x})/(2*PI))"


def _append_look(
    lines: list[str], *, source: str, target: str, look: str, light: ShotLight,
    width: int, height: int,
) -> None:
    if look == "mono":
        # Silver print: a red filter lights the skin and darkens the sky, then deep
        # blacks, bright highlights, a little grain.
        luma = _graded_luma(light, black=0.75, headroom=16, middle=0.50, gamma=(0.6, 1.3),
                            face=(0.42, 0.62), contrast=0.8, floor=16, reach=219)
        red_filter = ":".join(["0.5:0.42:0.08:0"] * 3)
        lines.append(
            f"[{source}]format=gbrp,colorchannelmixer={red_filter},format=yuv420p,"
            f"lutyuv=y='{luma}':u=128:v=128,vignette=angle=PI/5.8:dither=0,"
            f"noise=c0_seed=5:c0s=9:c0f=t[{target}]"
        )
        return
    # A memory: faded blacks, washed warm colours, light spilling over its edges.
    # The whites stay white: dimmed, a sunny place turns to mud.
    luma = _graded_luma(light, black=0.35, headroom=14, middle=0.44, gamma=(0.8, 1.3),
                        face=(0.38, 0.52), contrast=0.35, floor=34, reach=198)
    lines += [
        f"[{source}]lutyuv=y='{luma}':u='122+(val-128)*0.5':v='132+(val-128)*0.55',"
        f"split=2[{target}_sharp][{target}_wide]",
        f"[{target}_wide]scale={width // 4}:{height // 4}:flags=fast_bilinear,"
        f"gblur=sigma={number(width / 60)},scale={width}:{height}:flags=bilinear[{target}_glow]",
        f"[{target}_sharp][{target}_glow]blend=c0_mode=screen:c0_opacity=0.6:"
        "c1_mode=normal:c1_opacity=1:c2_mode=normal:c2_opacity=1,"
        f"vignette=angle=PI/5.4:dither=0,noise=c0_seed=5:c0s=6:c0f=t[{target}]",
    ]


# --- transitions ----------------------------------------------------------------


def _white(amount: float, first: int, last: int) -> str:
    if amount >= 1:
        luma, chroma = "maxval", "128"
    else:
        luma, chroma = f"val+(maxval-val)*{amount}", f"val+(128-val)*{amount}"
    return f"lutyuv=y='{luma}':u='{chroma}':v='{chroma}':enable='between(n,{first},{last})'"


def _flash_filters(*, entering: bool, leaving: bool, frames: int) -> list[str]:
    filters = []
    if entering:
        filters += [_white(amount, i, i) for i, amount in enumerate(FLASH_DECAY) if i < frames]
    if leaving:
        filters.append(_white(1, frames - 1, frames - 1))
    return filters


def _append_whip(
    lines: list[str], *, source: str, target: str, frames: int, leaving: bool,
    fps: int, width: int, height: int,
) -> None:
    """Slide the last (or first) frames sideways, over their own mirrored edges."""
    cut = frames - WHIP_FRAMES if leaving else WHIP_FRAMES
    moving, still = f"{target}_moving", f"{target}_still"
    head, tail = (still, moving) if leaving else (moving, still)
    travel = WHIP_TRAVEL if leaving else tuple(reversed(WHIP_TRAVEL))
    speeds = [
        round((far - near) * width / 2)
        for near, far in zip((0.0, *WHIP_TRAVEL), WHIP_TRAVEL, strict=False)
    ]
    if not leaving:
        speeds.reverse()
    offset = "+".join(f"eq(n,{i})*{number(share)}" for i, share in enumerate(travel))
    blur = ",".join(
        f"{_BLUR.format(radius=radius)}:enable='eq(n,{i})'" for i, radius in enumerate(speeds)
    )
    lines += [
        f"[{source}]split=2[{head}_in][{tail}_in]",
        f"[{head}_in]trim=end_frame={cut},{_retime(fps)}[{head}]",
        f"[{tail}_in]trim=start_frame={cut},{_retime(fps)}[{tail}]",
        f"[{moving}]split=3[{target}_m][{target}_l][{target}_r]",
        f"[{target}_l]hflip[{target}_lf]",
        f"[{target}_r]hflip[{target}_rf]",
        f"[{target}_lf][{target}_m][{target}_rf]hstack=inputs=3,{blur},"
        f"crop=w={width}:h={height}:x='{width}{'+' if leaving else '-'}{width}*({offset})':y=0"
        f"[{target}_slid]",
    ]
    order = (f"[{still}][{target}_slid]" if leaving else f"[{target}_slid][{still}]")
    lines.append(f"{order}concat=n=2:v=1:a=0[{target}]")


def _append_tape(
    lines: list[str], *, source: str, target: str, frames: int, spoken_frames: int,
    fps: int, width: int, height: int,
) -> None:
    """The shot run backwards on tape in ``frames`` frames: colours washed out, a
    band of static rolling down the picture. Looks and zooms are on the tape; the
    flash or the slide the shot came in with is not."""
    # Fast at first, then slowing to a stop on the opening frame of the shot.
    sampled = sorted({
        round((spoken_frames - 1) * (index / (frames - 1)) ** 1.5)
        for index in range(frames)
    })
    picks = "+".join(f"eq(n,{frame})" for frame in sampled)
    band, snow = round(height * 0.135), round(height * 0.115)
    # The band rolls down fast enough to cross the picture more than once.
    roll = f"mod({round(height * 3.8)}-n*{round(height * 0.137)},{round(height * 1.125)})-{snow}"
    strip_y = f"clip({roll}-{round(height * 0.01)},0,{height - band})"
    lines += [
        f"[{source}]trim=end_frame={spoken_frames},select='{picks}',{_retime(fps)},reverse,"
        f"{_retime(fps)},tpad=stop_mode=clone:stop={frames},"
        f"trim=end_frame={frames},{_retime(fps)},"
        "eq=saturation=0.5:contrast=1.08:brightness=0.03,"
        "chromashift=cbh=-14:crh=14:edge=smear,avgblur=sizeX=4:sizeY=2,"
        f"split=2[{target}_base][{target}_strip]",
        f"[{target}_strip]scale={round(width * 0.6) * 2}:{height}:flags=fast_bilinear,"
        f"crop=w={width}:h={band}:x='{number(width * 0.1)}+{number(width * 0.065)}*sin(n*2.1)':"
        f"y='{strip_y}',{_BLUR.format(radius=18)},format=yuva420p,"
        "geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='255*min(1,min(Y,H-Y)/50)'"
        f"[{target}_torn]",
        f"[{target}_base][{target}_torn]overlay=x=0:y='{strip_y}'[{target}_rolled]",
        f"color=c=gray:s={width}x{snow}:r={fps}:d={number(frames / fps)},format=gray,"
        f"noise=all_seed=7:alls=100:allf=t+u,{_BLUR.format(radius=9)},"
        "lut=y='clip((val-128)*9+90,0,255)',format=yuva420p,"
        "geq=lum=225:cb=128:cr=128:a='0.9*lum(X,Y)*pow(max(0,1-abs(2*Y/H-1)),1.4)'"
        f"[{target}_snow]",
        f"[{target}_rolled][{target}_snow]overlay=x=0:y='{roll}':eof_action=pass,"
        f"noise=all_seed=3:alls=18:allf=t,format=yuv420p,trim=end_frame={frames},"
        f"{_retime(fps)},setsar=1[{target}]",
    ]


# --- one shot -------------------------------------------------------------------


def append_treated_pictures(
    lines: list[str],
    *,
    source_label: str,
    shot_index: int,
    treatment: CompiledTreatment | None,
    shot_frames: int,
    entering: str,
    leaving: str,
    fps: int,
    width: int,
    height: int,
    anchors: Sequence[ZoomAnchor],
    light: ShotLight,
) -> str:
    """Every picture tool of one shot, in the order a compositor stacks them:
    camera, look, light, then the cut."""
    t = treatment or CompiledTreatment()
    spoken = shot_frames - t.tail_frames
    visible = spoken + t.hold_frames
    # Exactly the spoken frames first: a held picture is the last of them.
    chain = ["tpad=stop_mode=clone:stop=3", f"trim=end_frame={spoken}", _retime(fps)]
    if t.hold_frames:
        chain += [f"tpad=stop_mode=clone:stop={t.hold_frames}", _retime(fps)]
    chain.append("format=yuv420p")
    if t.zooms:
        chain.append(zoom_filter(t.zooms, fps=fps, width=width, height=height, anchors=anchors))
    if t.look != "none":
        graded = f"v_look_{shot_index}"
        lines.append(f"[{source_label}]{','.join(chain)}[{graded}_in]")
        _append_look(lines, source=f"{graded}_in", target=graded, look=t.look, light=light,
                     width=width, height=height)
        source_label, chain = graded, []
    if t.hold_frames:
        # A fade that would need far longer than the hold: only its start is seen.
        chain.append(f"fade=t=out:s={spoken}:n={round(t.hold_frames / HOLD_DIM)}")
    label, tape = f"v_tool_{shot_index}", f"v_tape_{shot_index}"
    ends = f"split=2[{label}][{tape}_in]" if t.rewind_frames else f"null[{label}]"
    lines.append(f"[{source_label}]{','.join([*chain, 'setsar=1', ends])}")
    flash = _flash_filters(entering=entering == "flash", leaving=leaving == "flash",
                           frames=visible)
    if flash:
        lines.append(f"[{label}]{','.join(flash)}[{label}_flash]")
        label = f"{label}_flash"
    for active, is_leaving in ((entering == "whip", False), (leaving == "whip", True)):
        if active:
            target = f"v_whip_{shot_index}_{'out' if is_leaving else 'in'}"
            _append_whip(lines, source=label, target=target, frames=visible, leaving=is_leaving,
                         fps=fps, width=width, height=height)
            label = target
    if t.rewind_frames:
        _append_tape(lines, source=f"{tape}_in", target=tape, frames=t.rewind_frames,
                     spoken_frames=spoken, fps=fps, width=width, height=height)
        lines.append(f"[{label}][{tape}]concat=n=2:v=1:a=0[v_rewind_{shot_index}]")
        label = f"v_rewind_{shot_index}"
    return label


def mute_filter(windows: Sequence[MuteWindow]) -> str:
    """The voice off inside each window, to the sample."""
    gate = "*".join(
        f"(1-clip(min(t-{number(window.in_ms / 1000)},{number(window.out_ms / 1000)}-t)"
        f"/{number(MUTE_FADE_SECONDS)},0,1))"
        for window in windows
    )
    return (
        f"aeval=exprs='val(0)*{gate}|val(1)*{gate}':c=same,"
        "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
    )
