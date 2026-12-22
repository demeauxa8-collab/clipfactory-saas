"""Read-only verification of the private corpus, costs and cached alignments."""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from decimal import Decimal
from pathlib import Path

from metrics import normalize_tokens, timing_metrics

from bench import (
    HARD_LIMIT_USD,
    Settings,
    _alignment_plan,
    _hash,
    _read,
    _slug,
    _timed_units,
    _validate_alignment,
    _write,
)


def verify(plan: dict, settings: Settings) -> dict:
    """Fail on changed audio, settings, missing cells, mismatched costs or pending calls."""
    sources = _read(settings.output / "manifest.json")
    calls = _read(settings.output / "cost_ledger.json")["calls"]
    if any(c["state"] not in {"settled", "rejected_held"} for c in calls):
        raise ValueError("unresolved charge in ledger")
    amounts = [
        Decimal(c["cost_usd"] if c["state"] == "settled" else c["reserved_usd"]) for c in calls
    ]
    if any(not x.is_finite() or x < 0 for x in amounts):
        raise ValueError("invalid ledger amount")
    total = sum(amounts, Decimal(0))
    if total > min(settings.budget_usd, HARD_LIMIT_USD):
        raise ValueError("budget ceiling exceeded")
    successful = [c for c in calls if c["state"] == "settled" and c["http_status"] == 200]
    pairs = Counter((c["source"], c["model"]) for c in successful)
    expected = {(s["id"], m) for s in sources for m in plan["models"]}
    if set(pairs) != expected or any(n != 1 for n in pairs.values()):
        raise ValueError("ledger must contain exactly one successful call per source/model")
    diagnostics = []
    for source in sources:
        audio = Path(source["audio"])
        if _hash(audio) != source["audio_sha256"]:
            raise ValueError("audio hash differs from manifest")
        probe = subprocess.run(
            [
                settings.ffprobe_bin,
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=codec_name,channels,sample_rate:format=duration",
                "-of",
                "json",
                str(audio),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        metadata = json.loads(probe.stdout)
        stream = metadata["streams"][0]
        if (
            stream["codec_name"] != "mp3"
            or stream["channels"] != 1
            or int(stream["sample_rate"]) != 16000
            or abs(float(metadata["format"]["duration"]) - source["duration"]) > 0.1
        ):
            raise ValueError("audio does not match mono 16kHz MP3 manifest")
        for model in plan["models"]:
            relative = Path(source["id"]) / (_slug(model) + ".json")
            raw = _read(settings.output / "raw" / relative)
            if (
                raw["http_status"] != 200
                or raw["model"] != model
                or raw["language_requested"] != source["language"]
            ):
                raise ValueError("raw response does not match source/model/language")
            call = next(c for c in successful if (c["source"], c["model"]) == (source["id"], model))
            if Decimal(str(raw["payload"]["usage"]["cost"])) != Decimal(call["cost_usd"]):
                raise ValueError("API cost differs from ledger")
            chunks, chunk_metadata = _alignment_plan(raw["payload"], source["duration"], settings)
            cached = _read(settings.output / "aligned" / relative)
            aligned = _validate_alignment(cached, raw["payload"], chunks, settings)
            native, granularity = _timed_units(raw["payload"])
            diagnostics.append(
                {
                    "source": source["id"],
                    "engine": model,
                    "native_granularity": granularity,
                    "native_clock": timing_metrics(native, source["duration"]),
                    "aligned_clock": timing_metrics(aligned, source["duration"]),
                    "alignment_preserves_input_normalized_text": (
                        normalize_tokens(" ".join(w.text for w in aligned))
                        == normalize_tokens(" ".join(c["text"] for c in chunks))
                    ),
                    "chunk_strategy": cached.get(
                        "chunk_strategy", chunk_metadata["chunk_strategy"]
                    ),
                    "chunk_metadata_reconstructed": "chunk_strategy" not in cached,
                    "revision": cached["revision"],
                    "device": cached["device"],
                }
            )
    return {
        "sources": len(sources),
        "transcriptions": len(expected),
        "alignments": len(diagnostics),
        "accounted_ceiling_usd": str(total),
        "diagnostics": diagnostics,
        "status": "verified",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    args = parser.parse_args()
    plan = _read(args.plan)
    config = dict(plan["settings"])
    config["output"] = Path(config["output"]).resolve()
    for field in ("budget_usd", "reserve_multiplier"):
        if field in config:
            config[field] = Decimal(str(config[field]))
    settings = Settings(**config)
    result = verify(plan, settings)
    _write(settings.output / "verification.json", result)
    print(json.dumps({k: v for k, v in result.items() if k != "diagnostics"}))


if __name__ == "__main__":
    main()
