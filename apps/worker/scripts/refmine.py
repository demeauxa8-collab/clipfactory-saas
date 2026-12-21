#!/usr/bin/env python3
"""Reference miner: discover Shorts that perform, keep a dated research base, read them.

Subcommands
  discover    niche queries on the YouTube Data API, then a scroll of each account
  snapshot    daily statistics of every tracked video and channel (cron/launchd)
  rank        score the base and pick, per niche, the top and a contrast sample
  read        native-video reading of a selection (or of local files) with Gemini
  verify      compare the model's first 3 seconds with YouTube automatic captions
  synthesize  top vs contrast statistics, per niche and overall
  export      selection + metrics + readings as one JSON file

Keys are read at run time from dotenv files given on the command line and never
printed. Paid model calls share one JSONL cost ledger with a hard cap. The database
and every output live outside the repository, at paths chosen by the operator.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import statistics
import sys
import time
from pathlib import Path

from app.refmine.analyzer import ANALYZER_VERSION, GeminiVideoReader, ReadingError
from app.refmine.budget import BudgetExceededError, CostLedger
from app.refmine.discovery import Query, YtDlpCaptions, discover, snapshot
from app.refmine.openrouter import OpenRouterClient, OpenRouterError, load_api_key
from app.refmine.ranking import Eligibility, score_rows, select_niche
from app.refmine.schema import ShortReading
from app.refmine.store import ResearchStore
from app.refmine.subtitles import agreement, parse_json3
from app.refmine.synthesis import compare
from app.refmine.youtube_api import YouTubeApiError, YouTubeDataApi


def _log(row: dict) -> None:
    print(json.dumps(row, ensure_ascii=False), flush=True)


def _api(args: argparse.Namespace, store: ResearchStore) -> YouTubeDataApi:
    spent = store.units_today()
    budget = max(0, args.unit_budget - spent)
    return YouTubeDataApi(load_api_key(args.env_file, "YOUTUBE_API_KEY"), unit_budget=budget)


def cmd_discover(args: argparse.Namespace) -> int:
    store = ResearchStore(args.db)
    queries = [Query(**q) for q in json.loads(args.queries.read_text(encoding="utf-8"))]
    params = {
        "queries": [q.__dict__ for q in queries],
        "published_after": args.published_after,
        "orders": args.orders,
        "pages": args.pages,
        "uploads_per_channel": args.uploads_per_channel,
    }
    run_id = store.start_run("discover", params)
    api = _api(args, store)
    try:
        result = discover(
            api,
            store,
            queries,
            run_id=run_id,
            published_after=args.published_after,
            orders=tuple(args.orders.split(",")),
            pages=args.pages,
            uploads_per_channel=args.uploads_per_channel,
            log=_log,
        )
    except YouTubeApiError as exc:
        store.finish_run(run_id, api.units_used, "failed", str(exc))
        _log({"run": run_id, "error": str(exc), "units": api.units_used})
        return 1
    finally:
        api.close()
    store.finish_run(run_id, api.units_used)
    _log({"run": run_id, **result})
    return 0


def cmd_snapshot(args: argparse.Namespace) -> int:
    store = ResearchStore(args.db)
    run_id = store.start_run("snapshot", {})
    api = _api(args, store)
    try:
        result = snapshot(api, store, run_id=run_id, log=_log)
    except YouTubeApiError as exc:
        store.finish_run(run_id, api.units_used, "failed", str(exc))
        _log({"run": run_id, "error": str(exc)})
        return 1
    finally:
        api.close()
    store.finish_run(run_id, api.units_used)
    _log({"run": run_id, **result})
    return 0


def cmd_rank(args: argparse.Namespace) -> int:
    store = ResearchStore(args.db)
    as_of = dt.datetime.fromisoformat(args.as_of).replace(tzinfo=dt.UTC).timestamp()
    niches = args.niches.split(",")
    rules = Eligibility(max_duration_s=args.max_duration)
    keywords = json.loads(args.keywords.read_text(encoding="utf-8")) if args.keywords else None
    scored, rejected = score_rows(store.latest_videos(), as_of, rules, niches, keywords)
    rows = []
    counts = {}
    for niche in niches:
        top, bottom = select_niche(
            scored,
            niche,
            top_n=args.top,
            bottom_n=args.bottom,
            per_channel_cap=args.per_channel_cap,
            bottom_min_subscribers=args.bottom_min_subscribers,
        )
        counts[niche] = {
            "eligible": sum(r["niche"] == niche for r in scored),
            "top": len(top),
            "bottom": len(bottom),
        }
        for tier, group in (("top", top), ("bottom", bottom)):
            for rank, row in enumerate(group, 1):
                rows.append(
                    {
                        "id": row["video_id"],
                        "source": f"https://www.youtube.com/shorts/{row['video_id']}",
                        "niche": niche,
                        "tier": tier,
                        "rank": rank,
                        "score": round(row["score"], 4),
                        "title": row["title"],
                        "channel": row.get("channel_title"),
                        "channel_id": row["channel_id"],
                        "published_at": row["published_at"],
                        "duration_s": row["duration_s"],
                        "views": row["views"],
                        "likes": row.get("likes"),
                        "comments": row.get("comments"),
                        "subscribers": row.get("subscribers"),
                        "age_days": round(row["age_days"], 1),
                        "views_per_day": round(row["views_per_day"], 2),
                        "views_per_subscriber": (
                            round(row["views_per_subscriber"], 4)
                            if row["views_per_subscriber"] is not None
                            else None
                        ),
                        "channel_outlier": (
                            round(row["channel_outlier"], 3)
                            if row["channel_outlier"] is not None
                            else None
                        ),
                        "measured_at": row["taken_at"],
                    }
                )
    store.save_selection(args.selection_id, rows)
    report = {
        "selection_id": args.selection_id,
        "as_of": args.as_of,
        "videos_in_base": len(store.tracked_video_ids()),
        "eligible": len(scored),
        "rejected": rejected,
        "per_niche": counts,
    }
    _log(report)
    if args.export:
        args.export.write_text(json.dumps({**report, "rows": rows}, ensure_ascii=False, indent=1))
    return 0


def _read_one(reader, store, item, model, row_out) -> bool:
    started = time.perf_counter()
    row = {
        "video_id": item["id"],
        "source": item["source"],
        "model": model,
        "analyzer_version": ANALYZER_VERSION,
    }
    try:
        reading, result = reader.read(item["source"], item["id"], item.get("duration_s"))
        row.update(
            ok=True,
            reading=reading.model_dump(),
            cost_usd=result.cost_usd,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            reasoning_tokens=result.reasoning_tokens,
        )
    except (OpenRouterError, ReadingError) as exc:
        row.update(ok=False, error=str(exc)[:300], cost_usd=getattr(exc, "cost_usd", 0.0))
    row["seconds"] = round(time.perf_counter() - started, 2)
    store.add_analysis(row)
    if row_out:
        with row_out.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row["ok"]


def cmd_read(args: argparse.Namespace) -> int:
    store = ResearchStore(args.db)
    if args.items:
        items = json.loads(args.items.read_text(encoding="utf-8"))
    else:
        items = [
            r
            for r in store.selection(args.selection_id)
            if (not args.niche or r["niche"] == args.niche)
            and (not args.tier or r["tier"] == args.tier)
        ]
    done = set(store.readings(ANALYZER_VERSION))
    todo = [i for i in items if i["id"] not in done][: args.limit or None]
    ledger = CostLedger(args.ledger, args.cap)
    client = OpenRouterClient(load_api_key(args.key_file), ledger)
    reader = GeminiVideoReader(
        client, args.model, reserve_usd=args.reserve, reasoning_effort=args.reasoning or None
    )
    failures = 0
    try:
        for item in todo:
            try:
                ok = _read_one(reader, store, item, args.model, args.output)
            except BudgetExceededError as exc:
                _log({"stop": str(exc)})
                break
            failures += not ok
            _log({"id": item["id"], "ok": ok, "spent": round(ledger.spent(), 4)})
    finally:
        client.close()
    _log({"read": len(todo), "failures": failures, "spent": round(ledger.spent(), 4)})
    return 0


def _selection_readings(store, selection_id):
    readings = store.readings(ANALYZER_VERSION)
    rows = store.selection(selection_id)
    return (
        rows,
        {k: ShortReading.model_validate(v["reading"]) for k, v in readings.items()},
        readings,
    )


def cmd_verify(args: argparse.Namespace) -> int:
    store = ResearchStore(args.db)
    rows, parsed, raw = _selection_readings(store, args.selection_id)
    pool = [r for r in rows if r["id"] in parsed and parsed[r["id"]].spoken_first_3s.strip()]
    random.Random(args.seed).shuffle(pool)
    captions = YtDlpCaptions()
    results = []
    for item in pool:
        if len(results) == args.count:
            break
        reading = parsed[item["id"]]
        lang = (reading.language or "fr").split("-")[0].lower()
        path = captions.fetch(item["id"], lang, args.subs_dir)
        tokens = parse_json3(path) if path else []
        if not tokens:
            continue
        score = agreement(reading.spoken_first_3s, tokens)
        check = {
            **score.__dict__,
            "reference_text": " ".join(t.text for t in tokens if t.start_s < 3.0),
            "model_text": reading.spoken_first_3s,
        }
        store.add_caption_check(raw[item["id"]]["analysis_id"], item["id"], check)
        results.append({"id": item["id"], "niche": item["niche"], "tier": item["tier"], **check})
        _log(results[-1])
    summary = {
        "checked": len(results),
        **{
            f"median_{k}": statistics.median(r[k] for r in results) if results else None
            for k in ("precision", "recall", "f1", "sequence_ratio")
        },
    }
    args.output.write_text(
        json.dumps({"summary": summary, "rows": results}, ensure_ascii=False, indent=1)
    )
    _log(summary)
    return 0


def cmd_synthesize(args: argparse.Namespace) -> int:
    store = ResearchStore(args.db)
    rows, parsed, _ = _selection_readings(store, args.selection_id)
    niches = sorted({r["niche"] for r in rows})
    result = {}
    for label in ["all", *niches]:
        members = [r for r in rows if r["id"] in parsed and label in ("all", r["niche"])]
        top = [parsed[r["id"]] for r in members if r["tier"] == "top"]
        bottom = [parsed[r["id"]] for r in members if r["tier"] == "bottom"]
        result[label] = compare(top, bottom)
    result["unread"] = [r["id"] for r in rows if r["id"] not in parsed]
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    _log({k: (v["n_top"], v["n_bottom"]) for k, v in result.items() if k != "unread"})
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    store = ResearchStore(args.db)
    rows, _, raw = _selection_readings(store, args.selection_id)
    out = []
    for row in rows:
        analysis = raw.get(row["id"])
        out.append(
            {
                **row,
                "velocity_views_per_day": store.velocity(row["id"]),
                "reading": analysis["reading"] if analysis else None,
                "reading_model": analysis["model"] if analysis else None,
                "reading_cost_usd": analysis["cost_usd"] if analysis else None,
            }
        )
    args.output.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    _log({"exported": len(out), "with_reading": sum(r["reading"] is not None for r in out)})
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def youtube(p):
        p.add_argument("--db", type=Path, required=True)
        p.add_argument("--env-file", type=Path, required=True, help="holds YOUTUBE_API_KEY")
        p.add_argument("--unit-budget", type=int, default=9000, help="daily quota guard")

    p = sub.add_parser("discover")
    youtube(p)
    p.add_argument("--queries", type=Path, required=True, help="JSON list of {text, niche}")
    p.add_argument("--published-after", required=True, help="RFC 3339, e.g. 2025-06-21T00:00:00Z")
    p.add_argument("--orders", default="viewCount,relevance")
    p.add_argument("--pages", type=int, default=1)
    p.add_argument("--uploads-per-channel", type=int, default=50)
    p.set_defaults(func=cmd_discover)

    p = sub.add_parser("snapshot")
    youtube(p)
    p.set_defaults(func=cmd_snapshot)

    p = sub.add_parser("rank")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--as-of", required=True)
    p.add_argument("--niches", required=True, help="comma-separated, priority order")
    p.add_argument("--selection-id", required=True)
    p.add_argument("--top", type=int, default=40)
    p.add_argument("--bottom", type=int, default=20)
    p.add_argument("--per-channel-cap", type=int, default=2)
    p.add_argument("--bottom-min-subscribers", type=int, default=1000)
    p.add_argument("--max-duration", type=float, default=90)
    p.add_argument("--keywords", type=Path, help="JSON {niche: [keywords]} for scrolled videos")
    p.add_argument("--export", type=Path)
    p.set_defaults(func=cmd_rank)

    p = sub.add_parser("read")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--selection-id")
    p.add_argument("--items", type=Path, help="JSON list of {id, source} instead of a selection")
    p.add_argument("--niche")
    p.add_argument("--tier")
    p.add_argument("--ledger", type=Path, required=True)
    p.add_argument("--cap", type=float, required=True, help="global USD cap of the ledger")
    p.add_argument("--key-file", type=Path, required=True, help="holds OPENROUTER_API_KEY")
    p.add_argument("--model", default="google/gemini-3.8-flash")
    p.add_argument("--reserve", type=float, default=0.03)
    p.add_argument("--reasoning", default="low")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--output", type=Path, help="also append readings to this JSONL")
    p.set_defaults(func=cmd_read)

    p = sub.add_parser("verify")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--selection-id", required=True)
    p.add_argument("--subs-dir", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--count", type=int, default=5)
    p.add_argument("--seed", type=int, default=20261221)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("synthesize")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--selection-id", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.set_defaults(func=cmd_synthesize)

    p = sub.add_parser("export")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--selection-id", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.set_defaults(func=cmd_export)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "read" and not (args.items or args.selection_id):
        raise SystemExit("read needs --items or --selection-id")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
