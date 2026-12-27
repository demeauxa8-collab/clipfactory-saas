import base64
import json
import struct
from decimal import Decimal

import httpx
import pytest

from app.golden.budget import Budget, BudgetExceeded, duration_context, inline_video_seconds
from app.golden.harness import PreloadJournal
from app.golden.judge import parse_verdict
from app.golden.metrics import (
    audience_overlap,
    boundary_diagnostic,
    clip_metrics,
    normalize,
    union,
)
from app.golden.review import generate_review
from app.golden.sources import sha256, verify_source
from app.pipeline.job_memory import JobMemory


def test_preload_verifies_immutable_media_and_remembers_an_absent_curve(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    media = source / "source.mp4"
    media.write_bytes(b"frozen source")
    (source / "meta.json").write_text(json.dumps({"sha256": sha256(media)}))
    (source / "heatmap.json").write_text("null")
    work = tmp_path / "work"
    PreloadJournal(source, work).start("job", "token")
    assert (work / "job/token/source.mp4").read_bytes() == b"frozen source"
    assert JobMemory(work / "job/memory").read("page")["curve"] is None
    media.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="hash mismatch"):
        verify_source(source)


def test_metrics_detect_inner_word_cut_and_suspended_segment():
    words = [
        {"word": w, "start": i, "end": i + 0.8}
        for i, w in enumerate(["Ça", "marche", "mais", "fin"])
    ]
    transcript = {"words": words, "sentences": [{"end": 3.8}]}
    render = {
        "edl": {
            "shots": [
                {"from_word_id": 0, "to_word_id": 2, "source_in_ms": 200, "source_out_ms": 2800}
            ]
        },
        "technical_qc": {
            "duration_seconds": 20,
            "black_intervals": [[1, 2], [1.5, 3]],
            "silence_intervals": [],
        },
    }
    result = clip_metrics(render, transcript)
    assert result["suspended_ending"] and result["dependent_opening"]
    assert result["cut_inside_word"]
    assert result["black_seconds"] == 2
    assert result["audience_overlap"] is None
    assert normalize("Ça,") == "ca"
    assert union([(1, 2), (2, 3)]) == [(1, 3)]


def test_a_clip_made_from_a_timeline_is_measured_like_the_others():
    words = [
        {"word": w, "start": i, "end": i + 0.8}
        for i, w in enumerate(["Ça", "marche", "mais", "fin."])
    ]
    transcript = {"words": words, "sentences": [{"end": 3.8, "text": "fin."}]}
    qc = {"technical_qc": {"duration_seconds": 20}}
    shots = [
        {"from_word_id": 3, "to_word_id": 3, "source_in_ms": 2700, "source_out_ms": 3900},
        {"from_word_id": 0, "to_word_id": 2, "source_in_ms": 200, "source_out_ms": 3100},
    ]
    # Each piece holds the words whose middle it holds; the last one is a breath, without a word.
    voice = [{"at": 0, "from": 2700, "to": 3900}, {"at": 1200, "from": 200, "to": 3100},
             {"at": 4100, "from": 3850, "to": 3990}]
    compiled, line = {"edl": {"shots": shots}} | qc, {"timeline": {"voice": voice}} | qc
    assert clip_metrics(line, transcript) == clip_metrics(compiled, transcript)
    assert boundary_diagnostic(line, transcript, {3: "."}) == boundary_diagnostic(
        compiled, transcript, {3: "."})


def test_heatmap_union_and_reproducible_same_duration_baseline():
    heatmap = [{"start_time": i, "end_time": i + 1, "value": i} for i in range(10)]
    result = audience_overlap([(9, 10), (9, 10)], heatmap, 10)
    assert result["selected_fraction"] == 1
    assert 0 < result["random_same_duration_fraction"] < 0.1
    assert result == audience_overlap([(9, 10), (9, 10)], heatmap, 10)
    assert (
        result["random_same_duration_fraction"]
        != audience_overlap([(9, 10)], heatmap, 10)["random_same_duration_fraction"]
    )


