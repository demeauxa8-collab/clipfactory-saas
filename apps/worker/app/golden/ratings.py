"""Score the founder's blind ratings per variant (offline, no provider call).

The review page exports ratings.csv with opaque clip IDs; only
review_mapping.json, kept outside the review folder, says which source and
which selection method made each clip.
"""

from __future__ import annotations

import csv
import io
import json
from collections import Counter
from pathlib import Path

TRUE, FALSE = "true", "false"


def _flag(value: str) -> bool | None:
    value = (value or "").strip().lower()
    return True if value == TRUE else False if value == FALSE else None


def read_ratings(text: str) -> list[dict]:
    """Rows of the page's export (UTF-8 with BOM, booleans as true/false)."""
    rows = []
    for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        publishable = _flag(row.get("publishable", ""))
        if publishable is None:
            continue
        hook = (row.get("hook_0_3s") or "").strip()
        rows.append({
            "clip_id": (row.get("clip_id") or "").strip(),
            "publishable": publishable,
            "first_sentence": _flag(row.get("first_sentence_stands_alone", "")),
            "hook_0_3s": int(hook) if hook.isdigit() else None,
            "reasons": [r for r in (row.get("reasons") or "").split("|") if r],
            "comment": (row.get("comment") or "").lstrip("'"),
        })
    return rows


def score_ratings(mapping: dict[str, dict], rows: list[dict]) -> dict:
    """Per variant: rated, publishable (count and share), first sentence that
    stands alone, mean hook, rejection reasons, and per-source counts, so the
    same sources can be compared method against method."""
    variants: dict[str, dict] = {}
    unknown = 0
    for row in rows:
        identity = mapping.get(row["clip_id"])
        if identity is None:
            unknown += 1
            continue
        v = variants.setdefault(identity.get("variant", "legacy"), {
            "rated": 0, "publishable": 0, "first_sentence_yes": 0, "first_sentence_rated": 0,
            "hooks": [], "reasons": Counter(), "per_source": {},
        })
        v["rated"] += 1
        v["publishable"] += row["publishable"]
        if row["first_sentence"] is not None:
            v["first_sentence_rated"] += 1
            v["first_sentence_yes"] += row["first_sentence"]
        if row["hook_0_3s"] is not None:
            v["hooks"].append(row["hook_0_3s"])
        if not row["publishable"]:
            v["reasons"].update(row["reasons"])
        source = v["per_source"].setdefault(identity["source_id"],
                                             {"rated": 0, "publishable": 0})
        source["rated"] += 1
        source["publishable"] += row["publishable"]
    out = {}
    for name, v in sorted(variants.items()):
        hooks = v.pop("hooks")
        out[name] = {
            **v,
            "publishable_share": round(v["publishable"] / v["rated"], 3),
            "first_sentence_share": (
                round(v["first_sentence_yes"] / v["first_sentence_rated"], 3)
                if v["first_sentence_rated"] else None
            ),
            "hook_mean": round(sum(hooks) / len(hooks), 2) if hooks else None,
            "reasons": dict(v["reasons"].most_common()),
        }
    expected = len(mapping)
    return {"variants": out, "rated": len(rows) - unknown, "clips": expected,
            "unknown_clip_ids": unknown}


def score_run(run: Path, ratings_csv: Path) -> dict:
    mapping = json.loads((run / "review_mapping.json").read_text())
    return score_ratings(mapping, read_ratings(ratings_csv.read_text(encoding="utf-8")))
