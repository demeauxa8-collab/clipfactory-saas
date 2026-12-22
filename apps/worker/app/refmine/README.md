# Reference miner (`app.refmine`)

Research tooling that finds short vertical clips that perform in a niche, keeps a dated,
private record of their statistics, and reads a sample with a native video model. It is
**not imported by the job runner**. No data, media, keys or machine paths belong in Git:
the database, the readings and the reports live in a private folder chosen at run time.

## Pieces

| Module | Role |
|---|---|
| `youtube_api.py` | YouTube Data API v3: `search.list` (100 units), `videos.list`, `channels.list`, `playlistItems.list` (1 unit per 50). Quota guard per process. |
| `discovery.py` | Niche queries (most viewed + most relevant, region FR, language fr, `videoDuration=short`), then a scroll of the recent uploads of every account that posted a vertical short. Daily `snapshot`. yt-dlp is kept **only** for automatic captions (the API serves captions to owners only). |
| `store.py` | SQLite base: `videos`, `video_snapshots` (dated views/likes/comments), `channels`, `channel_snapshots`, `discoveries` (niche, query, origin), `selections`, `analyses` (model, analyzer version, cost, tokens), `caption_checks`, `runs` (quota units). |
| `ranking.py` | Eligibility (vertical, 15-90 s, 14-548 days old, French) and a score per niche: mean percentile of log views/day since publication, log views per subscriber, log views/day relative to the median of the same channel's shorts. Top N and a contrast sample (channels with 1,000+ subscribers, videos 21+ days old), two videos per channel at most. |
| `openrouter.py`, `analyzer.py`, `schema.py` | Native video reading (YouTube URL pinned to Google AI Studio, or a local MP4 sent as base64) into a strict JSON schema: on-screen hook, first 3 s of speech, every cut timestamp, zooms, captions, B-roll, structure, ending. |
| `episodes.py`, `pairing.py` | Candidate source episodes of a Short (description link, or rare title words on the same channel within 45 days) and the reading order of a bounded study. |
| `caption_fetch.py` | Public automatic captions and replay curve, no media: one request every 4 to 8 s, each video asked once, a hard allowance, and a full stop at the first refusal (the `STOPPED` file must be removed by hand). |
| `alignment.py`, `recipes.py` | Words of the Short on the words of the episode: ordered source ranges, jumps, teaser taken from later, moments, compression, replay percentile. |
| `recipe_stats.py` | Top vs bottom third, with a permutation test inside each channel; Shorts of one episode against each other. |
| `budget.py` | JSONL cost ledger shared by every paid call, with a hard cap checked before each call. |
| `subtitles.py` | YouTube `json3` captions and a token agreement score for the first 3 seconds. |
| `synthesis.py` | Top vs contrast: medians and quartiles, frequencies, Mann-Whitney and Fisher p-values (small samples: correlation only). |

## Typical run

```sh
export R="$HOME/clipfactory-research"   # private folder: .env with YOUTUBE_API_KEY (mode 600)
PYTHONPATH=apps/worker python apps/worker/scripts/refmine.py discover --db "$R/refmine.sqlite" \
  --env-file "$R/.env" --queries "$R/queries.json" --published-after 2025-06-21T00:00:00Z
PYTHONPATH=apps/worker python apps/worker/scripts/refmine.py rank --db "$R/refmine.sqlite" \
  --as-of 2026-12-21 --niches infopreneur_business,lifestyle_devperso,podcasts_fr \
  --selection-id sel-2026-12-21 --export "$R/selection.json"
PYTHONPATH=apps/worker python apps/worker/scripts/refmine.py read --db "$R/refmine.sqlite" \
  --selection-id sel-2026-12-21 --ledger "$R/ledger.jsonl" --cap 1.00 --key-file <dotenv>
```

`queries.json` is a list of `{"text": "...", "niche": "..."}`. `verify`, `synthesize` and
`export` take the same `--db` and `--selection-id`.

## How Shorts were cut from their episode (one-off study)

```sh
python apps/worker/scripts/refmine_recipes.py episodes --db ... --env-file ... # long uploads
python apps/worker/scripts/refmine_recipes.py collect  --db ... --captions-dir ... --target 60
python apps/worker/scripts/refmine_recipes.py realign  --db ... --captions-dir ...
python apps/worker/scripts/refmine_recipes.py export   --db ... --output recipes.json --csv recipes.csv
```

All four take `--as-of`, `--niches` and `--keywords`, as `rank` does, so the score is the same.
A pair is accepted when at least 70 % of the Short's words lie in runs of four words or more
found in the episode. Bounds are caption times of matched words (about 0.3 s): fine for
order and jumps, not for frame-accurate cuts. Captions are private analysis material and
are never republished.

## Daily snapshot (prepared, not enabled)

`scripts/refmine_snapshot.sh` re-measures every tracked video and channel (about one unit
per 50 items, far below the 10,000 daily units). Views per day between two snapshots
(`ResearchStore.velocity`) become available from the second day; the first ranking uses
views per day since publication. To enable it on the Mac that holds the base:

```sh
sed -e "s|__HOME__|$HOME|g" -e "s|__REPO__|$PWD|g" ops/macos/com.clipfactory.refmine-snapshot.plist \
  > "$HOME/Library/LaunchAgents/com.clipfactory.refmine-snapshot.plist"
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.clipfactory.refmine-snapshot.plist"
```

`ops/macos/install.sh` does not load it. Environment overrides: `REFMINE_HOME`,
`REFMINE_PYTHON`, `REFMINE_UNIT_BUDGET`.

## Limits

- Only YouTube. TikTok and Instagram have no clean access for this use (no public research
  API open to us, scraping is against their terms); they are not covered.
- The model reads video at about one frame per second: it misses cuts. On eight clips
  checked frame by frame it listed 44 cuts where 71 exist, 41 of them within 0.5 s of a
  real one: cut statistics are lower bounds.
- Views depend on distribution, timing and the account as much as on the edit. Top vs
  contrast differences are correlations measured on small samples, not causes.