@pytest.mark.parametrize(
    "sentence,expected", [("The method works.", False), ("The method works,", True)]
)
def test_articles_are_not_dependent_openings_and_asr_fragments_are_not_sentence_ends(
    sentence, expected
):
    words = [
        {"word": w, "start": i, "end": i + 0.8} for i, w in enumerate(["The", "method", "works"])
    ]
    transcript = {"words": words, "sentences": [{"text": sentence, "end": 2.8}]}
    render = {
        "edl": {
            "shots": [
                {"from_word_id": 0, "to_word_id": 2, "source_in_ms": 0, "source_out_ms": 2800}
            ]
        },
        "technical_qc": {"duration_seconds": 20},
    }
    result = clip_metrics(render, transcript)
    assert not result["dependent_opening"]
    assert result["suspended_ending"] is expected


@pytest.mark.parametrize(
    "change",
    [
        {"hook_0_3s": True},
        {"hook_0_3s": 5},
        {"publishable": 1},
        {"reasons": ["unknown"]},
        {"extra": 1},
        {"explanation": ""},
    ],
)
def test_judge_strict_closed_rubric(change):
    verdict = {
        "publishable": False,
        "hook_0_3s": 2,
        "reasons": ["fin_coupee"],
        "explanation": "Incomplete ending.",
    }
    with pytest.raises(ValueError):
        parse_verdict({**verdict, **change})


async def test_budget_counts_discarded_answers_and_blocks_before_http(tmp_path):
    budget = Budget(
        "0.05", tmp_path / "ledger.json", {"model": {"input": "0.000001", "output": "0.000001"}}
    )
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"usage": {"cost": 0.02}, "choices": []})

    # Bound includes 1,024 overhead tokens plus the declared output ceiling.
    body = {"model": "model", "messages": [], "max_tokens": 25000}
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with budget.intercept():
            await client.post("https://openrouter.ai/api/v1/chat/completions", json=body)
            await client.post("https://openrouter.ai/api/v1/chat/completions", json=body)
            with pytest.raises(BudgetExceeded):
                await client.post("https://openrouter.ai/api/v1/chat/completions", json=body)
    assert len(calls) == 2
    assert budget.committed == Decimal("0.04")
    assert [e["accounting"] for e in budget.entries] == ["provider_reported"] * 2 + [
        "blocked_before_send"
    ]


@pytest.mark.parametrize(("version", "box"), [
    (0, struct.pack(">IIII", 0, 0, 1000, 20_500)),
    (1, struct.pack(">QQIQ", 0, 0, 90_000, 1_845_000)),
])
def test_a_clip_is_reserved_at_its_own_length_not_its_episode_s(tmp_path, version, box):
    mp4 = b"\0\0\0\x18ftypmp42mvhd" + bytes([version, 0, 0, 0]) + box + b"\0" * 80
    part = {"type": "video_url", "video_url": {
        "url": "data:video/mp4;base64," + base64.b64encode(mp4).decode()}}
    assert inline_video_seconds(part) == 20.5
    budget = Budget("1", tmp_path / "ledger.json", {"viewer": {"input": "0.000001", "output": "0"}})
    body = {"model": "viewer", "max_tokens": 10, "messages": [{"role": "user", "content": [part]}]}
    token = duration_context.set(3600)
    try:
        assert budget.quote(body)[2] < Decimal("0.03")
        part["video_url"]["url"] = "https://example.com/clip.mp4"  # unknown length: the episode's
        assert budget.quote(body)[2] > Decimal("3")
    finally:
        duration_context.reset(token)


async def test_ambiguous_transport_keeps_asr_reservation(tmp_path):
    budget = Budget("0.02", tmp_path / "ledger.json", {})
    token = duration_context.set(60)

    def handler(request):
        raise httpx.ReadTimeout("unknown charge", request=request)

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with budget.intercept(), pytest.raises(httpx.ReadTimeout):
                await client.post(
                    "https://api.openai.com/v1/audio/transcriptions", content=b"fixture"
                )
        assert budget.committed == Decimal("0.0061")
        assert budget.entries[0]["accounting"] == "uncertain_transport_upper_bound"
    finally:
        duration_context.reset(token)


