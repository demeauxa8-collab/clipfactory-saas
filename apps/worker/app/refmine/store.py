"""Private SQLite research base: videos, dated statistics, selections, analyses.

The database file lives outside the repository (operator-chosen path). Statistics
are append-only snapshots, so views per day can be measured between two dates.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import uuid
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .youtube_api import ChannelRecord, VideoRecord

SCHEMA_VERSION = 1

_DDL = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, kind TEXT NOT NULL, started_at TEXT NOT NULL,
  finished_at TEXT, params TEXT NOT NULL, quota_units INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'running', notes TEXT);
CREATE TABLE IF NOT EXISTS channels (
  channel_id TEXT PRIMARY KEY, title TEXT NOT NULL, country TEXT,
  uploads_playlist TEXT, first_seen_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS channel_snapshots (
  channel_id TEXT NOT NULL REFERENCES channels(channel_id), taken_at TEXT NOT NULL,
  subscribers INTEGER, subscribers_hidden INTEGER NOT NULL, video_count INTEGER,
  view_count INTEGER, run_id TEXT NOT NULL, PRIMARY KEY (channel_id, taken_at));
CREATE TABLE IF NOT EXISTS videos (
  video_id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, title TEXT NOT NULL,
  description TEXT NOT NULL, published_at TEXT NOT NULL, duration_s REAL NOT NULL,
  embed_width INTEGER, embed_height INTEGER, audio_language TEXT, text_language TEXT,
  tags TEXT NOT NULL, first_seen_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS video_snapshots (
  video_id TEXT NOT NULL REFERENCES videos(video_id), taken_at TEXT NOT NULL,
  views INTEGER NOT NULL, likes INTEGER, comments INTEGER, run_id TEXT NOT NULL,
  PRIMARY KEY (video_id, taken_at));
CREATE TABLE IF NOT EXISTS discoveries (
  video_id TEXT NOT NULL, niche TEXT NOT NULL, query TEXT NOT NULL, origin TEXT NOT NULL,
  position INTEGER, run_id TEXT NOT NULL, discovered_at TEXT NOT NULL,
  PRIMARY KEY (video_id, niche, query, origin, run_id));
CREATE TABLE IF NOT EXISTS selections (
  selection_id TEXT NOT NULL, video_id TEXT NOT NULL, niche TEXT NOT NULL,
  tier TEXT NOT NULL, rank INTEGER NOT NULL, score REAL NOT NULL, metrics TEXT NOT NULL,
  created_at TEXT NOT NULL, PRIMARY KEY (selection_id, video_id));
CREATE TABLE IF NOT EXISTS analyses (
  analysis_id INTEGER PRIMARY KEY AUTOINCREMENT, video_id TEXT NOT NULL,
  source TEXT NOT NULL, model TEXT NOT NULL, analyzer_version TEXT NOT NULL,
  created_at TEXT NOT NULL, ok INTEGER NOT NULL, reading TEXT, error TEXT,
  cost_usd REAL NOT NULL, prompt_tokens INTEGER, completion_tokens INTEGER,
  reasoning_tokens INTEGER, seconds REAL);
CREATE TABLE IF NOT EXISTS caption_checks (
  analysis_id INTEGER PRIMARY KEY REFERENCES analyses(analysis_id), video_id TEXT NOT NULL,
  created_at TEXT NOT NULL, precision REAL, recall REAL, f1 REAL, sequence_ratio REAL,
  reference_text TEXT, model_text TEXT);
CREATE TABLE IF NOT EXISTS episode_links (
  short_id TEXT NOT NULL, episode_id TEXT NOT NULL, method TEXT NOT NULL,
  strength REAL NOT NULL, days_apart REAL NOT NULL, created_at TEXT NOT NULL,
  PRIMARY KEY (short_id, episode_id));
CREATE TABLE IF NOT EXISTS replay_curves (
  video_id TEXT PRIMARY KEY, read_at TEXT NOT NULL, points TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS edit_recipes (
  short_id TEXT NOT NULL, episode_id TEXT NOT NULL, version TEXT NOT NULL,
  created_at TEXT NOT NULL, accepted INTEGER NOT NULL, coverage REAL NOT NULL,
  niche TEXT NOT NULL, tier TEXT NOT NULL, score REAL NOT NULL, score_quantile REAL NOT NULL,
  features TEXT, segments TEXT, boundaries TEXT, replay_percentile REAL,
  PRIMARY KEY (short_id, episode_id, version));
CREATE INDEX IF NOT EXISTS video_snapshots_by_time ON video_snapshots(taken_at);
CREATE INDEX IF NOT EXISTS discoveries_by_niche ON discoveries(niche);
CREATE INDEX IF NOT EXISTS analyses_by_video ON analyses(video_id);
"""


