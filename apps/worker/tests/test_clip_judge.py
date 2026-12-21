"""Clip judge: strict JSON verdicts, mocked providers only (no paid call)."""

import json

import httpx
import pytest
import structlog

from app.pipeline import runner
from app.pipeline.clip_judge import ClipJudgeError, judge_clip, parse_verdict
from app.providers import openrouter
from app.providers.base import LLMCallResult
from app.providers.openrouter import OpenRouterProvider

GOOD = {
    "publishable": True,
    "hook_0_3s": True,
    "cut_mid_sentence": False,
    "framing_ok": True,
    "caption_overlap": False,
    "reason": "Clear hook and a complete thought.",
}


class FakeProvider:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    async def video_json(self, **kwargs):
        self.calls.append(kwargs)
        return LLMCallResult(payload=self.payload, tokens_in=900, tokens_out=40, model="m")


@pytest.fixture
def clip(tmp_path):
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42fake")
    return str(path)


async def test_valid_verdict_is_returned_with_usage(clip):
    provider = FakeProvider(GOOD)
    verdict = await judge_clip(clip, provider=provider, model="judge-model")
    assert verdict.publishable is True and verdict.cut_mid_sentence is False
    assert (verdict.tokens_in, verdict.tokens_out) == (900, 40)
    assert provider.calls[0]["model"] == "judge-model"
    assert provider.calls[0]["video_mp4"].startswith(b"\x00\x00\x00\x18ftyp")


@pytest.mark.parametrize(
    "payload",
    [
        [GOOD],
        {k: v for k, v in GOOD.items() if k != "framing_ok"},
        {**GOOD, "score": 7},
        {**GOOD, "publishable": "true"},
        {**GOOD, "hook_0_3s": 1},
        {**GOOD, "reason": "   "},
    ],
)
async def test_non_strict_answers_are_rejected(clip, payload):
    with pytest.raises(ClipJudgeError):
        await judge_clip(clip, provider=FakeProvider(payload), model="m")


async def test_oversized_or_empty_clip_is_not_sent(tmp_path):
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    provider = FakeProvider(GOOD)
    with pytest.raises(ClipJudgeError):
        await judge_clip(str(empty), provider=provider, model="m")
    big = tmp_path / "big.mp4"
    big.write_bytes(b"x" * 2048)
    with pytest.raises(ClipJudgeError):
        await judge_clip(str(big), provider=provider, model="m", max_video_mb=0.001)
    assert provider.calls == []


def test_parse_trims_reason():
    assert parse_verdict({**GOOD, "reason": "  ok  "})["reason"] == "ok"


async def test_runner_judge_is_off_by_default(monkeypatch, clip):
    def boom(*_a, **_k):
        raise AssertionError("judge must not be called when disabled")

    monkeypatch.setattr(runner, "judge_clip", boom)
    monkeypatch.setattr(runner, "OpenRouterProvider", boom)
    assert runner.get_settings().clip_judge_enabled is False
    assert await runner._advisory_clip_verdict(clip, log_ctx=structlog.get_logger()) is None


async def test_openrouter_sends_native_video(monkeypatch):
    requests = []

    async def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(GOOD)}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 5},
            },
        )

    provider = OpenRouterProvider()
    monkeypatch.setattr(
        provider,
        "_client",
        lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="https://example.com"
        ),
    )
    monkeypatch.setattr(openrouter.asyncio, "sleep", lambda *_: None)
    result = await provider.video_json(
        model="google/gemini-3.8-flash", system="s", user_text="u", video_mp4=b"mp4"
    )
    assert result.payload == GOOD
    part = requests[0]["messages"][1]["content"][0]
    assert part["type"] == "video_url"
    assert part["video_url"]["url"].startswith("data:video/mp4;base64,")
    assert requests[0]["max_tokens"] >= 6000


def _enabled(monkeypatch, **overrides):
    settings = runner.get_settings().model_copy(
        update={"clip_judge_enabled": True, "openrouter_api_key": "test-key", **overrides}
    )
    monkeypatch.setattr(runner, "get_settings", lambda: settings)
    return settings


async def test_observation_verdict_is_a_complete_record(monkeypatch, clip):
    _enabled(monkeypatch)
    from app.pipeline.clip_judge import ClipVerdict

    async def fake_judge(path, **kwargs):
        assert path == clip  # small clip: sent as delivered
        return ClipVerdict(**GOOD, model="judge-model", tokens_in=900, tokens_out=40)

    monkeypatch.setattr(runner, "judge_clip", fake_judge)
    monkeypatch.setattr(runner, "OpenRouterProvider", lambda: object())
    record = await runner._advisory_clip_verdict(clip, log_ctx=structlog.get_logger())
    assert record["status"] == "ok" and record["mode"] == "observation_only"
    assert record["publishable"] is True and record["input_media"] == "original"
    assert (record["tokens_in"], record["tokens_out"]) == (900, 40)


async def test_failed_judge_is_recorded_not_swallowed(monkeypatch, clip, capsys):
    _enabled(monkeypatch)

    async def broken(*_a, **_k):
        raise ClipJudgeError("judge answer keys mismatch")

    monkeypatch.setattr(runner, "judge_clip", broken)
    monkeypatch.setattr(runner, "OpenRouterProvider", lambda: object())
    record = await runner._advisory_clip_verdict(clip, log_ctx=structlog.get_logger())
    assert record == {
        "mode": "observation_only", "model": runner.get_settings().clip_judge_model,
        "status": "failed", "error_type": "ClipJudgeError",
    }
    assert "pipeline.clip_judge_failed" in capsys.readouterr().out


async def test_enabled_judge_without_key_says_so(monkeypatch, clip):
    _enabled(monkeypatch, openrouter_api_key="")
    record = await runner._advisory_clip_verdict(clip, log_ctx=structlog.get_logger())
    assert record["status"] == "failed" and record["error_type"] == "missing_openrouter_key"


def test_manifest_amendment_adds_and_never_overwrites(tmp_path):
    manifest = tmp_path / "clip.manifest.json"
    manifest.write_text(json.dumps({"edl": {}}))
    runner._amend_manifest(str(manifest), {"clip_judge": {"status": "disabled"}})
    assert json.loads(manifest.read_text())["clip_judge"] == {"status": "disabled"}
    with pytest.raises(RuntimeError):
        runner._amend_manifest(str(manifest), {"edl": None})


@pytest.mark.skipif(__import__("shutil").which("ffmpeg") is None, reason="ffmpeg required")
async def test_oversized_clip_is_judged_through_a_720p_proxy(tmp_path):
    import asyncio

    from app.pipeline.clip_judge import prepare_judge_input
    from app.pipeline.ffmpeg import probe_media

    big = tmp_path / "clip.mp4"
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30:duration=2",
        "-f", "lavfi", "-i", "sine=duration=2", "-shortest",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "10", "-c:a", "aac", str(big),
    )
    assert await proc.wait() == 0
    small, kind = await prepare_judge_input(str(big), max_video_mb=1000, proxy_path="unused")
    assert (small, kind) == (str(big), "original")
    proxy = tmp_path / "clip.judge-input.mp4"
    sent, kind = await prepare_judge_input(str(big), max_video_mb=0.01, proxy_path=str(proxy))
    assert kind == "720p_judge_proxy" and sent == str(proxy)
    probe = await probe_media(sent)
    assert probe.height == 720 and probe.has_audio
    assert abs(probe.duration_seconds - 2.0) < 0.1