async def test_openrouter_transcription_is_reserved_then_settled_on_its_cost(tmp_path):
    budget = Budget("0.05", tmp_path / "ledger.json", {})
    token = duration_context.set(120)

    def handler(request):
        return httpx.Response(200, json={
            "text": "bonjour", "duration": 120, "words": [], "segments": [],
            "usage": {"seconds": 120, "cost": 0.0009},
        })

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with budget.intercept():
                await client.post(
                    "https://openrouter.ai/api/v1/audio/transcriptions", content=b"fixture"
                )
        entry = budget.entries[0]
        assert entry["stage"] == "transcription" and entry["model"] == "openrouter_stt"
        assert entry["reserved_usd"] == "0.0121"
        assert entry["accounting"] == "provider_reported"
        assert budget.committed == Decimal("0.0009")
    finally:
        duration_context.reset(token)


async def test_a_long_source_reserves_one_chunk_per_request(tmp_path):
    # 83 minutes at the whole-source bound would reserve $0.50 for each chunk.
    budget = Budget("0.20", tmp_path / "ledger.json", {})
    token = duration_context.set(4985)
    replies = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"usage": {"seconds": 1500, "cost": 0.0113}}))
    try:
        async with httpx.AsyncClient(transport=replies) as client:
            with budget.intercept():
                for _ in range(4):
                    await client.post(
                        "https://openrouter.ai/api/v1/audio/transcriptions", content=b"chunk")
        assert {entry["reserved_usd"] for entry in budget.entries} == {"0.1513"}
        assert budget.committed == Decimal("0.0452")
    finally:
        duration_context.reset(token)


async def test_openrouter_transcription_without_cost_keeps_its_reservation(tmp_path):
    budget = Budget("0.05", tmp_path / "ledger.json", {})
    token = duration_context.set(60)

    def handler(request):
        return httpx.Response(200, json={"text": "x", "duration": 60})

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with budget.intercept():
                await client.post(
                    "https://openrouter.ai/api/v1/audio/transcriptions", content=b"fixture"
                )
        assert budget.entries[0]["accounting"] == "missing_usage_upper_bound"
        assert budget.committed == Decimal("0.0061")
    finally:
        duration_context.reset(token)


def test_portable_review_contains_only_blind_data_and_escapes_transcript(tmp_path):
    source = tmp_path / "PRIVATE_SOURCE"
    source.mkdir()
    (source / "clip.mp4").write_bytes(b"fixture")
    (tmp_path / "report.json").write_text(
        json.dumps(
            {
                "run_id": "fixture",
                "sources": [
                    {
                        "source_id": "PRIVATE_SOURCE",
                        "clips": [
                            {
                                "idx": 0,
                                "media": "clip.mp4",
                                "title": "PRIVATE_TITLE",
                                "judge": {"publishable": True},
                                "score_total": 99,
                                "transcript_excerpt": "</script><script>alert(1)</script>",
                            }
                        ],
                    }
                ],
            }
        )
    )
    path = generate_review(tmp_path)
    html = path.read_text()
    assert "PRIVATE_SOURCE" not in html and "PRIVATE_TITLE" not in html
    assert "score_total" not in html and '"judge"' not in html
    assert "\\u003c/script>" in html
    assert len(list((path.parent / "clips").glob("*.mp4"))) == 1


async def test_openai_sdk_internal_retry_is_accounted(tmp_path):
    from openai import AsyncOpenAI

    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(
                500, json={"error": {"message": "temporary"}}, headers={"retry-after-ms": "1"}
            )
        return httpx.Response(200, json={"text": "Test", "duration": 70, "words": []})

    budget = Budget("0.10", tmp_path / "ledger.json", {})
    token = duration_context.set(70)
    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            async with AsyncOpenAI(api_key="offline", http_client=http, max_retries=1) as client:
                with budget.intercept():
                    await client.audio.transcriptions.create(
                        model="whisper-1",
                        file=("fixture.mp3", b"fixture", "audio/mpeg"),
                        response_format="verbose_json",
                    )
        assert len(calls) == 2
        assert budget.committed == Decimal("0.0141")
        assert budget.entries[0]["accounting"] == "missing_usage_upper_bound"
        assert budget.entries[1]["accounting"] == "asr_duration_tariff"
    finally:
        duration_context.reset(token)


