# Niche research MVP

This feature runs separately from video processing. It collects public YouTube
Shorts candidates and Exa excerpts, plus metadata from client-supplied TikTok,
Instagram Reel and Shorts inspiration links. Available captions supply the observed
opening text and structure/CTA evidence. It produces a versioned profile with
clickable evidence; campaign edits and clip selection remain explicit later steps.
Video/audio downloads and automatic TikTok/Instagram discovery are disabled.

## Configuration and process

Apply the `db/migrations/20261222150*_niche_*.sql` files in name order, after the billing
(`20261222100000`–`100200`), agency (`20261222130000`–`130700`) and workspace
(`20261222140000`) migrations. If a newer version is already applied, renumber them first.

`20261222150000_niche_research.sql` creates the research tables.
It adds `niche_research_runs`, `niche_evidence`, `niche_profiles`, their indexes,
owner-only read policies, service-role write grants, citation/decision validation,
and `public.purge_expired_niche_data()`. It does not change signup, billing,
existing policies, or the campaigns table. The new migration can be reapplied.

`20261222150100_niche_discovery_sources.sql` adds
the run's `inspiration_urls` snapshot and evidence `source`, `provider`, `analysis`,
extends evidence kinds, and purges expired input URLs.

`20261222150200_niche_research_usage.sql` adds the ledger behind the daily ceilings.

All of them are idempotent and preserve the original tables' policies and signup
function.

The feature is **off by default**. `NICHE_RESEARCH_ENABLED` is read at startup by both
processes. While it is false, the API answers 503 before writing anything and the
worker claims no run: it calls no provider, needs no key, and only applies the
retention rules. Existing results stay readable.

YouTube and OpenRouter keys are required once enabled. Without an Exa key, web pages are
not searched: `coverage.gaps` contains `web_search_not_configured` and the run still
completes.

The API reads `app.niche_settings.NicheSettings`. The research worker extends the
existing worker settings through `app.niche.settings.NicheSettings`. Provider keys
belong to the worker only.

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `NICHE_RESEARCH_ENABLED` | `false` | Master switch, API and worker |
| `YOUTUBE_API_KEY` | empty | Official YouTube Data API key (worker) |
| `EXA_API_KEY` | empty | Exa search key (worker), optional |
| `OPENROUTER_API_KEY` | empty | Existing synthesis client (worker) |
| `NICHE_MAX_COST_USD` | `0.20` | Maximum reservation per run |
| `NICHE_DAILY_RUNS_PER_ACCOUNT` | `3` | Runs per account and per day (API) |
| `NICHE_DAILY_RUNS` | `50` | Runs per day, all accounts: one or two YouTube searches each (API) |
| `NICHE_DAILY_COST_USD` | `1.00` | Reserved dollars per day, all accounts (API) |
| `NICHE_RATE_LIMIT` | `5/hour` | Anti-burst limit per user, in memory (API) |
| `NICHE_CACHE_DAYS` | `14` | Cache lifetime, bounded to 30 days |
| `NICHE_MAX_VIDEOS` | `15` | Selected Shorts candidate cap, maximum 20 |
| `NICHE_YOUTUBE_CANDIDATES` | `50` | Candidates per result page, maximum 50 |
| `NICHE_YOUTUBE_SEARCH_PAGES` | `2` | Result pages read at most; each one is a search of the daily quota |
| `NICHE_SEARCH_DAYS` | `365` | Only videos published in this period |
| `NICHE_MIN_VIEWS` | `1000` | Videos below it are left out |
| `NICHE_VIDEOS_PER_CHANNEL` | `3` | Maximum videos of one channel in a sample |
| `NICHE_SHORT_MAX_DURATION_SECONDS` | `180` | Duration filter after official metadata |
| `NICHE_YTDLP_TIMEOUT_SECONDS` | `20` | Hard timeout for each metadata subprocess |
| `NICHE_YTDLP_SOCKET_TIMEOUT_SECONDS` | `10` | Extractor socket timeout |
| `NICHE_CAPTIONS_ENABLED` | `true` | Read the public pages of the videos for their captions |
| `NICHE_METADATA_CONCURRENCY` | `2` | Concurrent metadata/caption extractions, maximum 4 |
| `NICHE_THROTTLE_LIMIT` | `2` | Refusals in a row by one platform before a run stops asking it |
| `NICHE_YTDLP_MAX_OUTPUT_BYTES` | `8388608` | Maximum stdout/stderr per subprocess |
| `NICHE_SUBTITLE_MAX_BYTES` | `262144` | Maximum bytes read per subtitle file |
| `NICHE_TRANSCRIPT_CHARS` | `3000` | Caption text given to the model, per video |
| `NICHE_HOOK_SECONDS` | `3` | Opening caption window, maximum 3 seconds |
| `NICHE_THIRD_PARTY_DISCOVERY_ENABLED` | `false` | Fail-closed gate; no live adapter is wired |
| `NICHE_THIRD_PARTY_REQUEST_COST_USD` | unset | Required before a test-injected adapter can run |
| `NICHE_WEB_RESULTS` | `5` | Exa result cap, maximum 10 |
| `NICHE_RUN_TIMEOUT_SECONDS` | `720` | Maximum processing time per run. Real runs took ten to twenty seconds; reaching the limit loses the synthesis |
| `NICHE_MAINTENANCE_SECONDS` | `60` | Maintenance interval between runs |
| `NICHE_POLL_SECONDS` | `2` | Idle queue/database polling interval |
| `NICHE_YOUTUBE_SEARCH_UNITS` | `1` | Configurable search quota accounting |
| `NICHE_YOUTUBE_VIDEO_UNITS` | `1` | Metadata quota accounting |
| `NICHE_YOUTUBE_MAX_UNITS` | `1000` | Per-run YouTube ceiling |
| `NICHE_EXA_SEARCH_COST_USD` | `0.007` | Search reservation |
| `NICHE_EXA_PAGE_COST_USD` | `0.001` | Additional reservation per requested page |
| `NICHE_COST_SAFETY_FACTOR` | `1.10` | Cost reservation margin |

