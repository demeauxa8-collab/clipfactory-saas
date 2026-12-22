from __future__ import annotations

import json
import subprocess
from decimal import Decimal

import httpx
import numpy as np
import pytest
from metrics import consensus_energy_onset
from test_bench import _fixture_run
from verify import verify

import bench
from bench import Settings


def test_two_native_anchors_measure_one_shared_energy_rise():
    audio = np.zeros(16000)
    audio[8000:] = 0.1
    result = consensus_energy_onset(audio, 16000, [0.55, 0.65], 2, 0.4, 0.4, 5)
    assert result["anchor"] == pytest.approx(0.6)
    assert result["onset"] == pytest.approx(0.5, abs=0.005)


def test_legacy_identity_cannot_replay_a_settled_transcription(tmp_path):
    budget = bench.Budget(tmp_path / "cost_ledger.json", Decimal(1))
    index = budget.reserve("audiohash:test/engine", Decimal("0.10"), {"model": "test/engine"})
    budget.settle(index, "0.01", {})
    with pytest.raises(RuntimeError, match="duplicate"):
        budget.reserve(
            "audiohash:test/engine:word,segment", Decimal("0.10"), {"model": "test/engine"}
        )


def test_stale_catalogue_fails_before_reserving_or_dispatching(tmp_path, monkeypatch):
    settings, plan = _fixture_run(tmp_path)
    bench._write(tmp_path / "catalog/retrieved_at.json", {"utc": "2000-01-01T00:00:00+00:00"})
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-test-credential")
    with pytest.raises(ValueError, match="refresh the catalogue"):
        bench._transcribe(plan, settings)
    assert not (tmp_path / "cost_ledger.json").exists()


@pytest.mark.parametrize(
    "starts,reason",
    [
        ([0.5], "insufficient_matching_native_engines"),
        ([0.1, 0.8], "native_anchors_disagree"),
    ],
)
def test_missing_or_conflicting_anchors_never_become_zero_error(starts, reason):
    result = consensus_energy_onset(np.zeros(16000), 16000, starts, 2, 0.4, 0.4, 5)
    assert result == {"onset": None, "reason": reason}


@pytest.mark.parametrize(
    "starts,count,spread", [([float("nan")], 2, 1), ([0], 1, 1), ([0], 2, -1), ([-1], 2, 1)]
)
def test_invalid_consensus_settings_fail(starts, count, spread):
    with pytest.raises(ValueError):
        consensus_energy_onset([], 16000, starts, count, spread, 0.4, 5)


@pytest.mark.parametrize("failure", ["non_json", "timeout", "rate_limit"])
def test_uncertain_transcription_never_retries_or_releases_budget(monkeypatch, tmp_path, failure):
    settings, plan = _fixture_run(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-test-credential")
    requests = []

    def handler(request):
        requests.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        if failure == "non_json":
            return httpx.Response(502, text="synthetic upstream failure")
        return httpx.Response(429, json={"error": {"message": "synthetic rate limit"}})

    real = httpx.Client
    monkeypatch.setattr(
        bench.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    with pytest.raises((RuntimeError, httpx.ReadTimeout)):
        bench._transcribe(plan, settings)
    assert len(requests) == 1
    calls = bench._read(tmp_path / "cost_ledger.json")["calls"]
    assert calls[0]["state"] == "pending"
    assert calls[0]["cost_usd"] is None
    with pytest.raises(RuntimeError, match="unknown charge"):
        bench.Budget(tmp_path / "cost_ledger.json", Decimal(1)).reserve(
            "other", Decimal("0.01"), {}
        )
    if failure == "non_json":
        response = bench._read(tmp_path / "raw/synthetic/test--engine.json")
        assert response["response_text"] == "synthetic upstream failure"


def _verified_fixture(tmp_path, monkeypatch):
    settings, plan = _fixture_run(tmp_path)
    source = bench._read(tmp_path / "manifest.json")[0]
    payload = {
        "text": "bonjour.",
        "words": [{"word": "bonjour.", "start": 0, "end": 1}],
        "usage": {"cost": 0.003},
    }
    raw = {
        "model": "test/engine",
        "language_requested": "fr",
        "http_status": 200,
        "payload": payload,
    }
    bench._write(tmp_path / "raw/synthetic/test--engine.json", raw)
    chunks, _ = bench._alignment_plan(payload, source["duration"], settings)
    cached = {
        "text": payload["text"],
        "chunks": chunks,
        "model": settings.aligner_model,
        "revision": settings.aligner_revision,
        "device": settings.aligner_device,
        "dtype": settings.aligner_dtype,
        "words": [{"text": "bonjour", "start": 0, "end": 1}],
    }
    bench._write(tmp_path / "aligned/synthetic/test--engine.json", cached)
    bench._write(
        tmp_path / "cost_ledger.json",
        {
            "calls": [
                {
                    "state": "settled",
                    "source": "synthetic",
                    "model": "test/engine",
                    "http_status": 200,
                    "cost_usd": "0.003",
                    "reserved_usd": "0.01",
                }
            ]
        },
    )
    probe = {
        "streams": [{"codec_name": "mp3", "channels": 1, "sample_rate": "16000"}],
        "format": {"duration": "300"},
    }
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a, 0, stdout=json.dumps(probe)),
    )
    return settings, plan


