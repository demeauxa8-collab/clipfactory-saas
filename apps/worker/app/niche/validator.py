"""Deterministic output contract; numbers are joined from API evidence only."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..log_sanitize import EMAIL_RE
from ..safety import sanitize_text
from .models import Evidence, ResearchError

_NUMBERS = re.compile(
    r"\d|[%‰]|\b(?:zero|zéro|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|"
    r"million|billion|trillion|percent|percentage|dozen|deux|trois|quatre|cinq|"
    r"sept|huit|neuf|dix|onze|douze|treize|quatorze|quinze|seize|vingt|"
    r"trente|quarante|cinquante|soixante|cent|cents|mille|milliers|millions|"
    r"milliard|milliards|pourcent|pourcentage|moitié|half|double|triple|k|"
    r"hundreds|thousands|billions|trillions|dozens|centaines?|dizaines?|douzaines?|"
    r"first|second|third|fourth|premi[eè]re?|deuxi[eè]me|troisi[eè]me)\b",
    re.IGNORECASE,
)


# This module's own prompt fences; sanitize_text already defuses the dash runs.
_FENCE = re.compile(r"\b(?:BEGIN|END)\s+NICHE\s+(?:DATA|CONTEXT)\b", re.IGNORECASE)
# Creators publish contact details for sponsors, not for this product to store.
_CONTACT_DETAILS = re.compile(
    rf"{EMAIL_RE.pattern}"
    r"|\b(?:https?://|www\.)\S+"
    r"|(?<![\d+])0[1-9](?:[ .-]?\d{2}){4}(?!\d)"
    r"|\+\d{1,3}(?:[ .()-]*\d){7,12}(?!\d)",
    re.IGNORECASE,
)


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        self.parts.append(" ")
        if tag in ("script", "style"):
            self.hidden += 1

    def handle_endtag(self, tag):
        self.parts.append(" ")
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_untrusted_text(value: str, max_chars: int = 500) -> str:
    """Third-party text, safe to store, show and put in a prompt. Titles stay readable."""
    parser = _TextParser()
    parser.feed(str(value)[:10000])
    # Without close(), the parser keeps back a text ending in "R&B" as a cut entity.
    parser.close()
    # Before the length limit, which could cut an address into an unrecognizable half.
    text = _CONTACT_DETAILS.sub("…", "".join(parser.parts))
    text = _FENCE.sub("[marker]", sanitize_text(text, max_len=10000))
    return " ".join(text.split())[:max_chars].rstrip()


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    category: Literal[
        "pains",
        "desires",
        "objections",
        "terms",
        "slang",
        "avoid_terms",
        "working",
        "hook_patterns",
        "structures",
        "calls_to_action",
        "norms",
        "sensitive",
    ]
    text: str = Field(min_length=1, max_length=400)
    evidence_ids: list[str] = Field(min_length=1, max_length=10)


class SynthesisOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    items: list[Claim] = Field(max_length=100)


def validate_synthesis(
    payload: dict,
    evidence: list[Evidence],
    *,
    max_items: int = 60,
    max_chars: int = 240,
    now: datetime | None = None,
) -> list[dict]:
    try:
        output = SynthesisOutput.model_validate(payload)
    except ValidationError as exc:
        raise ResearchError(
            "niche_invalid_synthesis", "Synthesis does not match the output contract."
        ) from exc
    if len(output.items) > max_items:
        raise ResearchError("niche_invalid_synthesis", "Too many profile items.")
    now = now or datetime.now(UTC)
    sources = {str(e.id): e for e in evidence if e.fetched_at <= now < e.expires_at}
    items = []
    for claim in output.items:
        if (
            len(claim.text) > max_chars
            or _NUMBERS.search(unicodedata.normalize("NFKC", claim.text))
            or any(c.isnumeric() for c in claim.text)
        ):
            raise ResearchError(
                "niche_unsourced_number", "Numbers in generated text are forbidden."
            )
        ids = list(dict.fromkeys(claim.evidence_ids))
        if any(eid not in sources for eid in ids):
            raise ResearchError("niche_invalid_citation", "Unknown or expired evidence reference.")
        text = clean_untrusted_text(claim.text, max_chars)
        if not text:
            raise ResearchError("niche_invalid_synthesis", "Empty profile item.")
        selected = [sources[eid] for eid in ids]
        if claim.category in ("terms", "slang") and not any(
            text.casefold() in f"{e.title} {e.excerpt}".casefold() for e in selected
        ):
            raise ResearchError(
                "niche_invalid_citation", "Vocabulary must occur in the cited evidence."
            )
        if claim.category in ("hook_patterns", "structures", "calls_to_action") and any(
            e.kind == "web_page" for e in selected
        ):
            raise ResearchError("niche_invalid_citation", "Hook patterns require video evidence.")
        if claim.category == "structures" and not any(
            e.analysis.subtitles_status == "available" for e in selected
        ):
            raise ResearchError("niche_invalid_citation", "Structures require timed subtitles.")
        if claim.category == "calls_to_action" and not any(e.analysis.cta_text for e in selected):
            raise ResearchError("niche_invalid_citation", "Calls to action require observed text.")
        item = {"id": str(uuid4()), "category": claim.category, "text": text, "evidence_ids": ids}
        # These fields never come from the LLM.
        item["sources"] = [
            {
                "evidence_id": str(e.id),
                "kind": e.kind,
                "platform": e.platform,
                "source": e.source,
                "provider": e.provider,
                "url": e.url,
                "title": e.title,
                "channel": e.channel,
                "published_at": e.published_at.isoformat() if e.published_at else None,
                "fetched_at": e.fetched_at.isoformat(),
                "metrics": e.metrics,
                "observations": {
                    "fetched_at": e.analysis.fetched_at.isoformat()
                    if e.analysis.fetched_at
                    else None,
                    "subtitles_status": e.analysis.subtitles_status,
                    "hook_text": e.analysis.hook_text,
                    "cta_text": e.analysis.cta_text,
                },
            }
            for e in selected
        ]
        if claim.category == "hook_patterns":
            item["example_text"] = selected[0].analysis.hook_text or selected[0].title
            item["example_basis"] = "subtitles" if selected[0].analysis.hook_text else "title"
        items.append(item)
    return items


def build_profile(
    niche: str,
    lang: str,
    items: list[dict],
    evidence: list[Evidence],
    *,
    expires_at: datetime,
    gaps: list[str] | None = None,
    client_urls: Collection[str] = (),
    web_search: bool = True,
    youtube_search: dict | None = None,
    third_party_status: str = "disabled_no_approved_provider",
) -> dict:
    videos = [e for e in evidence if e.kind != "web_page"]
    durations = sorted(
        e.metrics["duration_seconds"] for e in videos if "duration_seconds" in e.metrics
    )

    def percentile(fraction: float):
        if not durations:
            return None
        position = (len(durations) - 1) * fraction
        lower = int(position)
        upper = min(lower + 1, len(durations) - 1)
        return round(
            durations[lower] + (durations[upper] - durations[lower]) * (position - lower), 3
        )

    label = (
        f"sur {len(videos)} vidéos échantillonnées"
        if lang == "fr"
        else f"across {len(videos)} sampled videos"
    )
    return {
        "schema_version": 2,
        "niche_key": niche,
        "lang": lang,
        "generated_at": datetime.now(UTC).isoformat(),
        "expires_at": expires_at.isoformat(),
        "items": items,
        "decisions": {},
        "formats": {
            "sample_label": label,
            "evidence_ids": [str(e.id) for e in videos],
            "duration_p25_s": percentile(0.25),
            "duration_p50_s": percentile(0.5),
            "duration_p75_s": percentile(0.75),
        },
        "coverage": {
            "sources_used": sorted({e.kind for e in evidence}),
            "platforms": sorted({e.platform for e in evidence}),
            "by_source": {
                source: {
                    "evidence_ids": [str(e.id) for e in evidence if e.source == source],
                    "platforms": sorted({e.platform for e in evidence if e.source == source}),
                }
                for source in sorted({e.source for e in evidence})
            },
            "by_platform": {
                platform: {
                    "evidence_ids": [str(e.id) for e in videos if e.platform == platform],
                    "n_videos": sum(e.platform == platform for e in videos),
                    "n_with_subtitles": sum(
                        e.platform == platform and e.analysis.subtitles_status == "available"
                        for e in videos
                    ),
                }
                for platform in sorted({e.platform for e in videos})
            },
            "client_inspiration_evidence_ids": [
                str(e.id) for e in evidence if e.url in client_urls
            ],
            "third_party_discovery": third_party_status,
            "youtube_shorts_classification": "candidates_duration_only_not_verified_shorts",
            "youtube_search": youtube_search,
            "velocity_definition": (
                "view_count / max(1, days_between_publication_and_fetch); "
                "lifetime_average; computed_by_clipfactory_not_by_the_platform"
            ),
            "n_videos_analyzed": len(videos),
            "sample_label": label,
            "gaps": list(
                dict.fromkeys(
                    [
                        *(gaps or []),
                        *([] if web_search else ["web_search_not_configured"]),
                        *(
                            ["titles_and_descriptions_only", "no_transcript_or_comments"]
                            if not any(e.analysis.subtitles_status == "available" for e in videos)
                            else ["subtitle_samples_only", "no_comments"]
                        ),
                        "not_representative_of_entire_niche",
                        "no_trend_or_saturation_measurement",
                    ]
                )
            ),
        },
    }
