"""Deterministic output contract; numbers are joined from API evidence only."""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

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


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_untrusted_text(value: str, max_chars: int = 500) -> str:
    parser = _TextParser()
    parser.feed(str(value)[:10000])
    text = " ".join(parser.parts)
    text = re.sub(r"\b(?:BEGIN|END)\b", "[marker]", text, flags=re.IGNORECASE)
    return " ".join(sanitize_text(text, max_len=max_chars).split())[:max_chars]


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
        if claim.category == "hook_patterns" and any(e.kind != "youtube_video" for e in selected):
            raise ResearchError("niche_invalid_citation", "Hook patterns require video evidence.")
        item = {"id": str(uuid4()), "category": claim.category, "text": text, "evidence_ids": ids}
        # These fields never come from the LLM.
        item["sources"] = [
            {
                "evidence_id": str(e.id),
                "url": e.url,
                "title": e.title,
                "channel": e.channel,
                "published_at": e.published_at.isoformat() if e.published_at else None,
                "fetched_at": e.fetched_at.isoformat(),
                "metrics": e.metrics,
            }
            for e in selected
        ]
        if claim.category == "hook_patterns":
            item["example_text"] = selected[0].title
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
) -> dict:
    videos = [e for e in evidence if e.kind == "youtube_video"]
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
        "schema_version": 1,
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
            "n_videos_analyzed": len(videos),
            "sample_label": label,
            "gaps": list(
                dict.fromkeys(
                    [
                        *(gaps or []),
                        "titles_and_descriptions_only",
                        "no_transcript_or_comments",
                        "not_representative_of_entire_niche",
                        "no_trend_or_saturation_measurement",
                    ]
                )
            ),
        },
    }