async def test_provider_json_retry_accounts_for_discarded_paid_response(tmp_path, monkeypatch):
    from app.providers.openrouter import OpenRouterProvider

    calls = []

    def handler(request):
        calls.append(request)
        text = "Not JSON" if len(calls) == 1 else '{"ok":true}'
        return httpx.Response(
            200,
            json={
                "usage": {"cost": 0.001},
                "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
            },
        )

    provider = OpenRouterProvider()
    monkeypatch.setattr(
        provider,
        "_client",
        lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="https://openrouter.ai/api/v1"
        ),
    )
    budget = Budget(
        "0.10", tmp_path / "ledger.json", {"model": {"input": "0.000001", "output": "0.000001"}}
    )
    with budget.intercept():
        result = await provider.chat_json(
            model="model", system="Test", user="Test", max_tokens=4000
        )
    assert result.payload == {"ok": True}
    assert len(calls) == 2 and budget.committed == Decimal("0.002")


async def test_default_sdk_transport_cannot_bypass_budget(tmp_path):
    import importlib

    from openai import AsyncOpenAI

    calls = []
    async with AsyncOpenAI(api_key="offline", max_retries=0) as client:
        # Exercise the SDK's actual default HTTP implementation, not an injected
        # legacy client. Newer SDKs may use httpx2 while our adapter uses httpx.
        implementation = importlib.import_module(
            type(client._client).__mro__[2].__module__.split(".")[0]
        )

        def handler(request):
            calls.append(request)
            return implementation.Response(200, json={"text": "Test", "duration": 70, "words": []})

        client._client._transport = implementation.MockTransport(handler)
        budget = Budget("0.10", tmp_path / "ledger.json", {})
        token = duration_context.set(70)
        try:
            with budget.intercept():
                await client.audio.transcriptions.create(
                    model="whisper-1",
                    file=("fixture.mp3", b"fixture", "audio/mpeg"),
                    response_format="verbose_json",
                )
        finally:
            duration_context.reset(token)
    assert len(calls) == 1
    assert budget.committed == Decimal("0.0070")
    assert budget.entries[0]["stage"] == "transcription"


def test_prior_attempts_share_one_mission_cap(tmp_path):
    prior = [{"charged_or_reserved_usd": "0.04", "stage": "transcription"}]
    budget = Budget("0.05", tmp_path / "ledger.json", {}, prior)
    with pytest.raises(BudgetExceeded):
        budget.reserve("model", "text", Decimal("0.02"))
    assert budget.committed == Decimal("0.04")


def test_a_violated_provider_bound_stops_all_future_requests(tmp_path):
    budget = Budget("0.10", tmp_path / "ledger.json", {})
    entry = budget.reserve("model", "text", Decimal("0.01"))
    with pytest.raises(BudgetExceeded, match="exceeded"):
        budget.settle(entry, "0.02", "provider_reported")
    with pytest.raises(BudgetExceeded):
        budget.reserve("model", "text", Decimal("0.01"))
    assert budget.committed == Decimal("0.02")


async def test_observation_reuses_native_judge_io_with_its_own_closed_rubric(tmp_path):
    from app.golden.judge import judge_clip
    from app.providers.base import LLMCallResult

    media = tmp_path / "clip.mp4"
    media.write_bytes(b"native fixture")
    requests = []

    class Provider:
        async def video_json(self, **kwargs):
            requests.append(kwargs)
            return LLMCallResult(
                payload={
                    "publishable": True,
                    "hook_0_3s": 3,
                    "reasons": [],
                    "explanation": "Complete passage.",
                },
                model="resolved-judge",
            )

    verdict = await judge_clip(
        media,
        provider=Provider(),
        model="requested-judge",
        campaign={"goal": "Teach"},
        transcript="Complete passage.",
    )
    assert requests[0]["video_mp4"] == b"native fixture"
    assert json.loads(requests[0]["user_text"])["campaign"]["goal"] == "Teach"
    assert verdict["hook_0_3s"] == 3 and verdict["model"] == "resolved-judge"
    assert verdict["mode"] == "observation_only"


# --- legacy vs editorial bench ------------------------------------------------


