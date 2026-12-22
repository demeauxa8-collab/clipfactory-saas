from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from metrics import Word

import bench
from bench import Budget, Settings


@pytest.mark.parametrize("amount", ["0", "-1", "1.01", "Infinity", "NaN"])
def test_settings_strict_ceiling(tmp_path, amount):
    with pytest.raises(ValueError):
        Settings(tmp_path, budget_usd=Decimal(amount))


def test_budget_durable_settlement_and_duplicate(tmp_path):
    budget = Budget(tmp_path / "ledger.json", Decimal(1))
    i = budget.reserve("one", Decimal("0.10"), {})
    # A new process sees the reservation, not merely the in-memory object.
    with pytest.raises(RuntimeError, match="unknown charge"):
        Budget(budget.path, Decimal(1)).reserve("two", Decimal("0.10"), {})
    budget.settle(i, "0.03", {"http_status": 200})
    with pytest.raises(RuntimeError, match="duplicate"):
        budget.reserve("one", Decimal("0.10"), {})
    with pytest.raises(RuntimeError, match="insufficient"):
        budget.reserve("two", Decimal("0.98"), {})
    with pytest.raises(RuntimeError, match="already settled"):
        budget.settle(i, "0.03", {})


@pytest.mark.parametrize("bad", ["-1", "NaN", "Infinity"])
def test_invalid_api_cost_stays_pending(tmp_path, bad):
    budget = Budget(tmp_path / "ledger.json", Decimal(1))
    i = budget.reserve("one", Decimal("0.1"), {})
    with pytest.raises(ValueError):
        budget.settle(i, bad, {})
    assert json.loads(budget.path.read_text())["calls"][i]["state"] == "pending"


def test_price_surprise_is_recorded_and_blocks_future_calls(tmp_path):
    budget = Budget(tmp_path / "ledger.json", Decimal(1))
    index = budget.reserve("one", Decimal("0.01"), {})
    with pytest.raises(RuntimeError, match="exceeded"):
        budget.settle(index, "0.02", {})
    with pytest.raises(RuntimeError, match="unknown charge"):
        budget.reserve("two", Decimal("0.01"), {})


def test_chunks_are_bounded_and_keep_all_text(tmp_path):
    settings = replace(Settings(tmp_path), aligner_chunk_seconds=2)
    words = [Word("a", 0.1, 1), Word("b.", 1, 2), Word("c", 2.2, 3)]
    chunks = bench._align_chunks(words, 3, settings)
    assert " ".join(c["text"] for c in chunks) == "a b. c"
    assert all(0 <= c["start"] < c["end"] <= 3 for c in chunks)
    with pytest.raises(ValueError, match="empty"):
        bench._align_chunks([], 3, settings)
    with pytest.raises(ValueError, match="order"):
        bench._align_chunks(words[::-1], 3, settings)


def _fixture_run(tmp_path: Path):
    settings = Settings(tmp_path)
    model = "test/engine"
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"synthetic-audio")
    bench._write(tmp_path / "catalog/retrieved_at.json", {"utc": datetime.now(UTC).isoformat()})
    bench._write(
        tmp_path / "manifest.json",
        [
            {
                "id": "synthetic",
                "audio": str(audio),
                "audio_sha256": bench._hash(audio),
                "duration": 300,
                "language": "fr",
            }
        ],
    )
    bench._write(
        tmp_path / "catalog/models.json",
        {"data": [{"id": model, "pricing": {"prompt": "0.00001", "completion": "0"}}]},
    )
    bench._write(
        tmp_path / "catalog/test--engine.json",
        {
            "output_modalities": [
                {
                    "supported_parameters": {
                        "response_format": {"values": ["verbose_json"]},
                        "timestamp_granularities": {"items": {"values": ["word", "segment"]}},
                    }
                }
            ]
        },
    )
    return settings, {"models": [model]}


def test_transcription_contract_cost_and_cache(monkeypatch, tmp_path):
    settings, plan = _fixture_run(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-test-credential")
    requests = []

    def handler(request):
        requests.append(request)
        body = json.loads(request.content)
        assert body["language"] == "fr"
        assert body["timestamp_granularities"] == ["word", "segment"]
        assert body["input_audio"]["format"] == "mp3"
        return httpx.Response(
            200,
            json={
                "text": "bonjour",
                "usage": {"cost": 0.003},
                "words": [{"word": "bonjour", "start": 0, "end": 1}],
            },
        )

    real = httpx.Client
    monkeypatch.setattr(
        bench.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    bench._transcribe(plan, settings)
    bench._transcribe(plan, settings)
    assert len(requests) == 1
    serialized = (tmp_path / "cost_ledger.json").read_text()
    assert "synthetic-test-credential" not in serialized
    assert json.loads(serialized)["calls"][0]["cost_usd"] == "0.003"


def test_missing_key_never_dispatches(monkeypatch, tmp_path):
    settings, plan = _fixture_run(tmp_path)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="required"):
        bench._transcribe(plan, settings)
    assert not (tmp_path / "cost_ledger.json").exists()


def test_missing_cost_freezes_but_keeps_response(monkeypatch, tmp_path):
    settings, plan = _fixture_run(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-test-credential")
    real = httpx.Client
    monkeypatch.setattr(
        bench.httpx,
        "Client",
        lambda **kw: real(
            transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"text": "x"})), **kw
        ),
    )
    with pytest.raises(RuntimeError, match="omitted cost"):
        bench._transcribe(plan, settings)
    assert (tmp_path / "raw/synthetic/test--engine.json").exists()
    assert json.loads((tmp_path / "cost_ledger.json").read_text())["calls"][0]["state"] == "pending"


