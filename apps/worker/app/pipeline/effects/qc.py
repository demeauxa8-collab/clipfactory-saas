"""Independent numeric checks against saved ASR clocks and sampled face boxes."""

from __future__ import annotations


def measure_word_boundaries(edl: dict, words: list[dict], tolerance_s: float = 0.0005) -> dict:
    if tolerance_s < 0:
        raise ValueError("negative_tolerance")
    violations = []
    max_penetration = 0.0
    count = 0
    for shot in edl["shots"]:
        for edge in ("source_in_ms", "source_out_ms"):
            boundary = shot[edge] / 1000
            count += 1
            for i, word in enumerate(words):
                penetration = min(boundary - word["start"], word["end"] - boundary)
                max_penetration = max(max_penetration, penetration)
                if penetration > tolerance_s:
                    violations.append(
                        {
                            "shot": shot["shot_id"],
                            "edge": edge,
                            "word_id": i,
                            "penetration_s": penetration,
                        }
                    )
    return {
        "checked_edges": count,
        "tolerance_s": tolerance_s,
        "violations": violations,
        "max_quantization_penetration_s": max_penetration,
    }


def measure_face_containment(
    edl: dict,
    selections: list[dict],
    samples: list[list[dict]],
    source_aspect: float,
    punches: list[dict],
) -> dict:
    if source_aspect <= 0:
        raise ValueError("invalid_aspect")
    checked = 0
    violations = []
    missing = 0
    for shot in edl["shots"]:
        segment = next(
            i
            for i, s in enumerate(selections)
            if s["first_word"] <= shot["from_word_id"] <= s["last_word"]
        )
        framing = shot["framing"]
        for sample in samples[segment]:
            timestamp = sample["source_time_s"]
            if not shot["source_in_ms"] / 1000 <= timestamp <= shot["source_out_ms"] / 1000:
                continue
            missing += not sample["boxes"]
            timeline = shot["timeline_in_ms"] / 1000 + timestamp - shot["source_in_ms"] / 1000
            for box in sample["boxes"]:
                x, y, w, h = (box[key] for key in ("x", "y", "width", "height"))
                if framing["mode"] == "locked_face":
                    fraction = min(1, (9 / 16) / source_aspect)
                    left = max(0, min(1 - fraction, framing["center_x"] - fraction / 2))
                    x = (x - left) / fraction
                    w /= fraction
                else:
                    fw = min(1, source_aspect / (9 / 16))
                    fh = min(1, (9 / 16) / source_aspect)
                    x = (1 - fw) / 2 + x * fw
                    y = (1 - fh) / 2 + y * fh
                    w *= fw
                    h *= fh
                for punch in punches:
                    if punch["start_s"] <= timeline <= punch["end_s"]:
                        # Maximum zoom is a conservative envelope for both ramps.
                        z = punch["scale"]
                        anchor = punch["face"]
                        cx = anchor["x"] + anchor["width"] / 2
                        cy = anchor["y"] + anchor["height"] / 2
                        x = z * x - (z - 1) * cx
                        y = z * y - (z - 1) * cy
                        w *= z
                        h *= z
                checked += 1
                if min(x, y) < -1e-6 or max(x + w, y + h) > 1.000001:
                    violations.append(
                        {
                            "shot": shot["shot_id"],
                            "source_time_s": timestamp,
                            "bounds": [x, y, x + w, y + h],
                        }
                    )
    return {
        "checked_face_boxes": checked,
        "samples_without_face": missing,
        "violations": violations,
    }
