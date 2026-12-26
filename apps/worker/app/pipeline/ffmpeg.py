from __future__ import annotations

import asyncio
import json
import math
import os
import re
import signal
import time
from collections import Counter
from collections.abc import Awaitable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..settings import get_settings
from .job_state import JobStateError, video_not_finished, video_too_long

if TYPE_CHECKING:
    from ..models import Transcript
    from .audio_map import AudioMap
    from .audio_render_plan import AudioRenderPlan
    from .edl import CompiledEDL


class FFmpegError(RuntimeError):
    pass


# Delivery loudness: -14 LUFS integrated, -1 dBTP. The EDL renderer measures
# the edited dialogue first and normalises in a second, linear pass; this
# single-pass dynamic filter is only the fallback (and the legacy renderers').
LOUDNORM_TARGET_I = -14.0
LOUDNORM_TARGET_TP = -1.0
LOUDNORM_TARGET_LRA = 11.0
LOUDNORM_FILTER = "loudnorm=I=-14:TP=-1:LRA=11"
# Sounds added on top of a finished voice: caught by a limiter working at four
# times the sample rate, a little under the ceiling the AAC encoder overshoots.
TOOL_MIX_LIMIT_DB = -1.5
TOOL_SOUND_CUT_FADE_SECONDS = 0.03
OUTPUT_VIDEO_FPS = 30.0
OUTPUT_AUDIO_SAMPLE_RATE = 48_000
# Delivery encode of the EDL renderer. Platforms re-encode whatever they get, so
# the master keeps headroom: High profile, CRF 18, 192 kb/s AAC.
DELIVERY_X264_ARGS = (
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
    "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1",
)
DELIVERY_AAC_ARGS = ("-c:a", "aac", "-b:a", "192k")

# Intentional dip-to-white at a montage joint: the outgoing segment fades to
# white over its last WHITE_DIP_SECONDS and the incoming one fades in from white
# over its first WHITE_DIP_SECONDS. Baked into the intermediates so the concat
# stays a hard cut; the audio acrossfade is unchanged and no frames are trimmed.
WHITE_DIP_SECONDS = 0.10


@dataclass(frozen=True)
class MediaProbe:
    duration_seconds: float
    has_audio: bool
    has_video: bool
    video_duration_seconds: float | None = None
    audio_duration_seconds: float | None = None
    video_fps: float | None = None
    audio_sample_rate: int | None = None
    audio_channels: int | None = None
    width: int | None = None
    height: int | None = None


@dataclass(frozen=True)
class RenderQualityReport:
    ok: bool
    problems: list[str]
    duration_seconds: float | None
    expected_duration_seconds: float
    has_audio: bool
    mean_volume_db: float | None
    mid_frame_luma: float | None
    black_intervals: tuple[tuple[float, float], ...] = ()
    silence_intervals: tuple[tuple[float, float], ...] = ()
    max_volume_db: float | None = None
    # EBU R128 measurements of the delivered file (reported, not gated).
    integrated_lufs: float | None = None
    true_peak_dbfs: float | None = None


@dataclass(frozen=True)
class LoudnessMeasurement:
    """First-pass loudnorm analysis of the edited dialogue."""

    input_i: float
    input_tp: float
    input_lra: float
    input_thresh: float
    target_offset: float


_LOUDNORM_JSON_RE = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.DOTALL)
_EBUR128_I_RE = re.compile(r"Integrated loudness:\s*I:\s*(-?\d+(?:\.\d+)?|-inf)\s*LUFS")
_EBUR128_TP_RE = re.compile(r"True peak:\s*Peak:\s*(-?\d+(?:\.\d+)?|-inf)\s*dBFS")


def parse_loudnorm_measurement(stderr: str) -> LoudnessMeasurement | None:
    """The last loudnorm JSON block, or None when absent or not finite (silence)."""
    blocks = _LOUDNORM_JSON_RE.findall(stderr or "")
    if not blocks:
        return None
    try:
        data = json.loads(blocks[-1])
        values = {
            name: float(data[name])
            for name in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
        }
    except (ValueError, KeyError, TypeError):
        return None
    if not all(math.isfinite(value) for value in values.values()):
        return None
    return LoudnessMeasurement(**values)


def two_pass_loudnorm_filter(measured: LoudnessMeasurement) -> str:
    """Second pass: linear gain from the measurement (loudnorm itself falls back
    to dynamic mode if a linear gain would break the true-peak ceiling)."""
    return (
        f"loudnorm=I={_ffmpeg_number(LOUDNORM_TARGET_I, label='target')}"
        f":TP={_ffmpeg_number(LOUDNORM_TARGET_TP, label='true peak')}"
        f":LRA={_ffmpeg_number(LOUDNORM_TARGET_LRA, label='range')}"
        f":measured_I={_ffmpeg_number(measured.input_i, label='measured I')}"
        f":measured_TP={_ffmpeg_number(measured.input_tp, label='measured TP')}"
        f":measured_LRA={_ffmpeg_number(measured.input_lra, label='measured LRA')}"
        f":measured_thresh={_ffmpeg_number(measured.input_thresh, label='measured threshold')}"
        f":offset={_ffmpeg_number(measured.target_offset, label='offset')}"
        ":linear=true"
    )


def _parse_ebur128_summary(stderr: str) -> tuple[float | None, float | None]:
    def last(pattern: re.Pattern[str]) -> float | None:
        found = pattern.findall(stderr or "")
        if not found or found[-1] == "-inf":
            return None
        return float(found[-1])

    return last(_EBUR128_I_RE), last(_EBUR128_TP_RE)


def time_limit(media_seconds: float, *, base: float, per_second: float) -> float:
    """How long a command that reads this much of a video may run before it is stopped.

    A small step that hangs is stopped after a time of its own size, not after the
    longest time any command may take.
    """
    longest = get_settings().subprocess_timeout_seconds
    return min(longest, base + per_second * max(0.0, media_seconds))


# A stretch of sound is asked for a little before it begins. FFmpeg 9 loses the first packet after
# a jump, a jump to zero included: up to 21 ms, and all the rest came that much too early.
SOUND_LEAD_SECONDS = 0.1


def stretch_of_sound(
    source: str, *, start: float, seconds: float, rate: int, through: str = ""
) -> list[str]:
    """The options that read these seconds of the sound of a file, then ``through`` filters.

    Its place comes from the times written in the file, and not from the first thing a decoder
    gives: silence stands where the file has no sound yet."""
    lead = min(start, SOUND_LEAD_SECONDS)
    placed = (f"aresample={rate}:async=1:first_pts=0,"
              f"atrim=start={lead:.6f}:end={lead + seconds:.6f}")
    return [
        *(["-ss", f"{start - lead:.6f}"] if start > lead else []),
        "-t", f"{seconds + lead:.6f}", "-i", source, "-map", "0:a:0",
        "-af", f"{placed},{through}" if through else placed,
    ]


async def _run(
    cmd: list[str], *, timeout_seconds: float | None = None, what: str | None = None
) -> tuple[int, str, str]:
    """Run a command to its end, or stop it: no command waits without end.

    ``what`` names the step in the error, as an editor would ("shot measurement").
    """
    timeout = (
        get_settings().subprocess_timeout_seconds
        if timeout_seconds is None else timeout_seconds
    )
    if not math.isfinite(timeout) or timeout <= 0:
        raise FFmpegError("subprocess timeout must be finite and positive")
    try:
        # Nothing to read: a command that asks a question gets its answer at once,
        # and one started from a terminal is not put to sleep for touching it.
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            start_new_session=os.name == "posix",
        )
    except OSError as exc:
        raise FFmpegError(f"cannot start {Path(cmd[0]).name}: {exc}") from exc
    communication = asyncio.create_task(proc.communicate())

    def stop(sig: int) -> None:
        try:
            if os.name == "posix":
                os.killpg(proc.pid, sig)
            elif sig == signal.SIGTERM:
                proc.terminate()
            else:
                proc.kill()
        except ProcessLookupError:
            pass

    try:
        stdout, stderr = await asyncio.wait_for(asyncio.shield(communication), timeout)
    except (TimeoutError, asyncio.CancelledError) as exc:
        stop(signal.SIGTERM)
        told = await until_done(communication, seconds=2.0)
        if not communication.done() or proc.returncode is None:
            stop(signal.SIGKILL)
            told = await until_done(communication) or told
        if told:
            raise told from exc
        if isinstance(exc, asyncio.CancelledError):
            raise
        tool = Path(cmd[0]).name
        raise FFmpegError(
            f"{f'{what} ({tool})' if what else tool} timed out after {timeout:g}s"
        ) from exc
    return (
        proc.returncode or 0,
        stdout.decode("utf-8", "replace"),
        stderr.decode("utf-8", "replace"),
    )


async def until_done(
    *tasks: asyncio.Future[Any], seconds: float | None = None,
) -> asyncio.CancelledError | None:
    """Waits for tasks that are putting their things away, for ``seconds`` at most, however often
    it is itself told to stop meanwhile. Returns that order, for the caller to obey afterwards."""
    told, loop = None, asyncio.get_running_loop()
    over = math.inf if seconds is None else loop.time() + seconds
    while not all(task.done() for task in tasks) and (left := over - loop.time()) > 0:
        try:
            await asyncio.wait(tasks, timeout=None if seconds is None else left)
        except asyncio.CancelledError as order:
            told = order
    for task in tasks:
        if task.done() and not task.cancelled():
            task.exception()  # read: what goes wrong on the way out is not why they stopped
    return told


async def together(*jobs: Awaitable[Any]) -> list[Any]:
    """All of them, or none: the first failure stops the others, and so does an order to stop.
    Nothing comes back before each of them has put its own files away."""
    tasks = [asyncio.ensure_future(job) for job in jobs]
    try:
        # Not gather(): it hands an order to stop on each time it gets one, and a job told twice
        # leaves its things where they are.
        if tasks:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
        for task in tasks:
            if task.done():
                task.result()
        return [task.result() for task in tasks]
    except BaseException as first:
        for task in tasks:
            if not (isinstance(task, asyncio.Task) and task.cancelling()):
                task.cancel()
        if told := await until_done(*tasks):
            raise told from first
        raise


