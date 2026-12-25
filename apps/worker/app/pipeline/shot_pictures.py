"""Which frames of the source belong to a shot, and how bright they are.

Episodes are edited videos. They cut, dissolve and burn where a sentence ends, right
where our shots stop: left alone, a shot ends on a flicker of the next picture, or on
the title card of the next chapter. So every shot is looked at once before the render.
What it shows of another picture after its last word, or before its first one, is covered
by its own nearest frame while the sound goes on. A cutaway has no words to wait for: it
slides inside the picture that was asked for, and slows down when that one is too short.

The decisions are plain functions on numbers; ``measure_pictures`` reads the numbers.
"""

from __future__ import annotations

import asyncio
import math
import os
import re
import statistics
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import groupby

from PIL import Image, ImageChops, ImageStat

from .edl import CompiledEDL, CompiledShot
from .edl_render import COMPARED_SIDE, shot_probe_graph
from .ffmpeg import FFmpegError, _run, time_limit, together
from .treatment_graph import ShotLight, ShotPictures

# How much a frame differs from the one before it, out of 100. In 200,000 frames of five
# episodes, a frame that differs 5 more than its predecessor is a cut, down to the jump
# cut of a face that hardly moved; one time in 40, a camera thrown around.
CUT_JUMP = 5.0
# Next to a cut, frames that still change this much, and this many times more than usual
# in the shot, belong to the same transition: a film burn, a whip, a zoom.
CHANGING, TIMES_USUAL = 6.0, 3.0
DOUBLED = 0.2  # a frame shown twice, 25 frames per second becoming 30
# A dissolve or a fade never jumps. But each of its frames is halfway between the ones
# around it, and a camera that moves never gives that: of 2,424 moving frames, the closest
# was off by 0.53 of the change. Past that proof, its paler ends are looked for more freely.
MIX_REACH = 3
MIX_CHANGE, MIX_RESIDUE = 2.0, 0.5
MIX_END_CHANGE, MIX_END_RESIDUE = 1.0, 0.7
# Light that changes in a car mixes frames just the same, but the picture is still there
# afterwards. A transition is over within a second, and what follows looks like something
# else: their correlation, whatever their brightness, is under this.
SAME_PICTURE, LONGEST_MIX = 0.7, 30
REACH = 10  # frames of a transition followed on each side of its proof

# A cut is covered when it comes this close to the last word, or after it. Any earlier, it
# is a picture the viewer has time to see. Its transition may begin as long before.
LEFTOVER_MS = 250
# One frame more on each side: a cut may be blended, and the frames looked at may be one
# off the frames rendered.
MARGIN = 1
LOOK_AROUND = 12  # frames read before and after, to see what starts there
# A picture held for long is a still. Within this many frames, the calmest is taken:
# neither blurred by a move nor caught in the middle of a blink.
CALM_REACH = 6

SLOWEST = 0.6  # of its speed, for a cutaway longer than the picture it shows

PROBES_AT_ONCE = 4


@dataclass(frozen=True)
class SourceCut:
    """The source going from one picture to another, proved at frame ``at``: the old
    picture is whole before ``start``, the new one from ``end`` on. All the same frame
    when it is a plain cut."""

    start: int
    at: int
    end: int


def source_cuts(
    steps: Sequence[float], mixes: Sequence[tuple[float, float]]
) -> list[SourceCut]:
    """The cuts and transitions of the source, in order.

    ``steps`` tells how much each frame differs from the one before it. ``mixes`` how much
    the picture changes around it, and what is left of that change once the frame is taken
    for the middle of its neighbours.
    """
    moves = _moves(steps)
    racing = max(CHANGING, TIMES_USUAL * statistics.median(steps))
    proofs = {i for i in range(1, len(steps)) if steps[i] - moves[i - 1] >= CUT_JUMP}
    changing = proofs | {i for i, step in enumerate(steps) if step >= racing}
    for index, (change, residue) in enumerate(mixes):
        mixed = range(max(1, index - MIX_REACH + 1), min(len(steps), index + MIX_REACH + 1))
        if change >= MIX_END_CHANGE and residue <= MIX_END_RESIDUE:
            changing.update(mixed)
        if change >= MIX_CHANGE and residue <= MIX_RESIDUE:
            proofs.update(mixed)
            changing.update(mixed)

    def follow(proof: int, way: int) -> int:
        """The last frame of the transition on this way, over the doubled ones."""
        last = proof
        for index in range(proof + way, proof + way * (REACH + 1), way):
            if index in changing:
                last = index
            elif not 0 < index < len(steps) or steps[index] > DOUBLED or abs(index - last) > 1:
                break
        return last

    return [SourceCut(follow(proof, -1), proof, follow(proof, 1)) for proof in sorted(proofs)]


def _moves(steps: Sequence[float]) -> list[float]:
    """``steps``, a doubled frame moving as much as the one it repeats."""
    return [
        steps[index - 1] if index and step <= DOUBLED else step
        for index, step in enumerate(steps)
    ]


