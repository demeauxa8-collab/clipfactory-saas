"""Isolated ASR preflight bench; never imports or starts the production worker."""

from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import json
import math
import os
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

import httpx
from metrics import (
    Word,
    consensus_energy_onset,
    edge_diagnostics,
    lexical_metrics,
    majority_reference,
    matched_word_indices,
    normalize_tokens,
    onset_summary,
    parse_words,
    sample_words,
    timing_metrics,
    wer_counts,
    word_dicts,
)

API = "https://openrouter.ai/api/v1"
HARD_LIMIT_USD = Decimal("1.00")


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    temp.replace(path)


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Settings:
    output: Path
    budget_usd: Decimal = HARD_LIMIT_USD
    reserve_multiplier: Decimal = Decimal("4")
    timeout_seconds: float = 240
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    aligner_model: str = "Qwen/Qwen3-ForcedAligner-0.6B"
    aligner_revision: str = "c7cbfc2048c462b0d63a45797104fc9db3ad62b7"
    aligner_device: str = "cpu"
    aligner_dtype: str = "float32"
    aligner_threads: int = 4
    aligner_chunk_seconds: float = 24
    aligner_margin_seconds: float = 0.6
    onset_radius_seconds: float = 0.4
    onset_frame_ms: float = 5
    sample_seed: int = 20261221
    sample_size: int = 200
    onset_min_engines: int = 2
    onset_max_anchor_spread_seconds: float = 0.4
    reference_seconds: float = 120
    edge_seconds: float = 10
    edge_silence_db: float = -50

    def __post_init__(self):
        if not self.budget_usd.is_finite() or not Decimal("0") < self.budget_usd <= HARD_LIMIT_USD:
            raise ValueError("budget must be >0 and <= $1.00")
        if not self.reserve_multiplier.is_finite() or self.reserve_multiplier < 1:
            raise ValueError("reservation multiplier must be >=1")
        if not 0 < self.aligner_chunk_seconds <= 240:
            raise ValueError("aligner chunks must be within (0, 240] seconds")
        if not 0 <= self.aligner_margin_seconds <= 10:
            raise ValueError("invalid aligner margin")
        if self.aligner_dtype not in {"float32", "float16", "bfloat16"}:
            raise ValueError("unsupported dtype")
        if self.aligner_device not in {"cpu", "mps"}:
            raise ValueError("only local cpu or mps alignment is supported")
        if (
            not all(
                math.isfinite(x) and x > 0
                for x in (
                    self.timeout_seconds,
                    self.onset_radius_seconds,
                    self.onset_frame_ms,
                    self.reference_seconds,
                    self.edge_seconds,
                    self.onset_max_anchor_spread_seconds,
                )
            )
            or not isinstance(self.sample_size, int)
            or self.sample_size <= 0
            or not isinstance(self.onset_min_engines, int)
            or self.onset_min_engines < 2
            or not math.isfinite(self.edge_silence_db)
            or self.edge_silence_db >= 0
            or not isinstance(self.aligner_threads, int)
            or self.aligner_threads < 1
        ):
            raise ValueError("positive finite time settings and sample size required")