async def test_variants_share_one_paid_asr_pass_per_source():
    from app.golden.budget import source_context
    from app.golden.harness import SharedTranscription
    from app.models import Transcript, TranscriptWord

    calls = []

    async def asr(path, *, trace_ctx=None, language=None):
        calls.append((path, language))
        return Transcript("x", [TranscriptWord("x", 0.0, 0.5)], language=language)

    shared = SharedTranscription(asr)
    token = source_context.set("src_a")
    try:
        first = await shared("a.mp4", language="fr")
        second = await shared("a2.mp4", language="fr")
        second.words[0].word = "changed"
        third = await shared("a3.mp4", language="fr")
    finally:
        source_context.reset(token)
    assert calls == [("a.mp4", "fr")] and shared.paid_calls == 1
    assert first.words[0].word == "x" and third.words[0].word == "x"  # deep copies


def test_selection_methods_are_validated():
    from types import SimpleNamespace

    from app.golden.harness import selection_methods

    assert selection_methods(SimpleNamespace(selection_methods="legacy,editorial,montage")) == [
        "legacy", "editorial", "montage",
    ]
    assert selection_methods(SimpleNamespace(selection_methods=None)) == ["legacy"]
    for bad in ("legacy,legacy", "magic", "legacy,"):
        with pytest.raises(ValueError):
            selection_methods(SimpleNamespace(selection_methods=bad))


def _entry(source, variant, stage, usd, model="google/gemini-3.8-flash"):
    return {"source": source, "variant": variant, "stage": stage, "model": model,
            "charged_or_reserved_usd": usd, "accounting": "provider_reported"}


def test_variant_cost_charges_the_full_asr_and_leaves_the_bench_judge_apart():
    from app.golden.harness import variant_costs

    entries = [
        _entry("s1", "legacy", "transcription", "0.010", model="openrouter_stt"),
        _entry("s1", "legacy", "text", "0.100"),
        _entry("s1", "legacy", "vision_cheap", "0.020", model="qwen/qwen3-vl-30b-a3b-instruct"),
        _entry("s1", "legacy", "judge", "0.015"),
        _entry("s1", "editorial", "text", "0.040"),
        _entry("s1", "editorial", "vision_deep", "0.010"),
        _entry("s1", "editorial", "judge", "0.015"),
    ]
    sources = [
        {"source_id": "s1", "variant": "legacy", "clips": [{}] * 5},
        {"source_id": "s1", "variant": "editorial", "clips": [{}] * 4},
    ]
    legacy = variant_costs(entries, sources, "legacy")
    editorial = variant_costs(entries, sources, "editorial")
    assert Decimal(legacy["production_cost_usd"]) == Decimal("0.130")
    assert Decimal(legacy["production_cost_per_clip_usd"]) == Decimal("0.026")
    # 2027-01-01: gemini at 1.50/7.50 (x1.818 of 0.825/4.125), qwen and the ASR unchanged.
    factor = Decimal("1.50") / Decimal("0.825")
    assert Decimal(legacy["production_cost_per_clip_usd_2027_01_01"]) == (
        (Decimal("0.100") * factor + Decimal("0.020") + Decimal("0.010")) / 5
    )
    assert Decimal(editorial["production_cost_usd"]) == Decimal("0.060")  # ASR included
    assert Decimal(editorial["production_cost_per_clip_usd_2027_01_01"]) == (
        (Decimal("0.050") * factor + Decimal("0.010")) / 4
    )
    assert editorial["bench_judge_usd"] == "0.015"


def test_mixed_review_hides_the_variant_and_asks_the_first_sentence(tmp_path):
    for variant in ("legacy", "editorial"):
        directory = tmp_path / "SRC" / variant
        directory.mkdir(parents=True)
        (directory / "clip_00.mp4").write_bytes(variant.encode())
    (tmp_path / "report.json").write_text(json.dumps({
        "run_id": "fixture",
        "sources": [
            {"source_id": "SRC", "variant": v, "directory": f"SRC/{v}",
             "clips": [{"idx": 0, "media": "clip_00.mp4", "transcript_excerpt": "x"}]}
            for v in ("legacy", "editorial")
        ],
    }))
    html = generate_review(tmp_path).read_text()
    assert "legacy" not in html and "editorial" not in html
    assert "la première phrase tient-elle seule et donne-t-elle envie" in html
    assert "first_sentence_stands_alone" in html
    mapping = json.loads((tmp_path / "review_mapping.json").read_text())
    assert sorted(m["variant"] for m in mapping.values()) == ["editorial", "legacy"]
    media = sorted(p.read_bytes() for p in (tmp_path / "review/clips").glob("*.mp4"))
    assert media == [b"editorial", b"legacy"]


