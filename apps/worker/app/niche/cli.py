"""Offline fixture runner, never a backdoor into production or paid providers."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .models import EVIDENCE_TTL, Evidence, normalize_niche
from .settings import NicheOptions
from .validator import build_profile, validate_synthesis


def dry_run(niche: str, lang: str) -> dict:
    if lang not in ("fr", "en"):
        raise ValueError("unsupported language")
    niche = normalize_niche(niche)
    options = NicheOptions(_env_file=None)
    fixture = json.loads((Path(__file__).parent / "fixtures" / f"{lang}.json").read_text())
    now = datetime.now(UTC)
    evidence = [
        Evidence(**{**e, "fetched_at": now, "expires_at": now + EVIDENCE_TTL})
        for e in fixture["evidence"]
    ]
    items, rejected = validate_synthesis(fixture["synthesis"], evidence, lang)
    return {
        "dry_run": True,
        "cost_usd": 0,
        "profile": build_profile(
            niche,
            lang,
            items,
            evidence,
            expires_at=now + timedelta(days=options.niche_cache_days),
            gaps=["offline_fixture_not_live_research"],
            rejected_claims=rejected,
        ),
        "evidence": [e.model_dump(mode="json") for e in evidence],
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Offline niche research contract check")
    parser.add_argument("--niche", required=True)
    parser.add_argument("--lang", choices=("fr", "en"), default="fr")
    parser.add_argument("--dry-run", action="store_true", required=True)
    args = parser.parse_args(argv)
    print(json.dumps(dry_run(args.niche, args.lang), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
