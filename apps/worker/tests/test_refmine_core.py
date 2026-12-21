import json

import httpx
import pytest

from app.refmine.analyzer import GeminiVideoReader, ReadingError, parse_reading
from app.refmine.budget import BudgetExceededError, CostLedger, LedgerEntry
from app.refmine.openrouter import (
    OpenRouterClient,
    OpenRouterError,
    load_api_key,
    video_part,
)
from app.refmine.schema import RESPONSE_SCHEMA


def _reading(**overrides):
    data = {
        "duration_s": 30.0,
        "language": "fr",
        "hook_text_on_screen": "Il a dit qu'il serait riche",
        "hook_text_visible_until_s": 2.5,
        "hook_text_position": "top",
        "spoken_first_3s": "regardez ça",
        "speech_starts_s": 0.2,
        "hook_formula": "transformation",
        "hook_reveals_payoff": False,
        "hook_has_number": False,
        "hook_has_stakes": True,
        "opening_technique": "cold_open",
        "first_frame": "A teenager films himself walking in the street.",
        "cut_times_s": [2.5, 4.0, 4.02, 6.0, 7.5, 9.0, 10.5, 12.0, 15.0, 18.0, 21.0, 24.0, 27.0],
        "zoom_count": 1,
        "zoom_style": "cut_zoom",
        "captions_present": True,
        "caption_case": "sentence",
        "caption_words_per_group": 1,
        "caption_emphasis_color": "yellow",
        "caption_position": "middle",
        "broll_count": 4,
        "music": True,
        "layout": "single_face",
        "structure": "story",
        "ending": "call_to_action",
        "summary": "Before and after story.",
    }
    data.update(overrides)
    return data


def test_schema_requires_every_field_and_forbids_extras():
    assert set(RESPONSE_SCHEMA["required"]) == set(RESPONSE_SCHEMA["properties"])
    assert RESPONSE_SCHEMA["additionalProperties"] is False


def test_parse_reading_converts_sentinels_and_computes_pace():
    reading = parse_reading(json.dumps(_reading(hook_text_on_screen="  ", cut_times_s=[])))
    assert reading.hook_text_on_screen is None
    assert reading.first_cut_s is None
    assert reading.cuts_per_10s == 0
    assert reading.median_shot_s == 30
    full = parse_reading(json.dumps(_reading()))
    # 4.0 and 4.02 are one event; 12 cuts over 30 s.
    assert full.cut_count == 12
    assert full.first_cut_s == 2.5
    assert full.cuts_per_10s == pytest.approx(4.0)
    assert full.median_shot_s == pytest.approx(2.5)


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        json.dumps([1]),
        json.dumps(_reading(hook_formula="clickbait")),
        json.dumps(_reading(cut_times_s=[-1.0])),
        json.dumps(_reading(cut_times_s=[2.0, 99.0])),  # after the end
        json.dumps(_reading(captions_present=False)),  # words without captions
        json.dumps({**_reading(), "extra": 1}),
    ],
)
def test_parse_reading_rejects_invalid_answers(bad):
    with pytest.raises(ReadingError):
        parse_reading(bad)


def test_platform_duration_is_the_authority():
    raw = json.dumps(_reading(duration_s=20.0, cut_times_s=[2.0, 25.0, 61.0]))
    with pytest.raises(ReadingError):
        parse_reading(raw)  # the model's own duration contradicts its cuts
    reading = parse_reading(raw, true_duration_s=30.0)
    assert reading.duration_s == 30.0
    assert reading.cut_times_s == [2.0, 25.0]
    assert reading.cuts_dropped == 1


def test_parse_reading_accepts_fenced_json():
    assert parse_reading("```json\n" + json.dumps(_reading()) + "\n```").cut_count == 12


def test_ledger_caps_before_spending(tmp_path):
    ledger = CostLedger(tmp_path / "ledger.jsonl", cap_usd=0.10)
    ledger.check(0.05)
    assert ledger.record(LedgerEntry("s", "m", "a", 0.07)) == pytest.approx(0.07)
    with pytest.raises(BudgetExceededError):
        ledger.check(0.05)
    # A second process sees the same total.
    assert CostLedger(tmp_path / "ledger.jsonl", cap_usd=1).spent() == pytest.approx(0.07)
    with pytest.raises(ValueError):
        ledger.record(LedgerEntry("s", "m", "a", -1))
    with pytest.raises(ValueError):
        CostLedger(tmp_path / "x.jsonl", cap_usd=0)


def test_load_api_key_reads_only_the_named_line(tmp_path):
    env = tmp_path / ".env"
    env.write_text("OTHER=1\nexport OPENROUTER_API_KEY='sk-test'\n")
    assert load_api_key(env) == "sk-test"
    env.write_text("OPENROUTER_API_KEY=\n")
    with pytest.raises(OpenRouterError, match="missing_key"):
        load_api_key(env)


def test_video_part_keeps_youtube_urls_and_encodes_files(tmp_path):
    url = "https://www.youtube.com/shorts/abcdefghijk"
    assert video_part(url) == {"type": "video_url", "video_url": {"url": url}}
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"\x00\x01")
    assert video_part(clip)["video_url"]["url"] == "data:video/mp4;base64,AAE="
    with pytest.raises(OpenRouterError):
        video_part(clip, max_bytes=1)


def _client(tmp_path, handler, cap=1.0):
    ledger = CostLedger(tmp_path / "ledger.jsonl", cap_usd=cap)
    return OpenRouterClient("sk-test", ledger, transport=httpx.MockTransport(handler)), ledger


def test_reader_sends_video_pins_ai_studio_and_books_the_cost(tmp_path):
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        assert request.headers["Authorization"] == "Bearer sk-test"
        return httpx.Response(
            200,
            json={
                "model": "google/gemini-x",
                "choices": [
                    {"finish_reason": "stop", "message": {"content": json.dumps(_reading())}}
                ],
                "usage": {"prompt_tokens": 9000, "completion_tokens": 500, "cost": 0.0123},
            },
        )

    client, ledger = _client(tmp_path, handler)
    reader = GeminiVideoReader(client, "google/gemini-x")
    reading, result = reader.read("https://www.youtube.com/shorts/abcdefghijk", "abc")
    assert reading.structure == "story"
    assert result.cost_usd == pytest.approx(0.0123)
    assert ledger.spent() == pytest.approx(0.0123)
    assert seen["provider"] == {"order": ["google-ai-studio"], "allow_fallbacks": False}
    assert seen["response_format"]["type"] == "json_schema"
    assert seen["messages"][1]["content"][1]["type"] == "video_url"


def test_client_records_billed_failures_and_refuses_over_budget(tmp_path):
    def handler(request):
        return httpx.Response(
            400, json={"error": {"message": "bad video"}, "usage": {"cost": 0.01}}
        )

    client, ledger = _client(tmp_path, handler, cap=0.05)
    with pytest.raises(OpenRouterError, match="http_400"):
        client.chat(model="m", messages=[], stage="s", item="i", reserve_usd=0.03)
    assert ledger.spent() == pytest.approx(0.01)
    with pytest.raises(BudgetExceededError):
        client.chat(model="m", messages=[], stage="s", item="i", reserve_usd=0.045)


def test_client_rejects_truncated_answers(tmp_path):
    def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "length", "message": {"content": "{"}}],
                "usage": {"cost": 0.001},
            },
        )

    client, _ = _client(tmp_path, handler)
    with pytest.raises(OpenRouterError, match="truncated"):
        client.chat(model="m", messages=[], stage="s", item="i", reserve_usd=0.01)
