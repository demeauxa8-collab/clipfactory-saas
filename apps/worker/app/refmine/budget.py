"""Append-only cost ledger with a hard spending cap, checked before every call."""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from pathlib import Path


class BudgetExceededError(RuntimeError):
    """A paid call would push the ledger past its cap. Nothing was sent."""


@dataclass(frozen=True)
class LedgerEntry:
    stage: str
    model: str
    item: str
    cost_usd: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cost_source: str = "provider"
    ok: bool = True


class CostLedger:
    """JSONL ledger shared by every paid stage of an experiment.

    The cap is global: several scripts may append to the same file, and each one
    re-reads the file before a call so the total stays truthful across processes
    run one after another.
    """

    def __init__(self, path: Path, cap_usd: float) -> None:
        if not math.isfinite(cap_usd) or cap_usd <= 0:
            raise ValueError("cap_must_be_positive")
        self.path = path
        self.cap_usd = cap_usd

    def spent(self) -> float:
        if not self.path.is_file():
            return 0.0
        total = 0.0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                total += float(json.loads(line)["cost_usd"])
        return total

    def check(self, reserve_usd: float) -> None:
        """Raise before a call whose worst-case cost could cross the cap."""
        if reserve_usd < 0:
            raise ValueError("negative_reserve")
        spent = self.spent()
        if spent + reserve_usd > self.cap_usd:
            raise BudgetExceededError(
                f"budget_cap:{self.cap_usd:.4f}:spent:{spent:.4f}:reserve:{reserve_usd:.4f}"
            )

    def record(self, entry: LedgerEntry) -> float:
        if not math.isfinite(entry.cost_usd) or entry.cost_usd < 0:
            raise ValueError("invalid_cost")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"ts": round(time.time(), 3), **entry.__dict__}
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False) + "\n")
        return self.spent()