def own_frames(
    cuts: Sequence[SourceCut], steps: Sequence[float], *, count: int, first_word: int,
    last_word: int, fps: int, held: int = 0,
) -> tuple[int, int | None]:
    """The frames of a shot of ``count`` between the leftovers of its neighbours in the
    source. Its words start at ``first_word`` and stop at ``last_word``; its last frame
    stays on screen for ``held`` more. The pictures of a file often stop a little before its
    sound: the ones that are missing are covered too."""
    slack = round(LEFTOVER_MS * fps / 1000)
    first, last = 0, min(count, len(steps))
    for cut in cuts:
        # In a very short shot, a cut near both ends goes with the nearer one.
        if cut.at - first_word <= min(slack, last_word - cut.at):
            first = max(first, cut.end + MARGIN)
        elif cut.at >= last_word - slack:
            last = min(last, max(cut.start, last_word - 2 * slack) - MARGIN)
    if first >= last:  # a transition from one end to the other
        return 0, None if len(steps) >= count else len(steps)
    reach = min(CALM_REACH, (count - last + held) // 2)
    earliest = max(first, last - 1 - reach)
    if last == count:  # nothing to cover: the mouth moves until the last word
        earliest = max(earliest, min(last_word, last - 1))
    last = 1 + _calmest(steps[:last + MARGIN], range(earliest, last))
    return first, None if last == count else last


def _calmest(steps: Sequence[float], frames: Sequence[int]) -> int:
    """The latest of the frames around which the picture hardly moves."""
    moves = _moves(steps)
    around = {
        index: moves[index] + next(
            (step for step in steps[index + 1:index + 3] if step > DOUBLED), moves[index])
        for index in frames
    }
    return max(index for index in frames if around[index] <= 1.2 * min(around.values()))


def own_window(
    cuts: Sequence[SourceCut], *, asked: int, frames: int, count: int, fps: int
) -> tuple[int, int]:
    """Where a cutaway of ``frames`` starts and stops, in the ``count`` frames looked at,
    to show nothing but the picture that was asked for.

    ``asked`` may fall a moment before that picture starts. From there it goes back as far
    as it has to, and stops short when the whole picture is shorter than the cutaway.
    """
    slack = round(LEFTOVER_MS * fps / 1000)
    low = 0
    for old_out, new_in in [*((c.start - MARGIN, c.end + MARGIN) for c in cuts), (count, count)]:
        if old_out - max(low, asked) > slack:
            start = max(low, min(max(low, asked), old_out - frames))
            return start, min(old_out, start + frames)
        low = max(low, new_in)
    return asked, min(count, asked + frames)


# --- reading the source ---------------------------------------------------------


def _mixes(raw: bytes) -> list[tuple[float, float]]:
    """For each small grey picture, how much changes around it, out of 100, and which
    share of that is left when it is taken for the middle of its neighbours."""
    size = COMPARED_SIDE * COMPARED_SIDE
    pictures = [
        Image.frombytes("L", (COMPARED_SIDE, COMPARED_SIDE), raw[at:at + size])
        for at in range(0, len(raw) - size + 1, size)
    ]

    def between(one: Image.Image, other: Image.Image) -> float:
        return ImageStat.Stat(ImageChops.difference(one, other)).mean[0] / 2.55

    none = (0.0, 1.0)
    found = [none] * len(pictures)
    for index in range(MIX_REACH, len(pictures) - MIX_REACH):
        before, after = pictures[index - MIX_REACH], pictures[index + MIX_REACH]
        if (change := between(before, after)) >= MIX_END_CHANGE:
            middle = Image.blend(before, after, 0.5)
            found[index] = change, 2 * between(middle, pictures[index]) / change
    for mixed, group in groupby(range(len(found)), key=lambda i: found[i][1] <= MIX_END_RESIDUE):
        run = list(group)
        if mixed and (len(run) > LONGEST_MIX or _likeness(
            pictures[max(0, run[0] - MIX_REACH)],
            pictures[min(len(pictures) - 1, run[-1] + MIX_REACH)],
        ) > SAME_PICTURE):
            found[run[0]:run[-1] + 1] = [none] * len(run)
    return found


def _likeness(one: Image.Image, other: Image.Image) -> float:
    """The correlation of two grey pictures: 1 when only their light differs."""
    first, second = ImageStat.Stat(one).var[0], ImageStat.Stat(other).var[0]
    if min(first, second) < 4:  # nothing on it: black, or white
        return 0.0
    together = ImageStat.Stat(Image.blend(one, other, 0.5)).var[0]
    return (2 * together - (first + second) / 2) / math.sqrt(first * second)


async def _look(
    shot: CompiledShot, *, source: str, from_ms: int, until_ms: int, fps: int,
    ffmpeg_bin: str, workdir: str,
) -> tuple[list[dict[str, float]], list[dict[str, float]], list[tuple[float, float]]]:
    """What FFmpeg measures on each frame, on its face, and the mixes."""
    descriptor, small = tempfile.mkstemp(suffix=".gray", prefix="shot_", dir=workdir)
    os.close(descriptor)
    try:
        code, printed, errors = await _run([
            ffmpeg_bin, "-hide_banner", "-nostats", "-loglevel", "error", "-y",
            "-ss", f"{from_ms / 1000:.3f}", "-t", f"{(until_ms - from_ms) / 1000:.3f}",
            "-i", source, "-filter_complex", shot_probe_graph(shot, fps=fps, origin_ms=from_ms),
            "-map", "[measured]", "-f", "null", "-",
            "-map", "[compared]", "-fps_mode", "passthrough", "-f", "rawvideo", small,
        ], what="shot measurement", timeout_seconds=time_limit(
            (until_ms - from_ms) / 1000, base=60.0, per_second=30.0))
        if code != 0:
            raise FFmpegError(f"shot measurement failed (rc={code}): {errors.strip()[-300:]}")
        with open(small, "rb") as stream:
            mixes = await asyncio.to_thread(_mixes, stream.read())
    finally:
        os.remove(small)
    frames, faces = [], []
    for block in printed.split("frame:")[1:]:
        values = {
            name: float(value)
            for name, value in re.findall(r"\.(mafd|YLOW|YAVG|YHIGH)=([\d.]+)", block)
        }
        (faces if "part=face" in block else frames).append(values)
    if not frames or len(frames) != len(mixes):
        raise FFmpegError("shot measurement returned nothing")
    return frames, faces, mixes


async def _measure(
    shot: CompiledShot, *, source: str, fps: int, ffmpeg_bin: str, workdir: str
) -> ShotPictures:
    picture = shot.treatment.picture if shot.treatment else None
    window = picture or shot
    count = shot.spoken_out_frame - shot.timeline_in_frame
    frame_ms = 1000 / fps * (1.0 if picture else shot.speed)
    # A cutaway may have to go back by its whole length, but never into its own voice.
    before, after = window.source_in_ms, float("inf")
    if picture and shot.source_out_ms <= picture.source_in_ms:
        before -= shot.source_out_ms
    elif picture:
        after = shot.source_in_ms - picture.source_out_ms
    asked = min(int(before / frame_ms), count if picture else LOOK_AROUND)
    frames, faces, mixes = await _look(
        shot, source=source, fps=fps, ffmpeg_bin=ffmpeg_bin, workdir=workdir,
        from_ms=window.source_in_ms - round(asked * frame_ms),
        until_ms=window.source_out_ms + round(min(after, LOOK_AROUND * frame_ms)),
    )
    steps = [frame["mafd"] for frame in frames]
    missing = 0 if picture else asked + count - len(frames)
    if missing * frame_ms > 2 * LEFTOVER_MS:
        raise FFmpegError(f"the pictures of the source stop {missing} frames before a shot does")
    cuts = source_cuts(steps, mixes)
    first, end, slide, pace = 0, None, 0, 1.0
    if picture:
        start, stop = own_window(cuts, asked=asked, frames=count, count=len(frames), fps=fps)
        slide = start - asked
        if stop - start < count:
            pace = max(SLOWEST, (stop - start) / count)
            end = min(count, max(1, round((stop - start) / pace)))
            end = None if end == count else end
    else:
        words = shot.word_occurrences
        first, end = own_frames(
            [SourceCut(cut.start - asked, cut.at - asked, cut.end - asked) for cut in cuts],
            steps[asked:], count=count, fps=fps,
            first_word=words[0].timeline_in_frame - shot.timeline_in_frame,
            last_word=words[-1].timeline_out_frame - shot.timeline_in_frame,
            held=shot.treatment.hold_frames if shot.treatment else 0)
        start, stop = asked + first, asked + (count if end is None else end)

    def mean(name: str, measured: list[dict[str, float]]) -> int:
        return round(statistics.fmean(
            values[name] for values in measured[start:stop] or measured))

    return ShotPictures(
        light=ShotLight(
            mean("YLOW", frames), mean("YAVG", frames), mean("YHIGH", frames),
            mean("YAVG", faces) if faces else None,
        ),
        first=first, end=end, slide_ms=round(slide * frame_ms), pace=round(pace, 3),
    )


async def measure_pictures(
    edl: CompiledEDL, *, source: str, ffmpeg_bin: str, workdir: str
) -> dict[str, ShotPictures]:
    """The own frames of every shot, and their light."""
    turns = asyncio.Semaphore(PROBES_AT_ONCE)

    async def one(shot: CompiledShot) -> ShotPictures:
        async with turns:
            return await _measure(
                shot, source=source, fps=edl.fps, ffmpeg_bin=ffmpeg_bin, workdir=workdir)

    measured = await together(*(one(shot) for shot in edl.shots))
    return {shot.shot_id: item for shot, item in zip(edl.shots, measured, strict=True)}