def test_preload_hands_the_frozen_language_to_the_worker(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    media = source / "source.mp4"
    media.write_bytes(b"frozen source")
    (source / "meta.json").write_text(json.dumps({"sha256": sha256(media), "language": "en-US"}))
    (source / "heatmap.json").write_text("null")
    PreloadJournal(source, tmp_path / "work").start("job", "token")
    assert JobMemory(tmp_path / "work/job/memory").read("page")["language"] == "en"


def test_boundary_diagnostic_measures_the_distance_to_the_sentence_end():
    words = [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4}
             for i, w in enumerate(["Mais", "on", "a", "gagné", "et", "puis", "fini"])]
    render = {"edl": {"shots": [{"from_word_id": 0, "to_word_id": 3}]}}
    result = boundary_diagnostic(render, {"words": words}, {3: ",", 6: "."})
    assert result["last_word"] == "gagné" and result["last_mark"] == ","
    assert result["ends_on_sentence_end"] is False
    assert result["words_to_next_sentence_end"] == 3
    assert result["seconds_to_next_sentence_end"] == pytest.approx(1.5)
    assert result["opens_on_dependent_word"] is True


def test_word_level_ending_and_onset_aware_cut_flags():
    words = [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.5}
             for i, w in enumerate(["Bon", "voilà", "fini.", "Et", "après"])]
    transcript = {"words": words, "sentences": [{"text": "Bon voilà fini. Et après", "end": 2.5}]}
    render = {
        "edl": {"shots": [{"source_in_ms": 430, "source_out_ms": 1500, "from_word_id": 1,
                           "to_word_id": 2, "onset_ms": 430}]},
        "technical_qc": {"duration_seconds": 1.07, "black_intervals": [],
                         "silence_intervals": []},
    }
    metrics = clip_metrics(render, transcript)
    # The segment-end test misses this large-v3 style ending; the word says ".".
    assert metrics["suspended_ending"] is True
    assert metrics["suspended_ending_word_level"] is False
    # The start sits inside "Bon" by design (measured onset): not a cut word.
    assert metrics["cut_inside_word"] is False
    render["edl"]["shots"][0]["onset_ms"] = None
    assert clip_metrics(render, transcript)["cut_inside_word"] is True


def test_blind_ratings_are_scored_per_method_from_the_page_export():
    from app.golden.ratings import read_ratings, score_ratings

    mapping = {
        "a1": {"source_id": "S1", "variant": "editorial", "idx": 0},
        "a2": {"source_id": "S1", "variant": "legacy", "idx": 0},
        "a3": {"source_id": "S2", "variant": "editorial", "idx": 1},
        "a4": {"source_id": "S2", "variant": "legacy", "idx": 0},
    }
    # Exactly what the page writes: BOM, quoted cells, JS booleans, CRLF.
    export = (
        "\ufeff\"clip_id\",\"publishable\",\"reasons\",\"hook_0_3s\","
        "\"first_sentence_stands_alone\",\"comment\"\r\n"
        "\"a1\",\"true\",\"\",\"3\",\"true\",\"\"\r\n"
        "\"a2\",\"false\",\"fin_coupee|trop_long\",\"1\",\"false\",\"'=coupe\"\r\n"
        "\"a3\",\"false\",\"fin_coupee\",\"2\",\"true\",\"\"\r\n"
        "\"zz\",\"true\",\"\",\"4\",\"true\",\"\"\r\n"
    )
    result = score_ratings(mapping, read_ratings(export))
    editorial, legacy = result["variants"]["editorial"], result["variants"]["legacy"]
    assert (editorial["publishable"], editorial["rated"]) == (1, 2)
    assert editorial["first_sentence_share"] == 1.0 and editorial["hook_mean"] == 2.5
    assert editorial["reasons"] == {"fin_coupee": 1}
    assert legacy["per_source"] == {"S1": {"rated": 1, "publishable": 0}}
    assert legacy["reasons"] == {"fin_coupee": 1, "trop_long": 1}
    assert (result["rated"], result["clips"], result["unknown_clip_ids"]) == (3, 4, 1)