Other limits are declared in `app/niche/settings.py`. The model and token prices
come from the existing `models.lock.toml`, including `PRIMARY_TEXT_MODEL`
overrides. An unknown model price prevents a paid request.

Start the **separate** process from `apps/worker`:

```bash
python -m app.niche.worker
```

`DATABASE_URL` must be the same application database as the API; use a scratch
database for tests. The worker uses `REDIS_URL` and only
`clipfactory:niche:queue`. PostgreSQL queued rows also form a durable outbox:
lost Redis notifications are recovered by polling. Atomic claims prevent a
duplicate message from repeating paid work. A crashed active run is marked
`interrupted` after the processing deadline plus a grace period; it is not
automatically billed again. SIGTERM stops admission and drains the current run,
whose execution remains bounded by its timeout.

Cost is a **reserved upper estimate**, not measured provider billing. Each Exa
call and each OpenRouter HTTP attempt reserves its maximum cost first; retries,
timeouts, one semantic repair and the second reading consume the same budget. OpenRouter
price caps come from the model lock and exclude per-request fees. Its existing retry logic
is retained. The amount OpenRouter says it charged is kept apart, in the run's audit
(`openrouter_billed_usd`). A budget rejection returns a partial profile with a coverage
gap, without making the rejected request. HTTP response bodies are hashed for audit;
the bodies and credentials are not stored in the audit.

### Daily ceilings

A run is admitted only if the three daily ceilings allow it. The check and the insert
happen in one transaction, one admission at a time, so parallel requests cannot pass
together. Each run holds `NICHE_MAX_COST_USD` until the worker settles it to what it
really reserved; it counts on the day it was admitted or started, and as long as it is
active. Days follow the YouTube quota, reset at midnight Pacific time. A cache hit costs
nothing and does not count. `niche_research_usage` survives the deletion of a campaign
or an account, has no client access, and keeps 30 days.

The dollar ceiling counts reservations, not invoices: a run settles at about $0.10 and is
billed about $0.01. With the default values it stops first, after about ten runs a day.

A refusal returns 429: `niche_daily_limit` (this account) or `niche_daily_capacity` (the
service). The official quota is 100 searches a day for the whole Google project, and a run
makes up to `NICHE_YOUTUBE_SEARCH_PAGES`: lower `NICHE_DAILY_RUNS` if the key serves
anything else.

