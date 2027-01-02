"""Aggregate a completed bench without publishing audio, transcripts or paths."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean

from metrics import onset_summary


def summarize(results: list[dict], ledger: dict) -> dict:
    if not results:
        raise ValueError("no measurements to summarize")
    groups = defaultdict(list)
    for row in results:
        groups[(row["engine"], row["variant"])].append(row)
    summaries = []
    for (engine, variant), rows in sorted(groups.items()):
        words = sum(r["words"] for r in rows)
        gaps = sum(r["gaps"] for r in rows)
        nulls = sum(r["zero_duration_words"] for r in rows)
        zeros = sum(r["zero_gaps"] for r in rows)
        duration = sum(r["duration"] for r in rows)
        error_counts = [r["wer_majority_draft"] for r in rows]
        reference_words = sum(w["reference_words"] for w in error_counts)
        hypothesis_words = sum(w["hypothesis_words"] for w in error_counts)
        errors = sum(w["edits"] for w in error_counts)
        onsets = [e["error_seconds"] for r in rows for e in r["onset_errors"]]
        summaries.append(
            {
                "engine": engine,
                "variant": variant,
                "excerpts": len(rows),
                "audio_minutes": duration / 60,
                "words": words,
                "zero_gaps": zeros,
                "gaps": gaps,
                "zero_gap_fraction": zeros / gaps if gaps else None,
                "zero_duration_words": nulls,
                "zero_duration_fraction": nulls / words if words else None,
                "sentence_marks": sum(r["sentence_marks_in_text"] for r in rows),
                "sentence_marks_per_minute": sum(r["sentence_marks_in_text"] for r in rows)
                * 60
                / duration,
                "punctuated_word_tokens": sum(r.get("punctuated_word_tokens", 0) for r in rows),
                "punctuated_word_fraction": (
                    sum(r.get("punctuated_word_tokens", 0) for r in rows) / words if words else None
                ),
                "out_of_audio_words": sum(r.get("out_of_audio_words", 0) for r in rows),
                "overlapping_gaps": sum(r.get("overlapping_gaps", 0) for r in rows),
                "out_of_order_starts": sum(r.get("out_of_order_starts", 0) for r in rows),
                "alignment_text_changed_excerpts": sum(
                    bool(r.get("alignment_changes_normalized_text")) for r in rows
                ),
                "joined_french_elision_word_tokens": sum(
                    r["joined_french_elision_word_tokens"] or 0 for r in rows
                ),
                "possible_split_french_elisions": sum(
                    r["possible_split_french_elisions"] or 0 for r in rows
                ),
                "pseudo_wer_against_majority_draft": (
                    errors / reference_words if reference_words else None
                ),
                "reference_words": reference_words,
                "hypothesis_words": hypothesis_words,
                "word_errors_against_majority_draft": errors,
                "wer_human_reviewed": (
                    None
                    if not all(r["wer_reviewed"] is not None for r in rows)
                    else (
                        sum(r["wer_reviewed"]["edits"] for r in rows)
                        / sum(r["wer_reviewed"]["reference_words"] for r in rows)
                    )
                ),
                "onsets": onset_summary(onsets),
                "sampled_words": sum(r["onset_sampled"] for r in rows),
                "api_cost_usd_per_minute": sum(r["api_cost_usd"] for r in rows) * 60 / duration,
                "mean_total_latency_seconds": mean(r["latency_seconds"] for r in rows),
                "mean_alignment_seconds": (
                    mean(r["alignment_seconds"] for r in rows)
                    if all(r["alignment_seconds"] is not None for r in rows)
                    else None
                ),
            }
        )
    paired = []
    for engine in sorted({r["engine"] for r in results}):
        variants = {}
        for variant in ("native", "qwen"):
            variants[variant] = {
                (r["source"], e["word_index"]): e["error_seconds"]
                for r in results
                if r["engine"] == engine and r["variant"] == variant
                for e in r["onset_errors"]
            }
        common = variants["native"].keys() & variants["qwen"].keys()
        paired.append(
            {
                "engine": engine,
                "common_words": len(common),
                "native": onset_summary([variants["native"][k] for k in sorted(common)]),
                "qwen": onset_summary([variants["qwen"][k] for k in sorted(common)]),
            }
        )
    calls = ledger["calls"]
    settled = sum((Decimal(c["cost_usd"]) for c in calls if c["state"] == "settled"), Decimal(0))
    held = sum(
        (Decimal(c["reserved_usd"]) for c in calls if c["state"] == "rejected_held"), Decimal(0)
    )
    pending = [c for c in calls if c["state"] not in {"settled", "rejected_held"}]
    uncertain = sum(
        (max(Decimal(c["reserved_usd"]), Decimal(c.get("cost_usd") or 0)) for c in pending),
        Decimal(0),
    )
    return {
        "groups": summaries,
        "paired_onsets": paired,
        "cost_usd_reported": str(settled),
        "cost_usd_validation_reserve_held": str(held),
        "cost_usd_uncertain_reserve_held": str(uncertain),
        "accounted_ceiling_usd": str(settled + held + uncertain),
        "settled_calls": sum(c["state"] == "settled" for c in calls),
        "held_rejections": sum(c["state"] == "rejected_held" for c in calls),
        "pending_calls": len(pending),
        "human_reference_status": (
            "complete" if all(r["wer_reviewed"] for r in results) else "pending"
        ),
        "energy_metric_status": "energy_proxy_not_phonetic_ground_truth",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    data = summarize(
        json.loads((args.output / "results.json").read_text()),
        json.loads((args.output / "cost_ledger.json").read_text()),
    )
    args.destination.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    main()
