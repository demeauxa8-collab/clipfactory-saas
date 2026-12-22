"""Strict reading of one short video, as returned by a native video model.

Sentinels instead of nulls (empty string, -1) keep the JSON schema inside the
subset every Gemini route accepts. ``ShortReading`` converts them back to None.
"""

from __future__ import annotations

import math
from itertools import pairwise
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

HOOK_FORMULAS = (
    "mistake",
    "counterintuitive",
    "transformation",
    "warning",
    "secret",
    "other",
    "none",
)
OPENINGS = (
    "cold_open",
    "payoff_first",
    "question",
    "bold_claim",
    "visual_break",
    "greeting_or_intro",
    "other",
)
ZOOM_STYLES = ("none", "cut_zoom", "progressive", "mixed")
CAPTION_CASES = ("upper", "sentence", "lower", "none")
POSITIONS = ("top", "middle", "bottom", "none")
LAYOUTS = ("single_face", "split_screen", "wide_shot", "screen_or_other")
STRUCTURES = ("setup_payoff", "story", "list", "question_answer", "monologue", "skit", "other")
ENDINGS = ("punchline", "loop", "call_to_action", "abrupt", "other")

_FIELDS: dict[str, dict[str, Any]] = {
    "duration_s": {"type": "number", "description": "Total duration in seconds."},
    "language": {"type": "string", "description": "ISO 639-1 code of the speech."},
    "hook_text_on_screen": {
        "type": "string",
        "description": "Exact overlay text visible during the first 3 seconds that is NOT a "
        "transcription of the speech (title, hook banner). Empty string if none.",
    },
    "hook_text_visible_until_s": {
        "type": "number",
        "description": "When that overlay disappears, in seconds. -1 if there is none.",
    },
    "hook_text_position": {"type": "string", "enum": list(POSITIONS)},
    "spoken_first_3s": {
        "type": "string",
        "description": "Verbatim words spoken between 0.0 and 3.0 s, in the original language. "
        "Empty string if nobody speaks.",
    },
    "speech_starts_s": {
        "type": "number",
        "description": "Second at which speech starts. -1 if there is no speech.",
    },
    "hook_formula": {"type": "string", "enum": list(HOOK_FORMULAS)},
    "hook_reveals_payoff": {
        "type": "boolean",
        "description": "True if the first 3 seconds already give away the conclusion.",
    },
    "hook_has_number": {"type": "boolean"},
    "hook_has_stakes": {
        "type": "boolean",
        "description": "True if the opening states what the viewer gains or loses.",
    },
    "opening_technique": {"type": "string", "enum": list(OPENINGS)},
    "first_frame": {
        "type": "string",
        "description": "One short sentence describing the very first frame.",
    },
    "cut_times_s": {
        "type": "array",
        "items": {"type": "number"},
        "description": "Time of EVERY visible cut, camera change, jump cut or zoom jump, in "
        "order, to the tenth of a second. Empty list if the video is one continuous shot.",
    },
    "zoom_count": {"type": "integer", "description": "Number of zoom-ins or punch-ins."},
    "zoom_style": {"type": "string", "enum": list(ZOOM_STYLES)},
    "captions_present": {"type": "boolean", "description": "Burned-in speech captions."},
    "caption_case": {"type": "string", "enum": list(CAPTION_CASES)},
    "caption_words_per_group": {
        "type": "number",
        "description": "Typical number of words displayed at once. 0 if no captions.",
    },
    "caption_emphasis_color": {
        "type": "string",
        "description": "Colour used to highlight words, in English. Empty string if none.",
    },
    "caption_position": {"type": "string", "enum": list(POSITIONS)},
    "broll_count": {
        "type": "integer",
        "description": "Number of inserted cutaway shots that are not the speaker.",
    },
    "music": {"type": "boolean", "description": "Background music audible."},
    "layout": {"type": "string", "enum": list(LAYOUTS)},
    "structure": {"type": "string", "enum": list(STRUCTURES)},
    "ending": {"type": "string", "enum": list(ENDINGS)},
    "summary": {"type": "string", "description": "One sentence: what happens in the video."},
}

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": _FIELDS,
    "required": list(_FIELDS),
    "additionalProperties": False,
}


