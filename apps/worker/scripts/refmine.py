#!/usr/bin/env python3
"""Reference miner CLI: discover Shorts, rank them, read them, verify, synthesize.

Every paid call goes through one cost ledger with a hard cap. The OpenRouter key is
read from ``--key-file`` at run time and never printed. Outputs are plain JSON files
written to a folder chosen by the operator, outside the repository.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from app.refmine.analyzer import GeminiVideoReader, ReadingError
from app.refmine.budget import BudgetExceededError, CostLedger
from app.refmine.openrouter import OpenRouterClient, OpenRouterError, load_api_key


def _jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _append(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def cmd_read(args: argparse.Namespace) -> int:
    items = json.loads(args.items.read_text(encoding="utf-8"))
    done = {row["id"] for row in _jsonl(args.output) if row.get("ok")}
    ledger = CostLedger(args.ledger, args.cap)
    client = OpenRouterClient(load_api_key(args.key_file), ledger)
    reader = GeminiVideoReader(
        client,
        args.model,
        reserve_usd=args.reserve,
        reasoning_effort=args.reasoning or None,
    )
    failures = 0
    try:
        for item in items[: args.limit or None]:
            if item["id"] in done:
                continue
            started = time.perf_counter()
            row = {"id": item["id"], "source": item["source"], "model": args.model}
            try:
                reading, result = reader.read(item["source"], item["id"])
                row.update(
                    ok=True,
                    reading=reading.model_dump(),
                    cost_usd=result.cost_usd,
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                    reasoning_tokens=result.reasoning_tokens,
                )
            except BudgetExceededError as exc:
                print(json.dumps({"stop": str(exc)}), flush=True)
                break
            except (OpenRouterError, ReadingError) as exc:
                failures += 1
                row.update(ok=False, error=str(exc)[:300])
            row["seconds"] = round(time.perf_counter() - started, 2)
            _append(args.output, row)
            print(
                json.dumps(
                    {
                        "id": row["id"],
                        "ok": row["ok"],
                        "cost": row.get("cost_usd"),
                        "spent": round(ledger.spent(), 4),
                        "error": row.get("error"),
                    }
                ),
                flush=True,
            )
    finally:
        client.close()
    return 1 if failures and args.strict else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    read = sub.add_parser("read", help="read videos (YouTube URL or local MP4) with Gemini")
    read.add_argument("--items", type=Path, required=True, help="JSON list of {id, source}")
    read.add_argument("--output", type=Path, required=True, help="readings JSONL (appended)")
    read.add_argument("--ledger", type=Path, required=True)
    read.add_argument("--cap", type=float, required=True, help="global USD cap of the ledger")
    read.add_argument("--key-file", type=Path, required=True)
    read.add_argument("--model", default="google/gemini-3.8-flash")
    read.add_argument("--reserve", type=float, default=0.03, help="worst-case USD per call")
    read.add_argument("--reasoning", default="low")
    read.add_argument("--limit", type=int, default=0)
    read.add_argument("--strict", action="store_true")
    read.set_defaults(func=cmd_read)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
