"""What a brief asks of a clip and what is left to do. No HTTP, database or storage here."""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contracts import CaptionTheme

Text = Annotated[str, Field(min_length=1, max_length=200)]
Status = Literal["compliant", "to_complete", "non_compliant"]
Action = Literal["add_to_publication_text", "check"]

# The worker has stored every word of each passage since the release of 4 October 2026.
# An older clip may only have the beginning of them.
ALL_WORDS_SINCE = datetime(2026, 10, 5, tzinfo=UTC)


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
    status: Status
    reason: str
    # What a person has left to do, and the words, tags or topics it is about.
    action: Action | None = None
    items: tuple[str, ...] = ()


@dataclass(frozen=True)
class ComplianceReport:
    status: Status | None  # None: the brief asks nothing of a clip.
    rules: dict[str, RuleResult]


def _measured(respected: bool, reason: str) -> RuleResult:
    return RuleResult("compliant" if respected else "non_compliant", reason)


def _check(reason: str, *items: str) -> RuleResult:
    return RuleResult("to_complete", reason, "check", items)


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    value = float(value)
    return value if math.isfinite(value) and value >= 0 else None


def _normal(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\u2019", "'")
    return " ".join(text.casefold().split())


def _plain(text: str) -> str:
    """Without accents: "Téléphone" and "telephone" are the same."""
    letters = unicodedata.normalize("NFKD", _normal(text))
    return "".join(letter for letter in letters if not unicodedata.combining(letter))


def _contains(text: str, phrase: str) -> bool:
    pattern = r"(?<!\w)" + re.escape(_normal(phrase)) + r"(?!\w)"
    return re.search(pattern, _normal(text)) is not None


@lru_cache(maxsize=64)
def _patterns(words: tuple[str, ...]) -> tuple[re.Pattern[str], re.Pattern[str]]:
    """The forbidden words as written, and their plurals, feminines or missing accents.

    One expression for all of them: a dashboard reads thousands of clips at once.
    """
    exact = "|".join(re.escape(_normal(word)) for word in sorted(words, key=len, reverse=True))
    stems = {re.sub(r"(?<=\w{3})[sx]$", "", _plain(word)) for word in words}
    close = "|".join(re.escape(stem) for stem in sorted(stems, key=len, reverse=True))
    return (
        re.compile(rf"(?<!\w)(?:{exact})(?!\w)"),
        re.compile(rf"(?<!\w)(?:{close})(?:es?|s|x)?(?!\w)"),
    )


def _found(pattern: re.Pattern[str], text: str) -> tuple[str, ...]:
    return tuple(sorted(set(pattern.findall(text))))


def _duration(clip: Mapping[str, Any]) -> float | None:
    measured = _number(clip.get("rendered_duration_seconds"))
    segments = clip.get("segments")
    if measured is None and (not isinstance(segments, list) or len(segments) <= 1):
        # With several passages this column is their span in the source, not the length.
        measured = _number(clip.get("duration_seconds"))
    return measured


def _speech(clip: Mapping[str, Any]) -> tuple[str, bool]:
    """What is said in the clip, and whether that is every word of it."""
    segments = clip.get("segments")
    passages = [
        passage.get("transcript_excerpt") if isinstance(passage, dict) else None
        for passage in (segments if isinstance(segments, list) else [])
    ]
    made = clip.get("created_at")
    if not passages or not all(passages):
        passages.append(clip.get("transcript_excerpt"))
        made = None
    return " ".join(filter(None, passages)), made is not None and made >= ALL_WORDS_SINCE


def _forbidden_words(clip: Mapping[str, Any], words: list[str]) -> RuleResult:
    exact, close = _patterns(tuple(words))
    speech, complete = _speech(clip)
    if said := _found(exact, _normal(speech)):
        reason = f"Forbidden words said in the clip: {', '.join(said)}."
        return RuleResult("non_compliant", reason, items=said)
    # The suggested hook can end up on screen.
    if suspects := _found(close, _plain(f"{speech} | {clip.get('hook_text') or ''}")):
        return _check(f"Close to a forbidden word: {', '.join(suspects)}.", *suspects)
    if not complete:
        return _check("Listen for forbidden words: part of what is said is not stored.")
    return RuleResult("compliant", "No forbidden word is said in the clip.")


def check_clip_compliance(clip: Mapping[str, Any], rules: BriefRules) -> ComplianceReport:
    """Only the video can breach a brief, and only on evidence.

    What a brief wants in the publication text is not missing from the clip: it is added
    when the clip is published, publication_text() writes it. What nothing stored can
    prove is left to a person. clip_count is asked of the campaign, not of each clip.
    """
    results: dict[str, RuleResult] = {}
    duration = _duration(clip)
    for name, limit, sign in (
        ("min_duration_seconds", rules.min_duration_seconds, ">="),
        ("max_duration_seconds", rules.max_duration_seconds, "<="),
    ):
        if limit is not None and duration is None:
            results[name] = _check("Check the length: it was not measured.")
        elif limit is not None:
            respected = duration >= limit if sign == ">=" else duration <= limit
            results[name] = _measured(
                respected, f"Measured duration: {duration:g}s; required {sign} {limit:g}s."
            )
    if rules.formats:
        width, height = _number(clip.get("width")), _number(clip.get("height"))
        if not width or not height:
            results["formats"] = _check("Check the format: it was not measured.")
        else:
            ratios = [int(w) / int(h) for w, h in (name.split(":") for name in rules.formats)]
            results["formats"] = _measured(
                any(abs(width / height - ratio) < 0.001 for ratio in ratios),
                f"Measured frame: {width:g}x{height:g}; required {' or '.join(rules.formats)}.",
            )
    if rules.forbidden_words:
        results["forbidden_words"] = _forbidden_words(clip, rules.forbidden_words)
    for name, wanted in (
        ("required_hashtags", rules.required_hashtags),
        ("required_mentions", rules.required_mentions),
        ("call_to_action", [rules.call_to_action] if rules.call_to_action else []),
        ("partnership_mention", [rules.partnership_mention] if rules.partnership_mention else []),
    ):
        if wanted:
            results[name] = RuleResult(
                "to_complete",
                f"Add to the publication text: {', '.join(wanted)}.",
                "add_to_publication_text",
                tuple(wanted),
            )
    for name, label, expected in (
        ("forbidden_topics", "Check that these topics are absent", rules.forbidden_topics),
        ("caption_style", "Check the subtitle style", [rules.caption_style]),
        ("language", "Check the language", [rules.language]),
    ):
        if any(expected):
            results[name] = _check(f"{label}: {', '.join(expected)}.", *expected)
    states = {result.status for result in results.values()}
    worst = next((s for s in ("non_compliant", "to_complete", "compliant") if s in states), None)
    return ComplianceReport(worst, results)


def publication_text(clip: Mapping[str, Any], rules: BriefRules) -> str:
    """The text to publish with the clip, ready to copy, with all the brief wants in it.

    The partnership mention comes first: applications cut a text after a line or two.
    """
    close = _patterns(tuple(rules.forbidden_words))[1] if rules.forbidden_words else None
    opening = next(
        (
            " ".join(line.split())
            for line in (clip.get("title"), clip.get("hook_text"))
            if line and not (close and close.search(_plain(line)))
        ),
        None,
    )
    text = ""
    for group in (
        [rules.partnership_mention],
        [opening],
        [rules.call_to_action],
        rules.required_mentions,
        rules.required_hashtags,
    ):
        line = ""
        for phrase in group:
            if phrase and not _contains(f"{text} {line}", phrase):
                line = f"{line} {phrase}".strip()
        text = "\n".join(filter(None, (text, line)))
    return text
