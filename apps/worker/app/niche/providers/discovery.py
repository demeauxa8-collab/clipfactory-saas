"""Discovery boundary. No third-party endpoint or credentials are wired in this MVP."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..budget import Budget
from ..models import Evidence, ResearchError
from ..settings import NicheSettings


@runtime_checkable
class DiscoveryProvider(Protocol):
    name: str

    async def search(self, niche: str, lang: str) -> list[Evidence]: ...


class ThirdPartyDiscoveryProvider:
    """Fail-closed gate around a future approved adapter.

    Tests inject a simulated adapter through this same boundary. It is never
    selected by runtime configuration; an enabled flag alone cannot make calls.
    """

    name = "third_party"

    def __init__(
        self, settings: NicheSettings, budget: Budget, adapter: DiscoveryProvider | None = None
    ) -> None:
        self.settings, self.budget, self.adapter = settings, budget, adapter

    async def search(self, niche: str, lang: str) -> list[Evidence]:
        if not self.settings.niche_third_party_discovery_enabled:
            return []
        if self.adapter is None or self.settings.niche_third_party_request_cost_usd is None:
            raise ResearchError(
                "third_party_discovery_unavailable", "No approved discovery adapter is configured."
            )
        await self.budget.reserve(
            self.settings.niche_third_party_request_cost_usd
            * self.settings.niche_cost_safety_factor
        )
        raw = await self.adapter.search(niche, lang)
        try:
            result = [Evidence.model_validate(e.model_dump()) for e in raw]
        except (ValueError, TypeError, AttributeError) as exc:
            raise ResearchError(
                "third_party_invalid_response", "Invalid third-party data."
            ) from exc
        if any(
            e.source != "third_party" or e.kind not in ("tiktok_video", "instagram_reel")
            for e in result
        ):
            raise ResearchError("third_party_invalid_response", "Invalid third-party provenance.")
        return result