class Budget:
    """Durable, locked reservations; uncertain inference charges freeze dispatch.

    A reservation is written *before* dispatch. Crashes, timeouts, missing usage
    and uncertain HTTP errors stay pending. No retries or remote reconciliation
    that could accidentally replay an inference request.
    """

    def __init__(self, path: Path, limit: Decimal):
        if not limit.is_finite() or not 0 < limit <= HARD_LIMIT_USD:
            raise ValueError("invalid budget")
        self.path, self.limit = path, limit

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = _read(self.path) if self.path.exists() else {"calls": []}
            try:
                yield data
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def reserve(self, identity: str, bound: Decimal, metadata: dict) -> int:
        if not bound.is_finite() or bound <= 0:
            raise ValueError("invalid cost bound")
        with self._locked() as data:
            calls = data["calls"]
            if any(c["state"] not in {"settled", "rejected_held"} for c in calls):
                raise RuntimeError("unknown charge: reconcile ledger before another API call")
            if any(
                c["identity"] == identity
                or (
                    c["state"] == "settled"
                    and metadata.get("model")
                    and c.get("model") == metadata["model"]
                    and c["identity"].split(":", 1)[0] == identity.split(":", 1)[0]
                )
                for c in calls
            ):
                raise RuntimeError("already dispatched: refusing duplicate inference")
            spent = sum(
                (
                    Decimal(c["reserved_usd"] if c["state"] == "rejected_held" else c["cost_usd"])
                    for c in calls
                ),
                Decimal(0),
            )
            if spent + bound > self.limit:
                raise RuntimeError("strict budget: insufficient unreserved funds")
            calls.append(
                {
                    "identity": identity,
                    "state": "pending",
                    "reserved_usd": str(bound),
                    "cost_usd": None,
                    "started_at": datetime.now(UTC).isoformat(),
                    **metadata,
                }
            )
            _write(self.path, data)
            return len(calls) - 1

    def settle(self, index: int, cost, metadata: dict) -> None:
        actual = Decimal(str(cost))
        if not actual.is_finite() or actual < 0:
            raise ValueError("invalid API cost")
        with self._locked() as data:
            call = data["calls"][index]
            if call["state"] != "pending":
                raise RuntimeError("call already settled")
            call.update(metadata, cost_usd=str(actual), state="settled")
            _write(self.path, data)
            if actual > Decimal(call["reserved_usd"]):
                call["state"] = "cost_exceeded_reservation"
                _write(self.path, data)
                raise RuntimeError("API price exceeded reserved bound; all calls stopped")

    def hold_rejection(self, index: int, response: dict) -> None:
        """Keep the *entire* reservation for an explicit parameter rejection.

        This never asserts that an unmetered request cost zero. Other failures
        remain pending and block all dispatch. The raw evidence must be saved.
        """
        error = response.get("payload", {}).get("error", {})
        if (
            response.get("http_status") != 400
            or response.get("generation_id")
            or error.get("code") != 400
            or "does not support word-level timestamps" not in error.get("message", "")
        ):
            raise ValueError("only explicit word timestamp validation rejections may be held")
        with self._locked() as data:
            call = data["calls"][index]
            if call["state"] != "pending":
                raise RuntimeError("call is not pending")
            call.update(
                state="rejected_held",
                http_status=400,
                reason="word_timestamp_parameter_rejected_no_usage",
            )
            _write(self.path, data)


def _slug(model: str) -> str:
    return model.replace("/", "--").replace(":", "-")