### Cache

Only successful, unexpired generic profiles are cached by normalized niche and
language. A cache hit copies public evidence with new IDs into the owner's run,
resets decisions and preserves the original freshness deadline. Campaign
audience, goal and user decisions never enter the shared synthesis or cache.
Runs containing client inspiration links bypass the shared cache entirely, even
when another customer supplies the same URLs. Profiles of an older schema version
cannot satisfy the new collection contract. Repeated active requests compare
the canonical inspiration set as well as niche/language.

Contact details are removed from every collected title, description and caption before
storage: creators publish e-mail addresses, phone numbers and links for their sponsors,
and this feature has no use for them.

Evidence expires at 30 days from retrieval. API reads hide expired evidence and
dependent profiles immediately. The worker physically purges expired evidence
and profiles, including copies of titles/metrics inside profile JSON. Operators
must keep maintenance running; if this process can remain stopped, schedule
`select public.purge_expired_niche_data()` independently in the database.

Provider assumptions were checked against the official
[YouTube quota table](https://developers.google.com/youtube/data/determine_quota_cost),
[YouTube retention policies](https://developers.google.com/youtube/terms/developer-policies),
[Exa search contract](https://exa.ai/docs/reference/search),
[Exa pricing](https://exa.ai/docs/admin/pricing), and
[OpenRouter price caps](https://openrouter.ai/docs/guides/routing/provider-selection).
The current quota documentation gives search its own daily bucket and one unit
per call. Legacy accounting can be configured at 100 units. Do not compare the
combined run counter to a project's daily quota without separating its buckets.
The request shape, the answer schema and the reported cost were checked against the real
OpenRouter endpoint on 2026-12-22. Two things only show there: the provider refuses size
limits in the schema, and unrestrained reasoning fills the whole output, so the answer
comes back cut and charged. Both are covered by a test that imitates the endpoint. The
editorial usefulness of the claims still needs a human reader.

## API and review contract

All three routes require a Supabase bearer token and ownership of the campaign.
Another user's IDs return 404. Direct authenticated database access is read-only
and constrained by campaign ownership. While the feature is disabled, creation
returns HTTP 503 with `detail.code = "niche_research_unavailable"`.

| Method | Path | Body | Result |
| --- | --- | --- | --- |
| POST | `/campaigns/{id}/niche-research` | `{"lang":"fr","inspiration_urls":[]}` | 202, run; may already be completed on generic cache hit |
| GET | `/niche-research/{run_id}` | none | 200, run plus `profile` and `evidence` |
| POST | `/niche-research/{run_id}/decisions` | `{"decisions":[{"item_id":"<uuid>","decision":"accepted"}]}` | 200, updated detail |

The niche comes from `campaigns.niche`, normalized with Unicode NFKC, case
folding and whitespace collapse. An empty niche returns `niche_required`.
Language defaults to French. Repeating creation while an identical research
request is active returns that run. Changing its language or niche returns 409
`niche_research_in_progress`.

`inspiration_urls` is optional: supply none or **3–10 distinct public video URLs**,
over HTTPS only. The hosts are a closed list and the stored URL is rebuilt, never
copied from the input:

| Platform | Accepted forms |
| --- | --- |
| TikTok | `/@handle/video/id`; share links `vm.tiktok.com/code`, `vt.tiktok.com/code`, `/t/code` |
| Instagram | `/reel/id`, `/reels/id`, `/handle/reel/id`, on `instagram.com` or `instagr.am` |
| YouTube | `/shorts/id`, `/watch?v=id`, `youtu.be/id` |

YouTube aliases become canonical Shorts candidate URLs and are duration-checked
after extraction. A share link is followed once, by the worker, and only counts if it
leads to a TikTok video; two links to the same video make one piece of evidence.
Tracking parameters/fragments are discarded; normalized duplicates, profiles,
playlists and foreign hosts are rejected with 422. The response includes the
normalized `inspiration_urls`. An active request with a different set of links
returns 409.

```json
{
  "lang": "fr",
  "inspiration_urls": [
    "https://www.tiktok.com/@fixture/video/1234567890123456789",
    "https://www.instagram.com/reel/FixtureAbcd/",
    "https://www.youtube.com/shorts/fixture0002"
  ]
}
```

These are synthetic contract examples, not real customer data. A failed link
adds a per-input coverage gap; successful proofs remain available. A client link
that matches an official result is fetched once, keeps its official metrics, and
appears in `coverage.client_inspiration_evidence_ids`.

Poll `current_step` (`queued`, `youtube`, `exa`, `third_party`, `inspirations`,
`synthesis`, then terminal status).
Terminal statuses are `completed`, `partial`, `failed`, `interrupted`, `expired`.
Inspect `error_code` and `profile.coverage.gaps` for partial results. The base
coverage gaps also describe known limitations; a completed result still declares
which texts/subtitles were available and is not representative of a whole niche.
`profile` is null until available and after expiry. `cost_usd` and
`max_cost_usd` are decimal strings in the HTTP response;
`cost_kind = "reserved_upper_estimate_usd"` identifies their interpretation.

Profile `schema_version = 3` uses a flat `items` array. Supported categories: `pains`,
`desires`, `objections`, `terms`, `slang`, `avoid_terms`, `working`, `hook_patterns`,
`structures`, `calls_to_action`, `norms`, `sensitive`. Each item holds:

| Field | Origin |
| --- | --- |
| `text` | The only words written by the model: its reading of the quotes |
| `quotes` | `{evidence_id, field, text}`: collected words, in the source's own spelling. `field` is `title`, `description`, `opening`, `call_to_action`, `captions` or `page` |
| `support` | Counted by code: `videos`, `sampled_videos`, `channels`, `web_pages`, `min_views`, `max_views` and a ready `label` ("observé dans 2 vidéos sur 15, 2 chaînes") |
| `evidence_ids`, `sources` | Joined by code: URL, metrics, dates, observations |

A keyword search also returns videos that have nothing to do with the niche. The model lists
them first; the code takes them out of every count, percentile and claim and reports them in
`coverage.off_topic_evidence_ids`. They stay in `evidence`: leave them out of a list of the
niche's videos, or show them as set aside. The customer's own links are never concerned.

The same passage is often published several times, by a sponsor or by several clippers. Code
compares the captions: videos that share half of their words count as one, the most viewed.
The others are reported in `coverage.copy_evidence_ids`, to be shown the same way.

### What the code refuses

The model must quote its evidence. A claim is dropped, alone, unless the code finds those
consecutive words (3 to 40, one for vocabulary) in the cited evidence:

- `quote_not_found`, `unknown_evidence`, `quote_length`, `no_citation`: no proof. A false
  quote next to a real one counts for nothing.
- `number`: digits and number words. All figures come from the evidence.
- `unprovable_wording`: trend, virality, frequency, effectiveness, effect on viewers. A
  small sample of videos that already succeeded cannot show any of it.
- `contact_or_link`, `text_length`, `duplicate`, `too_many`.
- `word_not_in_quote`: `terms` and `slang` must be words of the quote. They are then
  counted in the whole sample, not only where the model cited them.
- `order_not_shown`: `structures` need two passages or more of one video, in that order.
- `too_few_videos`: `working` means shared by three videos of two channels or more.
- `beyond_quote`: the words of the quote are real, but the sentence says more than they do.
  Code cannot judge that: a second, separate request receives the sentences and their
  quotes only, one video at a time, and names the pairs a reader could not accept. A video
  that does not show the whole sentence leaves its count and its quotes; the claim is
  dropped when the videos left are not enough. Tried on 36 pairs labelled beforehand, it
  found 15 of the 16 wrong ones and refused one of the 15 faithful ones, for a quarter of a
  cent. It is a model too: its opinion on arguable sentences can change.
  If it fails, the claims are published and `coverage.gaps` contains `claims_not_reread`.
- Hooks are quoted from the spoken opening, or from the title, and the `field` says which.
  Calls to action are quoted from the observed request.

`coverage.rejected_claims` counts the refusals by reason. If every claim is refused, one
repair is attempted. The quotes are exact; the last word on `text` belongs to a human,
hence the explicit accept/reject decisions. Always show the quotes and
`support.label` next to `text`.

`formats` contains duration percentiles of the videos found by the search, without the
customer's own examples, from five videos on; below, they are null. Its `sample_label`
says "sur N vidéos échantillonnées" or "across N sampled videos".

Evidence and item sources expose `kind`, `platform`, `source`, and `provider`.
Kinds are `youtube_short` (candidate), `tiktok_video`, `instagram_reel`, `web_page`
and the legacy `youtube_video`. Origins are `youtube_api`, `exa`,
`client_inspiration`, `third_party`. `coverage.by_source`, `by_platform`, and
`client_inspiration_evidence_ids` identify the observed sample and caption
availability. The profile explicitly identifies the disabled third-party path.
`coverage.youtube_formats` counts confirmed Shorts, ordinary short videos and unverified
ones.

## Shorts and metadata collection

Official discovery makes one `search.list` call with `videoDuration=short`,
`type=video`, `order=relevance`, `relevanceLanguage`, `regionCode` (FR or US) and
`publishedAfter`, then one `videos.list` call for statistics, durations and languages.
The same search brings different videos from one minute to the next, and half of a page
can be unusable: the next page is read when fewer than `NICHE_MAX_VIDEOS` remain.

- **Query**: the keywords of the niche only (`search_terms`). YouTube tries to match
  every word, so connectors and "en français" bring other subjects, and a hashtag brings
  tiny videos. `order=viewCount` returns the biggest videos of the world whatever the
  language: views rank the results afterwards, they do not choose them.
- **Filters**: declared language (`defaultAudioLanguage`, then `defaultLanguage`; an
  undeclared one is kept), duration, minimum views, videos per channel.
- **Rank**: `views_per_day`, a lifetime average computed by ClipFactory as
  `view_count / max(1, age_days_at_fetch)`. The first day counts in full, so a few hours
  of views are never extrapolated. It is not a recent growth measurement and must not be
  shown as a YouTube metric.

`coverage.youtube_search` states how the sample was built: query, region, period,
thresholds, number of candidates, exclusions by reason, videos and channels kept.

The official search has no definitive Shorts flag;
a video is a `youtube_short` until its page says otherwise (`youtube_video`), and
`short_format_unverified` marks those whose page was not read. See the [official search parameters](https://developers.google.com/youtube/data/reference/rest/v3/search/list)
and [Shorts eligibility](https://support.google.com/youtube/answer/15424877).

yt-dlp runs through `app/niche/providers/ytdlp_guard.py`, in a process that inherits no
environment variable (no key, database URL or proxy). Its audit hook only lets it
resolve the platforms' own hosts, only connect to public addresses on port 443, never
start another program and never write more than 2 MB to a file. This holds for redirects
and for a DNS answer pointing inside the private network; a refusal is logged as
`niche.destination_refused`. The extractor list is closed too: without `generic`,
yt-dlp cannot fetch an arbitrary address.

It is called with `--skip-download --write-auto-subs
--write-subs --dump-single-json --no-simulate`, no playlist, config, plugins,
cookies, browser credentials or persistent cache. Its installed CLI parser is
tested to ensure video download remains disabled despite `--no-simulate`.
Only temporary caption files are written; they are deleted on success,
failure, timeout and cancellation. No visual editing or audio analysis is inferred.

### Captions

- **Track**: the language spoken in the video. YouTube only gets its `-orig` tracks: any
  other name may be a machine translation, which it refuses to anonymous clients. Among
  several originals (automatic dubs), the language declared by the page decides. TikTok
  adds an unmarked English translation to foreign videos, so another language wins, and
  `captions_may_be_translated` marks the doubt.
- **Opening** (`hook_text`): the words that start before the third second. YouTube times
  each word. TikTok times lines, marked `hook_may_run_past_three_seconds`. Without speech
  in the opening, it stays null: later words are never presented as the hook.
- **Call to action** (`cta_text`): the last request addressed to the viewer, with the
  words around it, found with a separate vocabulary per language.
- **Storage**: the transcript is given to the model, then dropped. The database and the
  API only hold the opening, the call to action and the quotes used in the profile.
- **Refusals**: YouTube intermittently asks anonymous clients to prove they are human
  (HTTP 429, "not a bot"). After `NICHE_THROTTLE_LIMIT` refusals in a row a run stops
  asking that platform, keeps its official data, and ends `partial` with
  `captions_throttled`. Do not raise it on a host that also imports customers' videos:
  both use the same address, and YouTube refuses addresses, not features.

Reading captions from public pages is not covered by the YouTube API and its terms
restrict automated access. `NICHE_CAPTIONS_ENABLED=false` turns it off: official data and
client links still work, without openings or structures for the YouTube sample.

yt-dlp metrics never replace official YouTube metrics; their separate retrieval time
remains in `analysis.fetched_at`. Client metrics come from public extraction (TikTok
rounds them), with day precision flagged when only an upload date exists, and Instagram
gives neither views nor captions to anonymous clients. A title invented by the extractor
("Video by …") is replaced by the first line of the description, or by the account name.
Extractor failures become sanitized codes, never raw stderr.

`DiscoveryProvider` is the structural async `search(niche, lang)` boundary used
by collection. `ThirdPartyDiscoveryProvider` gates an injected adapter and its
budget; runtime wires **no** live endpoint or credentials. The simulated Apify
adapter lives only in tests and is exercised through the worker. Setting the
enabled flag alone returns `third_party_discovery_unavailable` and makes no
third-party call. Approval, an actual adapter and pricing validation are separate
future work; the founder comparison is in the private mission report.

The `profile.decisions` map contains only explicitly accepted/rejected item IDs.
Absent entries mean pending. Send `decision = "rejected"` to reverse an
acceptance. Unknown or duplicate item IDs reject the whole request with
`niche_invalid_decision`; an unavailable/expired profile returns 409
`niche_profile_not_ready`. Decisions never update campaign fields.

Render evidence text as text, show the URL and retrieval date, and display the
sample label and coverage gaps. Only offer campaign edits behind explicit user
actions. The future selection integration may call
`niche_profile_to_brief_context(detail["profile"])`: it includes only accepted,
unexpired items in an untrusted-data block of at most 1,200 characters. Selection
and scoring are deliberately not connected in this change.

## Offline validation

No keys, database or Redis are needed for the fixture CLI:

```bash
cd apps/worker
python -m app.niche.cli --niche "podcast" --lang fr --dry-run
python -m app.niche.cli --niche "podcast" --lang en --dry-run
```

Output explicitly identifies synthetic fixtures, zero cost and the coverage gap
`offline_fixture_not_live_research`. This tests contracts, not actual research.

The suites run in CI (`.github/workflows/pipeline-quality.yml`) with every provider
simulated and one disposable PostgreSQL service. `respx` and `fakeredis` are declared
in the `dev` extras and pinned in both `requirements.lock` files. Locally, start a
throwaway server and use the same variables:

```bash
docker run -d --name cf-scratch-niche -e POSTGRES_USER=clipfactory_test \
  -e POSTGRES_PASSWORD=test -e POSTGRES_DB=clipfactory_test \
  -p 127.0.0.1:55434:5432 postgres:17
export CLIPFACTORY_TEST_DATABASE_URL=postgresql://clipfactory_test:test@127.0.0.1:55434/clipfactory_test
export DATABASE_URL=$CLIPFACTORY_TEST_DATABASE_URL
export OPENAI_API_KEY=local STORAGE_BACKEND=local STORAGE_LOCAL_DIR=/tmp/clipfactory-test-clips
PYTHONPATH=apps/api apps/api/.venv/bin/python -m pytest apps/api/tests/test_niche_postgres.py -q
PYTHONPATH=apps/worker apps/worker/.venv/bin/python -m pytest apps/worker/tests -k niche -q
PYTHONPATH=apps/worker apps/worker/.venv/bin/python -m pytest \
  tests/integration/worker/test_niche_worker_process.py -q
docker rm -f cf-scratch-niche
```

`CLIPFACTORY_TEST_DATABASE_URL` must be a local `clipfactory_test` database. The API
suite creates its own `clipfactory_test_niche_<uuid>` database next to it with
`tests/integration/apply_schema.py` (the full migration chain), then drops it. It
replays the research migrations over existing data, checks real row-level security and
concurrent claims, and drives the API → worker → review path. The process test starts
`python -m app.niche.worker` for real, without Redis, and stops it with SIGTERM.
