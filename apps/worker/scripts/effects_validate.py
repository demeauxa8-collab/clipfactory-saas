#!/usr/bin/env python3
"""Independently validate a completed effects lab run, including every caption frame."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

from PIL import Image

from app.pipeline.effects.qc import measure_face_containment, measure_word_boundaries
from app.pipeline.effects.render import probe_source, run_media
from app.pipeline.effects.settings import EffectsSettings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--videos", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = json.loads(args.results.read_text())
    manifest = {r["id"]: r for r in json.loads(args.manifest.read_text())}
    settings = EffectsSettings.model_validate(report["settings"])
    validations = []
    for clip in report["clips"]:
        row = manifest[clip["id"]]
        words = json.loads(Path(row["transcript"]).read_text())["words"]
        for variant, result in clip["variants"].items():
            video = args.videos / result["file"]
            metadata = probe_source(video, settings)
            # Decode full A/V and measure the final AAC signal in the same pass.
            process = subprocess.run(
                [
                    settings.ffmpeg_bin,
                    "-hide_banner",
                    "-v",
                    "info",
                    "-i",
                    str(video),
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a:0",
                    "-af",
                    "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=settings.subprocess_timeout_s,
            )
            loudness, _ = json.JSONDecoder().raw_decode(process.stderr[process.stderr.rfind("{") :])
            cuts = measure_word_boundaries(result["edl"], words)
            faces = measure_face_containment(
                result["edl"],
                clip["selections"],
                clip["face_samples"],
                clip["source_dimensions"][0] / clip["source_dimensions"][1],
                result["punches"],
            )
            overlay_checks = []
            for overlay in result["overlays"]:
                with Image.open(overlay["path"]) as image:
                    box = image.getchannel("A").getbbox()
                if box is None:
                    raise ValueError("invisible_overlay")
                x, y = overlay["x"], overlay["y"]
                bounds = [x + box[0], y + box[1], x + box[2], y + box[3]]
                overlay_checks.append(
                    {
                        "path": overlay["path"],
                        "alpha_bounds": bounds,
                        "inside": 90 <= bounds[0] < bounds[2] <= 990
                        and 260 <= bounds[1] < bounds[3] <= 1660,
                    }
                )
            raster = None
            if variant == "pack":
                ass = args.results.parent / clip["id"] / "pack.ass"
                stats = args.results.parent / clip["id"] / "caption-raster-stats.txt"
                # Black out the allowed rectangle after rendering ASS. Any remaining
                # nonblack pixel belongs to out-of-zone text/outline/shadow.
                graph = (
                    f"subtitles=filename='{ass.resolve()}',"
                    "drawbox=x=90:y=260:w=900:h=1400:color=black:t=fill,"
                    f"signalstats,metadata=print:key=lavfi.signalstats.YMAX:file='{stats.resolve()}'"
                )
                run_media(
                    [
                        settings.ffmpeg_bin,
                        "-v",
                        "error",
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        f"color=black:s=1080x1920:r=30:d={result['duration_s']}",
                        "-vf",
                        graph,
                        "-an",
                        "-f",
                        "null",
                        "-",
                    ],
                    settings,
                )
                maxima = [
                    float(v)
                    for v in re.findall(r"lavfi.signalstats.YMAX=([\d.]+)", stats.read_text())
                ]
                if not maxima:
                    raise ValueError("missing_caption_raster_measurement")
                raster = {
                    "frames": len(maxima),
                    "max_luma_outside_safe_zone": max(maxima),
                    "black_reference_luma": 16,
                    "violating_frames": sum(v > 18 for v in maxima),
                }
            validation = {
                "clip": clip["id"],
                "variant": variant,
                "decode_ok": True,
                "dimensions": [metadata["width"], metadata["height"]],
                "duration_s": metadata["duration_s"],
                "cut_safety": cuts,
                "face_containment": faces,
                "overlay_checks": overlay_checks,
                "caption_raster": raster,
                "loudness": loudness,
            }
            result["cut_safety"] = cuts
            result["face_containment"] = faces
            result["cut_inside_word_count"] = len(cuts["violations"])
            result["sampled_face_outside_frame_count"] = len(faces["violations"])
            validations.append(validation)
            args.output.write_text(json.dumps({"variants": validations}, indent=2))
            print(
                json.dumps(
                    {
                        "clip": clip["id"],
                        "variant": variant,
                        "word_cut_violations": len(cuts["violations"]),
                        "face_violations": len(faces["violations"]),
                        "raster": raster,
                    }
                ),
                flush=True,
            )
            if cuts["violations"] or (variant == "pack" and faces["violations"]):
                raise ValueError("word_or_face_safety_failed")
            if any(not c["inside"] for c in overlay_checks) or (
                raster and raster["violating_frames"]
            ):
                raise ValueError("safe_zone_failed")
    args.results.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    if len(validations) != 12:
        raise ValueError("twelve_variants_required")


if __name__ == "__main__":
    main()