# ---------------- probe / scene detection ----------------


def _probe_json(output: str) -> tuple[dict, float]:
    try:
        data = json.loads(output)
        duration = float(data["format"]["duration"])
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("duration must be finite and positive")
    except (ValueError, TypeError, KeyError) as exc:
        raise FFmpegError(f"unreadable ffprobe metadata: {exc}") from exc
    return data, duration


async def probe_duration_seconds(path: str) -> float:
    settings = get_settings()
    code, out, err = await _run(
        [
            settings.ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            path,
        ]
    )
    if code != 0:
        raise FFmpegError(f"ffprobe failed: {err.strip()}")
    return _probe_json(out)[1]


async def probe_media(path: str, *, ffprobe_bin: str | None = None) -> MediaProbe:
    probe_binary = ffprobe_bin or get_settings().ffprobe_bin
    code, out, err = await _run(
        [
            probe_binary,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-show_streams",
            "-of",
            "json",
            path,
        ]
    )
    if code != 0:
        raise FFmpegError(f"ffprobe failed: {err.strip()}")
    data, duration = _probe_json(out)
    streams = data.get("streams") or []
    if not isinstance(streams, list) or any(not isinstance(stream, dict) for stream in streams):
        raise FFmpegError("ffprobe returned invalid stream metadata")
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    def optional_float(value: object) -> float | None:
        try:
            number = float(value) if value not in (None, "N/A") else None
            return number if number is not None and math.isfinite(number) else None
        except (TypeError, ValueError):
            return None

    def stream_duration(stream: dict[str, object] | None) -> float | None:
        if not stream:
            return None
        direct = optional_float(stream.get("duration"))
        if direct is not None:
            return direct
        ticks = optional_float(stream.get("duration_ts"))
        time_base = str(stream.get("time_base") or "")
        if ticks is not None and "/" in time_base:
            numerator, denominator = time_base.split("/", 1)
            try:
                return optional_float(ticks * float(numerator) / float(denominator))
            except (TypeError, ValueError, ZeroDivisionError):
                return None
        return None

    def frame_rate(stream: dict[str, object] | None) -> float | None:
        if not stream:
            return None
        rate = str(stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "")
        if "/" not in rate:
            return optional_float(rate)
        numerator, denominator = rate.split("/", 1)
        try:
            value = float(numerator) / float(denominator)
            return value if math.isfinite(value) and value > 0 else None
        except (TypeError, ValueError, ZeroDivisionError):
            return None

    def optional_int(value: object) -> int | None:
        number = optional_float(value)
        return int(number) if number is not None and number > 0 and number.is_integer() else None

    return MediaProbe(
        duration_seconds=duration,
        has_audio=audio is not None,
        has_video=video is not None,
        video_duration_seconds=stream_duration(video),
        audio_duration_seconds=stream_duration(audio),
        video_fps=frame_rate(video),
        audio_sample_rate=(
            optional_int(audio.get("sample_rate")) if audio else None
        ),
        audio_channels=optional_int(audio.get("channels")) if audio else None,
        width=optional_int(video.get("width")) if video else None,
        height=optional_int(video.get("height")) if video else None,
    )


async def analyze_audio_map(
    path: str,
    *,
    silence_noise_db: float = -38.0,
    min_silence_seconds: float = 0.30,
    ffmpeg_bin: str | None = None,
    ffprobe_bin: str | None = None,
) -> AudioMap:
    """Measure silence, loudness and peaks in one local audio decode pass."""
    from .audio_map import build_audio_map

    if not math.isfinite(silence_noise_db) or not -100.0 <= silence_noise_db <= 0.0:
        raise FFmpegError("silence_noise_db must be finite and in [-100, 0]")
    if not math.isfinite(min_silence_seconds) or not 0.05 <= min_silence_seconds <= 5.0:
        raise FFmpegError("min_silence_seconds must be finite and in [0.05, 5]")
    probe = await probe_media(path, ffprobe_bin=ffprobe_bin)
    if not probe.has_audio:
        raise FFmpegError("audio analysis source has no audio stream")
    binary = ffmpeg_bin or get_settings().ffmpeg_bin
    noise = _ffmpeg_number(silence_noise_db, label="silence noise")
    silence_duration = _ffmpeg_number(
        min_silence_seconds,
        label="minimum silence duration",
    )
    graph = (
        "[0:a]asplit=3[a_silence][a_loudness][a_stats];"
        f"[a_silence]silencedetect=noise={noise}dB:d={silence_duration}[a_silence_out];"
        "[a_loudness]ebur128=peak=true[a_loudness_out];"
        "[a_stats]astats=metadata=1:reset=0[a_stats_out]"
    )
    code, _, err = await _run(
        [
            binary,
            "-hide_banner",
            "-nostats",
            "-i",
            path,
            "-filter_complex",
            graph,
            "-map",
            "[a_silence_out]",
            "-map",
            "[a_loudness_out]",
            "-map",
            "[a_stats_out]",
            "-f",
            "null",
            "-",
        ]
    )
    if code != 0:
        raise FFmpegError(f"audio analysis failed: {err.strip()[-800:]}")
    return build_audio_map(
        silencedetect_output=err,
        duration_seconds=probe.duration_seconds,
        ebur128_output=err,
        astats_output=err,
    )


_SCENE_PTS_RE = re.compile(r"pts_time:(\d+(?:\.\d+)?)")


async def detect_scene_changes(path: str, threshold: float = 0.4) -> list[float]:
    """Return a list of timestamps (seconds) where a scene change is detected."""
    settings = get_settings()
    code, _, err = await _run(
        [
            settings.ffmpeg_bin,
            "-hide_banner",
            "-nostats",
            "-i",
            path,
            "-filter:v",
            f"select='gt(scene,{threshold})',showinfo",
            "-f",
            "null",
            "-",
        ]
    )
    if code != 0:
        raise FFmpegError(f"scene detection failed: {err.strip()[-400:]}")
    timestamps = [float(m.group(1)) for m in _SCENE_PTS_RE.finditer(err)]
    return timestamps


_BLACK_RE = re.compile(r"black_start:(-?\d+(?:\.\d+)?)\s+black_end:(-?\d+(?:\.\d+)?)")


async def detect_black_intervals(
    source: str,
    start: float,
    *,
    window_seconds: float = 1.5,
    min_black_seconds: float = 0.1,
    pix_threshold: float = 0.10,
    ffmpeg_bin: str | None = None,
) -> list[tuple[float, float]]:
    """Detect black (near-fully dark) intervals in [start, start+window] of the
    source. Returns (black_start, black_end) offsets RELATIVE to `start` — the
    input-seek resets output timestamps so 0.0 is the window start. Used to catch
    clips that open on a black frame. Best-effort: any ffmpeg error yields []."""
    binary = ffmpeg_bin or get_settings().ffmpeg_bin
    code, _, err = await _run(
        [
            binary,
            "-hide_banner",
            "-nostats",
            "-ss",
            f"{max(0.0, start):.3f}",
            "-t",
            f"{max(0.1, window_seconds):.3f}",
            "-i",
            source,
            "-vf",
            f"blackdetect=d={min_black_seconds}:pix_th={pix_threshold}",
            "-an",
            "-f",
            "null",
            "-",
        ]
    )
    if code != 0:
        return []
    return [(float(m.group(1)), float(m.group(2))) for m in _BLACK_RE.finditer(err)]


async def detect_black_open_for_segments(
    source: str,
    segments: list[tuple[float, float]],
    *,
    window_seconds: float = 1.5,
    min_black_seconds: float = 0.1,
    pix_threshold: float = 0.10,
) -> list[list[tuple[float, float]]]:
    """Per-segment black-open detection for montages. Runs `detect_black_intervals`
    at the opening of each segment and returns one interval list per segment (same
    index order). Lets the runner guard every joint of a multi-segment clip, not
    just the first segment's opening, without changing `detect_black_intervals`.
    Offsets are RELATIVE to each segment's own start (0.0 == that segment's start).
    """
    results: list[list[tuple[float, float]]] = []
    for start, _end in segments:
        results.append(
            await detect_black_intervals(
                source,
                start,
                window_seconds=window_seconds,
                min_black_seconds=min_black_seconds,
                pix_threshold=pix_threshold,
            )
        )
    return results


# ---------------- frame extraction ----------------


async def extract_frame(source: str, at_seconds: float, out_path: str) -> None:
    """Extract a single frame at the given timestamp as JPEG."""
    settings = get_settings()
    code, _, err = await _run(
        [
            settings.ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{at_seconds:.3f}",
            "-i",
            source,
            "-frames:v",
            "1",
            "-vf",
            "scale='min(512,iw)':-2",
            "-q:v",
            "5",
            out_path,
        ]
    )
    if code != 0 or not os.path.exists(out_path):
        raise FFmpegError(f"frame extract failed at {at_seconds}: {err.strip()}")