def test_verification_checks_every_cell_and_reconstructs_legacy_metadata(tmp_path, monkeypatch):
    settings, plan = _verified_fixture(tmp_path, monkeypatch)
    result = verify(plan, settings)
    assert result["status"] == "verified"
    assert result["alignments"] == 1
    assert result["accounted_ceiling_usd"] == "0.003"
    assert result["diagnostics"][0]["chunk_metadata_reconstructed"]


@pytest.mark.parametrize(
    "failure,pattern",
    [
        ("audio", "hash"),
        ("cost", "cost differs"),
        ("revision", "cached alignment"),
        ("missing", "successful call"),
        ("pending", "unresolved"),
        ("duplicate", "successful call"),
        ("budget", "ceiling"),
        ("language", "language"),
        ("words", "no words"),
    ],
)
def test_verification_refuses_incomplete_changed_or_unaccounted_artifacts(
    tmp_path,
    monkeypatch,
    failure,
    pattern,
):
    settings, plan = _verified_fixture(tmp_path, monkeypatch)
    if failure == "audio":
        (tmp_path / "audio.mp3").write_bytes(b"changed")
    elif failure in {"revision", "words"}:
        path = tmp_path / "aligned/synthetic/test--engine.json"
        data = bench._read(path)
        data["revision" if failure == "revision" else "words"] = (
            "changed" if failure == "revision" else []
        )
        bench._write(path, data)
    elif failure in {"cost", "language"}:
        path = tmp_path / "raw/synthetic/test--engine.json"
        data = bench._read(path)
        if failure == "cost":
            data["payload"]["usage"]["cost"] = 0.004
        else:
            data["language_requested"] = "en"
        bench._write(path, data)
    else:
        path = tmp_path / "cost_ledger.json"
        data = bench._read(path)
        if failure == "missing":
            data["calls"] = []
        elif failure == "duplicate":
            data["calls"] *= 2
        elif failure == "budget":
            data["calls"][0]["cost_usd"] = "1.01"
        else:
            data["calls"][0]["state"] = "pending"
        bench._write(path, data)
    with pytest.raises(ValueError, match=pattern):
        verify(plan, settings)


@pytest.mark.parametrize(
    "override",
    [
        {"sample_size": 1.5},
        {"onset_min_engines": 1},
        {"onset_max_anchor_spread_seconds": 0},
        {"edge_silence_db": float("nan")},
        {"edge_seconds": -1},
    ],
)
def test_measurement_settings_are_validated(tmp_path, override):
    with pytest.raises(ValueError):
        Settings(tmp_path, **override)
