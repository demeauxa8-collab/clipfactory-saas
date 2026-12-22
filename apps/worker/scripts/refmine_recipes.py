#!/usr/bin/env python3
"""One-off study: how published Shorts were cut from their long episode.

  episodes  long uploads of the channels that posted eligible Shorts (YouTube Data API)
  collect   link, read public captions slowly, align, store accepted recipes
  realign   measure every cached pair again, without any request
  export    accepted recipes with statistics as JSON and CSV

Everything is written to the private research folder given on the command line.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
from itertools import pairwise
from pathlib import Path

from app.refmine.alignment import align, atoms
from app.refmine.caption_fetch import CaptionReader, CaptionStop
from app.refmine.episodes import EpisodeLink, candidate_links, linked_ids
from app.refmine.openrouter import load_api_key
from app.refmine.pairing import PairQueue
from app.refmine.ranking import Eligibility, score_rows, with_terciles
from app.refmine.recipes import (
    ReplayCurve,
    ReplayPoint,
    features,
    replay_percentile,
    restore_trailer_line,
)
from app.refmine.store import ResearchStore
from app.refmine.subtitles import TimedToken, parse_json3
from app.refmine.youtube_api import YouTubeApiError, YouTubeDataApi

VERSION = "recipe-3"


def _log(row: dict) -> None:
    print(json.dumps(row, ensure_ascii=False), flush=True)


def _scored(args: argparse.Namespace, store: ResearchStore, max_duration: float = 90):
    as_of = dt.datetime.fromisoformat(args.as_of).replace(tzinfo=dt.UTC).timestamp()
    keywords = json.loads(args.keywords.read_text(encoding="utf-8"))
    videos = store.latest_videos()
    scored, _ = score_rows(
        videos, as_of, Eligibility(max_duration_s=max_duration), args.niches.split(","), keywords
    )
    return {v["video_id"]: v for v in videos}, {r["video_id"]: r for r in with_terciles(scored)}


def cmd_episodes(args: argparse.Namespace) -> int:
    store = ResearchStore(args.db)
    videos, shorts = _scored(args, store)
    channels = sorted({r["channel_id"] for r in shorts.values()})
    run = store.start_run("episodes", {"channels": len(channels)})
    api = YouTubeDataApi(
        load_api_key(args.env_file, "YOUTUBE_API_KEY"), unit_budget=args.unit_budget
    )
    ids = [i for r in shorts.values() for i in linked_ids(r["description"], r["video_id"])]
    try:
        for channel in channels:
            try:
                # Uploads without the Shorts tab: same id, other prefix.
                ids += api.recent_uploads("UULF" + channel[2:], args.uploads_per_channel)
            except YouTubeApiError as exc:
                if "budget" in str(exc) or "quota" in str(exc).lower():
                    raise
        records = api.videos(i for i in dict.fromkeys(ids) if i not in videos)
        store.upsert_videos(records, run)
    except YouTubeApiError as exc:
        store.finish_run(run, api.units_used, "failed", str(exc))
        _log({"error": str(exc), "units": api.units_used})
        return 1
    finally:
        api.close()
    store.finish_run(run, api.units_used)
    _log({"channels": len(channels), "stored": len(records), "units": api.units_used})
    return 0


def _spoken(tokens: list[TimedToken], segments) -> list[str]:
    """Everything the clip says, cut at the segment starts: unmatched words included."""
    if not segments:
        return []
    starts = [0.0, *(s.clip_start for s in segments[1:]), float("inf")]
    return [
        " ".join(t.text for t in tokens if a - 0.01 <= t.start_s < b - 0.01)
        for a, b in pairwise(starts)
    ]


def _measure(short: dict, link, short_file: Path, episode_file: Path, episode: dict, curve) -> dict:
    episode_tokens = parse_json3(episode_file)
    short_tokens = parse_json3(short_file)
    result = align(short_tokens, episode_tokens)
    accepted = result.coverage >= 0.7 and result.matched_words >= 20
    row = {
        "short_id": link.short_id,
        "episode_id": link.episode_id,
        "version": VERSION,
        "accepted": accepted,
        "coverage": round(result.coverage, 3),
        "niche": short["niche"],
        "tier": short["tier"],
        "score": short["score"],
        "score_quantile": short["score_quantile"],
        "segments": [
            {**s.__dict__, "spoken": spoken}
            for s, spoken in zip(
                result.segments, _spoken(short_tokens, result.segments), strict=True
            )
        ],
        "boundaries": [b.__dict__ for b in result.boundaries],
    }
    if result.segments:
        placed, from_trailer = restore_trailer_line(result, atoms(episode_tokens))
        row["features"] = {
            **features(placed, short["duration_s"], episode["duration_s"]),
            "first_line_from_trailer": from_trailer,
            "covers_short_s": round(
                sum(s.clip_end - s.clip_start for s in result.segments) / short["duration_s"], 3
            ),
        }
        if curve:
            replay = ReplayCurve([ReplayPoint(*p) for p in curve])
            row["replay_percentile"] = replay_percentile(replay, placed.segments)
    return row


def cmd_collect(args: argparse.Namespace) -> int:
    store = ResearchStore(args.db)
    videos, shorts = _scored(args, store)
    links = candidate_links(list(shorts.values()), videos)
    store.save_episode_links(links)
    queue = PairQueue(shorts, links, per_channel=args.per_channel)
    known = {(k.short_id, k.episode_id): k for k in links}
    for row in store.recipes(VERSION, accepted_only=False):  # an interrupted run goes on
        pair = (row["short_id"], row["episode_id"])
        if pair in known:
            queue.report(known[pair], bool(row["accepted"]))
    reader = CaptionReader(args.captions_dir, allowance=args.allowance)
    reasons: dict[str, int] = {}
    while sum(queue.totals.values()) < args.target:
        link = queue.next()
        if link is None:
            break
        try:
            short_captions = reader.fetch(link.short_id)
            if short_captions.status != "ok":
                queue.report(link, False, readable=False)
                reasons["short_" + short_captions.status] = (
                    reasons.get("short_" + short_captions.status, 0) + 1
                )
                continue
            episode_captions = reader.fetch(link.episode_id)
        except CaptionStop as exc:
            _log({"stop": str(exc)[:200]})
            break
        if episode_captions.status != "ok":
            queue.report(link, False, readable=False)
            key = "episode_" + episode_captions.status
            reasons[key] = reasons.get(key, 0) + 1
            continue
        if episode_captions.replay:
            store.save_replay_curve(link.episode_id, episode_captions.replay)
        row = _measure(
            shorts[link.short_id],
            link,
            Path(short_captions.path),
            Path(episode_captions.path),
            videos[link.episode_id],
            episode_captions.replay,
        )
        store.save_recipe(row)
        queue.report(link, row["accepted"])
        key = "accepted" if row["accepted"] else "words_do_not_match"
        reasons[key] = reasons.get(key, 0) + 1
        _log(
            {
                "short": link.short_id,
                "method": link.method,
                "coverage": row["coverage"],
                "accepted": row["accepted"],
                "tier": row["tier"],
                "totals": queue.totals,
                "asked": reader.used,
                "http": reader.pace.requests,
            }
        )
    _log({"done": queue.totals, "asked": reader.used, "outcomes": reasons})
    return 0


def cmd_realign(args: argparse.Namespace) -> int:
    """Every cached Short against every cached episode it links to or shares a channel
    with. No request: used after a change of the alignment rules."""
    store = ResearchStore(args.db)
    videos, shorts = _scored(args, store)
    links = {(k.short_id, k.episode_id): k for k in candidate_links(list(shorts.values()), videos)}
    reader = CaptionReader(args.captions_dir, allowance=0)
    cached = [c for c in reader.results() if c.status == "ok"]
    episodes = [c for c in cached if videos[c.video_id]["duration_s"] >= 480]
    totals = {"accepted": 0, "refused": 0, "found_without_link": 0}
    for short in (c for c in cached if c.video_id in shorts):
        best = None
        for episode in episodes:
            link = links.get((short.video_id, episode.video_id))
            same = videos[short.video_id]["channel_id"] == videos[episode.video_id]["channel_id"]
            if link is None and not same:
                continue
            row = _measure(
                shorts[short.video_id],
                link or EpisodeLink(short.video_id, episode.video_id, "words", 0.0, 0.0),
                Path(short.path),
                Path(episode.path),
                videos[episode.video_id],
                episode.replay,
            )
            if best is None or row["coverage"] > best[0]["coverage"]:
                best = (row, link)
        if best is None:
            continue
        row, link = best
        store.save_recipe(row)
        totals["accepted" if row["accepted"] else "refused"] += 1
        if row["accepted"] and link is None:
            totals["found_without_link"] += 1
            store.save_episode_links(
                [EpisodeLink(row["short_id"], row["episode_id"], "words", 0.0, 0.0)]
            )
    _log(totals)
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    store = ResearchStore(args.db)
    videos, shorts = _scored(args, store)
    links = {
        (r["short_id"], r["episode_id"]): dict(r)
        for r in store.db.execute("SELECT * FROM episode_links")
    }
    rows = []
    for recipe in store.recipes(VERSION, accepted_only=not args.all):
        short, episode = shorts[recipe["short_id"]], videos[recipe["episode_id"]]
        link = links.get(
            (recipe["short_id"], recipe["episode_id"]),
            {"method": "words", "strength": 0.0, "days_apart": 0.0},
        )
        rows.append(
            {
                **recipe,
                "short_url": f"https://www.youtube.com/shorts/{recipe['short_id']}",
                "episode_url": f"https://www.youtube.com/watch?v={recipe['episode_id']}",
                "channel": short["channel_title"],
                "channel_id": short["channel_id"],
                "short_title": short["title"],
                "episode_title": episode["title"],
                "short_duration_s": short["duration_s"],
                "episode_duration_s": episode["duration_s"],
                "views": short["views"],
                "episode_views": episode["views"],
                "subscribers": short["subscribers"],
                "views_per_day": round(short["views_per_day"], 1),
                "views_per_subscriber": short["views_per_subscriber"],
                "link_method": link["method"],
                "link_strength": round(link["strength"], 2),
                "days_after_episode": round(link["days_apart"], 1),
            }
        )
    args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.csv and rows:
        flat = []
        for row in rows:
            item = {k: v for k, v in row.items() if k not in ("features", "segments", "boundaries")}
            item.update(row["features"] or {})
            item["source_ranges"] = " | ".join(
                f"{s['source_start']:.1f}-{s['source_end']:.1f}" for s in row["segments"]
            )
            flat.append(item)
        with args.csv.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(flat[0]))
            writer.writeheader()
            writer.writerows(flat)
    _log({"exported": len(rows)})
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, func in (
        ("episodes", cmd_episodes),
        ("collect", cmd_collect),
        ("realign", cmd_realign),
        ("export", cmd_export),
    ):
        p = sub.add_parser(name)
        p.add_argument("--db", type=Path, required=True)
        p.add_argument("--as-of", required=True)
        p.add_argument("--niches", required=True, help="comma-separated, priority order")
        p.add_argument("--keywords", type=Path, required=True)
        p.set_defaults(func=func)
        if name == "episodes":
            p.add_argument("--env-file", type=Path, required=True)
            p.add_argument("--unit-budget", type=int, default=3000)
            p.add_argument("--uploads-per-channel", type=int, default=100)
        elif name == "collect":
            p.add_argument("--captions-dir", type=Path, required=True)
            p.add_argument("--allowance", type=int, default=200, help="videos asked for, ever")
            p.add_argument("--target", type=int, default=60)
            p.add_argument("--per-channel", type=int, default=6)
        elif name == "realign":
            p.add_argument("--captions-dir", type=Path, required=True)
        else:
            p.add_argument("--output", type=Path, required=True)
            p.add_argument("--csv", type=Path)
            p.add_argument("--all", action="store_true", help="refused pairs too")
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