_MEAN_VOLUME_RE = re.compile(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB")
_YAVG_RE = re.compile(r"lavfi\.signalstats\.YAVG=(\d+(?:\.\d+)?)")


async def measure_mean_volume_db(path: str) -> float | None:
    settings = get_settings()
    code, _, err = await _run(
        [
            settings.ffmpeg_bin,
            "-hide_banner",
            "-nostats",
            "-i",
            path,
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ]
    )
    if code != 0:
        return None
    match = _MEAN_VOLUME_RE.search(err)
    return float(match.group(1)) if match else None


async def sample_mid_frame_luma(path: str, duration_seconds: float) -> float | None:
    settings = get_settings()
    code, out, err = await _run(
        [
            settings.ffmpeg_bin,
            "-hide_banner",
            "-nostats",
            "-ss",
            f"{max(0.0, duration_seconds / 2.0):.3f}",
            "-i",
            path,
            "-frames:v",
            "1",
            "-vf",
            "signalstats,metadata=mode=print:file=-",
            "-f",
            "null",
            "-",
        ]
    )
    if code != 0:
        return None
    match = _YAVG_RE.search(out + err)
    return float(match.group(1)) if match else None


def _unasked(start: float, end: float, wanted: Sequence[tuple[float, float]]) -> float:
    """How long an interval lasts, without what was ``wanted`` of it (no two overlap)."""
    return (end - start) - sum(max(0.0, min(end, b) - max(start, a)) for a, b in wanted)


async def validate_rendered_clip(
    *,
    path: str,
    expected_duration_seconds: float,
    duration_tolerance_seconds: float = 0.5,
    min_mean_volume_db: float = -55.0,
    min_mid_frame_luma: float = 4.0,
    expected_width: int | None = None,
    expected_height: int | None = None,
    max_black_edge_seconds: float = 0.25,
    max_black_ratio: float = 0.15,
    max_silent_edge_seconds: float = 0.8,
    expected_fps: float = OUTPUT_VIDEO_FPS,
    dark_on_purpose: Sequence[tuple[float, float]] = (),
) -> RenderQualityReport:
    """Inspect the complete output timeline, including its opening and landing.

    Silence inside the edit is reported, not automatically deleted: a deliberate
    pause can carry the payoff. Unreadable measurements cannot pass QC.
    ``dark_on_purpose`` lists when the edit puts the light out, in seconds: that
    much of a black is reported and never held against the clip.
    """
    from .audio_map import parse_silencedetect

    problems: list[str] = []
    if not math.isfinite(expected_duration_seconds) or expected_duration_seconds <= 0:
        raise FFmpegError("expected render duration must be finite and positive")
    try:
        probe = await probe_media(path)
    except FFmpegError as exc:
        return RenderQualityReport(
            ok=False,
            problems=[f"probe_failed:{str(exc)[:120]}"],
            duration_seconds=None,
            expected_duration_seconds=expected_duration_seconds,
            has_audio=False,
            mean_volume_db=None,
            mid_frame_luma=None,
        )

    if (
        not math.isfinite(probe.duration_seconds)
        or probe.duration_seconds <= 0
        or abs(probe.duration_seconds - expected_duration_seconds) > duration_tolerance_seconds
    ):
        problems.append(
            f"duration_mismatch:{probe.duration_seconds:.2f}!={expected_duration_seconds:.2f}"
        )
    if not probe.has_video:
        problems.append("missing_video")
    if not probe.has_audio:
        problems.append("missing_audio")
    if expected_width is not None and probe.width != expected_width:
        problems.append(f"width_mismatch:{probe.width}!={expected_width}")
    if expected_height is not None and probe.height != expected_height:
        problems.append(f"height_mismatch:{probe.height}!={expected_height}")
    try:
        _validate_mux_timeline(probe, expected_duration_seconds, expected_fps=expected_fps)
    except FFmpegError as exc:
        problems.append(f"timeline_mismatch:{exc}")

    mean_volume = None
    max_volume = None
    integrated_lufs = true_peak = None
    black: tuple[tuple[float, float], ...] = ()
    silences: tuple[tuple[float, float], ...] = ()
    if probe.has_audio and probe.has_video:
        try:
            code, _, diagnostic = await _run([
                get_settings().ffmpeg_bin, "-hide_banner", "-nostats", "-i", path,
                "-vf", "scale=320:-2,blackdetect=d=0.1:pix_th=0.10",
                "-af", "silencedetect=noise=-50dB:d=0.2,volumedetect,ebur128=peak=true",
                "-f", "null", "-",
            ])
            if code != 0:
                raise FFmpegError("temporal analysis failed")
            mean_match = _MEAN_VOLUME_RE.search(diagnostic)
            peak_match = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", diagnostic)
            mean_volume = float(mean_match.group(1)) if mean_match else None
            max_volume = float(peak_match.group(1)) if peak_match else None
            integrated_lufs, true_peak = _parse_ebur128_summary(diagnostic)
            black = tuple((float(m[1]), float(m[2])) for m in _BLACK_RE.finditer(diagnostic))
            silences = tuple(
                (s.start, s.end)
                for s in parse_silencedetect(diagnostic, duration_seconds=probe.duration_seconds)
            )
        except (FFmpegError, ValueError):
            problems.append("temporal_analysis_unreadable")
        for label, intervals, limit, wanted in (
            ("black", black, max_black_edge_seconds, dark_on_purpose),
            ("silence", silences, max_silent_edge_seconds, ()),
        ):
            if any(
                start <= 0.05 and _unasked(start, end, wanted) > limit
                for start, end in intervals
            ):
                problems.append(f"{label}_opening")
            if any(
                end >= probe.duration_seconds - 0.05 and _unasked(start, end, wanted) > limit
                for start, end in intervals
            ):
                problems.append(f"{label}_ending")
        black_duration = sum(
            max(0.0, _unasked(start, end, dark_on_purpose)) for start, end in black)
        if black_duration > max_black_ratio * probe.duration_seconds:
            problems.append("excessive_black_coverage")
    if probe.has_audio and mean_volume is None:
        problems.append("volume_unreadable")
    elif mean_volume is not None and mean_volume < min_mean_volume_db:
        problems.append(f"volume_too_low:{mean_volume:.1f}dB")

    luma = await sample_mid_frame_luma(path, probe.duration_seconds) if probe.has_video else None
    if probe.has_video and luma is None:
        problems.append("mid_frame_unreadable")
    elif luma is not None and luma < min_mid_frame_luma:
        problems.append(f"mid_frame_too_dark:{luma:.1f}")

    return RenderQualityReport(
        ok=not problems,
        problems=problems,
        duration_seconds=probe.duration_seconds,
        expected_duration_seconds=expected_duration_seconds,
        has_audio=probe.has_audio,
        mean_volume_db=mean_volume,
        mid_frame_luma=luma,
        black_intervals=black,
        silence_intervals=silences,
        max_volume_db=max_volume,
        integrated_lufs=integrated_lufs,
        true_peak_dbfs=true_peak,
    )


# ---------------- download ----------------

# The vertical crop keeps 9/16 of the source height, i.e. ~31% of a 16:9 frame.
# From 720p that slice is 405 px wide and must be upscaled x2.67 to 1080 px;
# from 1080p it is 607 px (x1.78). The cap stays configurable for slow links.
DEFAULT_SOURCE_MAX_HEIGHT = 1080
SOURCE_MEDIA_EXTENSIONS = frozenset({".mp4", ".mkv", ".webm", ".mov"})


class YtDlpError(FFmpegError):
    """yt-dlp could not fetch the source; ``category`` says why, in closed terms."""

    def __init__(self, message: str, *, category: str, stderr_tail: str = "") -> None:
        super().__init__(message)
        self.category = category
        self.stderr_tail = stderr_tail


# Ordered: the first matching rule wins, so specific causes (geo, login) beat the
# generic HTTP 403 that YouTube attaches to several of them. Patterns are
# lower-case substrings of yt-dlp's English error lines.
_YT_DLP_ERROR_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("disk_full", ("no space left on device",)),
    ("bot_check", (
        "confirm you’re not a bot", "confirm you're not a bot",  # noqa: RUF001
    )),
    ("geo_restricted", (
        "not available in your country", "geo restriction", "geo-restricted",
        "blocked it in your country", "not made this video available in your country",
    )),
    ("login_required", (
        "sign in to confirm", "login required", "requires login", "use --cookies", "private video",
        "members-only", "join this channel", "this video is only available for registered",
        "age-restricted", "confirm your age", "inappropriate for some users",
    )),
    ("live_or_premiere", (
        "live event will begin", "this live event", "premieres in",
        "live stream recording is not available",
    )),
    ("format_unavailable", ("requested format is not available", "no video formats found")),
    ("unavailable", (
        "video unavailable", "this video is unavailable", "has been removed",
        "no longer available", "account associated with this video has been terminated",
        "this video does not exist", "http error 404", "404: not found",
        "is not available",
    )),
    ("rate_limited", ("http error 429", "too many requests", "rate-limit", "rate limit")),
    ("http_403", ("http error 403", "403: forbidden")),
    ("unsupported_url", ("unsupported url",)),
    ("network", (
        "unable to download webpage", "connection reset", "connection refused",
        "timed out", "temporary failure in name resolution", "nodename nor servname",
        "network is unreachable", "ssl:", "unable to connect",
    )),
)
_YT_DLP_ERROR_LINE_RE = re.compile(r"^ERROR:\s*(.+)$", re.MULTILINE)


def classify_yt_dlp_error(stderr: str) -> str:
    """Map yt-dlp stderr to one closed category (``unknown`` when nothing fits).

    The category is what an operator needs first ("cookies expired" and "video
    deleted" call for opposite actions); the raw stderr still goes to the logs.
    """
    text = (stderr or "").lower()
    if not text.strip():
        return "unknown"
    for category, needles in _YT_DLP_ERROR_RULES:
        if any(needle in text for needle in needles):
            return category
    return "unknown"


def summarize_yt_dlp_error(stderr: str, *, max_chars: int = 300) -> str:
    """The last ``ERROR:`` line yt-dlp printed (or the last non-empty line)."""
    errors = _YT_DLP_ERROR_LINE_RE.findall(stderr or "")
    if errors:
        line = errors[-1]
    else:
        lines = [item.strip() for item in (stderr or "").splitlines() if item.strip()]
        line = lines[-1] if lines else "no output"
    return line.strip()[:max_chars]


def yt_dlp_format_selectors(max_height: int) -> tuple[str, str]:
    """H.264 first (cheap to decode, universally playable), then any MP4 codec."""
    if not 240 <= int(max_height) <= 2160:
        raise ValueError("source max height must be within [240, 2160]")
    height = int(max_height)
    return (
        f"bv*[height<={height}][vcodec^=avc1][ext=mp4]+ba[ext=m4a]/"
        f"b[height<={height}]/best[ext=mp4]/best",
        f"bv*[height<={height}][ext=mp4]+ba[ext=m4a]/b[height<={height}]/best[ext=mp4]/best",
    )


# A real cut-off loses far more; rounding and a last still picture stay below.
CUT_OFF_SECONDS = 5.0


def find_source_media(out_dir: str) -> list[Path]:
    return [
        p for p in Path(out_dir).glob("source.*")
        if p.stem == "source" and p.suffix in SOURCE_MEDIA_EXTENSIONS
        and p.is_file() and p.stat().st_size > 0
    ]