def utc_now() -> str:
    return dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat()


class ResearchStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(_DDL)
        found = self.db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if found is None:
            self.db.execute(
                "INSERT INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
            )
        elif int(found["value"]) != SCHEMA_VERSION:
            raise RuntimeError(f"unsupported_schema:{found['value']}")
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    # -- runs --------------------------------------------------------------
    def start_run(self, kind: str, params: dict[str, Any]) -> str:
        run_id = f"{kind}-{dt.datetime.now(dt.UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
        self.db.execute(
            "INSERT INTO runs(run_id, kind, started_at, params) VALUES (?, ?, ?, ?)",
            (run_id, kind, utc_now(), json.dumps(params, ensure_ascii=False, sort_keys=True)),
        )
        self.db.commit()
        return run_id

    def finish_run(self, run_id: str, units: int, status: str = "ok", notes: str = "") -> None:
        self.db.execute(
            "UPDATE runs SET finished_at=?, quota_units=?, status=?, notes=? WHERE run_id=?",
            (utc_now(), units, status, notes, run_id),
        )
        self.db.commit()

    def units_today(self) -> int:
        """Quota spent by runs started today (Pacific midnight resets; UTC is close enough
        for a guard: the API itself is the authority)."""
        today = dt.datetime.now(dt.UTC).date().isoformat()
        row = self.db.execute(
            "SELECT COALESCE(SUM(quota_units), 0) AS units FROM runs WHERE started_at >= ?",
            (today,),
        ).fetchone()
        return int(row["units"])

    # -- writes ------------------------------------------------------------
    def upsert_channels(self, records: Iterable[ChannelRecord], run_id: str) -> int:
        taken = utc_now()
        count = 0
        for r in records:
            self.db.execute(
                "INSERT INTO channels(channel_id, title, country, uploads_playlist, first_seen_at)"
                " VALUES (?, ?, ?, ?, ?) ON CONFLICT(channel_id) DO UPDATE SET"
                " title=excluded.title, country=excluded.country,"
                " uploads_playlist=excluded.uploads_playlist",
                (r.channel_id, r.title, r.country, r.uploads_playlist, taken),
            )
            self.db.execute(
                "INSERT OR REPLACE INTO channel_snapshots VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    r.channel_id,
                    taken,
                    r.subscribers,
                    int(r.subscribers_hidden),
                    r.video_count,
                    r.view_count,
                    run_id,
                ),
            )
            count += 1
        self.db.commit()
        return count

    def upsert_videos(self, records: Iterable[VideoRecord], run_id: str) -> int:
        taken = utc_now()
        count = 0
        for r in records:
            self.db.execute(
                "INSERT INTO videos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(video_id) DO UPDATE SET title=excluded.title,"
                " description=excluded.description, duration_s=excluded.duration_s,"
                " embed_width=COALESCE(excluded.embed_width, videos.embed_width),"
                " embed_height=COALESCE(excluded.embed_height, videos.embed_height),"
                " audio_language=excluded.audio_language, text_language=excluded.text_language,"
                " tags=excluded.tags",
                (
                    r.video_id,
                    r.channel_id,
                    r.title,
                    r.description,
                    r.published_at,
                    r.duration_s,
                    r.embed_width,
                    r.embed_height,
                    r.audio_language,
                    r.text_language,
                    json.dumps(list(r.tags), ensure_ascii=False),
                    taken,
                ),
            )
            self.db.execute(
                "INSERT OR REPLACE INTO video_snapshots VALUES (?, ?, ?, ?, ?, ?)",
                (r.video_id, taken, r.views, r.likes, r.comments, run_id),
            )
            count += 1
        self.db.commit()
        return count

    def add_discoveries(
        self, rows: Iterable[tuple[str, str, str, str, int | None]], run_id: str
    ) -> None:
        taken = utc_now()
        self.db.executemany(
            "INSERT OR IGNORE INTO discoveries VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(v, n, q, o, p, run_id, taken) for v, n, q, o, p in rows],
        )
        self.db.commit()

    def save_selection(self, selection_id: str, rows: list[dict[str, Any]]) -> None:
        created = utc_now()
        self.db.executemany(
            "INSERT OR REPLACE INTO selections VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    selection_id,
                    row["id"],
                    row["niche"],
                    row["tier"],
                    row["rank"],
                    row["score"],
                    json.dumps(row, ensure_ascii=False),
                    created,
                )
                for row in rows
            ],
        )
        self.db.commit()

    def add_analysis(self, row: dict[str, Any]) -> int:
        cursor = self.db.execute(
            "INSERT INTO analyses(video_id, source, model, analyzer_version, created_at, ok,"
            " reading, error, cost_usd, prompt_tokens, completion_tokens, reasoning_tokens,"
            " seconds) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                row["video_id"],
                row["source"],
                row["model"],
                row["analyzer_version"],
                utc_now(),
                int(row["ok"]),
                json.dumps(row["reading"], ensure_ascii=False) if row.get("reading") else None,
                row.get("error"),
                float(row.get("cost_usd") or 0.0),
                row.get("prompt_tokens"),
                row.get("completion_tokens"),
                row.get("reasoning_tokens"),
                row.get("seconds"),
            ),
        )
        self.db.commit()
        return int(cursor.lastrowid)

    def add_caption_check(self, analysis_id: int, video_id: str, check: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO caption_checks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                analysis_id,
                video_id,
                utc_now(),
                check["precision"],
                check["recall"],
                check["f1"],
                check["sequence_ratio"],
                check["reference_text"],
                check["model_text"],
            ),
        )
        self.db.commit()

    def save_episode_links(self, links: Iterable[Any]) -> None:
        self.db.executemany(
            "INSERT OR REPLACE INTO episode_links VALUES (?, ?, ?, ?, ?, ?)",
            [
                (k.short_id, k.episode_id, k.method, k.strength, k.days_apart, utc_now())
                for k in links
            ],
        )
        self.db.commit()

    def save_replay_curve(self, video_id: str, points: Iterable[Any]) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO replay_curves VALUES (?, ?, ?)",
            (video_id, utc_now(), json.dumps([list(p) for p in points])),
        )
        self.db.commit()

    def save_recipe(self, row: dict[str, Any]) -> None:
        def packed(key: str) -> str | None:
            return json.dumps(row[key], ensure_ascii=False) if row.get(key) is not None else None

        self.db.execute(
            "INSERT OR REPLACE INTO edit_recipes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                row["short_id"],
                row["episode_id"],
                row["version"],
                utc_now(),
                int(row["accepted"]),
                row["coverage"],
                row["niche"],
                row["tier"],
                row["score"],
                row["score_quantile"],
                packed("features"),
                packed("segments"),
                packed("boundaries"),
                row.get("replay_percentile"),
            ),
        )
        self.db.commit()

    # -- reads -------------------------------------------------------------
    def tracked_video_ids(self) -> list[str]:
        return [r["video_id"] for r in self.db.execute("SELECT video_id FROM videos")]

    def tracked_channel_ids(self) -> list[str]:
        return [r["channel_id"] for r in self.db.execute("SELECT channel_id FROM channels")]

    def channel_uploads(self) -> dict[str, str]:
        return {
            r["channel_id"]: r["uploads_playlist"]
            for r in self.db.execute(
                "SELECT channel_id, uploads_playlist FROM channels"
                " WHERE uploads_playlist IS NOT NULL"
            )
        }

    def latest_videos(self) -> list[dict[str, Any]]:
        """Each video with its latest snapshot, its channel's latest subscriber count and
        the niches that discovered it (first discovery order kept)."""
        rows = self.db.execute(
            """
            WITH last_v AS (
              SELECT s.* FROM video_snapshots s
              JOIN (SELECT video_id, MAX(taken_at) AS t FROM video_snapshots GROUP BY video_id) m
                ON m.video_id = s.video_id AND m.t = s.taken_at),
            last_c AS (
              SELECT s.* FROM channel_snapshots s
              JOIN (SELECT channel_id, MAX(taken_at) AS t FROM channel_snapshots
                    GROUP BY channel_id) m
                ON m.channel_id = s.channel_id AND m.t = s.taken_at)
            SELECT v.*, last_v.views, last_v.likes, last_v.comments, last_v.taken_at,
                   last_c.subscribers, c.title AS channel_title, c.country
            FROM videos v JOIN last_v USING (video_id)
            LEFT JOIN channels c ON c.channel_id = v.channel_id
            LEFT JOIN last_c ON last_c.channel_id = v.channel_id
            """
        ).fetchall()
        niches: dict[str, list[tuple[str, str]]] = {}
        for r in self.db.execute(
            "SELECT video_id, niche, query, origin FROM discoveries ORDER BY discovered_at, rowid"
        ):
            niches.setdefault(r["video_id"], []).append((r["niche"], r["origin"]))
        result = []
        for row in rows:
            item = dict(row)
            item["tags"] = json.loads(item["tags"])
            item["discovered"] = niches.get(item["video_id"], [])
            result.append(item)
        return result

    def velocity(self, video_id: str, min_hours: float = 20) -> float | None:
        """Views per day between the two most distant snapshots at least min_hours apart."""
        rows = self.db.execute(
            "SELECT taken_at, views FROM video_snapshots WHERE video_id=? ORDER BY taken_at",
            (video_id,),
        ).fetchall()
        if len(rows) < 2:
            return None
        first, last = rows[0], rows[-1]
        hours = (
            dt.datetime.fromisoformat(last["taken_at"])
            - dt.datetime.fromisoformat(first["taken_at"])
        ).total_seconds() / 3600
        if hours < min_hours:
            return None
        return (last["views"] - first["views"]) / (hours / 24)

    def readings(self, analyzer_version: str | None = None) -> dict[str, dict[str, Any]]:
        """Latest successful reading per video."""
        query = "SELECT * FROM analyses WHERE ok=1"
        params: tuple[Any, ...] = ()
        if analyzer_version:
            query += " AND analyzer_version=?"
            params = (analyzer_version,)
        result = {}
        for row in self.db.execute(query + " ORDER BY analysis_id", params):
            result[row["video_id"]] = {**dict(row), "reading": json.loads(row["reading"])}
        return result

    def selection(self, selection_id: str) -> list[dict[str, Any]]:
        return [
            json.loads(r["metrics"])
            for r in self.db.execute(
                "SELECT metrics FROM selections WHERE selection_id=? ORDER BY niche, tier, rank",
                (selection_id,),
            )
        ]

    def recipes(self, version: str, accepted_only: bool = True) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM edit_recipes WHERE version=? AND accepted>=? ORDER BY short_id",
            (version, int(accepted_only)),
        )
        result = []
        for row in rows:
            item = dict(row)
            for key in ("features", "segments", "boundaries"):
                item[key] = json.loads(item[key]) if item[key] else None
            result.append(item)
        return result

    def as_dict(self, record: Any) -> dict[str, Any]:
        return asdict(record)