def _duration(path: Path, settings: Settings) -> float:
    result = subprocess.run(
        [
            settings.ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    value = float(json.loads(result.stdout)["format"]["duration"])
    if not math.isfinite(value) or value <= 0:
        raise ValueError("invalid media duration")
    return value


def _audio(path: Path, settings: Settings):
    import numpy as np

    result = subprocess.run(
        [
            settings.ffmpeg_bin,
            "-v",
            "error",
            "-i",
            str(path),
            "-f",
            "f32le",
            "-ac",
            "1",
            "-ar",
            "16000",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
    )
    return np.frombuffer(result.stdout, dtype="<f4").copy(), 16000


def _prepare(plan: dict, settings: Settings) -> None:
    if not 3 <= len(plan["sources"]) <= 5:
        raise ValueError("corpus must contain three to five excerpts")
    ids = [source["id"] for source in plan["sources"]]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate source id")
    for source in plan["sources"]:
        if source["language"] not in {"fr", "en"}:
            raise ValueError("this bench supports French and English sources")
    manifest = []
    for source in plan["sources"]:
        if not source["id"].replace("_", "").isalnum():
            raise ValueError("source id must be alphanumeric")
        original = Path(source["path"]).expanduser().resolve()
        if source["start"] < 0 or not 300 <= source["seconds"] <= 600:
            raise ValueError("excerpts must be 5 to 10 minutes with nonnegative start")
        audio = settings.output / "audio" / (source["id"] + ".mp3")
        audio.parent.mkdir(parents=True, exist_ok=True)
        if audio.exists():
            raise FileExistsError(f"refusing to overwrite {audio}")
        subprocess.run(
            [
                settings.ffmpeg_bin,
                "-v",
                "error",
                "-nostdin",
                "-n",
                "-ss",
                str(source["start"]),
                "-i",
                str(original),
                "-t",
                str(source["seconds"]),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "64k",
                str(audio),
            ],
            check=True,
        )
        duration = _duration(audio, settings)
        if abs(duration - source["seconds"]) > 0.2:
            raise ValueError("excerpt shorter than requested")
        manifest.append(
            {
                **source,
                "audio": str(audio.resolve()),
                "duration": duration,
                "audio_sha256": _hash(audio),
            }
        )
    _write(settings.output / "manifest.json", manifest)


def _catalog(plan: dict, settings: Settings) -> None:
    target = settings.output / "catalog"
    with httpx.Client(timeout=40, follow_redirects=False) as client:
        response = client.get(API + "/models", params={"output_modalities": "transcription"})
        response.raise_for_status()
        _write(target / "models.json", response.json())
        for model in plan["models"]:
            response = client.get(API + "/audio/transcriptions/models/" + model)
            response.raise_for_status()
            _write(target / (_slug(model) + ".json"), response.json())
    _write(target / "retrieved_at.json", {"utc": datetime.now(UTC).isoformat()})


def _model_rate(model: str, settings: Settings, granularities=("word", "segment")) -> Decimal:
    retrieved = datetime.fromisoformat(_read(settings.output / "catalog/retrieved_at.json")["utc"])
    if retrieved.tzinfo is None or retrieved.astimezone(UTC).date() != datetime.now(UTC).date():
        raise ValueError("refresh the catalogue on the UTC day of transcription")
    catalog = _read(settings.output / "catalog/models.json")
    entry = next(m for m in catalog["data"] if m["id"] == model)
    caps = _read(settings.output / "catalog" / (_slug(model) + ".json"))
    params = caps["output_modalities"][0]["supported_parameters"]
    if not set(granularities).issubset(params["timestamp_granularities"]["items"]["values"]):
        raise ValueError("model does not advertise requested timestamps")
    if "verbose_json" not in params["response_format"]["values"]:
        raise ValueError("model does not advertise verbose_json")
    # This bench only admits duration-priced models. Their unit must be verified
    # in the saved catalogue/model documentation before adding them to the plan.
    rate = Decimal(entry["pricing"]["prompt"])
    if Decimal(entry["pricing"]["completion"]) != 0 or not rate.is_finite() or rate <= 0:
        raise ValueError("only verified positive per-second pricing is supported")
    return rate


def _transcribe(plan: dict, settings: Settings, max_calls: int | None = None) -> None:
    key = os.environ.get("OPENROUTER_API_KEY", "").strip().strip('"').strip("'")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is required")
    ledger = Budget(settings.output / "cost_ledger.json", settings.budget_usd)
    count = 0
    with httpx.Client(timeout=settings.timeout_seconds, follow_redirects=False) as client:
        for source in _read(settings.output / "manifest.json"):
            for model in plan["models"]:
                target = settings.output / "raw" / source["id"] / (_slug(model) + ".json")
                if target.exists():
                    continue
                if max_calls is not None and count >= max_calls:
                    return
                granularities = plan.get("request_granularities", {}).get(
                    model, ["word", "segment"]
                )
                rate = _model_rate(model, settings, granularities)
                audio = Path(source["audio"])
                if _hash(audio) != source["audio_sha256"]:
                    raise ValueError("audio changed since preparation")
                # Round duration up to a minute and reserve 4x the catalogue rate.
                bound = rate * Decimal(math.ceil(source["duration"] / 60) * 60)
                bound *= settings.reserve_multiplier
                identity = source["audio_sha256"] + ":" + model + ":" + ",".join(granularities)
                body = {
                    "model": model,
                    "input_audio": {
                        "data": base64.b64encode(audio.read_bytes()).decode(),
                        "format": "mp3",
                    },
                    "language": source["language"],
                    "response_format": "verbose_json",
                    "timestamp_granularities": granularities,
                }
                index = ledger.reserve(
                    identity,
                    bound,
                    {"source": source["id"], "model": model, "duration": source["duration"]},
                )
                start = time.monotonic()
                response = client.post(
                    API + "/audio/transcriptions",
                    json=body,
                    headers={"Authorization": "Bearer " + key},
                )
                elapsed = time.monotonic() - start
                # Save the response before parsing words or raising HTTP errors.
                try:
                    payload = response.json()
                except ValueError as exc:
                    _write(
                        target,
                        {
                            "http_status": response.status_code,
                            "response_text": response.text,
                            "latency_seconds": elapsed,
                            "model": model,
                        },
                    )
                    raise RuntimeError(
                        "API returned non-JSON: ledger pending, all calls stopped"
                    ) from exc
                _write(
                    target,
                    {
                        "payload": payload,
                        "latency_seconds": elapsed,
                        "http_status": response.status_code,
                        "generation_id": response.headers.get("x-generation-id"),
                        "language_requested": source["language"],
                        "model": model,
                    },
                )
                cost = payload.get("usage", {}).get("cost")
                if cost is None:
                    evidence = _read(target)
                    error = payload.get("error", {})
                    if (
                        response.status_code == 400
                        and not evidence["generation_id"]
                        and error.get("code") == 400
                        and "does not support word-level timestamps" in error.get("message", "")
                    ):
                        ledger.hold_rejection(index, evidence)
                        raise RuntimeError("word timestamp parameter rejected; reservation held")
                    raise RuntimeError("API omitted cost: ledger pending, all calls stopped")
                ledger.settle(
                    index, cost, {"latency_seconds": elapsed, "http_status": response.status_code}
                )
                response.raise_for_status()
                count += 1
                print(
                    json.dumps(
                        {
                            "source": source["id"],
                            "model": model,
                            "cost_usd": cost,
                            "latency_seconds": round(elapsed, 3),
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )


def _timed_units(payload: dict) -> tuple[list[Word], str]:
    if payload.get("words") or any(s.get("words") for s in payload.get("segments", [])):
        return parse_words(payload), "word"
    units = [
        Word(str(s["text"]).strip(), float(s["start"]), float(s["end"]))
        for s in payload.get("segments", [])
        if str(s.get("text", "")).strip()
    ]
    if not units:
        raise ValueError("no word or segment timestamps for chunking")
    return units, "segment"


def _align_chunks(words: list[Word], duration: float, settings: Settings) -> list[dict]:
    if not words:
        raise ValueError("cannot align empty transcript")
    if any(b.start < a.start for a, b in pairwise(words)):
        raise ValueError("out-of-order source words must be investigated before alignment")
    chunks, group = [], []
    for word in words:
        if group and word.end - group[0].start > settings.aligner_chunk_seconds:
            chunks.append(group)
            group = []
        group.append(word)
    if group:
        chunks.append(group)
    result = []
    for group in chunks:
        start = max(0, group[0].start - settings.aligner_margin_seconds)
        end = min(duration, group[-1].end + settings.aligner_margin_seconds)
        if not 0 < end - start <= 300:
            raise ValueError("invalid forced-alignment window")
        result.append(
            {
                "start": start,
                "end": end,
                "text": " ".join(w.text for w in group).replace("\u2019", "'"),
            }
        )
    return result


def _alignment_plan(payload: dict, duration: float, settings: Settings) -> tuple[list[dict], dict]:
    units, granularity = _timed_units(payload)
    outside = sum(w.start >= duration or w.end > duration + 0.05 for w in units)
    if outside:
        # A forced aligner can be tested on the full supplied text without
        # trusting invalid native timestamps. Preserve this failure in metadata;
        # never rescale the native timeline or silently trim/hide text.
        if duration > 300:
            raise ValueError("invalid native timestamps and audio exceeds aligner 300s limit")
        text = str(payload["text"]).strip().replace("\u2019", "'")
        if not text:
            raise ValueError("cannot align empty full text")
        return (
            [{"start": 0, "end": duration, "text": text}],
            {
                "chunk_input_granularity": granularity,
                "chunk_strategy": "full_audio_invalid_native_timestamps",
                "input_out_of_audio_units": outside,
            },
        )
    return (
        _align_chunks(units, duration, settings),
        {
            "chunk_input_granularity": granularity,
            "chunk_strategy": "native_coarse_windows",
            "input_out_of_audio_units": 0,
        },
    )


def _align(plan: dict, settings: Settings) -> None:
    import torch
    from huggingface_hub import snapshot_download
    from qwen_asr import Qwen3ForcedAligner

    torch.set_num_threads(settings.aligner_threads)
    started = time.monotonic()
    # Pass a pinned local snapshot to *both* model and processor. The upstream
    # wrapper otherwise forwards revision to the model but not the processor.
    snapshot = snapshot_download(
        settings.aligner_model, revision=settings.aligner_revision, token=False
    )
    model = Qwen3ForcedAligner.from_pretrained(
        snapshot,
        dtype=getattr(torch, settings.aligner_dtype),
        device_map=settings.aligner_device,
        attn_implementation="sdpa",
    )
    load_seconds = time.monotonic() - started
    for source in _read(settings.output / "manifest.json"):
        if _hash(Path(source["audio"])) != source["audio_sha256"]:
            raise ValueError("audio changed since preparation")
        samples, sr = _audio(Path(source["audio"]), settings)
        for engine in plan["models"]:
            target = settings.output / "aligned" / source["id"] / (_slug(engine) + ".json")
            raw = _read(settings.output / "raw" / source["id"] / (_slug(engine) + ".json"))
            chunks, chunk_metadata = _alignment_plan(raw["payload"], len(samples) / sr, settings)
            if target.exists():
                _validate_alignment(_read(target), raw["payload"], chunks, settings)
                continue
            start = time.monotonic()
            aligned = []
            for chunk in chunks:
                clip = samples[round(chunk["start"] * sr) : round(chunk["end"] * sr)]
                result = model.align(
                    audio=(clip, sr),
                    text=chunk["text"],
                    language={"fr": "French", "en": "English"}[source["language"]],
                )
                aligned.extend(
                    Word(
                        item.text, chunk["start"] + item.start_time, chunk["start"] + item.end_time
                    )
                    for item in result[0]
                )
            elapsed = time.monotonic() - start
            _write(
                target,
                {
                    "words": word_dicts(aligned),
                    "text": raw["payload"]["text"],
                    "chunks": chunks,
                    "latency_seconds": elapsed,
                    "model_load_seconds": load_seconds,
                    "model": settings.aligner_model,
                    "revision": settings.aligner_revision,
                    "device": settings.aligner_device,
                    "dtype": settings.aligner_dtype,
                    **chunk_metadata,
                },
            )
            print(
                json.dumps(
                    {
                        "source": source["id"],
                        "engine": engine,
                        "aligned_words": len(aligned),
                        "seconds": round(elapsed, 3),
                    }
                ),
                flush=True,
            )


def _validate_alignment(cached: dict, payload: dict, chunks: list[dict], settings: Settings):
    expected = {
        "text": payload["text"],
        "chunks": chunks,
        "model": settings.aligner_model,
        "revision": settings.aligner_revision,
        "device": settings.aligner_device,
        "dtype": settings.aligner_dtype,
    }
    if any(cached.get(k) != v for k, v in expected.items()):
        raise ValueError("cached alignment differs from audio/text/model settings")
    if not cached.get("words"):
        raise ValueError("cached alignment has no words")
    return [Word(**w) for w in cached["words"]]


def _measure(plan: dict, settings: Settings) -> None:
    manifest = _read(settings.output / "manifest.json")
    results, onset_records = [], []
    remaining = settings.sample_size
    for number, source in enumerate(manifest):
        words_by_engine, raw_by_engine, granularity_by_engine, window_words = {}, {}, {}, {}
        for engine in plan["models"]:
            raw = _read(settings.output / "raw" / source["id"] / (_slug(engine) + ".json"))
            raw_by_engine[engine] = raw
            units, granularity = _timed_units(raw["payload"])
            granularity_by_engine[engine] = granularity
            words_by_engine[engine] = units if granularity == "word" else []
            if granularity == "segment":
                aligned_path = (
                    settings.output / "aligned" / source["id"] / (_slug(engine) + ".json")
                )
                units = [Word(**w) for w in _read(aligned_path)["words"]]
            window_words[engine] = units
        reference_dir = settings.output / "references" / source["id"]
        draft = majority_reference(
            {
                engine: " ".join(w.text for w in words if w.start < settings.reference_seconds)
                for engine, words in window_words.items()
            }
        )
        _write(reference_dir / "majority.json", draft)
        reviewed = reference_dir / "reviewed.json"
        review = _read(reviewed) if reviewed.exists() else None
        if review and (
            review.get("status") != "audio_reviewed"
            or review.get("audio_sha256") != source["audio_sha256"]
            or review.get("start_seconds") != 0
            or review.get("end_seconds") != settings.reference_seconds
            or not normalize_tokens(str(review.get("text", "")))
            or not str(review.get("reviewed_by", "")).strip()
        ):
            raise ValueError("reference is not reviewed against this exact excerpt/window")
        # Fixed sample and native-clock energy reference shared by all variants.
        sample_engine = draft["medoid"]
        if not words_by_engine[sample_engine]:
            sample_engine = next(e for e, w in sorted(words_by_engine.items()) if w)
        baseline = words_by_engine[sample_engine]
        count = remaining // (len(manifest) - number)
        remaining -= count
        indices = sample_words(baseline, count, settings.sample_seed + number)
        mappings = {
            engine: matched_word_indices(baseline, words)
            for engine, words in words_by_engine.items()
        }
        samples, sr = _audio(Path(source["audio"]), settings)
        onsets = {}
        for i in indices:
            starts = [
                words_by_engine[e][mapping[i]].start
                for e, mapping in mappings.items()
                if i in mapping
            ]
            detection = consensus_energy_onset(
                samples,
                sr,
                starts,
                settings.onset_min_engines,
                settings.onset_max_anchor_spread_seconds,
                settings.onset_radius_seconds,
                settings.onset_frame_ms,
            )
            onsets[i] = detection
            onset_records.append(
                {
                    "source": source["id"],
                    "word_index": i,
                    "word": baseline[i].text,
                    "native_anchor_count": len(starts),
                    **detection,
                }
            )
        for engine, words in words_by_engine.items():
            raw = raw_by_engine[engine]
            variants = [("native", words, raw["latency_seconds"], None)]
            path = settings.output / "aligned" / source["id"] / (_slug(engine) + ".json")
            if path.exists():
                aligned = _read(path)
                variants.append(
                    (
                        "qwen",
                        [Word(**w) for w in aligned["words"]],
                        raw["latency_seconds"] + aligned["latency_seconds"],
                        aligned["latency_seconds"],
                    )
                )
            for variant, timeline, latency, alignment_seconds in variants:
                mapping = matched_word_indices(baseline, timeline)
                errors = [
                    timeline[mapping[i]].start - onsets[i]["onset"]
                    for i in indices
                    if i in mapping and onsets[i]["onset"] is not None
                ]
                onset_errors = [
                    {
                        "word_index": i,
                        "error_seconds": timeline[mapping[i]].start - onsets[i]["onset"],
                    }
                    for i in indices
                    if i in mapping and onsets[i]["onset"] is not None
                ]
                lexical = lexical_metrics(raw["payload"]["text"], timeline, source["language"])
                lexical["sentence_marks_per_minute"] = (
                    lexical["sentence_marks_in_text"] * 60 / source["duration"]
                )
                hypothesis = " ".join(
                    w.text for w in window_words[engine] if w.start < settings.reference_seconds
                )
                results.append(
                    {
                        "source": source["id"],
                        "language": source["language"],
                        "engine": engine,
                        "variant": variant,
                        "native_timestamp_granularity": granularity_by_engine[engine],
                        "word_timestamps_available": bool(timeline),
                        "onset_sample_engine": sample_engine,
                        "duration": source["duration"],
                        **timing_metrics(timeline, source["duration"]),
                        **lexical,
                        "onsets": onset_summary(errors),
                        "onset_errors": onset_errors,
                        "onset_sampled": len(indices),
                        "wer_reviewed": wer_counts(review["text"], hypothesis) if review else None,
                        "wer_majority_draft": wer_counts(draft["text"], hypothesis),
                        "reference_status": review["status"] if review else draft["status"],
                        "hallucination_review_status": (
                            (review.get("hallucination_review") or {}).get(
                                "status", "not_audio_reviewed"
                            )
                            if review
                            else "not_audio_reviewed"
                        ),
                        "edge_energy_diagnostics": edge_diagnostics(
                            timeline, samples, sr, settings.edge_seconds, settings.edge_silence_db
                        ),
                        "punctuated_word_fraction": (
                            lexical["punctuated_word_tokens"] / len(timeline) if timeline else None
                        ),
                        "alignment_changes_normalized_text": (
                            (
                                normalize_tokens(" ".join(w.text for w in timeline))
                                != normalize_tokens(raw["payload"]["text"])
                            )
                            if variant == "qwen"
                            else None
                        ),
                        "api_cost_usd": raw["payload"]["usage"]["cost"],
                        "api_cost_usd_per_minute": raw["payload"]["usage"]["cost"]
                        * 60
                        / source["duration"],
                        "latency_seconds": latency,
                        "alignment_seconds": alignment_seconds,
                    }
                )
    _write(settings.output / "results.json", results)
    _write(settings.output / "onset_sample.json", onset_records)
    print(
        json.dumps(
            {
                "rows": len(results),
                "sampled_words": len(onset_records),
                "identified_energy_rises": sum(x["onset"] is not None for x in onset_records),
            }
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=["prepare", "catalog", "transcribe", "align", "measure", "review"]
    )
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--max-calls", type=int)
    args = parser.parse_args()
    plan = _read(args.plan)
    config = dict(plan["settings"])
    config["output"] = Path(config["output"]).resolve()
    for field in ("budget_usd", "reserve_multiplier"):
        if field in config:
            config[field] = Decimal(str(config[field]))
    settings = Settings(**config)
    if args.max_calls is not None and args.max_calls < 1:
        parser.error("--max-calls must be positive")
    if args.command == "review":
        from review import build_review

        print(build_review(settings.output, settings.reference_seconds))
    elif args.command == "transcribe":
        _transcribe(plan, settings, args.max_calls)
    else:
        {"prepare": _prepare, "catalog": _catalog, "align": _align, "measure": _measure}[
            args.command
        ](plan, settings)


if __name__ == "__main__":
    main()
