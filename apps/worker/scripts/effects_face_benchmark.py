#!/usr/bin/env python3
"""Measure local face detectors on a manually frozen annotation JSON (no network)."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from dataclasses import asdict
from pathlib import Path

from PIL import Image

from app.pipeline.effects.faces import DetectorUnavailable, FaceBox, LocalFaceDetector, box_iou
from app.pipeline.effects.settings import EffectsSettings


def benchmark(annotations: dict, settings: EffectsSettings, repeats: int = 5) -> dict:
    import numpy as np

    if repeats < 1 or not annotations.get("images"):
        raise ValueError("images_and_positive_repeats_required")
    report = {"annotation_policy": annotations.get("policy"), "repeats": repeats, "detectors": {}}
    for name in ("yunet", "mediapipe", "vision"):
        begun = time.perf_counter()
        try:
            detector = LocalFaceDetector(name, settings)
            timings, images = [], []
            tp = fp = fn = 0
            ious = []
            for item in annotations["images"]:
                rgb = np.asarray(Image.open(item["image"]).convert("RGB"))
                detector.detect(rgb)  # warm up each input outside timed repeats
                for _ in range(repeats):
                    started = time.perf_counter()
                    boxes = detector.detect(rgb)
                    timings.append((time.perf_counter() - started) * 1000)
                boxes = tuple(
                    b
                    for b in boxes
                    if b.width * 640 >= 24 and b.height * rgb.shape[0] * 640 / rgb.shape[1] >= 24
                )
                truth = [FaceBox(**b) for b in item["boxes"]]
                pairs = sorted(
                    (
                        (box_iou(a, b), i, j)
                        for i, a in enumerate(truth)
                        for j, b in enumerate(boxes)
                    ),
                    reverse=True,
                )
                matched_truth, matched_boxes = set(), set()
                for iou, i, j in pairs:
                    if iou >= 0.5 and i not in matched_truth and j not in matched_boxes:
                        matched_truth.add(i)
                        matched_boxes.add(j)
                        ious.append(iou)
                tp += len(matched_truth)
                fn += len(truth) - len(matched_truth)
                fp += len(boxes) - len(matched_boxes)
                images.append(
                    {
                        "id": item["id"],
                        "boxes": [asdict(b) for b in boxes],
                        "tp": len(matched_truth),
                        "fn": len(truth) - len(matched_truth),
                        "fp": len(boxes) - len(matched_boxes),
                    }
                )
            report["detectors"][name] = {
                "tp": tp,
                "fp": fp,
                "fn": fn,
                "precision": tp / max(1, tp + fp),
                "recall": tp / max(1, tp + fn),
                "mean_iou": statistics.mean(ious) if ious else 0,
                "median_ms": statistics.median(timings),
                "p95_ms": sorted(timings)[int(0.95 * (len(timings) - 1))],
                "images": images,
                "total_seconds": time.perf_counter() - begun,
            }
        except DetectorUnavailable as exc:
            report["detectors"][name] = {"unavailable": str(exc)}
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = benchmark(
        json.loads(args.annotations.read_text()),
        EffectsSettings.model_validate_json(args.settings.read_text()),
    )
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(
        json.dumps(
            {
                k: {p: v for p, v in d.items() if p != "images"}
                for k, d in result["detectors"].items()
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
