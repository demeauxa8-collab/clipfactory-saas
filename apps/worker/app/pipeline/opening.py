"""First-second craft: opening frame choice and the on-screen hook overlay.

Two things decide whether a vertical clip is watched past its first second:

1. the frame the platform freezes as the thumbnail (the very first frame of the
   clip), and
2. the promise printed on top of it.

Both live here, because both are decisions about the same instant and both must
respect the same rule: the spoken word owns the clock. Nothing in this module
may move a cut past the first word, and nothing here invents a timestamp — the
caller passes offsets it already computed from the word-level transcript.

Part 1 — opening frame
----------------------
``choose_opening_frame`` ranks already-extracted candidate frames and returns
the best offset *and* its score, so the caller can keep the original cut when
nothing beats it. Everything is measured with Pillow (already a dependency):

* sharpness      variance of the 3x3 Laplacian on a normalized grayscale copy;
* exposure       mean luma inside a comfortable band, penalized by the fraction
                 of crushed/blown pixels;
* stillness      1 - gradient anisotropy. Motion blur smears detail along the
                 direction of travel, so it collapses the gradient energy on one
                 axis while leaving the other one intact. Defocus blur, by
                 contrast, kills both axes and is already caught by sharpness.

What this CANNOT measure without a new dependency (honest list): eyes open or
mid-blink, mouth closed vs caught mid-syllable, gaze direction, expression, and
whether the subject is even facing the camera. Those need a face/landmark model.
The extension point is ``FrameCandidate.external_quality``: when the deep-vision
pass can score a frame on those criteria, it fills that field with a 0..1 value
and it is blended in with ``EXTERNAL_WEIGHT``. No other code has to change.

Part 2 — hook overlay
---------------------
``hook_events`` builds the ASS events of the written hook: at most three lines, as
their author broke them, each black on its own white box at the top of the frame.
It is there on the first frame, stays long enough to be read once, and leaves on
a cut when one falls right after (``hook_display_seconds``). A hook that cannot
hold on three lines is not shown: it is never truncated. Deliberately unlike the
karaoke captions: top of the frame, dark on light, no word highlight.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

from PIL import Image

from .typeface import FONT_BOLD, FONT_NAME, text_width
from .wording import dangles

# ---------------------------------------------------------------------------
# Part 1 — opening frame selection
# ---------------------------------------------------------------------------

# Frames are normalized to a common width before measurement so that sharpness
# is comparable between sources of different resolutions.
WORK_WIDTH = 320

# Laplacian variance is unbounded, so it is squashed by v / (v + K). K is the
# value that scores 0.5; it was calibrated on real 512 px frames extracted from
# a 720p talking-head source (visibly blurred frames land near 40-120, clean
# frames near 400-1500).
SHARPNESS_HALF_POINT = 260.0

# Mean luma band that reads well after platform re-encoding, and the outer
# limits where a frame is considered unusable (0.0). The band is deliberately
# generous on the bright side: sunny outdoor vlogs and white product pages are
# normal footage, not mistakes.
EXPOSURE_IDEAL_LOW = 80.0
EXPOSURE_IDEAL_HIGH = 195.0
EXPOSURE_FLOOR = 20.0
EXPOSURE_CEILING = 245.0
# Fraction of crushed (<=2) or blown (>=253) pixels at which the clipping
# penalty saturates. A blown sky costs some points, it never disqualifies a
# frame on its own, hence the capped penalty.
CLIPPING_TOLERANCE = 0.35
MAX_CLIPPING_PENALTY = 0.6

WEIGHT_SHARPNESS = 0.55
WEIGHT_EXPOSURE = 0.30
WEIGHT_STILLNESS = 0.15
# Weight given to an externally supplied 0..1 quality (deep vision: eyes open,
# mouth closed, facing camera). Absent by default.
EXTERNAL_WEIGHT = 0.35

# Hard cap on how far the opening may be nudged. Larger windows change which
# words open the clip, which is a different (and much riskier) decision.
SEARCH_RADIUS_SECONDS = 0.4
# Silence kept in front of the first word: a clip that opens exactly on the
# attack of a syllable sounds clipped.
DEFAULT_LEAD_IN_SECONDS = 0.12
# Score subtracted at the very edge of the search window, scaled linearly with
# distance: a marginally prettier frame is not worth a visible drift.
DRIFT_PENALTY = 0.05
# Below this gain the caller should keep the original frame.
DEFAULT_MIN_GAIN = 0.04


@dataclass(frozen=True)
class FrameCandidate:
    """One already-extracted still, with its offset from the current cut point.

    ``offset_seconds`` is relative to the cut the clip currently uses: 0.0 is
    the frame we would ship today, negative starts earlier, positive later.

    ``external_quality`` is the extension point for criteria this module cannot
    measure (eyes open, mouth closed, gaze). It is a 0..1 score; leave it None
    until a vision pass can fill it.
    """

    offset_seconds: float
    path: str
    external_quality: float | None = None


@dataclass(frozen=True)
class FrameQuality:
    """Measured quality of a single still, all sub-scores normalized to 0..1."""

    sharpness: float  # raw Laplacian variance, kept for logs/thresholds
    sharpness_score: float
    brightness: float  # raw mean luma 0..255
    exposure_score: float
    clipped_fraction: float
    motion_blur: float  # 0 = isotropic detail, 1 = fully directional smear
    score: float


@dataclass(frozen=True)
class ScoredFrame:
    """A candidate with its measured quality and its final ranking score."""

    candidate: FrameCandidate
    quality: FrameQuality
    score: float  # quality.score blended with external_quality, minus drift


@dataclass(frozen=True)
class OpeningFrameChoice:
    """Best eligible candidate, plus what the original cut scored.

    The caller decides: ``gain`` is None when the original frame was not part of
    the candidate list, otherwise it is ``score - baseline_score``.
    """

    offset_seconds: float
    path: str
    score: float
    quality: FrameQuality
    baseline_offset_seconds: float
    baseline_score: float | None
    gain: float | None
    min_gain: float
    considered: tuple[ScoredFrame, ...]

    @property
    def is_worth_shifting(self) -> bool:
        """True when moving the cut is justified by a real quality gain."""
        if self.offset_seconds == self.baseline_offset_seconds:
            return False
        if self.gain is None:
            return True
        return self.gain >= self.min_gain


def _load_luma(path: str) -> tuple[list[int], int, int, list[int]] | None:
    """Return (pixels, width, height, full_resolution_histogram) or None.

    Clipping is measured on the full-resolution histogram (downscaling averages
    blown highlights away), sharpness on the normalized copy.
    """
    try:
        with Image.open(path) as image:
            grey = image.convert("L")
            histogram = grey.histogram()
            width, height = grey.size
            if width <= 0 or height <= 0:
                return None
            if width > WORK_WIDTH:
                new_height = max(1, round(height * WORK_WIDTH / width))
                grey = grey.resize((WORK_WIDTH, new_height), Image.Resampling.BILINEAR)
            # "L" mode packs one byte per pixel, so the raw buffer already is
            # the luma plane in row-major order.
            pixels = list(grey.tobytes())
            work_width, work_height = grey.size
    except (OSError, ValueError):
        return None
    if work_width < 3 or work_height < 3:
        return None
    return pixels, work_width, work_height, histogram


def _detail_metrics(pixels: list[int], width: int, height: int) -> tuple[float, float]:
    """Single pass returning (laplacian_variance, gradient_anisotropy).

    Anisotropy is |Ex - Ey| / (Ex + Ey) over squared first differences: a whip
    pan or a fast hand smears one axis only, so the two energies diverge.
    """
    total = 0.0
    total_squared = 0.0
    energy_x = 0.0
    energy_y = 0.0
    count = 0
    for y in range(1, height - 1):
        row = y * width
        above = row - width
        below = row + width
        for x in range(1, width - 1):
            index = row + x
            centre = pixels[index]
            left = pixels[index - 1]
            right = pixels[index + 1]
            up = pixels[above + x]
            down = pixels[below + x]
            laplacian = left + right + up + down - 4 * centre
            total += laplacian
            total_squared += laplacian * laplacian
            dx = right - centre
            dy = down - centre
            energy_x += dx * dx
            energy_y += dy * dy
            count += 1
    if count == 0:
        return 0.0, 0.0
    mean = total / count
    variance = max(0.0, total_squared / count - mean * mean)
    energy_sum = energy_x + energy_y
    anisotropy = abs(energy_x - energy_y) / energy_sum if energy_sum > 0 else 0.0
    return variance, min(1.0, anisotropy)


def _exposure_score(histogram: list[int], *, pixel_count: int) -> tuple[float, float, float]:
    """Return (brightness, clipped_fraction, exposure_score)."""
    if pixel_count <= 0:
        return 0.0, 1.0, 0.0
    weighted = sum(level * count for level, count in enumerate(histogram))
    brightness = weighted / pixel_count
    clipped = sum(histogram[:3]) + sum(histogram[253:])
    clipped_fraction = clipped / pixel_count

    if EXPOSURE_IDEAL_LOW <= brightness <= EXPOSURE_IDEAL_HIGH:
        band = 1.0
    elif brightness < EXPOSURE_IDEAL_LOW:
        span = EXPOSURE_IDEAL_LOW - EXPOSURE_FLOOR
        band = max(0.0, (brightness - EXPOSURE_FLOOR) / span) if span > 0 else 0.0
    else:
        span = EXPOSURE_CEILING - EXPOSURE_IDEAL_HIGH
        band = max(0.0, (EXPOSURE_CEILING - brightness) / span) if span > 0 else 0.0

    saturation = min(1.0, clipped_fraction / CLIPPING_TOLERANCE) if CLIPPING_TOLERANCE > 0 else 0.0
    penalty = MAX_CLIPPING_PENALTY * saturation
    return brightness, clipped_fraction, max(0.0, band * (1.0 - penalty))


def score_frame(path: str) -> FrameQuality | None:
    """Measure one still. Returns None when the file cannot be read as an image."""
    loaded = _load_luma(path)
    if loaded is None:
        return None
    pixels, width, height, histogram = loaded
    variance, anisotropy = _detail_metrics(pixels, width, height)
    sharpness_score = variance / (variance + SHARPNESS_HALF_POINT)
    brightness, clipped_fraction, exposure = _exposure_score(
        histogram, pixel_count=sum(histogram)
    )
    stillness = 1.0 - anisotropy
    score = (
        WEIGHT_SHARPNESS * sharpness_score
        + WEIGHT_EXPOSURE * exposure
        + WEIGHT_STILLNESS * stillness
    )
    return FrameQuality(
        sharpness=variance,
        sharpness_score=sharpness_score,
        brightness=brightness,
        exposure_score=exposure,
        clipped_fraction=clipped_fraction,
        motion_blur=anisotropy,
        score=min(1.0, max(0.0, score)),
    )


def _is_eligible(
    candidate: FrameCandidate,
    *,
    baseline_offset_seconds: float,
    search_radius_seconds: float,
    latest_offset_seconds: float | None,
) -> bool:
    distance = abs(candidate.offset_seconds - baseline_offset_seconds)
    if distance > search_radius_seconds + 1e-9:
        return False
    if latest_offset_seconds is None:
        return True
    return candidate.offset_seconds <= latest_offset_seconds + 1e-9


def choose_opening_frame(
    candidates: Sequence[FrameCandidate],
    *,
    baseline_offset_seconds: float = 0.0,
    first_word_offset_seconds: float | None = None,
    lead_in_seconds: float = DEFAULT_LEAD_IN_SECONDS,
    search_radius_seconds: float = SEARCH_RADIUS_SECONDS,
    min_gain: float = DEFAULT_MIN_GAIN,
) -> OpeningFrameChoice | None:
    """Pick the best opening frame among already-extracted candidates.

    ``first_word_offset_seconds`` is the offset (same origin as the candidates)
    at which the first spoken word starts. No candidate later than
    ``first_word_offset_seconds - lead_in_seconds`` is ever eligible: text beats
    picture, and a prettier frame is never worth eating the first word. The
    search window itself is clamped to ``SEARCH_RADIUS_SECONDS``.

    Returns None when no candidate is eligible or readable. Otherwise the result
    carries the winning offset, its score, and the score of the original cut so
    the caller can leave the clip alone (``is_worth_shifting``).
    """
    search_radius_seconds = min(max(0.0, search_radius_seconds), SEARCH_RADIUS_SECONDS)
    latest_offset_seconds: float | None = None
    if first_word_offset_seconds is not None:
        latest_offset_seconds = first_word_offset_seconds - max(0.0, lead_in_seconds)

    scored: list[ScoredFrame] = []
    for candidate in candidates:
        if not _is_eligible(
            candidate,
            baseline_offset_seconds=baseline_offset_seconds,
            search_radius_seconds=search_radius_seconds,
            latest_offset_seconds=latest_offset_seconds,
        ):
            continue
        quality = score_frame(candidate.path)
        if quality is None:
            continue
        score = quality.score
        if candidate.external_quality is not None:
            external = min(1.0, max(0.0, candidate.external_quality))
            score = (1.0 - EXTERNAL_WEIGHT) * score + EXTERNAL_WEIGHT * external
        if search_radius_seconds > 0:
            distance = abs(candidate.offset_seconds - baseline_offset_seconds)
            score -= DRIFT_PENALTY * (distance / search_radius_seconds)
        scored.append(ScoredFrame(candidate=candidate, quality=quality, score=score))

    if not scored:
        return None

    baseline = next(
        (
            item
            for item in scored
            if abs(item.candidate.offset_seconds - baseline_offset_seconds) <= 1e-9
        ),
        None,
    )
    # Ties go to the smallest move, then to the earliest offset, so the result
    # is deterministic and biased towards leaving the cut where it is.
    best = min(
        scored,
        key=lambda item: (
            -item.score,
            abs(item.candidate.offset_seconds - baseline_offset_seconds),
            item.candidate.offset_seconds,
        ),
    )
    baseline_score = baseline.score if baseline is not None else None
    return OpeningFrameChoice(
        offset_seconds=best.candidate.offset_seconds,
        path=best.candidate.path,
        score=best.score,
        quality=best.quality,
        baseline_offset_seconds=baseline_offset_seconds,
        baseline_score=baseline_score,
        gain=None if baseline_score is None else best.score - baseline_score,
        min_gain=min_gain,
        considered=tuple(scored),
    )


# ---------------------------------------------------------------------------
# Part 2 — on-screen hook overlay
# ---------------------------------------------------------------------------

HOOK_STYLE_NAME = "CFOpeningHook"
# Black on white boxes that hug each line: the look of the platforms' own text
# tool, which survives any picture and never reads as the captions. The band it
# replaces was drawn at 50 px on the first real runs: nobody would have read it.
HOOK_MAX_LINES = 3
HOOK_MAX_LINE_CHARS = 26
HOOK_TOP = 230  # under the apps' own top bar, above the eyes of a close-up
HOOK_HIGHEST = 150  # where it goes up to when a face is high in the frame
HOOK_LOWEST = 1200  # under a chin, it stays above two lines of captions
HOOK_MAX_FONT_SIZE = 104
HOOK_MIN_FONT_SIZE = 72
HOOK_MAX_TEXT_WIDTH = 900
BOX_LINE_HEIGHT = 1.02  # of the type size: the boxes of two lines touch
BOX_OVERLAP = 2  # pixels, or a hairline of picture shows between two boxes
BOX_PADDING = 0.25  # of the type size, on each side
BOX_RADIUS = 0.17
HOOK_LAYER = 1
HOOK_FADE_OUT_MS = 120
# Display time. In 173 measured Shorts the written hook left after 6.7 s (median)
# in the best ones against 28 s in the worst; the agency removes it at 2.5 s, on
# the first cut.
HOOK_READING_CHARS_PER_SECOND = 20.0
HOOK_MIN_SECONDS = 2.5
HOOK_MAX_SECONDS = 5.0
DEFAULT_HOOK_SECONDS = HOOK_MIN_SECONDS


@dataclass(frozen=True)
class HookLayout:
    """The written hook, line by line, at the size and the height that fit the frame."""

    lines: tuple[str, ...]
    font_size: int
    top: int = HOOK_TOP

    @property
    def bottom_y(self) -> int:
        return self.top + _hook_height(len(self.lines), self.font_size)


def _hook_height(lines: int, font_size: int) -> int:
    return lines * (box_height(font_size) - BOX_OVERLAP) + BOX_OVERLAP


def _splits(words: list[str], parts: int) -> Iterator[tuple[str, ...]]:
    if parts == 1:
        yield (" ".join(words),)
        return
    for i in range(1, len(words) - parts + 2):
        for rest in _splits(words[i:], parts - 1):
            yield (" ".join(words[:i]), *rest)


def hook_lines(text: str) -> tuple[str, ...] | None:
    """The lines to show: the author's own when they hold, else the most balanced
    break that leaves no article or preposition hanging. None when the text does
    not hold on three lines."""
    written = [line for line in (" ".join(raw.split()) for raw in text.splitlines()) if line]
    if not written:
        return None
    if (
        len(written) <= HOOK_MAX_LINES
        and all(len(line) <= HOOK_MAX_LINE_CHARS for line in written)
        and not any(dangles(line) for line in written[:-1])
    ):
        return tuple(written)
    words = " ".join(written).split(" ")
    if len(" ".join(words)) > HOOK_MAX_LINES * HOOK_MAX_LINE_CHARS + HOOK_MAX_LINES - 1:
        return None
    breaks = [
        (sum(dangles(line) for line in lines[:-1]), len(lines),
         max(map(len, lines)) - min(map(len, lines)), lines)
        for parts in range(1, min(HOOK_MAX_LINES, len(words)) + 1)
        for lines in _splits(words, parts)
        if max(map(len, lines)) <= HOOK_MAX_LINE_CHARS
    ]
    return min(breaks)[3] if breaks else None


def hook_layout(text: str, face: tuple[int, int] | None = None) -> HookLayout | None:
    """Lines, type size and place of the written hook, or None when it cannot be shown.

    ``face`` is the band of the frame, in pixels, where the face under the hook is
    while it is shown, from the forehead to the chin. The hook stays out of it: it
    goes up, then gets smaller, then goes under the chin.
    """
    lines = hook_lines(text)
    if lines is None:
        return None
    widest = max(text_width(line) for line in lines)
    size = min(HOOK_MAX_FONT_SIZE, int(HOOK_MAX_TEXT_WIDTH / widest))
    if face is None:
        return HookLayout(lines, size)
    forehead, chin = face
    sizes = range(size, min(size, HOOK_MIN_FONT_SIZE) - 1, -1)
    for smaller in sizes:
        height = _hook_height(len(lines), smaller)
        if HOOK_HIGHEST + height <= forehead:
            return HookLayout(lines, smaller, min(HOOK_TOP, forehead - height))
    for smaller in sizes:
        if chin + _hook_height(len(lines), smaller) <= HOOK_LOWEST:
            return HookLayout(lines, smaller, max(HOOK_TOP, chin))
    return HookLayout(lines, size, HOOK_HIGHEST)


def hook_display_seconds(text: str, cuts: Sequence[float] = ()) -> float:
    """How long the hook stays: the time to read it once, then until the first
    cut that follows, if one falls soon enough."""
    characters = sum(len(line) for line in hook_lines(text) or ())
    reading = min(
        max(characters / HOOK_READING_CHARS_PER_SECOND, HOOK_MIN_SECONDS), HOOK_MAX_SECONDS
    )
    # A cut slightly early still wins: text that leaves with its picture reads
    # as part of the edit.
    return next((cut for cut in cuts if 0.85 * reading <= cut <= HOOK_MAX_SECONDS), reading)


def hook_style_line() -> str:
    """The ``Style:`` line to append to a [V4+ Styles] block (ASS_STYLE_FORMAT)."""
    return (
        f"Style: {HOOK_STYLE_NAME},{FONT_NAME},{HOOK_MAX_FONT_SIZE},"
        "&H00000000,&H00000000,&H00000000,&H00000000,"
        f"{FONT_BOLD},0,0,0,100,100,0,0,1,0,0,8,0,0,0,1"
    )


def _format_ass_time(seconds: float) -> str:
    centiseconds = int(max(0.0, seconds) * 100 + 1e-6)
    hours, remainder = divmod(centiseconds, 360_000)
    minutes, rest = divmod(remainder, 6_000)
    return f"{hours}:{minutes:02d}:{rest // 100:02d}.{rest % 100:02d}"


def box_height(font_size: int) -> int:
    return round(BOX_LINE_HEIGHT * font_size)


def boxed_line(
    line: str, *, font_size: int, top: int, place: Callable[[int], str]
) -> tuple[str, str]:
    """One line of black type on its white box, as the texts of two ASS events:
    the box, then the letters. ``place`` writes the tags that put a thing at a
    height (``\\pos`` or ``\\move``, with what the two share)."""
    height = box_height(font_size)
    width = round(text_width(line) * font_size + 2 * BOX_PADDING * font_size)
    r = round(BOX_RADIUS * font_size)
    box = (
        f"m {r} 0 l {width - r} 0 b {width} 0 {width} 0 {width} {r} l {width} {height - r} "
        f"b {width} {height} {width} {height} {width - r} {height} l {r} {height} "
        f"b 0 {height} 0 {height} 0 {height - r} l 0 {r} b 0 0 0 0 {r} 0"
    )
    # libass reads braces as override blocks and a backslash as an escape.
    safe = line.replace("{", "(").replace("}", ")").replace("\\", "/")
    # Capitals sit a hair high in their line box.
    middle = top + round(height / 2 - 0.02 * font_size)
    return (
        f"{{\\an8{place(top)}\\1c&HFFFFFF&\\p1}}{box}{{\\p0}}",
        f"{{\\an5{place(middle)}\\fs{font_size}}}{safe}",
    )


def hook_events(
    text: str, *, end_seconds: float = DEFAULT_HOOK_SECONDS, face: tuple[int, int] | None = None
) -> list[str]:
    """The written hook as ASS Dialogue events, one box and one line of type per
    line, from the first frame to ``end_seconds``. Empty when there is nothing to
    show. ``face``: see :func:`hook_layout`."""
    layout = hook_layout(text, face)
    if layout is None or end_seconds <= 0:
        return []
    head = (
        f"Dialogue: {{layer}},{_format_ass_time(0)},{_format_ass_time(end_seconds)},"
        f"{HOOK_STYLE_NAME},,0,0,0,,"
    )
    step = box_height(layout.font_size) - BOX_OVERLAP

    def place(y: int) -> str:
        return f"\\pos(540,{y})\\fad(0,{HOOK_FADE_OUT_MS})"

    drawn = [
        boxed_line(line, font_size=layout.font_size, top=layout.top + index * step, place=place)
        for index, line in enumerate(layout.lines)
    ]
    # Every box under every letter: a box never covers the line above it.
    return [head.format(layer=HOOK_LAYER) + box for box, _ in drawn] + [
        head.format(layer=HOOK_LAYER + 1) + letters for _, letters in drawn
    ]
