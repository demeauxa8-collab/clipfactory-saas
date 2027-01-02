"""Offline single-encode renderer extending the existing EDL filter graph.

The production EDL compiler, base framing and codec defaults are reused; this
module is called only by scripts/effects_lab.py. No settings/credentials lookup.
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import asdict
from pathlib import Path

from ...models import Transcript
from ..edl import EditIntentPlan, EditShotIntent, FramingIntent, compile_edit_intent
from ..edl_captions import build_caption_plan, write_ass_for_edl
from ..edl_render import compile_ffmpeg_render_plan
from .captions import CaptionWord, plan_caption_groups, write_pop_ass
from .overlays import OverlayAsset
from .punch import Punch, punch_filter
from .settings import EffectsSettings
from .timing import KeepSpan, TimingPlan, WordSelection, assert_word_safe


class LabRenderError(RuntimeError):
    """The offline render or a mandatory media check failed."""


def run_media(command: list[str], settings: EffectsSettings) -> str:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=settings.subprocess_timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise LabRenderError(f"media_timeout:{command[0]}") from exc
    if result.returncode:
        raise LabRenderError(f"media_failed:{result.returncode}:{result.stderr[-3000:]}")
    return result.stdout


def probe_source(source: Path, settings: EffectsSettings) -> dict:
    if not source.is_file():
        raise FileNotFoundError(source)
    data = json.loads(
        run_media(
            [
                settings.ffprobe_bin,
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(source),
            ],
            settings,
        )
    )
    video = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    if not video:
        raise LabRenderError("missing_video")
    return {
        "width": video["width"],
        "height": video["height"],
        "duration_s": float(data["format"]["duration"]),
        "has_audio": any(s["codec_type"] == "audio" for s in data["streams"]),
        "streams": data["streams"],
    }


def compile_lab_edit(
    timing: TimingPlan,
    selections: tuple[WordSelection, ...],
    transcript: Transcript,
    source_duration_s: float,
    settings: EffectsSettings,
):
    assert_word_safe(timing.spans, transcript)
    shots = []
    for i, span in enumerate(timing.spans):
        word_ids = [
            w.word_id
            for w in timing.words
            if transcript.words[w.word_id].start >= span.start_s - 1e-6
            and transcript.words[w.word_id].end <= span.end_s + 1e-6
        ]
        if not word_ids:
            raise ValueError("empty_lab_shot")
        first, last = min(word_ids), max(word_ids)
        selection = selections[span.segment_index]
        shots.append(
            EditShotIntent(
                shot_id=f"lab_{i:03}",
                role="payoff" if selection.payoff_word_ids else "hook",
                from_word_id=first,
                to_word_id=last,
                framing=FramingIntent(selection.framing, selection.center_x),
                pre_roll_ms=round((transcript.words[first].start - span.start_s) * 1000),
                post_roll_ms=round((span.end_s - transcript.words[last].end) * 1000),
                transition_out="hard_cut",
                caption_theme="standard_karaoke",
            )
        )
    edl = compile_edit_intent(
        EditIntentPlan("2.0", "Frozen offline effects comparison", tuple(shots)),
        transcript,
        source_duration_ms=round(source_duration_s * 1000),
        width=settings.width,
        height=settings.height,
        fps=settings.fps,
    )
    assert_word_safe(
        tuple(
            KeepSpan(i, s.source_in_ms / 1000, s.source_out_ms / 1000)
            for i, s in enumerate(edl.shots)
        ),
        transcript,
    )
    return edl


def render_lab_variant(
    *,
    source: Path,
    transcript: Transcript,
    edl,
    output: Path,
    settings: EffectsSettings,
    pack: bool,
    punches: tuple[Punch, ...] = (),
    overlays: tuple[OverlayAsset, ...] = (),
    hook_text: str = "",
) -> dict:
    output.parent.mkdir(parents=True, exist_ok=True)
    probe = probe_source(source, settings)
    plan = compile_ffmpeg_render_plan(edl, transcript, source_has_audio=probe["has_audio"])
    if plan.deferred_music_asset_ids or plan.deferred_sfx_asset_ids:
        raise ValueError("audio_assets_are_not_allowed_in_effects_lab")
    duration = edl.duration_frames / edl.fps
    captions_path = output.with_suffix(".ass")
    groups = ()
    if pack:
        words = tuple(
            CaptionWord(
                o.word_id,
                transcript.words[o.word_id].word,
                o.timeline_in_ms / 1000,
                o.timeline_out_ms / 1000,
            )
            for shot in edl.shots
            for o in shot.word_occurrences
        )
        groups = plan_caption_groups(words, hook_text, settings)
        write_pop_ass(groups, captions_path, settings)
    else:
        if not write_ass_for_edl(build_caption_plan(edl, transcript), out_path=str(captions_path)):
            raise LabRenderError("missing_baseline_captions")
    for asset in overlays if pack else ():
        rect = (asset.x, asset.y, asset.x + asset.width, asset.y + asset.height)
        for group in groups:
            a, b, c, d = group.bounds
            if max(a, rect[0]) < min(c, rect[2]) and max(b, rect[1]) < min(d, rect[3]):
                raise ValueError("overlay_overlaps_required_captions")
    graph = [plan.filter_complex]
    video = plan.video_label
    if pack and punches:
        graph.append(f"[{video}]{punch_filter(punches, settings)}[v_punch]")
        video = "v_punch"
    command = [
        settings.ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-filter_complex_threads",
        str(settings.render_threads),
    ]
    for spec in plan.inputs:
        command.extend(spec.input_args(str(source)))
    for i, asset in enumerate(overlays if pack else ()):
        command.extend(["-loop", "1", "-framerate", str(settings.fps), "-i", str(asset.path)])
        label = f"overlay_{i}"
        index = len(plan.inputs) + i
        fade = ""
        if asset.fade_s:
            fade = (
                f",fade=t=in:st={asset.start_s}:d={asset.fade_s}:alpha=1"
                f",fade=t=out:st={asset.end_s - asset.fade_s}:d={asset.fade_s}:alpha=1"
            )
        graph.append(f"[{index}:v]format=rgba{fade}[{label}]")
        target = f"v_overlay_{i}"
        graph.append(
            f"[{video}][{label}]overlay=x={asset.x}:y={asset.y}:eof_action=repeat:"
            f"enable='between(t,{asset.start_s},{asset.end_s})'[{target}]"
        )
        video = target
    # Escape local filenames as filter values, not shell text.
    path = (
        str(captions_path.resolve()).replace("\\", "\\\\").replace(":", "\\:").replace("'", "'\\''")
    )
    graph.append(f"[{video}]subtitles=filename='{path}'[v_final]")
    # Tiny fades at the joints preserve duration and avoid sample discontinuities.
    audio = plan.audio_label
    fades = []
    if pack:
        for shot in edl.shots[:-1]:
            t = shot.timeline_out_frame / edl.fps
            envelope = f"min(1,abs(t-{t:.6f})/{settings.joint_fade_s})"
            fades.append(f"aeval=exprs='val(0)*{envelope}|val(1)*{envelope}':c=same")
    finish = (
        f"loudnorm=I={settings.loudness_lufs}:TP={settings.true_peak_db}:LRA=11,"
        f"aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,"
        f"apad=pad_dur={duration:.6f},atrim=duration={duration:.6f},asetpts=PTS-STARTPTS"
    )
    graph.append(f"[{audio}]" + ",".join([*fades, finish]) + "[a_final]")
    graph_path = output.with_suffix(".filter.txt")
    graph_path.write_text(";".join(graph))
    command.extend(
        [
            "-filter_complex",
            ";".join(graph),
            "-map",
            "[v_final]",
            "-map",
            "[a_final]",
            "-c:v",
            "libx264",
            "-preset",
            settings.video_preset,
            "-crf",
            str(settings.video_crf),
            "-profile:v",
            settings.video_profile,
            "-level",
            "4.1",
            "-pix_fmt",
            "yuv420p",
            "-threads",
            str(settings.render_threads),
            "-r",
            str(settings.fps),
            "-frames:v",
            str(edl.duration_frames),
            "-c:a",
            "aac",
            "-b:a",
            settings.audio_bitrate,
            "-ar",
            "48000",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            str(output),
        ]
    )
    begun = time.perf_counter()
    run_media(command, settings)
    elapsed = time.perf_counter() - begun
    actual = probe_source(output, settings)
    if (actual["width"], actual["height"]) != (settings.width, settings.height):
        raise LabRenderError("wrong_output_dimensions")
    if not actual["has_audio"] or abs(actual["duration_s"] - duration) > 0.12:
        raise LabRenderError("wrong_output_timeline")
    return {
        "render_seconds": elapsed,
        "duration_s": actual["duration_s"],
        "bytes": output.stat().st_size,
        "dimensions": [actual["width"], actual["height"]],
        "effect_counts": {
            "punch_in": len(punches) if pack else 0,
            "caption_pop_groups": len(groups),
            "keyword_groups": sum(g.keyword_id is not None for g in groups),
            "hook_pill": sum(a.start_s > 0 for a in overlays) if pack else 0,
            "brand_logo": sum(a.start_s == 0 for a in overlays) if pack else 0,
        },
        "caption_bounds": [g.bounds for g in groups],
        "edl": asdict(edl),
        "punches": [asdict(p) for p in punches],
        "overlays": [dict(asdict(a), path=str(a.path)) for a in overlays],
    }
