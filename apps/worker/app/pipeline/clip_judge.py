"""Judge a rendered clip by sending it to a model as native video.

Off by default (``CLIP_JUDGE_ENABLED``): one paid call per delivered clip. The
model comes from the ``clip_judge`` stage of models.lock.toml. The verdict is
observation only: the runner records it in the clip manifest and in
clips.segments, and it never blocks, reorders or retries a delivery.

The answer must be strict JSON with exactly these keys:

    {"publishable": bool, "hook_0_3s": bool, "cut_mid_sentence": bool,
     "framing_ok": bool, "caption_overlap": bool, "reason": str}
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

from ..providers.base import LLMCallResult
from ..settings import get_settings
from .ffmpeg import _run

JUDGE_SYSTEM_PROMPT = """You review a short vertical video clip cut from a longer video.
Watch the whole clip, with sound. Answer with one JSON object and nothing else:
{"publishable": true|false, "hook_0_3s": true|false, "cut_mid_sentence": true|false,
 "framing_ok": true|false, "caption_overlap": true|false, "reason": "<one sentence>"}
- publishable: a social media editor would post this clip as is.
- hook_0_3s: the first 3 seconds give a clear reason to keep watching.
- cut_mid_sentence: the clip starts or ends in the middle of a sentence or word.
- framing_ok: the speaker or subject is fully and correctly framed, no black bars
  or cropped faces.
- caption_overlap: burned-in captions overlap each other, a face, or on-screen text.
- reason: the main reason for the publishable verdict."""

JUDGE_USER_PROMPT = "Judge this clip."

_FIELDS: dict[str, type] = {
    "publishable": bool,
    "hook_0_3s": bool,
    "cut_mid_sentence": bool,
    "framing_ok": bool,
    "caption_overlap": bool,
    "reason": str,
}


class ClipJudgeError(RuntimeError):
    pass


class VideoJudgeProvider(Protocol):
    async def video_json(
        self,
        *,
        model: str,
        system: str,
        user_text: str,
        video_mp4: bytes,
        max_tokens: int = ...,
        temperature: float = ...,
    ) -> LLMCallResult: ...


@dataclass(frozen=True)
class ClipVerdict:
    publishable: bool
    hook_0_3s: bool
    cut_mid_sentence: bool
    framing_ok: bool
    caption_overlap: bool
    reason: str
    model: str = ""
    tokens_in: int = 0
    tokens_out: int = 0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_verdict(payload: Any) -> dict[str, Any]:
    """Validate the judge answer strictly: exact keys, exact types."""
    if not isinstance(payload, dict):
        raise ClipJudgeError("judge answer is not a JSON object")
    keys = set(payload)
    if keys != set(_FIELDS):
        missing = sorted(set(_FIELDS) - keys)
        extra = sorted(keys - set(_FIELDS))
        raise ClipJudgeError(f"judge answer keys mismatch: missing={missing} extra={extra}")
    for key, kind in _FIELDS.items():
        # bool is checked exactly: 0/1 or "true" are rejected.
        if type(payload[key]) is not kind:
            raise ClipJudgeError(f"judge field '{key}' must be {kind.__name__}")
    reason = payload["reason"].strip()
    if not reason:
        raise ClipJudgeError("judge reason is empty")
    return {**payload, "reason": reason[:500]}


async def call_native_video_judge(
    clip_path: str,
    *,
    provider: VideoJudgeProvider,
    model: str,
    max_video_mb: float = 18.0,
    system_prompt: str = JUDGE_SYSTEM_PROMPT,
    user_prompt: str = JUDGE_USER_PROMPT,
    max_tokens: int = 1024,
) -> LLMCallResult:
    """Shared native-video IO for the production, B0 observation and montage
    viewer rubrics."""
    data = Path(clip_path).read_bytes()
    if not data:
        raise ClipJudgeError("clip file is empty")
    if len(data) > max_video_mb * 1024 * 1024:
        raise ClipJudgeError(f"clip exceeds {max_video_mb} MB judge limit")
    return await provider.video_json(
        model=model,
        system=system_prompt,
        user_text=user_prompt,
        video_mp4=data,
        max_tokens=max_tokens,
        temperature=0.0,
    )


async def judge_clip(
    clip_path: str,
    *,
    provider: VideoJudgeProvider,
    model: str,
    max_video_mb: float = 18.0,
) -> ClipVerdict:
    result = await call_native_video_judge(
        clip_path, provider=provider, model=model, max_video_mb=max_video_mb
    )
    fields = parse_verdict(result.payload)
    return ClipVerdict(
        **fields,
        model=result.model or model,
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
    )


async def prepare_judge_input(
    clip_path: str, *, max_video_mb: float, proxy_path: str
) -> tuple[str, str]:
    """(path to send, "original" | "720p_judge_proxy").

    A delivered clip above the inline limit (CRF 18 at 1080x1920 often is) is
    judged through a 720p proxy with the full audio and duration; the
    delivered file itself is never touched. The proxy is the caller's to
    delete.
    """
    if Path(clip_path).stat().st_size <= max_video_mb * 1024 * 1024:
        return clip_path, "original"
    code, _, err = await _run([
        get_settings().ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y",
        "-i", clip_path, "-vf", "scale=-2:720", "-c:v", "libx264", "-preset", "fast",
        "-crf", "24", "-maxrate", "1500k", "-bufsize", "3000k",
        "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", proxy_path,
    ])
    if code != 0 or not Path(proxy_path).is_file():
        raise ClipJudgeError(f"judge proxy failed: {err.strip()[-200:]}")
    return proxy_path, "720p_judge_proxy"
