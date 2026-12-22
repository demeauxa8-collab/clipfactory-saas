"""What the model writes is refused unless collected text proves it, word for word.

Numbers, dates, links and counts are joined by code from the evidence, never generated.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Collection
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Literal, NamedTuple
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, ValidationError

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


# A small sample picked among successful videos cannot show how frequent something is, nor
# that it causes views. These words would make a reader believe it does.
_UNPROVABLE = re.compile(
    r"\b(?:tendances?|trend\w*|vira(?:l|le|ux|les|lit[ée]\w*)|virality|buzz|cartonne\w*|"
    r"populaires?|popular\w*|en vogue|plébiscit\w*|algorithm\w*|"
    r"la plupart|majorit\w+|mostly|most (?:of|videos|creators|people)|"
    r"souvent|toujours|jamais|généralement|habituellement|régulièrement|systémati\w+|"
    r"fréquemment|fréquen(?:ce|t|ts|te|tes)|récurren\w+|de plus en plus|"
    r"often|always|never|usually|generally|frequent(?:ly)?|"
    r"efficace\w*|effective\w*|performant\w*|performe\w*|outperform\w*|garanti\w*|guarantee\w*|"
    r"(?:marche|fonctionne)(?:nt)? (?:très |le )?(?:bien|mieux)|"
    r"(?:qui|ça|cela) (?:marche|fonctionne)(?:nt)?|(?:that|it) works?|works? (?:well|best)|"
    r"(?:capt|attir|reti|suscit|génér|maximis|boost)\w* (?:l'|la |le |les |des |plus d[e'] ?)?"
    r"(?:attention|curiosité|audience|vues|engagement)|"
    r"(?:grab|catch|hold|boost|drive|increase)\w* (?:the )?"
    r"(?:attention|curiosity|views|engagement))\b",
    re.IGNORECASE,
)
MIN_QUOTE_WORDS = 3
MAX_QUOTE_WORDS = 40
# Below this, "shared by several videos" would describe a coincidence.
MIN_SHARED_VIDEOS = 3
# Below this, a percentile describes the videos one by one, not a habit.
MIN_VIDEOS_FOR_PERCENTILES = 5
# Two speakers do not share this many runs of five words by chance: about fourteen in a row.
_RUN_WORDS = 5
_MIN_SHARED_RUNS = 10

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


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    evidence: str
    quote: str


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
    text: str
    citations: list[Citation]


# Also the schema sent to the model, whose provider refuses size limits ("too many states"):
# validate_synthesis enforces them.
class SynthesisOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    off_topic: list[str]
    items: list[Claim]


class Synthesis(NamedTuple):
    items: list[dict]
    # Claims written by the model and refused by the code, by reason.
    rejected: dict[str, int]
    # Evidence ids: what the search engines returned and the model finds foreign to the niche.
    off_topic: list[str]


class Passage(NamedTuple):
    evidence: Evidence
    field: str
    start: int
    text: str


def _words(text: str) -> list[tuple[str, int, int]]:
    return [
        (unicodedata.normalize("NFKC", m[0]).casefold(), m.start(), m.end())
        for m in re.finditer(r"\w+", text)
    ]


def _find(quote: str, text: str) -> tuple[int, str] | None:
    """Position and exact spelling, in ``text``, of the consecutive words of ``quote``."""
    wanted = [word for word, _, _ in _words(quote)]
    words = _words(text)
    for i in range(len(words) - len(wanted) + 1):
        if wanted and [word for word, _, _ in words[i : i + len(wanted)]] == wanted:
            start, end = words[i][1], words[i + len(wanted) - 1][2]
            return start, text[start:end]
    return None


# Where the proof of a category must be. A hook is an opening, not a sentence of the middle.
_PROOF_FIELDS = {
    "hook_patterns": ("opening", "title"),
    "structures": ("captions",),
    "calls_to_action": ("call_to_action",),
}
VOCABULARY = ("terms", "slang")


def quotable(e: Evidence) -> dict[str, str]:
    """The texts of a piece of evidence that a claim may quote, by origin."""
    if e.kind == "web_page":
        return {"title": e.title, "page": e.excerpt}
    return {
        "title": e.title,
        "description": e.excerpt,
        "opening": e.analysis.hook_text or "",
        "call_to_action": e.analysis.cta_text or "",
        "captions": " ".join(w.text for w in e.analysis.transcript),
    }


def copies(evidence: list[Evidence]) -> set[str]:
    """Videos that repeat another one: a sponsor or several clippers publish the same passage.

    Half of the words of the shorter one are enough, as each cuts it differently. The most
    viewed stays, after the customer's own examples, which are never set aside.
    """
    kept: list[set[tuple[str, ...]]] = []
    repeated: set[str] = set()
    for e in sorted(
        evidence,
        key=lambda e: (e.source != "client_inspiration", -e.metrics.get("view_count", 0)),
    ):
        words = [word for word, _, _ in _words(quotable(e).get("captions", ""))]
        runs = {tuple(words[i : i + _RUN_WORDS]) for i in range(len(words) - _RUN_WORDS + 1)}
        if e.source != "client_inspiration" and any(
            len(runs & other) >= max(_MIN_SHARED_RUNS, min(len(runs), len(other)) / 2)
            for other in kept
        ):
            repeated.add(str(e.id))
        else:
            kept.append(runs)
    return repeated


def _passage(category: str, citation: Citation, sources: dict[str, Evidence]) -> Passage | str:
    """The quoted passage as collected, or the reason why this citation proves nothing."""
    source = sources.get(citation.evidence)
    if source is None:
        return "unknown_evidence"
    count = len(_words(citation.quote))
    if count < (1 if category in VOCABULARY else MIN_QUOTE_WORDS) or count > MAX_QUOTE_WORDS:
        return "quote_length"
    texts = quotable(source)
    # An opening is part of the captions: naming it says more.
    fields = _PROOF_FIELDS.get(category) or ("title", "description", "page", "opening", "captions")
    for field in fields:
        found = _find(citation.quote, texts.get(field, ""))
        if found is not None:
            return Passage(source, field, *found)
    return "quote_not_found"


def _in_order(passages: list[Passage]) -> list[Passage]:
    """Passages of the videos quoted at least twice, in the order they are spoken."""
    starts: dict = {}
    for p in passages:
        starts.setdefault(p.evidence.id, []).append(p.start)
    return [
        p
        for p in passages
        if len(starts[p.evidence.id]) > 1
        and starts[p.evidence.id] == sorted(set(starts[p.evidence.id]))
    ]


def _unsupported(category: str, text: str, passages: list[Passage]) -> str | None:
    """Reason to refuse a claim whose quotes are real but do not prove it."""
    if category in VOCABULARY:
        if len(_words(text)) > 5 or not all(_find(text, p.text) for p in passages):
            return "word_not_in_quote"
    elif _UNPROVABLE.search(text):
        return "unprovable_wording"
    if category == "working":
        videos = {p.evidence.id: p.evidence for p in passages if p.evidence.kind != "web_page"}
        channels = {e.channel for e in videos.values() if e.channel}
        if len(videos) < MIN_SHARED_VIDEOS or len(channels) < 2:
            return "too_few_videos"
    return None


def _support(sources: list[Evidence], sample: int, lang: str) -> dict:
    """How much of the sample shows it. Counted here, never by the model."""
    videos = [e for e in sources if e.kind != "web_page"]
    pages = len(sources) - len(videos)
    channels = len({e.channel for e in videos if e.channel})
    views = [e.metrics["view_count"] for e in videos if "view_count" in e.metrics]
    n = len(videos)
    if lang == "fr":
        parts = [
            f"observé dans {n} vidéo{'s' * (n > 1)} sur {sample}" if n else "",
            f"{channels} chaînes" if channels > 1 else "",
            f"{pages} page{'s' * (pages > 1)} web" if pages else "",
        ]
    else:
        parts = [
            f"seen in {n} of {sample} video{'s' * (sample > 1)}" if n else "",
            f"{channels} channels" if channels > 1 else "",
            f"{pages} web page{'s' * (pages > 1)}" if pages else "",
        ]
    return {
        "videos": n,
        "sampled_videos": sample,
        "channels": channels,
        "web_pages": pages,
        "min_views": min(views, default=None),
        "max_views": max(views, default=None),
        "label": ", ".join(part for part in parts if part),
    }


def validate_synthesis(
    payload: dict,
    evidence: list[Evidence],
    lang: str = "fr",
    *,
    max_items: int = 24,
    max_chars: int = 240,
    now: datetime | None = None,
) -> Synthesis:
    """Keep the claims proven word for word.

    Evidence is cited as E1, E2… in the order given. A wrong claim is dropped alone: it does
    not cost the ones that hold.
    """
    try:
        output = SynthesisOutput.model_validate(payload)
    except ValidationError as exc:
        raise ResearchError(
            "niche_invalid_synthesis", "Synthesis does not match the output contract."
        ) from exc
    now = now or datetime.now(UTC)
    sources = {f"E{i}": e for i, e in enumerate(evidence, 1) if e.fetched_at <= now < e.expires_at}
    # The customer chose their own examples: they cannot be off topic.
    off_topic = [
        str(sources.pop(alias).id)
        for alias in dict.fromkeys(output.off_topic)
        if alias in sources and sources[alias].source != "client_inspiration"
    ]
    sample = sum(e.kind != "web_page" for e in sources.values())
    items, rejected, seen = [], Counter(), set()
    for claim in output.items:
        text = clean_untrusted_text(claim.text, max_chars + 1)
        key = (claim.category, tuple(word for word, _, _ in _words(text)))
        if not key[1] or len(text) > max_chars:
            rejected["text_length"] += 1
        elif _CONTACT_DETAILS.search(claim.text):
            rejected["contact_or_link"] += 1
        elif _NUMBERS.search(unicodedata.normalize("NFKC", text)) or any(
            c.isnumeric() for c in text
        ):
            rejected["number"] += 1
        elif key in seen:
            rejected["duplicate"] += 1
        elif len(items) >= max_items:
            rejected["too_many"] += 1
        else:
            checked = [_passage(claim.category, c, sources) for c in claim.citations]
            # A quote that is not in the evidence is ignored: the others must be enough.
            passages = [p for p in checked if isinstance(p, Passage)]
            if not passages:
                rejected[next(iter(checked), "no_citation")] += 1
                continue
            if claim.category == "structures":
                passages = _in_order(passages)
            reason = _unsupported(claim.category, text, passages) if passages else "order_not_shown"
            if reason:
                rejected[reason] += 1
                continue
            if claim.category in VOCABULARY:
                # A word can be counted exactly, beyond the evidence the model thought of.
                cited = {p.evidence.id for p in passages}
                passages += [
                    p
                    for alias, e in sources.items()
                    if e.id not in cited
                    and isinstance(
                        p := _passage(
                            claim.category, Citation(evidence=alias, quote=text), sources
                        ),
                        Passage,
                    )
                ]
            seen.add(key)
            items.append(_item(claim.category, text, passages, sample, lang))
    return Synthesis(items, dict(rejected), off_topic)


def _item(category: str, text: str, passages: list[Passage], sample: int, lang: str) -> dict:
    passages = list({(p.evidence.id, p.field, p.start): p for p in passages}.values())
    sources = list({p.evidence.id: p.evidence for p in passages}.values())
    return {
        "id": str(uuid4()),
        "category": category,
        # The only words written by the model. Everything below is collected or counted.
        "text": text,
        "quotes": [
            {"evidence_id": str(p.evidence.id), "field": p.field, "text": p.text} for p in passages
        ],
        "support": _support(sources, sample, lang),
        "evidence_ids": [str(e.id) for e in sources],
        "sources": [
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
            for e in sources
        ],
    }


def recount(
    item: dict, refused: Collection[str], evidence: list[Evidence], lang: str
) -> dict | None:
    """The same claim without this evidence, or None when what is left does not prove it."""
    sources = {str(e.id): e for e in evidence}
    passages = [
        Passage(sources[q["evidence_id"]], q["field"], position, q["text"])
        for position, q in enumerate(item["quotes"])
        if q["evidence_id"] not in refused
    ]
    if not passages or _unsupported(item["category"], item["text"], passages):
        return None
    return _item(item["category"], item["text"], passages, item["support"]["sampled_videos"], lang)


def build_profile(
    niche: str,
    lang: str,
    synthesis: Synthesis,
    evidence: list[Evidence],
    *,
    expires_at: datetime,
    gaps: list[str] | None = None,
    client_urls: Collection[str] = (),
    web_search: bool = True,
    youtube_search: dict | None = None,
    third_party_status: str = "disabled_no_approved_provider",
) -> dict:
    repeated = copies(evidence)
    aside = repeated.union(synthesis.off_topic)
    videos = [e for e in evidence if e.kind != "web_page" and str(e.id) not in aside]
    # The customer's own examples say what they like, not what the niche does.
    found = [e for e in videos if e.source != "client_inspiration"]
    durations = sorted(
        e.metrics["duration_seconds"] for e in found if "duration_seconds" in e.metrics
    )

    def percentile(fraction: float):
        if len(durations) < MIN_VIDEOS_FOR_PERCENTILES:
            return None
        position = (len(durations) - 1) * fraction
        lower = int(position)
        upper = min(lower + 1, len(durations) - 1)
        return round(
            durations[lower] + (durations[upper] - durations[lower]) * (position - lower), 3
        )

    def sample_label(count: int) -> str:
        if lang == "fr":
            return f"sur {count} vidéo{'s' * (count > 1)} échantillonnée{'s' * (count > 1)}"
        return f"across {count} sampled video{'s' * (count != 1)}"

    return {
        "schema_version": 3,
        "niche_key": niche,
        "lang": lang,
        "generated_at": datetime.now(UTC).isoformat(),
        "expires_at": expires_at.isoformat(),
        "items": synthesis.items,
        "decisions": {},
        "formats": {
            "sample_label": sample_label(len(durations)),
            "evidence_ids": [str(e.id) for e in found if "duration_seconds" in e.metrics],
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
            "youtube_formats": {
                "confirmed_shorts": sum(
                    e.kind == "youtube_short"
                    and "short_format_unverified" not in e.analysis.limitations
                    for e in videos
                ),
                "unverified": sum(
                    "short_format_unverified" in e.analysis.limitations for e in videos
                ),
                "other_videos": sum(e.kind == "youtube_video" for e in videos),
            },
            # Judged by the model, so kept in evidence, but out of every count above.
            "off_topic_evidence_ids": synthesis.off_topic,
            "copy_evidence_ids": sorted(repeated),
            "rejected_claims": synthesis.rejected,
            "youtube_search": youtube_search,
            "velocity_definition": (
                "view_count / max(1, days_between_publication_and_fetch); "
                "lifetime_average; computed_by_clipfactory_not_by_the_platform"
            ),
            "n_videos_analyzed": len(videos),
            "sample_label": sample_label(len(videos)),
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
