from __future__ import annotations

import hashlib
from datetime import UTC, datetime

import httpx

from ..budget import Budget
from ..models import EVIDENCE_TTL, Evidence, ResearchError, parse_date, public_url
from ..settings import NicheSettings
from ..validator import clean_untrusted_text


class ExaProvider:
    name = "exa"

    def __init__(self, settings: NicheSettings, budget: Budget) -> None:
        self.settings = settings
        self.budget = budget

    async def search(self, niche: str, lang: str) -> list[Evidence]:
        reserve = (
            self.settings.niche_exa_search_cost_usd
            + self.settings.niche_exa_page_cost_usd * self.settings.niche_web_results
        ) * self.settings.niche_cost_safety_factor
        await self.budget.reserve(reserve)
        query = (
            f"{niche} difficultés besoins public"
            if lang == "fr"
            else f"{niche} audience problems needs"
        )
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.niche_http_timeout_seconds
            ) as client:
                response = await client.post(
                    self.settings.niche_exa_base_url + "/search",
                    headers={"x-api-key": self.settings.exa_api_key},
                    json={
                        "query": query,
                        "type": "auto",
                        "numResults": self.settings.niche_web_results,
                        "contents": {"text": {"maxCharacters": self.settings.niche_excerpt_chars}},
                    },
                )
            self.budget.record_response("exa", response.content)
            if response.status_code in (402, 429):
                raise ResearchError("exa_quota_exceeded", "Exa quota or balance is exhausted.")
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                raise ValueError("missing results")
            now = datetime.now(UTC)
            evidence, seen = [], set()
            for item in data["results"][: self.settings.niche_web_results]:
                url = public_url(item["url"])
                if url in seen:
                    continue
                seen.add(url)
                excerpt = clean_untrusted_text(
                    item.get("text", ""), self.settings.niche_excerpt_chars
                )
                evidence.append(
                    Evidence(
                        kind="web_page",
                        source="exa",
                        provider="exa",
                        url=url,
                        title=clean_untrusted_text(item["title"], 500),
                        published_at=parse_date(item.get("publishedDate")),
                        fetched_at=now,
                        expires_at=now + EVIDENCE_TTL,
                        excerpt=excerpt,
                        content_hash=hashlib.sha256(excerpt.encode()).hexdigest(),
                    )
                )
            return evidence
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            # Not chained: httpx quotes a header it refuses to send, with the key.
            raise ResearchError(
                "exa_unavailable", f"Exa gave no valid response ({type(exc).__name__})."
            ) from None