def test_changed_audio_refuses_before_charging(monkeypatch, tmp_path):
    settings, plan = _fixture_run(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-test-credential")
    (tmp_path / "audio.mp3").write_bytes(b"changed")
    with pytest.raises(ValueError, match="audio changed"):
        bench._transcribe(plan, settings)
    assert not (tmp_path / "cost_ledger.json").exists()


def test_rejected_request_keeps_full_reservation(tmp_path):
    budget = Budget(tmp_path / "ledger.json", Decimal(1))
    index = budget.reserve("one", Decimal("0.10"), {})
    evidence = {
        "http_status": 400,
        "generation_id": None,
        "payload": {
            "error": {
                "code": 400,
                "message": "The selected model does not support word-level timestamps.",
            }
        },
    }
    budget.hold_rejection(index, evidence)
    assert json.loads(budget.path.read_text())["calls"][index]["cost_usd"] is None
    with pytest.raises(RuntimeError, match="insufficient"):
        budget.reserve("two", Decimal("0.91"), {})
    # Exactly $1 including the complete unknown reservation remains admissible.
    assert budget.reserve("two", Decimal("0.90"), {}) == 1


@pytest.mark.parametrize(
    "evidence",
    [
        {"http_status": 500},
        {"http_status": 400, "generation_id": "exists", "payload": {"error": {"code": 400}}},
        {
            "http_status": 400,
            "generation_id": None,
            "payload": {"error": {"code": 400, "message": "unsupported language"}},
        },
    ],
)
def test_uncertain_errors_cannot_release_or_hold_a_charge(tmp_path, evidence):
    budget = Budget(tmp_path / "ledger.json", Decimal(1))
    index = budget.reserve("one", Decimal("0.10"), {})
    with pytest.raises(ValueError):
        budget.hold_rejection(index, evidence)
    with pytest.raises(RuntimeError, match="unknown charge"):
        budget.reserve("two", Decimal("0.01"), {})


def test_segment_units_are_never_mistaken_for_words():
    words, granularity = bench._timed_units(
        {"segments": [{"text": "three different words", "start": 0, "end": 2}]}
    )
    assert granularity == "segment"
    assert len(words) == 1
    with pytest.raises(ValueError):
        bench._timed_units({"text": "no timestamps"})


def test_measure_requires_real_review_and_records_missing_native_words(monkeypatch, tmp_path):
    import numpy as np

    settings = Settings(tmp_path, sample_size=3, reference_seconds=1)
    models = ["test/a", "test/b", "test/c", "test/segment"]
    source = {
        "id": "synthetic",
        "duration": 2,
        "language": "fr",
        "audio_sha256": "synthetic-hash",
        "audio": "unused",
    }
    bench._write(tmp_path / "manifest.json", [source])
    words = [{"word": "hello", "start": 0, "end": 0.3}, {"word": "world.", "start": 0.5, "end": 1}]
    for model in models:
        payload = {"text": "hello world.", "usage": {"cost": 0.01}}
        payload.update(
            {"words": words}
            if model != "test/segment"
            else {"segments": [{"text": "hello world.", "start": 0, "end": 1}]}
        )
        bench._write(
            tmp_path / "raw/synthetic" / (bench._slug(model) + ".json"),
            {"payload": payload, "latency_seconds": 1, "model": model, "http_status": 200},
        )
        bench._write(
            tmp_path / "aligned/synthetic" / (bench._slug(model) + ".json"),
            {
                "words": [{"text": w["word"], "start": w["start"], "end": w["end"]} for w in words],
                "latency_seconds": 1,
            },
        )
    monkeypatch.setattr(bench, "_audio", lambda *a: (np.zeros(32000), 16000))
    bench._measure({"models": models}, settings)
    results = bench._read(tmp_path / "results.json")
    assert len(results) == 8
    assert all(r["wer_reviewed"] is None for r in results)
    segment = next(r for r in results if r["engine"] == "test/segment" and r["variant"] == "native")
    assert segment["zero_gap_fraction"] is None
    assert segment["word_timestamps_available"] is False
    bench._write(
        tmp_path / "references/synthetic/reviewed.json",
        {
            "status": "unreviewed",
            "text": "hello",
            "audio_sha256": "synthetic-hash",
            "end_seconds": 1,
        },
    )
    with pytest.raises(ValueError, match="not reviewed"):
        bench._measure({"models": models}, settings)
    bench._write(
        tmp_path / "references/synthetic/reviewed.json",
        {
            "status": "audio_reviewed",
            "start_seconds": 0,
            "end_seconds": 1,
            "audio_sha256": "synthetic-hash",
            "text": "hello world",
            "reviewed_by": "test-reviewer",
            "hallucination_review": {"status": "audio_reviewed", "notes": "synthetic test"},
        },
    )
    bench._measure({"models": models}, settings)
    assert all(r["wer_reviewed"]["edits"] == 0 for r in bench._read(tmp_path / "results.json"))
    assert all(
        r["hallucination_review_status"] == "audio_reviewed"
        for r in bench._read(tmp_path / "results.json")
    )


def test_review_page_is_private_and_never_auto_validates(tmp_path):
    from review import build_review

    bench._write(
        tmp_path / "manifest.json", [{"id": "synthetic", "audio_sha256": "hash", "duration": 300}]
    )
    bench._write(
        tmp_path / "references/synthetic/majority.json",
        {"text": "</script><script>unexpected()</script>", "disagreements": []},
    )
    bench._write(
        tmp_path / "raw/synthetic/test.json",
        {"http_status": 200, "model": "synthetic/test", "payload": {"text": "hello"}},
    )
    text = build_review(tmp_path, 120).read_text()
    assert "</script><script>unexpected()" not in text
    assert "\\u003c/script>" in text
    assert "if(!check.checked)" in text
    assert "fetch(" not in text
    assert "Math.max(0,entry.duration-10)" in text
    assert "if(audio.currentTime>=stopAt)audio.pause()" in text


def test_review_missing_draft_is_explicit_error(tmp_path):
    from review import build_review

    bench._write(tmp_path / "manifest.json", [{"id": "synthetic", "audio_sha256": "hash"}])
    with pytest.raises(FileNotFoundError):
        build_review(tmp_path, 120)


def test_invalid_segment_clock_uses_full_text_without_rewriting_native(tmp_path):
    settings = Settings(tmp_path)
    payload = {
        "text": "hello repeated hello",
        "segments": [
            {"text": "hello", "start": 0, "end": 100},
            {"text": "repeated hello", "start": 300, "end": 570},
        ],
    }
    chunks, metadata = bench._alignment_plan(payload, 300, settings)
    assert chunks == [{"start": 0, "end": 300, "text": payload["text"]}]
    assert metadata["chunk_strategy"] == "full_audio_invalid_native_timestamps"
    assert metadata["input_out_of_audio_units"] == 1
    assert payload["segments"][-1]["end"] == 570
    with pytest.raises(ValueError, match="300s limit"):
        bench._alignment_plan(payload, 301, settings)


def test_valid_word_alignment_plan_keeps_native_coarse_windows(tmp_path):
    payload = {"words": [{"word": "hello", "start": 0, "end": 1}]}
    chunks, metadata = bench._alignment_plan(payload, 2, Settings(tmp_path))
    assert len(chunks) == 1
    assert metadata["chunk_strategy"] == "native_coarse_windows"


def test_summary_weights_counts_and_never_promotes_silver_to_human():
    from summarize import summarize

    base = {
        "source": "synthetic",
        "engine": "test/engine",
        "duration": 300,
        "excerpts": 1,
        "words": 3,
        "gaps": 2,
        "zero_duration_words": 1,
        "zero_gaps": 1,
        "sentence_marks_in_text": 2,
        "wer_reviewed": None,
        "joined_french_elision_word_tokens": 1,
        "possible_split_french_elisions": 0,
        "wer_majority_draft": {"reference_words": 4, "hypothesis_words": 3, "edits": 1},
        "onset_sampled": 2,
        "api_cost_usd": 0.01,
        "latency_seconds": 1,
    }
    rows = [
        {
            **base,
            "variant": "native",
            "alignment_seconds": None,
            "onset_errors": [
                {"word_index": 0, "error_seconds": 0.1},
                {"word_index": 1, "error_seconds": 0.3},
            ],
        },
        {
            **base,
            "variant": "qwen",
            "alignment_seconds": 1,
            "onset_errors": [{"word_index": 0, "error_seconds": 0.02}],
        },
    ]
    result = summarize(
        rows,
        {
            "calls": [
                {"state": "settled", "cost_usd": "0.01"},
                {"state": "rejected_held", "reserved_usd": "0.1"},
            ]
        },
    )
    assert result["groups"][0]["zero_gap_fraction"] == 0.5
    assert result["groups"][0]["wer_human_reviewed"] is None
    assert result["accounted_ceiling_usd"] == "0.11"
    pair = result["paired_onsets"][0]
    assert pair["common_words"] == 1
    assert pair["native"]["mae_ms"] == pytest.approx(100)
    assert pair["qwen"]["mae_ms"] == pytest.approx(20)
    assert result["human_reference_status"] == "pending"


def test_non_finite_or_remote_aligner_settings_are_rejected(tmp_path):
    for override in (
        {"timeout_seconds": float("nan")},
        {"aligner_device": "remote"},
        {"sample_size": 0},
        {"reserve_multiplier": Decimal("NaN")},
    ):
        with pytest.raises(ValueError):
            Settings(tmp_path, **override)