# The page of a video gives its length rounded. The exact one is measured on the file.
LENGTH_MARGIN_SECONDS = 60
_NOT_FINISHED = ("is_live", "post_live")  # on air, or over and not published in full yet


def _turned_down(told: str, max_minutes: int) -> JobStateError | None:
    """Why yt-dlp left a video alone, from the line it printed before its own filter."""
    live_status, _, length = told.strip().partition(" ")
    if live_status in _NOT_FINISHED:
        return video_not_finished()
    try:
        return video_too_long(max_minutes) if float(length) > max_minutes * 60 else None
    except ValueError:  # "NA"
        return None


async def yt_dlp_download(url: str, out_dir: str, *, max_minutes: int) -> str:
    """The video, unless its page already says that it is far too long or not finished.

    Videos are made one at a time: hours of picture would hold everybody, only to be refused
    once fetched. The page is read by the download itself, YouTube gets no extra question.
    """
    settings = get_settings()
    Path(out_dir).mkdir(parents=True, exist_ok=True)

    # Idempotent re-runs: reuse a source already sitting in the workdir instead
    # of re-hitting YouTube (repeated downloads of the same video get 403'd).
    cached = find_source_media(out_dir)
    if cached:
        return str(cached[0].resolve())

    out_template = os.path.join(out_dir, "source.%(ext)s")
    formats = yt_dlp_format_selectors(
        getattr(settings, "source_max_height", DEFAULT_SOURCE_MAX_HEIGHT)
    )
    max_seconds = max_minutes * 60 + LENGTH_MARGIN_SECONDS
    still_live = " & ".join(f"live_status!=?{status}" for status in _NOT_FINISHED)
    err = ""
    categories: list[str] = []
    for format_selection in formats:
        cmd = [
            settings.yt_dlp_bin,
            "-f",
            format_selection,
            "--merge-output-format",
            "mp4",
            "--no-playlist",
            # YouTube gates media behind a JS "n challenge": needs a JS runtime (deno)
            # plus the EJS solver script, and browser cookies to dodge 403 bot-blocks.
            "--remote-components",
            "ejs:github",
            "--retries",
            "5",
            "--fragment-retries",
            "10",
            # The default skips what it could not fetch: the video would have holes.
            "--abort-on-unavailable-fragments",
            "--quiet",
            "--no-warnings",
            "--no-simulate",
            "--print",
            "pre_process:%(live_status)s %(duration)s",
            "--match-filters",
            f"{still_live} & duration<=?{max_seconds}",
            "-o",
            out_template,
        ]
        if settings.yt_dlp_cookies_from_browser:
            cmd += ["--cookies-from-browser", settings.yt_dlp_cookies_from_browser]
        cmd.append(url)
        try:
            code, told, err = await _run(cmd)
        except FFmpegError as exc:
            # Our own subprocess guard: a stalled download or a missing binary.
            category = "timeout" if "timed out" in str(exc) else "tool_unavailable"
            raise YtDlpError(f"[{category}] {exc}", category=category) from exc
        if code == 0:
            candidates = find_source_media(out_dir)
            if not candidates:
                raise _turned_down(told, max_minutes) or YtDlpError(
                    "yt-dlp produced no output file", category="no_output"
                )
            return str(candidates[0].resolve())
        categories.append(classify_yt_dlp_error(err))
        if categories[-1] == "live_or_premiere":  # announced: yt-dlp refuses it by itself
            raise video_not_finished()
        for partial in Path(out_dir).glob("source.*"):
            if partial.is_file():
                partial.unlink()
    # The last attempt is the most permissive selector; if its stderr names no
    # known cause, the first attempt's diagnosis is still better than nothing.
    category = next((c for c in reversed(categories) if c != "unknown"), "unknown")
    raise YtDlpError(
        f"[{category}] yt-dlp: {summarize_yt_dlp_error(err)}",
        category=category,
        stderr_tail=err.strip()[-2000:],
    )


async def is_cut_off(path: str, probe: MediaProbe) -> bool:
    """A download that stopped early: the file still announces its full length.

    The index of an MP4 places every frame, but the last ones cannot be read. Without a
    length of its own for the picture (other containers), nothing can be said.
    """
    end = probe.video_duration_seconds
    if end is None:
        return False
    code, packets, _ = await _run(
        [
            get_settings().ffprobe_bin,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-read_intervals",
            f"{max(0.0, end - CUT_OFF_SECONDS):.3f}%",
            "-show_entries",
            "packet=pts_time,duration_time",
            "-of",
            "csv=p=0",
            path,
        ]
    )
    if code != 0:
        return False
    last = 0.0
    for line in packets.split():
        try:
            last = max(last, sum(float(value) for value in line.split(",") if value))
        except ValueError:
            continue
    return last < end - CUT_OFF_SECONDS


# ---------------- download: audience heatmap (bonus) ----------------

# Cached next to source.* so the idempotent re-run above — which reuses the
# downloaded file and never calls YouTube again — does not silently lose the
# curve it fetched the first time round.
HEATMAP_CACHE_FILENAME = "heatmap.json"

# Metadata only, no media: a few seconds at worst. Capped anyway, because a
# bonus signal must never be able to hang a paying job.
HEATMAP_TIMEOUT_SECONDS = 45.0


def _read_cached_heatmap(cache: Path) -> tuple[bool, list[dict[str, float]] | None]:
    """(cache_hit, points). The cache stores misses too — a video with no curve
    must not cost a network round-trip on every re-run."""
    try:
        payload = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, None
    if not isinstance(payload, dict) or "points" not in payload:
        return False, None
    points = payload["points"]
    return True, points if isinstance(points, list) else None


async def fetch_audience_heatmap(url: str, out_dir: str) -> list[dict[str, float]] | None:
    """YouTube's "most replayed" curve for `url`, as raw yt-dlp points, or None.

    100 buckets of {"start_time", "end_time", "value"} — real audience
    behaviour, which is worth more than any model's guess about what should
    work. `value` is normalised per video; see `models.AudienceHeatmap`.

    THIS IS A BONUS AND IT FAILS OFTEN. Only well-watched, not-too-recent
    YouTube videos have a curve at all (the source of this very benchmark does
    not). So every failure path — non-YouTube host, no curve published, network
    down, yt-dlp absent or reshaped, timeout — returns None instead of raising,
    and the job proceeds exactly as it did before this signal existed. It runs
    as its own `--skip-download` call rather than riding on the download
    command, so nothing here can perturb the one call that must not break.
    """
    cache = Path(out_dir) / HEATMAP_CACHE_FILENAME
    hit, cached = _read_cached_heatmap(cache)
    if hit:
        return cached

    settings = get_settings()
    cmd = [
        settings.yt_dlp_bin,
        "--skip-download",
        "--no-playlist",
        "--quiet",
        "--no-warnings",
        # Print the one field we want instead of dumping the whole info dict:
        # ~7 KB rather than ~600 KB, and nothing else to parse.
        "--print",
        "%(heatmap)j",
    ]
    if settings.yt_dlp_cookies_from_browser:
        cmd += ["--cookies-from-browser", settings.yt_dlp_cookies_from_browser]
    cmd.append(url)

    points: list[dict[str, float]] | None = None
    try:
        code, stdout, _ = await _run(cmd, timeout_seconds=HEATMAP_TIMEOUT_SECONDS)
        if code == 0:
            # "NA" is what yt-dlp prints for a field the video does not have.
            raw = stdout.strip()
            parsed = json.loads(raw) if raw and raw != "NA" else None
            if isinstance(parsed, list):
                points = [p for p in parsed if isinstance(p, dict)]
    except Exception:
        # Anything at all: no curve, and no trace of it on disk either, so a
        # retry of the same job gets another chance at the network.
        return None

    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"points": points}), encoding="utf-8")
    except OSError:
        pass
    return points


# ---------------- download: what the page of the video says ----------------

_PAGE_FIELDS = (
    "title,channel,uploader,channel_follower_count,upload_date,description,chapters,"
    "language,heatmap"
)


async def fetch_page_info(url: str, out_dir: str) -> dict[str, Any]:
    """What the page of the video says of it: title, channel, description, chapters. {} when it
    cannot be read, like everything that is only a bonus here.

    One question to YouTube instead of three: the curve and the language come with it, and are left
    where ``fetch_audience_heatmap`` and ``fetch_source_language`` look before they ask. A failure
    leaves nothing there, and each of them then asks for itself.
    """
    settings = get_settings()
    cmd = [settings.yt_dlp_bin, "--skip-download", "--no-playlist", "--quiet", "--no-warnings",
           "--print", f"%(.{{{_PAGE_FIELDS}}})j"]
    if settings.yt_dlp_cookies_from_browser:
        cmd += ["--cookies-from-browser", settings.yt_dlp_cookies_from_browser]
    try:
        code, stdout, _ = await _run([*cmd, url], timeout_seconds=HEATMAP_TIMEOUT_SECONDS)
        info = json.loads(stdout) if code == 0 else None
    except (FFmpegError, ValueError):
        info = None
    if not isinstance(info, dict):
        return {}
    curve, language = info.pop("heatmap", None), info.pop("language", None)
    for name, found in (
        (HEATMAP_CACHE_FILENAME, {"points": curve if isinstance(curve, list) else None}),
        (LANGUAGE_CACHE_FILENAME, {"language": normalize_language_code(language)}),
    ):
        cache = Path(out_dir) / name
        if not cache.exists():
            try:
                cache.write_text(json.dumps(found), encoding="utf-8")
            except OSError:
                pass
    return info


# ---------------- download: spoken language (ASR hint) ----------------

LANGUAGE_CACHE_FILENAME = "language.json"
_LANGUAGE_RE = re.compile(r"^([A-Za-z]{2,3})(?:[-_][A-Za-z0-9]{2,8})*$")


_NO_LANGUAGE = frozenset({"na", "none", "null", "und", "zxx", "mul"})


