from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal

from .models import ResearchError


@dataclass
class Budget:
    """Reserve worst-case cost BEFORE each HTTP attempt, including retries.

    Reservations are deliberately never refunded: an ambiguous timeout may
    have been billed. cost_usd is an upper estimate, not an invoice amount.
    """

    limit: Decimal
    spent: Decimal = Decimal("0")
    quota_units: int = 0
    checkpoint: Callable[[Decimal, int], Awaitable[None]] | None = None
    response_hashes: list[dict[str, str]] = field(default_factory=list)
    # What the model provider says it charged. Reported, never used as the ceiling.
    billed: Decimal = Decimal("0")

    def record_response(self, provider: str, content: bytes) -> None:
        self.response_hashes.append(
            {"provider": provider, "sha256": hashlib.sha256(content).hexdigest()}
        )

    async def reserve(self, amount: Decimal, *, quota_units: int = 0) -> None:
        if amount < 0 or quota_units < 0:
            raise ValueError("negative reservation")
        total = self.spent + amount
        if total > self.limit:
            raise ResearchError("niche_cost_limit", "Research cost ceiling reached.")
        if self.checkpoint is not None:
            await self.checkpoint(total, self.quota_units + quota_units)
        self.spent = total
        self.quota_units += quota_units
