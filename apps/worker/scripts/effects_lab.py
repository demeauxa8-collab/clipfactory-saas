#!/usr/bin/env python3
"""Render six frozen word-ID selections in two arms, offline and without credentials.

Input: JSON list of {id, source, transcript, hook_text, selections:[{first_word,
last_word, payoff_word_ids, framing, center_x}]}. Timing is always read from ASR.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import statistics
import time
from dataclasses import asdict, replace
from pathlib import Path

from app.models import Transcript, TranscriptSentence, TranscriptWord
from app.pipeline.effects.brand import make_brand_logo
from app.pipeline.effects.faces import FaceBox, FaceSampler, LocalFaceDetector
from app.pipeline.effects.overlays import make_hook_pill
from app.pipeline.effects.punch import PayoffWindow, plan_punches
from app.pipeline.effects.qc import measure_face_containment, measure_word_boundaries
from app.pipeline.effects.render import compile_lab_edit, probe_source, render_lab_variant
from app.pipeline.effects.review import write_blind_review
from app.pipeline.effects.settings import EffectsSettings
from app.pipeline.effects.timing import WordSelection, plan_timing


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _project(box: FaceBox, center: float, aspect: float) -> FaceBox | None:
    crop_fraction = min(1, (9 / 16) / aspect)
    left = max(0, min(1 - crop_fraction, center - crop_fraction / 2))
    x = (box.x - left) / crop_fraction
    w = box.width / crop_fraction
    if x < 0 or x + w > 1:
        return None
    return FaceBox(x, box.y, w, box.height, box.confidence)


def run_lab(
    manifest: list[dict],
    settings: EffectsSettings,
    output: Path,
    artifacts: Path,
    logo: Path | None,
    seed: int,
) -> dict:
    if len(manifest) != 6 or len({m["id"] for m in manifest}) != 6:
        raise ValueError("six_distinct_clips_required")
    if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", m["id"]) for m in manifest):
        raise ValueError("unsafe_clip_id")
    if output.resolve() == artifacts.resolve() or output.resolve() in artifacts.resolve().parents:
        raise ValueError("technical_artifacts_must_be_outside_blind_review")
    # No credentials or production Settings object is constructed anywhere.
    primary = LocalFaceDetector(settings.detector, settings)
    fallback = LocalFaceDetector(settings.fallback, settings) if settings.fallback else None
    sampler = FaceSampler(primary, fallback, settings)
    output.mkdir(parents=True, exist_ok=True)
    artifacts.mkdir(parents=True, exist_ok=True)
    if list(output.glob("*.mp4")):
        raise ValueError("output_directory_must_be_empty")
    rng = random.Random(seed)
    mapping = []
    results = []
    started = time.perf_counter()
    for row in manifest:
        source = Path(row["source"])
        transcript_path = Path(row["transcript"])
        data = json.loads(transcript_path.read_text())
        transcript = Transcript(
            data["text"],
            [TranscriptWord(**w) for w in data["words"]],
            language=data.get("language"),
            sentences=[TranscriptSentence(**s) for s in data.get("sentences", [])],
        )
        selections = tuple(
            WordSelection(**dict(s, payoff_word_ids=tuple(s.get("payoff_word_ids", ()))))
            for s in row["selections"]
        )
        metadata = probe_source(source, settings)
        aspect = metadata["width"] / metadata["height"]
        detected = []
        pack_selections = []
        frames = []
        detect_started = time.perf_counter()
        for selection in selections:
            samples = sampler.sample_segment(
                str(source),
                transcript.words[selection.first_word].start,
                transcript.words[selection.last_word].end,
            )
            detected.append(samples)
            single = [sample.boxes[0] for sample in samples if len(sample.boxes) == 1]
            center = (
                statistics.median(b.center[0] for b in single) if single else selection.center_x
            )
            if (
                selection.framing == "locked_face"
                and single
                and not any(len(s.boxes) > 1 for s in samples)
                and all(_project(b, center, aspect) is not None for b in single)
            ):
                pack_selections.append(replace(selection, center_x=center))
            else:
                pack_selections.append(replace(selection, framing="fit_blur"))
            frames.append([asdict(s) for s in samples])
        detection_seconds = time.perf_counter() - detect_started
        record = {
            "id": row["id"],
            "source": str(source),
            "source_sha256": _hash(source),
            "transcript_sha256": _hash(transcript_path),
            "selections": [asdict(s) for s in selections],
            "source_dimensions": [metadata["width"], metadata["height"]],
            "face_analysis_seconds": detection_seconds,
            "face_samples": frames,
            "variants": {},
        }
        order = [False, True]
        rng.shuffle(order)
        pair = {}
        clip_dir = artifacts / row["id"]
        clip_dir.mkdir(exist_ok=True)
        for pack in order:
            variant_started = time.perf_counter()
            active_selections = tuple(pack_selections) if pack else selections
            timing = plan_timing(transcript, active_selections, settings, tighten=pack)
            edl = compile_lab_edit(
                timing, active_selections, transcript, metadata["duration_s"], settings
            )
            duration = edl.duration_frames / edl.fps
            windows = []
            if pack:
                # A word-ID payoff can span micro-cuts. Each shot remains its own window.
                for shot in edl.shots:
                    selected = next(
                        s
                        for s in active_selections
                        if s.first_word <= shot.from_word_id <= s.last_word
                    )
                    occurrences = [
                        o for o in shot.word_occurrences if o.word_id in selected.payoff_word_ids
                    ]
                    if not occurrences or selected.framing != "locked_face":
                        continue
                    index = active_selections.index(selected)
                    anchor_time = transcript.words[occurrences[0].word_id].start
                    nearest = min(detected[index], key=lambda s: abs(s.source_time_s - anchor_time))
                    if len(nearest.boxes) != 1:
                        continue
                    face = _project(nearest.boxes[0], selected.center_x, aspect)
                    if face is None:
                        continue
                    # Check all sampled faces in this payoff interval at maximum scale.
                    cx, cy = face.center
                    z = settings.punch_scale
                    left, top = cx * (1 - 1 / z), cy * (1 - 1 / z)
                    valid = True
                    for sample in detected[index]:
                        if (
                            not shot.source_in_ms / 1000
                            <= sample.source_time_s
                            <= shot.source_out_ms / 1000
                        ):
                            continue
                        for box in sample.boxes:
                            projected = _project(box, selected.center_x, aspect)
                            if (
                                projected is None
                                or projected.x < left
                                or projected.y < top
                                or projected.x + projected.width > left + 1 / z
                                or projected.y + projected.height > top + 1 / z
                            ):
                                valid = False
                    if valid:
                        windows.append(
                            PayoffWindow(
                                occurrences[0].timeline_in_ms / 1000,
                                occurrences[-1].timeline_out_ms / 1000,
                                face,
                            )
                        )
            punches = plan_punches(tuple(windows), duration, settings) if pack else ()
            overlays = []
            if pack:
                hook = make_hook_pill(
                    row.get("hook_text", ""),
                    " ".join(w.text for w in timing.words[:8]),
                    duration,
                    clip_dir / "hook.png",
                    settings,
                )
                if hook:
                    overlays.append(hook)
                if logo:
                    overlays.append(
                        make_brand_logo(logo, clip_dir / "logo.png", duration, settings)
                    )
            name = f"{rng.getrandbits(64):016x}.mp4"
            result = render_lab_variant(
                source=source,
                transcript=transcript,
                edl=edl,
                output=output / name,
                settings=settings,
                pack=pack,
                punches=punches,
                overlays=tuple(overlays),
                hook_text=row.get("hook_text", ""),
            )
            cut_check = measure_word_boundaries(result["edl"], data["words"])
            face_check = measure_face_containment(
                result["edl"], [asdict(s) for s in selections], frames, aspect, result["punches"]
            )
            if cut_check["violations"] or (pack and face_check["violations"]):
                raise ValueError("measured_word_or_face_safety_failed")
            result.update(
                {
                    "file": name,
                    "sha256": _hash(output / name),
                    "removals": [asdict(r) for r in timing.removals],
                    "warnings": timing.warnings,
                    "cut_inside_word_count": len(cut_check["violations"]),
                    "cut_safety": cut_check,
                    "face_containment": face_check,
                    "sampled_face_outside_frame_count": len(face_check["violations"]),
                    "preparation_and_render_seconds": time.perf_counter() - variant_started,
                }
            )
            result["effect_counts"]["silence_cuts"] = sum(
                r.reason == "silence" for r in timing.removals
            )
            result["effect_counts"]["filler_cuts"] = sum(
                r.reason == "filler" for r in timing.removals
            )
            side = "pack" if pack else "baseline"
            pair[side] = name
            record["variants"][side] = result
            print(
                json.dumps(
                    {
                        "clip": row["id"],
                        "variant": side,
                        "seconds": result["render_seconds"],
                        "effects": result["effect_counts"],
                    }
                ),
                flush=True,
            )
            # Keep review folder blind: move technical sidecars outside it immediately.
            for ext in (".ass", ".filter.txt"):
                (output / name).with_suffix(ext).replace(clip_dir / (side + ext))
            (clip_dir / (side + ".json")).write_text(
                json.dumps(result, ensure_ascii=False, indent=2)
            )
        mapping.append({"clip": row["id"], **pair})
        results.append(record)
        (artifacts / "results-partial.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2)
        )
    rng.shuffle(mapping)
    pairs = []
    for index, item in enumerate(mapping, 1):
        sides = ["baseline", "pack"]
        rng.shuffle(sides)
        pair_id = f"{index:02}"
        pairs.append({"id": pair_id, "A": item[sides[0]], "B": item[sides[1]]})
        item.update({"pair_id": pair_id, "A_variant": sides[0], "B_variant": sides[1]})
    study = hashlib.sha256(json.dumps(pairs, sort_keys=True).encode()).hexdigest()[:12]
    write_blind_review(pairs, output, study)
    report = {
        "study": study,
        "seed": seed,
        "settings": settings.model_dump(mode="json"),
        "elapsed_seconds": time.perf_counter() - started,
        "clips": results,
        "blind_mapping": mapping,
    }
    (artifacts / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--logo", type=Path)
    parser.add_argument("--seed", type=int, default=221226)
    args = parser.parse_args()
    run_lab(
        json.loads(args.manifest.read_text()),
        EffectsSettings.model_validate_json(args.settings.read_text()),
        args.output,
        args.artifacts,
        args.logo,
        args.seed,
    )


if __name__ == "__main__":
    main()
