"""Deterministic compliance checks. No HTTP, database, storage or FastAPI dependency."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contracts import CaptionTheme

Text = Annotated[str, Field(min_length=1, max_length=200)]


class BriefRules(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, str_strip_whitespace=True, allow_inf_nan=False
    )
    min_duration_seconds: float | None = Field(default=None, ge=0, le=3600)
    max_duration_seconds: float | None = Field(default=None, gt=0, le=3600)
    formats: list[Literal["9:16", "1:1", "4:5", "16:9"]] = Field(default_factory=list, max_length=4)
    required_hashtags: list[Annotated[str, Field(pattern=r"^#\w+$", max_length=100)]] = Field(
        default_factory=list, max_length=50
    )
    required_mentions: list[Annotated[str, Field(pattern=r"^@[\w.]+$", max_length=100)]] = Field(
        default_factory=list, max_length=50
    )
    forbidden_words: list[Text] = Field(default_factory=list, max_length=100)
    forbidden_topics: list[Text] = Field(default_factory=list, max_length=50)
    call_to_action: Text | None = None
    partnership_mention: Text | None = None
    clip_count: int | None = Field(default=None, ge=1, le=10000)
    caption_style: CaptionTheme | None = None
    language: Annotated[str, Field(pattern=r"^[a-z]{2}(?:-[A-Z]{2})?$")] | None = None

    @model_validator(mode="after")
    def duration_range(self):
        if (
            self.min_duration_seconds is not None
            and self.max_duration_seconds is not None
            and self.min_duration_seconds > self.max_duration_seconds
        ):
            raise ValueError("Minimum duration exceeds maximum duration")
        return self


@dataclass(frozen=True)
class RuleResult:
    status: Literal["ok", "ko", "not_verifiable"]
    reason: str
    applies: bool = True


@dataclass(frozen=True)
class ComplianceReport:
    status: Literal["ok", "ko", "not_verifiable"]
    rules: dict[str, RuleResult]


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    value = float(value)
    return value if math.isfinite(value) and value >= 0 else None


def _contains(text: str, token: str) -> bool:
    return (
        re.search(r"(?<!\w)" + re.escape(token.casefold()) + r"(?!\w)", text.casefold()) is not None
    )


def _result(condition: bool, reason: str) -> RuleResult:
    return RuleResult("ok" if condition else "ko", reason)


def check_clip_compliance(clip: Mapping[str, Any], rules: BriefRules) -> ComplianceReport:
    """Evaluate stored evidence without treating missing metadata as a passed check.

    ``hook_text`` is the current draft publication text. ``transcript_excerpt``
    can prove a forbidden-word hit, but only ``transcript_complete`` can prove
    absence. Topics, actual caption theme and detected language need explicit
    evidence; a requested brand-kit style is never evidence of the final render.
    """
    results = {
        name: RuleResult("not_verifiable", "Rule not configured.", False)
        for name in BriefRules.model_fields
    }
    unknown = RuleResult("not_verifiable", "Required evidence is unavailable.")
    duration = _number(clip.get("rendered_duration_seconds"))
    if duration is None:
        segments = clip.get("segments")
        if not isinstance(segments, list) or len(segments) <= 1:
            duration = _number(clip.get("duration_seconds"))
    for key, threshold, minimum in (
        ("min_duration_seconds", rules.min_duration_seconds, True),
        ("max_duration_seconds", rules.max_duration_seconds, False),
    ):
        if threshold is not None:
            results[key] = (
                unknown
                if duration is None
                else _result(
                    duration >= threshold if minimum else duration <= threshold,
                    f"Measured duration: {duration:g}s; "
                    f'required {">=" if minimum else "<="} {threshold:g}s.',
                )
            )
    if rules.formats:
        width, height = _number(clip.get("width")), _number(clip.get("height"))
        if not width or not height:
            results["formats"] = unknown
        else:
            matches = any(
                abs(width / height - int(fmt.split(":")[0]) / int(fmt.split(":")[1])) < 0.001
                for fmt in rules.formats
            )
            results["formats"] = _result(matches, f"Measured frame: {width:g}x{height:g}.")
    publication = clip.get("publication_text", clip.get("hook_text"))
    for key, required in (
        ("required_hashtags", rules.required_hashtags),
        ("required_mentions", rules.required_mentions),
    ):
        if required:
            if not isinstance(publication, str):
                results[key] = unknown
            else:
                missing = [token for token in required if not _contains(publication, token)]
                results[key] = _result(
                    not missing,
                    (
                        "Missing: " + ", ".join(missing)
                        if missing
                        else "All required tokens occur in the draft publication text."
                    ),
                )
    for key, value in (
        ("call_to_action", rules.call_to_action),
        ("partnership_mention", rules.partnership_mention),
    ):
        if value is not None:
            results[key] = (
                unknown
                if not isinstance(publication, str)
                else _result(
                    " ".join(value.casefold().split()) in " ".join(publication.casefold().split()),
                    "Exact required phrase checked in the draft publication text.",
                )
            )
    if rules.forbidden_words:
        speech = clip.get("transcript_text", clip.get("transcript_excerpt"))
        evidence = " ".join(value for value in (publication, speech) if isinstance(value, str))
        hits = [word for word in rules.forbidden_words if _contains(evidence, word)]
        if hits:
            results["forbidden_words"] = RuleResult(
                "ko", "Forbidden words found: " + ", ".join(hits)
            )
        elif isinstance(speech, str) and clip.get("transcript_complete") is True:
            results["forbidden_words"] = RuleResult(
                "ok", "No forbidden words in the complete stored transcript and draft text."
            )
        else:
            results["forbidden_words"] = RuleResult(
                "not_verifiable", "An excerpt cannot prove absence from the complete clip."
            )
    if rules.forbidden_topics:
        topics = clip.get("topics")
        if not isinstance(topics, list) or any(not isinstance(topic, str) for topic in topics):
            results["forbidden_topics"] = unknown
        else:
            hits = set(t.casefold() for t in topics) & set(
                t.casefold() for t in rules.forbidden_topics
            )
            results["forbidden_topics"] = _result(
                not hits,
                (
                    "Forbidden topics: " + ", ".join(sorted(hits))
                    if hits
                    else "No forbidden topics in the supplied classification."
                ),
            )
    if rules.clip_count is not None:
        count = clip.get("campaign_clip_count")
        results["clip_count"] = (
            unknown
            if type(count) is not int
            else _result(
                count == rules.clip_count, f"{count} completed clips; expected {rules.clip_count}."
            )
        )
    if rules.caption_style is not None:
        style = clip.get("caption_theme")
        results["caption_style"] = (
            unknown
            if style is None
            else _result(
                style == rules.caption_style, "Stored rendered caption theme compared to the brief."
            )
        )
    if rules.language is not None:
        language = clip.get("language")
        if not isinstance(language, str):
            results["language"] = unknown
        else:
            actual = language if "-" in rules.language else language.split("-")[0]
            results["language"] = _result(
                actual.casefold() == rules.language.casefold(),
                "Detected language compared to the brief.",
            )
    applicable = [value.status for value in results.values() if value.applies]
    status = (
        "ko"
        if "ko" in applicable
        else "not_verifiable" if not applicable or "not_verifiable" in applicable else "ok"
    )
    return ComplianceReport(status, results)