def normalize_language_code(raw: object) -> str | None:
    """"fr", "fr-FR", "en-US" -> "fr", "en"; anything else (NA, empty) -> None."""
    match = _LANGUAGE_RE.match(str(raw or "").strip())
    if match is None or match.group(1).lower() in _NO_LANGUAGE:
        return None
    return match.group(1).lower()


async def fetch_source_language(url: str, out_dir: str) -> str | None:
    """The language YouTube declares for the video, as an ISO 639-1 code.

    whisper-large-v3 without a language parameter translated a French source
    into English (October experiment). The ASR gets this hint when it exists;
    like the heatmap it is best effort: None on any failure, cached in the
    workdir (the golden harness preloads it from the frozen source's metadata).
    """
    cache = Path(out_dir) / LANGUAGE_CACHE_FILENAME
    try:
        payload = json.loads(cache.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and "language" in payload:
            return normalize_language_code(payload["language"])
    except (OSError, ValueError):
        pass
    settings = get_settings()
    cmd = [settings.yt_dlp_bin, "--skip-download", "--no-playlist", "--quiet",
           "--no-warnings", "--print", "%(language)s"]
    if settings.yt_dlp_cookies_from_browser:
        cmd += ["--cookies-from-browser", settings.yt_dlp_cookies_from_browser]
    cmd.append(url)
    try:
        code, stdout, _ = await _run(cmd, timeout_seconds=HEATMAP_TIMEOUT_SECONDS)
    except Exception:
        return None
    if code != 0:
        return None
    language = normalize_language_code(stdout.strip().splitlines()[-1] if stdout.strip() else "")
    try:
        cache.write_text(json.dumps({"language": language}), encoding="utf-8")
    except OSError:
        pass
    return language


# ---------------- render: single-window ----------------


def _vertical_fit_blur_vf(subtitles_path: str | None = None) -> str:
    """Fit the whole (usually 16:9) frame into 1080x1920 over a blurred fill of
    itself, so screen recordings, chats and slides stay readable instead of being
    centre-cropped into an unreadable strip. Optional caption burn-in comes last.
    """
    graph = (
        "split=2[bg][fg];"
        "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,boxblur=20:2[bgb];"
        "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[fgf];"
        "[bgb][fgf]overlay=(W-w)/2:(H-h)/2,setsar=1"
    )
    if subtitles_path:
        sub_esc = subtitles_path.replace(":", "\\:").replace("'", "\\'")
        graph += f",subtitles='{sub_esc}'"
    return graph


def _vertical_face_crop_vf(center_x: float, subtitles_path: str | None = None) -> str:
    """Crop a full-height 9:16 window centred on the main speaker's face, then
    scale to 1080x1920. Unlike the fit+blur builder this fills the frame edge to
    edge (no letterbox), so a talking head reads at full size instead of a thin
    strip. Reserve this for talking-head shots; keep fit+blur for screens/slides.

    `center_x` (0..1) is the average horizontal face position. The window width
    is 9:16 of the source height, and its x is clamped so it never leaves the
    frame. Expressions use iw/ih so it stays resolution-independent. Optional
    caption burn-in comes last (same escaping as `_vertical_fit_blur_vf`).
    """
    cx = max(0.0, min(1.0, center_x))
    # w = even 9:16 slice of the full height; x centres on the face (cx*iw) minus
    # half the window, clamped to [0, iw-ow]. In crop's x expr, `ow` is the crop
    # output width and `iw` the source width; commas inside min/max must be
    # escaped so the filtergraph parser keeps this as one filter.
    crop = f"crop=floor(ih*9/16/2)*2:ih:max(0\\,min(iw-ow\\,{cx:.4f}*iw-ow/2)):0"
    graph = f"{crop},scale=1080:1920,setsar=1"
    if subtitles_path:
        sub_esc = subtitles_path.replace(":", "\\:").replace("'", "\\'")
        graph += f",subtitles='{sub_esc}'"
    return graph


def _framing_vf(framing: tuple[str, float] | None, subtitles_path: str | None = None) -> str:
    """Pick the vertical filter chain. `framing` is ('face_crop', center_x) or
    ('fit_blur', _)/None. Default = fit+blur (current behaviour), so nothing
    changes until the caller opts into face-crop.
    """
    if framing is not None and framing[0] == "face_crop":
        return _vertical_face_crop_vf(framing[1], subtitles_path)
    return _vertical_fit_blur_vf(subtitles_path)


async def render_vertical_clip(
    *,
    source: str,
    start: float,
    end: float,
    out_path: str,
    subtitles_path: str | None = None,
    framing: tuple[str, float] | None = None,
) -> None:
    settings = get_settings()
    duration = max(0.1, end - start)
    source_probe = await probe_media(source)
    if not source_probe.has_video:
        raise FFmpegError("source has no video stream")

    cmd = [
        settings.ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{start:.6f}",
        "-accurate_seek",
        "-i",
        source,
    ]
    if not source_probe.has_audio:
        cmd.extend(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"])
    cmd.extend(
        [
            "-t",
            f"{duration:.6f}",
            "-map",
            "0:v:0",
            "-map",
            "0:a:0" if source_probe.has_audio else "1:a:0",
            "-vf",
            _framing_vf(framing, subtitles_path) + ",fps=30",
            "-af",
            (
                f"{LOUDNORM_FILTER},aresample={OUTPUT_AUDIO_SAMPLE_RATE},"
                "aformat=channel_layouts=stereo"
                if source_probe.has_audio
                else f"aresample={OUTPUT_AUDIO_SAMPLE_RATE},aformat=channel_layouts=stereo"
            ),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-profile:v",
            "main",
            "-level",
            "4.1",
            "-r",
            f"{OUTPUT_VIDEO_FPS:g}",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ar",
            str(OUTPUT_AUDIO_SAMPLE_RATE),
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            out_path,
        ]
    )
    code, _, err = await _run(cmd)
    if code != 0 or not os.path.exists(out_path):
        raise FFmpegError(f"render failed: {err.strip()}")


# ---------------- render: multi-segment montage ----------------


Framing = tuple[str, float]


def _normalize_framings(
    framings: Framing | list[Framing | None] | None,
    n: int,
) -> list[Framing | None]:
    """Normalise the montage framing input into exactly one framing per segment.

    Accepts, for backward compatibility, either a single framing tuple
    (`('face_crop', cx)` / `('fit_blur', _)`) applied to every segment, or a
    per-segment list. `None` (or a `None` entry) means fit+blur for that segment.
    A single-entry list is replicated across all segments. Any other length that
    is neither 1 nor `n` is a caller error.
    """
    if framings is None:
        return [None] * n
    if isinstance(framings, tuple):
        return [framings] * n
    items = list(framings)
    if not items:
        return [None] * n
    if len(items) == 1:
        return [items[0]] * n
    if len(items) == n:
        return items
    raise FFmpegError(f"framings length {len(items)} does not match {n} segments")


def _normalize_transitions(transitions: list[str] | None, n: int) -> list[str]:
    """Normalise the per-joint transition list. A montage of `n` segments has
    `n - 1` joints; `None` means all hard cuts. Valid values: 'cut' | 'white_dip'.
    """
    joints = max(0, n - 1)
    if transitions is None:
        return ["cut"] * joints
    items = list(transitions)
    if len(items) != joints:
        raise FFmpegError(f"transitions length {len(items)} must equal segments-1 ({joints})")
    for value in items:
        if value not in ("cut", "white_dip"):
            raise FFmpegError(f"unknown transition {value!r}")
    return items


def _segment_intermediate_vf(
    framing: Framing | None,
    *,
    duration: float,
    fade_in_white: bool = False,
    fade_out_white: bool = False,
) -> str:
    """Build the video filter chain for one montage intermediate: the segment's
    own framing first, then any dip-to-white fades at joints handled by THIS
    segment. Fade-in sits at the head (st=0) and fade-out at the tail
    (st=duration-WHITE_DIP_SECONDS); neither trims frames, so durations are
    unchanged. Pure/deterministic so the command builder is testable.
    """
    vf = _framing_vf(framing)
    fades: list[str] = []
    if fade_in_white:
        fades.append(f"fade=t=in:st=0:d={WHITE_DIP_SECONDS:.2f}:color=white")
    if fade_out_white:
        st = max(0.0, duration - WHITE_DIP_SECONDS)
        fades.append(f"fade=t=out:st={st:.3f}:d={WHITE_DIP_SECONDS:.2f}:color=white")
    if fades:
        vf = vf + "," + ",".join(fades)
    return vf


async def _render_single_segment_intermediate(
    *,
    source: str,
    start: float,
    end: float,
    out_path: str,
    framing: Framing | None = None,
    fade_in_white: bool = False,
    fade_out_white: bool = False,
) -> None:
    """Render a single segment as a temporary file. Used as input to the concat.

    `fade_in_white` / `fade_out_white` bake the dip-to-white at the joints this
    segment touches; the caller decides them from the transition list.
    """
    settings = get_settings()
    duration = max(0.1, end - start)
    vf = _segment_intermediate_vf(
        framing,
        duration=duration,
        fade_in_white=fade_in_white,
        fade_out_white=fade_out_white,
    )
    cmd = [
        settings.ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-i",
        source,
        "-t",
        f"{duration:.3f}",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-profile:v",
        "main",
        "-level",
        "4.1",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ar",
        "48000",
        "-ac",
        "2",
        out_path,
    ]
    code, _, err = await _run(cmd)
    if code != 0 or not os.path.exists(out_path):
        raise FFmpegError(f"segment render failed: {err.strip()}")


def _single_pass_video_parts(
    *,
    input_idx: int,
    duration: float,
    framing: Framing | None,
    fade_in_white: bool,
    fade_out_white: bool,
) -> list[str]:
    """Video graph for one ClipFactory edit segment.

    Every label includes ``input_idx`` so several fit+blur graphs can coexist in
    one filter_complex. The source input is already accurately seeked near the
    requested word boundary; trim is the final guard that fixes the decoded
    window duration, and setpts creates a zero-based montage segment.
    """
    dur = f"{duration:.6f}"
    parts = [f"[{input_idx}:v:0]trim=start=0:end={dur},setpts=PTS-STARTPTS[vt{input_idx}]"]
    if framing is not None and framing[0] == "face_crop":
        cx = max(0.0, min(1.0, framing[1]))
        chain = (
            f"[vt{input_idx}]crop=floor(ih*9/16/2)*2:ih:"
            f"max(0\\,min(iw-ow\\,{cx:.4f}*iw-ow/2)):0,"
            f"scale=1080:1920,setsar=1"
        )
    else:
        parts.extend(
            [
                f"[vt{input_idx}]split=2[v{input_idx}bg][v{input_idx}fg]",
                f"[v{input_idx}bg]scale=1080:1920:"
                "force_original_aspect_ratio=increase,crop=1080:1920,"
                f"boxblur=20:2[v{input_idx}bgb]",
                f"[v{input_idx}fg]scale=1080:1920:"
                f"force_original_aspect_ratio=decrease[v{input_idx}fgf]",
            ]
        )
        chain = f"[v{input_idx}bgb][v{input_idx}fgf]overlay=(W-w)/2:(H-h)/2,setsar=1"

    fades: list[str] = []
    if fade_in_white:
        fades.append(f"fade=t=in:st=0:d={WHITE_DIP_SECONDS:.2f}:color=white")
    if fade_out_white:
        fade_start = max(0.0, duration - WHITE_DIP_SECONDS)
        fades.append(f"fade=t=out:st={fade_start:.6f}:d={WHITE_DIP_SECONDS:.2f}:color=white")
    if fades:
        chain += "," + ",".join(fades)
    parts.append(chain + f"[v{input_idx}]")
    return parts


def _build_single_pass_montage(
    *,
    source: str,
    segments: list[tuple[float, float]],
    framings: Framing | list[Framing | None] | None,
    transitions: list[str] | None,
    audio_crossfade_seconds: float,
    subtitles_path: str | None,
    source_has_audio: bool = True,
) -> tuple[list[str], str, float]:
    """Compile the proprietary ClipFactory edit plan into one FFmpeg graph.

    There is one accurately-seeked decoder input per source window, but only one
    video/audio encode: the final output. This removes the old intermediate MP4
    generation and its second lossy encode. ``trim``/``atrim`` plus timestamp
    resets make the transcript-derived boundaries authoritative inside FFmpeg.

    Audio joints use ``acrossfade overlap=0``. The old overlapping crossfade
    shortened audio by 150ms per joint while video and captions kept their full
    length; after several joints they described different instants. A sequential
    fade keeps the smoothing without shortening the intended timeline. Video
    boundaries remain quantized to the source frame grid (for example 40ms at
    25fps); audio boundaries are sample-accurate.
    """
    if not segments:
        raise FFmpegError("no segments to render")
    n = len(segments)
    seg_framings = _normalize_framings(framings, n)
    seg_transitions = _normalize_transitions(transitions, n)
    durations: list[float] = []
    inputs: list[str] = []
    parts: list[str] = []

    for idx, (start, end) in enumerate(segments):
        duration = end - start
        if duration <= 0:
            raise FFmpegError(f"invalid segment {idx}: end must be after start")
        durations.append(duration)
        inputs.extend(
            [
                "-ss",
                f"{max(0.0, start):.6f}",
                "-t",
                f"{duration:.6f}",
                "-accurate_seek",
                "-i",
                source,
            ]
        )
        fade_in = idx > 0 and seg_transitions[idx - 1] == "white_dip"
        fade_out = idx < n - 1 and seg_transitions[idx] == "white_dip"
        parts.extend(
            _single_pass_video_parts(
                input_idx=idx,
                duration=duration,
                framing=seg_framings[idx],
                fade_in_white=fade_in,
                fade_out_white=fade_out,
            )
        )
        if source_has_audio:
            parts.append(
                f"[{idx}:a:0]atrim=start=0:end={duration:.6f},"
                "asetpts=PTS-STARTPTS,aresample=48000,"
                f"aformat=channel_layouts=stereo[a{idx}]"
            )

    if not source_has_audio:
        inputs.extend(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"])

    parts.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vconcat]")
    intended = sum(durations)
    parts.append(
        f"[vconcat]fps={OUTPUT_VIDEO_FPS:g},"
        "tpad=stop_mode=clone:stop_duration=0.100,"
        f"trim=start=0:end={intended:.6f},setpts=PTS-STARTPTS[vraw]"
    )

    if not source_has_audio:
        # A continuous silent bed follows the full edit timeline. Splitting and
        # joining silence at each cut can truncate the AAC stream on some builds.
        audio_label = f"[{n}:a:0]"
    elif n == 1:
        audio_label = "[a0]"
    else:
        previous = "[a0]"
        for idx in range(1, n):
            out = "[ajoin]" if idx == n - 1 else f"[ajoin{idx}]"
            parts.append(
                f"{previous}[a{idx}]acrossfade=d={audio_crossfade_seconds:.3f}:"
                f"o=0:c1=tri:c2=tri{out}"
            )
            previous = out
        audio_label = "[ajoin]"
    audio_finish = (
        f"{LOUDNORM_FILTER},aresample={OUTPUT_AUDIO_SAMPLE_RATE},aformat=channel_layouts=stereo"
        if source_has_audio
        else f"aresample={OUTPUT_AUDIO_SAMPLE_RATE},aformat=channel_layouts=stereo"
    )
    # loudnorm can add a short filter tail on real material (60ms observed on
    # the reference fixture). Re-trim after normalization so muxing cannot move
    # the edit's final word or exceed the shared intended timeline.
    parts.append(
        f"{audio_label}{audio_finish},atrim=start=0:end={intended:.6f},"
        "asetpts=PTS-STARTPTS[anorm]"
    )

    if subtitles_path:
        sub_esc = subtitles_path.replace(":", "\\:").replace("'", "\\'")
        parts.append(f"[vraw]subtitles='{sub_esc}'[vout]")

    return inputs, ";".join(parts), intended


def _validate_mux_timeline(
    probe: MediaProbe,
    intended_seconds: float,
    *,
    expected_fps: float = OUTPUT_VIDEO_FPS,
) -> None:
    """Enforce the physical A/V precision contract of the render engine.

    Transcript/audio boundaries are continuous-time values; encoded video is
    quantized to frames. With the fixed 30 fps output policy, every stream and
    the container must stay within one frame (plus a small mux allowance) of
    the intended edit timeline, and audio/video may not drift further apart.
    """
    if probe.video_fps is None or not math.isfinite(probe.video_fps) or probe.video_fps <= 0:
        raise FFmpegError("output frame rate is unreadable")
    fps = probe.video_fps
    tolerance = (1.0 / fps) + 0.012
    measured = {
        "container": probe.duration_seconds,
        "video": probe.video_duration_seconds,
        "audio": probe.audio_duration_seconds,
    }
    for label, duration in measured.items():
        if duration is None or not math.isfinite(duration):
            raise FFmpegError(f"{label} duration is unreadable")
        if abs(duration - intended_seconds) > tolerance:
            raise FFmpegError(
                f"{label} timeline drift {duration:.6f}s vs "
                f"{intended_seconds:.6f}s exceeds {tolerance:.6f}s"
            )
    if (
        probe.video_duration_seconds is not None
        and probe.audio_duration_seconds is not None
        and abs(probe.video_duration_seconds - probe.audio_duration_seconds) > tolerance
    ):
        raise FFmpegError(
            "audio/video timeline drift exceeds one output frame: "
            f"video={probe.video_duration_seconds:.6f}s "
            f"audio={probe.audio_duration_seconds:.6f}s"
        )
    if probe.video_fps is not None and abs(probe.video_fps - expected_fps) > 0.01:
        raise FFmpegError(
            f"unexpected output frame rate {probe.video_fps:.6f}; expected {expected_fps:.6f}"
        )
    if probe.audio_sample_rate != OUTPUT_AUDIO_SAMPLE_RATE or probe.audio_channels != 2:
        raise FFmpegError(
            "unexpected output audio format: "
            f"sample_rate={probe.audio_sample_rate} channels={probe.audio_channels}"
        )


def _escape_subtitles_filter_path(path: str) -> str:
    """Escape a trusted local path for one quoted FFmpeg filter argument."""
    return path.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def _ffmpeg_number(value: float, *, label: str) -> str:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        raise FFmpegError(f"{label} must be finite")
    return f"{float(value):.6f}".rstrip("0").rstrip(".")


def _resolved_audio_mix_graph(
    *,
    edl: CompiledEDL,
    audio_plan: AudioRenderPlan | None,
    first_input_index: int,
    dialogue_label: str,
    source_has_audio: bool,
    loudnorm_filter: str | None = None,
) -> tuple[list[str], list[str]]:
    """Build trusted asset inputs and the final dialogue/music/SFX master.

    Paths come only from ``ResolvedAudioAsset`` objects produced by the local
    registry.  No EDL asset ID or model-controlled path is interpolated into
    FFmpeg syntax.
    """
    intended_seconds = edl.duration_frames / edl.fps
    intended = f"{intended_seconds:.6f}"
    asset_input_args: list[str] = []
    graph: list[str] = []
    mix_labels: list[str] = []

    if audio_plan is not None:
        if audio_plan.duration_ms != edl.duration_ms:
            raise FFmpegError("resolved audio plan duration does not match the EDL")
        expected_music = Counter(track.asset_id for track in edl.music)
        resolved_music = Counter(item.track.asset_id for item in audio_plan.music)
        expected_sfx = Counter((cue.asset_id, cue.timeline_at_ms) for cue in edl.sfx)
        resolved_sfx = Counter(
            (item.cue.asset_id, item.cue.timeline_at_ms) for item in audio_plan.sfx
        )
        if expected_music != resolved_music or expected_sfx != resolved_sfx:
            raise FFmpegError("resolved audio plan assets do not match the compiled EDL")

    music_needs_sidechain = bool(
        audio_plan
        and any(item.ducking.id != "none" for item in audio_plan.music)
    )
    if music_needs_sidechain:
        graph.append(
            f"[{dialogue_label}]asplit=2[a_dialogue_mix][a_dialogue_sidechain]"
        )
        mix_labels.append("[a_dialogue_mix]")
    else:
        mix_labels.append(f"[{dialogue_label}]")

    next_input = first_input_index
    if audio_plan is not None:
        for track_index, item in enumerate(audio_plan.music):
            if not item.asset.path.is_file():
                raise FFmpegError("resolved music asset file is missing")
            if item.track.loop:
                asset_input_args.extend(("-stream_loop", "-1"))
            asset_input_args.extend(("-i", str(item.asset.path)))
            duration_seconds = (item.track.timeline_out_ms - item.track.timeline_in_ms) / 1000
            duration = _ffmpeg_number(duration_seconds, label="music duration")
            gain = _ffmpeg_number(item.effective_gain_db, label="music gain")
            fade_in_ms = min(
                item.track.fade_in_ms,
                round(duration_seconds * 1000),
            )
            fade_out_ms = min(
                item.track.fade_out_ms,
                round(duration_seconds * 1000),
            )
            chain = (
                f"[{next_input}:a]atrim=duration={duration},asetpts=PTS-STARTPTS,"
                "aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,"
                f"apad=pad_dur={duration},atrim=duration={duration},volume={gain}dB"
            )
            if fade_in_ms > 0:
                chain += f",afade=t=in:st=0:d={fade_in_ms / 1000:.3f}"
            if fade_out_ms > 0:
                fade_start = max(0.0, duration_seconds - fade_out_ms / 1000)
                chain += f",afade=t=out:st={fade_start:.3f}:d={fade_out_ms / 1000:.3f}"
            chain += (
                f",adelay=delays={item.track.timeline_in_ms}:all=1"
                f"[a_music_{track_index}]"
            )
            graph.append(chain)
            music_label = f"[a_music_{track_index}]"
            if item.ducking.id != "none":
                preset = item.ducking
                threshold = _ffmpeg_number(preset.threshold or 0.0, label="duck threshold")
                ratio = _ffmpeg_number(preset.ratio or 1.0, label="duck ratio")
                attack = _ffmpeg_number(preset.attack_ms or 0.0, label="duck attack")
                release = _ffmpeg_number(preset.release_ms or 0.0, label="duck release")
                graph.append(
                    f"{music_label}[a_dialogue_sidechain]"
                    f"sidechaincompress=threshold={threshold}:ratio={ratio}:"
                    f"attack={attack}:release={release}[a_music_ducked_{track_index}]"
                )
                music_label = f"[a_music_ducked_{track_index}]"
            mix_labels.append(music_label)
            next_input += 1

        for cue_index, item in enumerate(audio_plan.sfx):
            if not item.asset.path.is_file():
                raise FFmpegError("resolved SFX asset file is missing")
            asset_input_args.extend(("-i", str(item.asset.path)))
            duration_seconds = item.asset.asset.duration_seconds
            duration = _ffmpeg_number(duration_seconds, label="SFX duration")
            gain = _ffmpeg_number(item.effective_gain_db, label="SFX gain")
            fade_in_ms = min(item.asset.asset.mix.fade_in_ms, round(duration_seconds * 1000))
            fade_out_ms = min(item.asset.asset.mix.fade_out_ms, round(duration_seconds * 1000))
            chain = (
                f"[{next_input}:a]atrim=duration={duration},asetpts=PTS-STARTPTS,"
                "aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,"
                f"volume={gain}dB"
            )
            if fade_in_ms > 0:
                chain += f",afade=t=in:st=0:d={fade_in_ms / 1000:.3f}"
            if fade_out_ms > 0:
                fade_start = max(0.0, duration_seconds - fade_out_ms / 1000)
                chain += f",afade=t=out:st={fade_start:.3f}:d={fade_out_ms / 1000:.3f}"
            chain += (
                f",adelay=delays={item.cue.timeline_at_ms}:all=1"
                f"[a_sfx_{cue_index}]"
            )
            graph.append(chain)
            mix_labels.append(f"[a_sfx_{cue_index}]")
            next_input += 1

    if len(mix_labels) == 1:
        master_input = mix_labels[0]
    else:
        graph.append(
            "".join(mix_labels)
            + f"amix=inputs={len(mix_labels)}:duration=longest:"
            "dropout_transition=0:normalize=0[a_edl_mix]"
        )
        master_input = "[a_edl_mix]"

    has_resolved_assets = bool(audio_plan and (audio_plan.music or audio_plan.sfx))
    if audio_plan is not None:
        target_lufs = _ffmpeg_number(
            audio_plan.master_target_lufs,
            label="master target LUFS",
        )
        true_peak = _ffmpeg_number(
            audio_plan.master_true_peak_db,
            label="master true peak",
        )
        loudnorm = f"loudnorm=I={target_lufs}:TP={true_peak}:LRA=11"
    else:
        loudnorm = loudnorm_filter or LOUDNORM_FILTER
    audio_finish = (
        f"{loudnorm},aresample={OUTPUT_AUDIO_SAMPLE_RATE},"
        "aformat=sample_rates=48000:channel_layouts=stereo"
        if source_has_audio or has_resolved_assets
        else (
            f"aresample={OUTPUT_AUDIO_SAMPLE_RATE},"
            "aformat=sample_rates=48000:channel_layouts=stereo"
        )
    )
    graph.append(
        f"{master_input}{audio_finish},apad=pad_dur={intended},"
        f"atrim=duration={intended},asetpts=PTS-STARTPTS[a_edl_out]"
    )
    return asset_input_args, graph


def _tool_mix_graph(
    *,
    edl: CompiledEDL,
    audio_plan: AudioRenderPlan,
    first_input_index: int,
    dialogue_label: str,
    source_has_audio: bool,
    loudnorm_filter: str | None,
) -> tuple[list[str], list[str]]:
    """The voice at its delivery level, the tools' sounds on top, then a limiter.

    The voice is normalised alone: a sound never changes how loud it plays. The
    sounds keep fixed levels, and the limiter only ever catches their peaks.
    """
    if tuple(item.sound for item in audio_plan.tools) != edl.sounds:
        raise FFmpegError("resolved sounds do not match the compiled EDL")
    if audio_plan.music or audio_plan.sfx or edl.music or edl.sfx:
        raise FFmpegError("tool sounds cannot be mixed with catalogue music or SFX")
    stereo = (
        f"aresample={OUTPUT_AUDIO_SAMPLE_RATE},aformat=sample_rates=48000:channel_layouts=stereo"
    )
    voice = f"{loudnorm_filter or LOUDNORM_FILTER}," if source_has_audio else ""
    graph = [f"[{dialogue_label}]{voice}{stereo}[a_voice]"]
    # A mono file keeps its level on both sides; FFmpeg's own upmix takes 3 dB off.
    both_sides = f"aresample={OUTPUT_AUDIO_SAMPLE_RATE},pan=stereo|FL=FL+FC|FR=FR+FC"
    args: list[str] = []
    labels = ["[a_voice]"]
    for index, item in enumerate(audio_plan.tools):
        if not item.asset.path.is_file():
            raise FFmpegError("resolved sound file is missing")
        args.extend(("-i", str(item.asset.path)))
        sound, asset = item.sound, item.asset.asset
        seconds, skip = sound.duration_ms / 1000, sound.skip_ms / 1000
        played = _ffmpeg_number(seconds, label="sound length")
        length = asset.duration_seconds
        chain = f"[{first_input_index + index}:a]"
        if skip + seconds > length + 0.001:
            # Only a steady tone may play longer than its file: loop its middle.
            if sound.kind != "bleep":
                raise FFmpegError("a sound is asked to outlast its file")
            chain += (
                "atrim=start=0.1:duration=1,asetpts=PTS-STARTPTS,"
                f"aloop=loop=-1:size={OUTPUT_AUDIO_SAMPLE_RATE},atrim=duration={played},"
            )
        else:
            start = _ffmpeg_number(skip, label="sound start")
            chain += f"atrim=start={start}:duration={played},"
        cut_short = sound.kind != "bleep" and skip + seconds < length - 0.001
        fade_in = asset.mix.fade_in_ms / 1000
        fade_out = min(
            seconds / 2, TOOL_SOUND_CUT_FADE_SECONDS if cut_short else asset.mix.fade_out_ms / 1000
        )
        chain += (
            f"asetpts=PTS-STARTPTS,{both_sides},"
            f"volume={_ffmpeg_number(item.gain_db, label='gain')}dB,"
            f"afade=t=in:st=0:d={_ffmpeg_number(fade_in, label='fade in')},"
            f"afade=t=out:st={_ffmpeg_number(seconds - fade_out, label='fade out start')}:"
            f"d={_ffmpeg_number(fade_out, label='fade out')},"
            f"adelay=delays={sound.timeline_in_ms}:all=1[a_tool_{index}]"
        )
        graph.append(chain)
        labels.append(f"[a_tool_{index}]")
    intended = f"{edl.duration_frames / edl.fps:.6f}"
    limit = _ffmpeg_number(10 ** (TOOL_MIX_LIMIT_DB / 20), label="limit")
    graph.append(
        f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:dropout_transition=0:"
        f"normalize=0,aresample={4 * OUTPUT_AUDIO_SAMPLE_RATE},"
        f"alimiter=limit={limit}:attack=2:release=60:level=false:latency=true,{stereo},"
        f"apad=pad_dur={intended},atrim=duration={intended},asetpts=PTS-STARTPTS[a_edl_out]"
    )
    return args, graph


async def _measure_dialogue_loudness(
    plan, *, source: str, ffmpeg_bin: str, seconds: float
) -> tuple[LoudnessMeasurement | None, str]:
    """Pass 1: decode only the edited dialogue and let loudnorm analyse it."""
    graph = (
        f"{plan.audio_filter_complex};[{plan.audio_label}]"
        f"loudnorm=I={_ffmpeg_number(LOUDNORM_TARGET_I, label='target')}"
        f":TP={_ffmpeg_number(LOUDNORM_TARGET_TP, label='true peak')}"
        f":LRA={_ffmpeg_number(LOUDNORM_TARGET_LRA, label='range')}"
        ":print_format=json[a_loudness_probe]"
    )
    # loudnorm prints its analysis at the info level: no "-loglevel error".
    code, _, err = await _run([
        ffmpeg_bin, "-hide_banner", "-nostats", *plan.sound_input_args(source),
        "-filter_complex", graph, "-map", "[a_loudness_probe]", "-f", "null", "-",
    ], what="loudness measurement",
        timeout_seconds=time_limit(seconds, base=60.0, per_second=15.0))
    if code != 0:
        return None, f"measure_failed:{err.strip()[-200:]}"
    measured = parse_loudnorm_measurement(err)
    if measured is None:
        return None, "measurement_missing_or_not_finite"
    return measured, ""


async def render_compiled_edl(
    *,
    source: str,
    edl: CompiledEDL,
    transcript: Transcript,
    out_path: str,
    subtitles_path: str | None = None,
    audio_plan: AudioRenderPlan | None = None,
    ffmpeg_bin: str | None = None,
    ffprobe_bin: str | None = None,
    render_log: dict | None = None,
) -> float:
    """Execute a validated V2 EDL as one island-aware FFmpeg render.

    The EDL and renderer compiler are the trust boundary: source ranges,
    filters, labels and timings have already been reduced to closed
    vocabularies.  External music/SFX IDs are deliberately rejected here until
    a trusted asset resolver supplies concrete inputs; they are never ignored
    and an LLM-provided path can never reach this command.

    Dialogue loudness is normalised in two passes: the edited dialogue chain is
    measured alone first (audio decode only), then the encode applies a linear
    gain to -14 LUFS / -1 dBTP. ``render_log`` (optional) receives the mode,
    the measurement and the elapsed time of each pass.
    """
    from .edl_render import EDLRenderError, compile_ffmpeg_render_plan
    from .shot_pictures import measure_pictures

    if ffmpeg_bin is None or ffprobe_bin is None:
        settings = get_settings()
        ffmpeg_bin = ffmpeg_bin or settings.ffmpeg_bin
        ffprobe_bin = ffprobe_bin or settings.ffprobe_bin
    source_probe = await probe_media(source, ffprobe_bin=ffprobe_bin)
    if not source_probe.has_video:
        raise FFmpegError("EDL source has no video stream")
    treated = any(shot.treatment is not None for shot in edl.shots)
    output = Path(out_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    pictures = await measure_pictures(
        edl, source=source, ffmpeg_bin=ffmpeg_bin, workdir=str(output.parent)
    ) if treated else {}
    if pictures and render_log is not None:
        render_log["pictures"] = {shot_id: asdict(item) for shot_id, item in pictures.items()}
    if subtitles_path is not None and not Path(subtitles_path).is_file():
        raise FFmpegError(f"EDL subtitles file does not exist: {subtitles_path}")

    try:
        plan = compile_ffmpeg_render_plan(
            edl,
            transcript,
            source_has_audio=source_probe.has_audio,
            source_aspect=(
                source_probe.width / source_probe.height
                if source_probe.width and source_probe.height else None
            ),
            pictures=pictures,
        )
    except EDLRenderError as exc:
        raise FFmpegError(f"EDL render plan is invalid: {exc}") from exc
    if (plan.deferred_music_asset_ids or plan.deferred_sfx_asset_ids) and audio_plan is None:
        raise FFmpegError(
            "EDL contains unresolved audio catalogue assets; resolve them before rendering"
        )
    tool_sounds = audio_plan is not None and bool(audio_plan.tools)
    if edl.sounds and not tool_sounds:
        raise FFmpegError("EDL contains unresolved tool sounds; resolve them before rendering")

    loudnorm_filter = None
    loudness_log: dict = {"mode": "none" if not source_probe.has_audio else "single_pass"}
    if source_probe.has_audio and (audio_plan is None or tool_sounds):
        measure_started = time.monotonic()
        measured, reason = await _measure_dialogue_loudness(
            plan, source=source, ffmpeg_bin=ffmpeg_bin, seconds=edl.duration_frames / edl.fps
        )
        loudness_log["measure_seconds"] = round(time.monotonic() - measure_started, 3)
        if measured is not None:
            loudnorm_filter = two_pass_loudnorm_filter(measured)
            loudness_log.update(mode="two_pass", measurement=asdict(measured))
        else:
            # Explicit, recorded degradation: the clip keeps the dynamic
            # single-pass normalisation rather than being lost.
            loudness_log.update(mode="single_pass_fallback", reason=reason)
    if render_log is not None:
        render_log["loudnorm"] = loudness_log

    # Loudnorm reads seconds ahead of what it lets out. In one graph with the pictures,
    # every 1080x1920 frame of the clip ends up waiting for it: 6 to 10 GB measured on
    # 45 s, against 1 to 3 GB for the same file when the sound has a graph of its own.
    # Every edit is rendered that way, treated or not. The sound opens the source by
    # itself too: FFmpeg 8.0 stops for ever when two graphs read the same openings.
    picture_graph = [plan.video_filter_complex]
    sound_graph = [plan.sound_graph(len(plan.inputs))]
    video_map = f"[{plan.video_label}]"
    if subtitles_path is not None:
        escaped = _escape_subtitles_filter_path(subtitles_path)
        picture_graph.append(f"[{plan.video_label}]subtitles='{escaped}'[v_edl_out]")
        video_map = "[v_edl_out]"

    mix_graph = _tool_mix_graph if tool_sounds else _resolved_audio_mix_graph
    asset_input_args, audio_graph = mix_graph(
        edl=edl,
        audio_plan=audio_plan,
        first_input_index=len(plan.inputs) + len(plan.sound_inputs),
        dialogue_label=plan.audio_label,
        source_has_audio=source_probe.has_audio,
        loudnorm_filter=loudnorm_filter,
    )
    sound_graph.extend(audio_graph)
    graphs = [picture_graph, sound_graph]
    intended_seconds = edl.duration_frames / edl.fps

    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *plan.input_args(source),
        *plan.sound_input_args(source),
        *asset_input_args,
        *(arg for graph in graphs for arg in ("-filter_complex", ";".join(graph))),
        "-map",
        video_map,
        "-map",
        "[a_edl_out]",
        *DELIVERY_X264_ARGS,
        "-r",
        str(edl.fps),
        "-frames:v",
        str(edl.duration_frames),
        *DELIVERY_AAC_ARGS,
        "-ar",
        str(OUTPUT_AUDIO_SAMPLE_RATE),
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(output),
    ]
    encode_started = time.monotonic()
    code, _, err = await _run(
        cmd, what="clip render",
        timeout_seconds=time_limit(intended_seconds, base=180.0, per_second=30.0))
    if render_log is not None:
        render_log["encode_seconds"] = round(time.monotonic() - encode_started, 3)
    if code != 0 or not output.exists():
        raise FFmpegError(f"EDL render failed: {err.strip()[-1200:]}")

    output_probe = await probe_media(str(output), ffprobe_bin=ffprobe_bin)
    _validate_mux_timeline(
        output_probe,
        intended_seconds,
        expected_fps=float(edl.fps),
    )
    return output_probe.duration_seconds


async def render_montage_clip(
    *,
    source: str,
    segments: list[tuple[float, float]],     # list of (start, end) in source seconds
    out_path: str,
    workdir: str,
    subtitles_path: str | None = None,
    audio_crossfade_seconds: float = 0.15,
    framings: Framing | list[Framing | None] | None = None,
    transitions: list[str] | None = None,
    framing: Framing | None = None,          # legacy single-framing alias
) -> float:
    """Render a multi-segment vertical clip from a horizontal source.

    Framing is PER-SEGMENT: pass `framings` as a list with one entry per segment
    (`('face_crop', cx)` / `('fit_blur', _)` / `None` for fit+blur). A single
    framing tuple — or the legacy `framing=` alias — is replicated across every
    segment. `transitions` has one entry per joint (`len(segments) - 1`), each
    'cut' (hard cut, current behaviour) or 'white_dip' (intentional dip-to-white
    baked into the two intermediates around the joint). `None` means all cuts.

    Strategy: compile every transcript-derived window, framing decision,
    transition and caption layer into one ClipFactory filter_complex. FFmpeg
    decodes each selected source window directly and encodes only the final MP4.

    Returns the shared audio/video timeline duration in seconds.
    """
    settings = get_settings()
    if not segments:
        raise FFmpegError("no segments to render")
    n = len(segments)
    seg_framings = _normalize_framings(framings if framings is not None else framing, n)
    seg_transitions = _normalize_transitions(transitions, n)

    if n == 1:
        # Single segment — use the simpler renderer (no joints, no fades).
        s, e = segments[0]
        await render_vertical_clip(
            source=source,
            start=s,
            end=e,
            out_path=out_path,
            subtitles_path=subtitles_path,
            framing=seg_framings[0],
        )
        output_probe = await probe_media(out_path)
        _validate_mux_timeline(output_probe, max(0.1, e - s))
        return max(0.1, output_probe.duration_seconds)

    source_probe = await probe_media(source)
    if not source_probe.has_video:
        raise FFmpegError("source has no video stream")

    # ``workdir`` remains in the public signature for compatibility with the
    # runner, but the single-pass engine intentionally creates no intermediates.
    del workdir
    inputs_args, filter_complex, rendered = _build_single_pass_montage(
        source=source,
        segments=segments,
        framings=seg_framings,
        transitions=seg_transitions,
        audio_crossfade_seconds=audio_crossfade_seconds,
        subtitles_path=subtitles_path,
        source_has_audio=source_probe.has_audio,
    )
    v_map = "[vout]" if subtitles_path else "[vraw]"

    cmd = [
        settings.ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *inputs_args,
        "-filter_complex",
        filter_complex,
        "-map",
        v_map,
        "-map",
        "[anorm]",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-profile:v",
        "main",
        "-level",
        "4.1",
        "-r",
        f"{OUTPUT_VIDEO_FPS:g}",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        out_path,
    ]
    code, _, err = await _run(cmd)
    if code != 0 or not os.path.exists(out_path):
        raise FFmpegError(f"montage render failed: {err.strip()[-400:]}")

    output_probe = await probe_media(out_path)
    _validate_mux_timeline(output_probe, rendered)
    return max(0.1, output_probe.duration_seconds)