class ShortReading(BaseModel):
    """Validated model reading. Sentinels become None; ranges are enforced."""

    model_config = ConfigDict(extra="forbid")

    duration_s: float = Field(gt=0, le=600)
    language: str = Field(max_length=12)
    hook_text_on_screen: str | None
    hook_text_visible_until_s: float | None
    hook_text_position: Literal[POSITIONS]  # type: ignore[valid-type]
    spoken_first_3s: str
    speech_starts_s: float | None
    hook_formula: Literal[HOOK_FORMULAS]  # type: ignore[valid-type]
    hook_reveals_payoff: bool
    hook_has_number: bool
    hook_has_stakes: bool
    opening_technique: Literal[OPENINGS]  # type: ignore[valid-type]
    first_frame: str = Field(max_length=400)
    cut_times_s: list[float] = Field(max_length=400)
    zoom_count: int = Field(ge=0, le=300)
    zoom_style: Literal[ZOOM_STYLES]  # type: ignore[valid-type]
    captions_present: bool
    caption_case: Literal[CAPTION_CASES]  # type: ignore[valid-type]
    caption_words_per_group: float = Field(ge=0, le=40)
    caption_emphasis_color: str | None
    caption_position: Literal[POSITIONS]  # type: ignore[valid-type]
    broll_count: int = Field(ge=0, le=300)
    music: bool
    layout: Literal[LAYOUTS]  # type: ignore[valid-type]
    structure: Literal[STRUCTURES]  # type: ignore[valid-type]
    ending: Literal[ENDINGS]  # type: ignore[valid-type]
    summary: str = Field(max_length=600)
    # Set by ``anchored``, not by the model.
    cuts_dropped: int = 0

    @field_validator("hook_text_on_screen", "caption_emphasis_color", mode="before")
    @classmethod
    def _empty_to_none(cls, value: Any) -> Any:
        if isinstance(value, str):
            value = " ".join(value.split())
            return value or None
        return value

    @field_validator("cut_times_s")
    @classmethod
    def _sorted_cuts(cls, value: list[float]) -> list[float]:
        if any(not math.isfinite(t) or t < 0 for t in value):
            raise ValueError("invalid_cut_time")
        # Models sometimes repeat a cut; two cuts closer than 80 ms are one event.
        merged: list[float] = []
        for t in sorted(value):
            if not merged or t - merged[-1] >= 0.08:
                merged.append(round(t, 3))
        return merged

    @field_validator("hook_text_visible_until_s", "speech_starts_s", mode="before")
    @classmethod
    def _negative_to_none(cls, value: Any) -> Any:
        if isinstance(value, int | float):
            if not math.isfinite(value):
                raise ValueError("non_finite")
            if value < 0:
                return None
        return value

    @property
    def cut_count(self) -> int:
        return len(self.cut_times_s)

    @property
    def first_cut_s(self) -> float | None:
        return self.cut_times_s[0] if self.cut_times_s else None

    @property
    def cuts_per_10s(self) -> float:
        return self.cut_count / self.duration_s * 10

    @property
    def median_shot_s(self) -> float:
        """Median shot length, the edges of the video included."""
        edges = [0.0, *(t for t in self.cut_times_s if t < self.duration_s), self.duration_s]
        shots = sorted(b - a for a, b in pairwise(edges) if b > a)
        middle = len(shots) // 2
        return shots[middle] if len(shots) % 2 else (shots[middle - 1] + shots[middle]) / 2

    def anchored(self, true_duration_s: float | None) -> ShortReading:
        """Replace the model's duration by the platform's and drop times past the end.

        The model sometimes misreads the length while its timestamps are right; the
        platform duration is the authority. Dropped cuts are counted, never hidden.
        """
        if not true_duration_s or true_duration_s <= 0:
            return self
        end = true_duration_s + 0.5
        kept = [t for t in self.cut_times_s if t <= end]
        visible = self.hook_text_visible_until_s
        return self.model_copy(
            update={
                "duration_s": float(true_duration_s),
                "cut_times_s": kept,
                "cuts_dropped": self.cuts_dropped + len(self.cut_times_s) - len(kept),
                "hook_text_visible_until_s": (
                    min(visible, float(true_duration_s)) if visible is not None else None
                ),
                "speech_starts_s": (
                    self.speech_starts_s
                    if self.speech_starts_s is None or self.speech_starts_s <= end
                    else None
                ),
            }
        )

    def checked(self) -> ShortReading:
        """Cross-field coherence; raises on an internally inconsistent reading."""
        for name in ("hook_text_visible_until_s", "speech_starts_s"):
            value = getattr(self, name)
            if value is not None and value > self.duration_s + 1.0:
                raise ValueError(f"{name}_after_end")
        if self.cut_times_s and self.cut_times_s[-1] > self.duration_s + 1.0:
            raise ValueError("cut_after_end")
        if not self.captions_present and self.caption_words_per_group:
            raise ValueError("caption_words_without_captions")
        return self
