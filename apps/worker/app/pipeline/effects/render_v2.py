"""Single-encode renderer of the hooks lab (v2): EDL graph, cut-zooms, hook title,
display-fused captions. Finishing is identical to v1 so only the edit differs."""

from __future__ import annotations

import time
from dataclasses import asdict
from pathlib import Path

from ...models import Transcript
from ..edl_render import compile_ffmpeg_render_plan
from .captions import CaptionWord, plan_caption_groups, write_pop_ass
from .elision import fuse_caption_words
from .overlays import OverlayAsset
from .render import LabRenderError, probe_source, run_media
from .rhythm import ZoomWindow, step_zoom_filter
from .settings_v2 import HooksLabSettings


def caption_words_for(edl, transcript: Transcript) -> tuple[CaptionWord, ...]:
    return tuple(
        CaptionWord(
            o.word_id,
            transcript.words[o.word_id].word,
            o.timeline_in_ms / 1000,
            o.timeline_out_ms / 1000,
        )
        for shot in edl.shots
        for o in shot.word_occurrences
    )


def render_v2(
    *,
    source: Path,
    transcript: Transcript,
    edl,
    output: Path,
    settings: HooksLabSettings,
    zoom_windows: tuple[ZoomWindow, ...],
    hook: OverlayAsset | None,
    keyword_text: str,
    break_after: frozenset[int] = frozenset(),
) -> dict:
    output.parent.mkdir(parents=True, exist_ok=True)
    probe = probe_source(source, settings)
    plan = compile_ffmpeg_render_plan(edl, transcript, source_has_audio=probe["has_audio"])
    if plan.deferred_music_asset_ids or plan.deferred_sfx_asset_ids:
        raise ValueError("audio_assets_are_not_allowed_in_hooks_lab")
    duration = edl.duration_frames / edl.fps
    words, fusions = fuse_caption_words(caption_words_for(edl, transcript))
    groups = plan_caption_groups(
        words,
        keyword_text,
        settings,
        max_words=settings.caption_words_max,
        uppercase=settings.caption_uppercase,
        break_after=break_after,
    )
    captions_path = output.with_suffix(".ass")
    write_pop_ass(groups, captions_path, settings, uppercase=settings.caption_uppercase)
    if hook is not None:
        rect = (hook.x, hook.y, hook.x + hook.width, hook.y + hook.height)
        for group in groups:
            a, b, c, d = group.bounds
            if max(a, rect[0]) < min(c, rect[2]) and max(b, rect[1]) < min(d, rect[3]):
                raise ValueError("hook_overlaps_captions")
    graph = [plan.filter_complex]
    video = plan.video_label
    zoom = step_zoom_filter(zoom_windows, settings.width, settings.height, settings.fps)
    if zoom != "null":
        graph.append(f"[{video}]{zoom}[v_zoom]")
        video = "v_zoom"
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
    if hook is not None:
        command.extend(["-loop", "1", "-framerate", str(settings.fps), "-i", str(hook.path)])
        index = len(plan.inputs)
        # Full opacity on the first frame; fade out only.
        fade_start = max(hook.start_s, hook.end_s - hook.fade_s)
        graph.append(
            f"[{index}:v]format=rgba,fade=t=out:st={fade_start:.3f}:d={hook.fade_s:.3f}:alpha=1"
            "[hook_png]"
        )
        graph.append(
            f"[{video}][hook_png]overlay=x={hook.x}:y={hook.y}:eof_action=repeat:"
            f"enable='between(t,{hook.start_s:.3f},{hook.end_s:.3f})'[v_hook]"
        )
        video = "v_hook"
    path = (
        str(captions_path.resolve()).replace("\\", "\\\\").replace(":", "\\:").replace("'", "'\\''")
    )
    graph.append(f"[{video}]subtitles=filename='{path}'[v_final]")
    fades = []
    for shot in edl.shots[:-1]:
        t = shot.timeline_out_frame / edl.fps
        envelope = f"min(1,abs(t-{t:.6f})/{settings.joint_fade_s})"
        fades.append(f"aeval=exprs='val(0)*{envelope}|val(1)*{envelope}':c=same")
    finish = (
        f"loudnorm=I={settings.loudness_lufs}:TP={settings.true_peak_db}:LRA=11,"
        f"aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,"
        f"apad=pad_dur={duration:.6f},atrim=duration={duration:.6f},asetpts=PTS-STARTPTS"
    )
    graph.append(f"[{plan.audio_label}]" + ",".join([*fades, finish]) + "[a_final]")
    output.with_suffix(".filter.txt").write_text(";".join(graph))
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
        "caption_groups": len(groups),
        "caption_fusions": [asdict(f) for f in fusions],
        "caption_bounds": [g.bounds for g in groups],
        "zoom_windows": [asdict(w) for w in zoom_windows],
        "hook": dict(asdict(hook), path=str(hook.path)) if hook else None,
        "edl": asdict(edl),
    }
