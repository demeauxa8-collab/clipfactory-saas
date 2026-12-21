# Niche research MVP

This feature runs separately from video processing. It collects public YouTube
metadata and Exa excerpts, then produces a versioned profile with clickable
evidence. It does not update a campaign, select clips, score virality, download
media, or scrape pages. Titles and descriptions are the only video text used.

## Configuration and process

Apply `db/migrations/20261222090000_niche_research.sql` after existing migrations.
It adds `niche_research_runs`, `niche_evidence`, `niche_profiles`, their indexes,
owner-only read policies, service-role write grants, citation/decision validation,
and `public.purge_expired_niche_data()`. It does not change signup, billing,
existing policies, or the campaigns table. The new migration can be reapplied.

The API reads `app.niche_settings.NicheSettings`. The research worker extends the
existing worker settings through `app.niche.settings.NicheSettings`. Set the same
research options on both processes; existing settings files remain unchanged.

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `YOUTUBE_API_KEY` | empty | Official YouTube Data API key |
| `EXA_API_KEY` | empty | Exa search key |
| `OPENROUTER_API_KEY` | empty | Existing synthesis client |
| `NICHE_MAX_COST_USD` | `0.50` | Maximum reservation per run |
| `NICHE_CACHE_DAYS` | `14` | Cache lifetime, bounded to 30 days |
| `NICHE_RATE_LIMIT` | `5/hour` | API creation limit per authenticated user |
| `NICHE_MAX_VIDEOS` | `15` | YouTube result cap, maximum 50 |
| `NICHE_WEB_RESULTS` | `5` | Exa result cap, maximum 10 |
| `NICHE_RUN_TIMEOUT_SECONDS` | `240` | Maximum processing time per run |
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
timeouts and one semantic repair consume the same budget. OpenRouter price caps
come from the model lock and exclude per-request fees. Its existing retry logic
is retained. A budget rejection returns a partial profile with a coverage gap,
without making the rejected request. HTTP response bodies are hashed for audit;
the bodies and credentials are not stored in the audit.

Only successful, unexpired generic profiles are cached by normalized niche and
language. A cache hit copies public evidence with new IDs into the owner's run,
resets decisions and preserves the original freshness deadline. Campaign
audience, goal and user decisions never enter the shared synthesis or cache.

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
No live paid call has been used to validate billing or editorial usefulness.

## API and review contract

All three routes require a Supabase bearer token and ownership of the campaign.
Another user's IDs return 404. Direct authenticated database access is read-only
and constrained by campaign ownership. Missing provider keys return HTTP 503
with `detail.code = "niche_research_unavailable"` before inserting a run.

| Method | Path | Body | Result |
| --- | --- | --- | --- |
| POST | `/campaigns/{id}/niche-research` | `{"lang":"fr"}` or `{"lang":"en"}` | 202, run; may already be completed on cache hit |
| GET | `/niche-research/{run_id}` | none | 200, run plus `profile` and `evidence` |
| POST | `/niche-research/{run_id}/decisions` | `{"decisions":[{"item_id":"<uuid>","decision":"accepted"}]}` | 200, updated detail |

The niche comes from `campaigns.niche`, normalized with Unicode NFKC, case
folding and whitespace collapse. An empty niche returns `niche_required`.
Language defaults to French. Repeating creation while an identical research
request is active returns that run. Changing its language or niche returns 409
`niche_research_in_progress`.

Poll `current_step` (`queued`, `youtube`, `exa`, `synthesis`, then terminal status).
Terminal statuses are `completed`, `partial`, `failed`, `interrupted`, `expired`.
Inspect `error_code` and `profile.coverage.gaps` for partial results. The base
coverage gaps also describe known limitations; a completed result still declares
that it only inspected titles/descriptions and is not representative of a whole
niche. `profile` is null until available and after expiry. `cost_usd` and
`max_cost_usd` are decimal strings in the HTTP response;
`cost_kind = "reserved_upper_estimate_usd"` identifies their interpretation.

Profile `schema_version = 1` uses a flat `items` array. Every item has a UUID,
`category`, `text`, `evidence_ids`, and `sources` joined by code. Supported
categories: `pains`, `desires`, `objections`, `terms`, `slang`, `avoid_terms`,
`working`, `hook_patterns`, `structures`, `norms`, `sensitive`. A hook's
`example_text` is an actual source title; its generated `text` describes a
formula. Metrics, dates and URLs are copied from evidence, never LLM output.
Free text containing digits, numeric Unicode symbols or recognized French/
English number words is rejected even when a citation exists.

`formats` contains duration percentiles computed by code and evidence IDs. Its
`sample_label` explicitly says “sur N vidéos échantillonnées” or “across N
sampled videos”. Missing durations remain null. No trend, saturation or
subscriber-normalized performance claim is produced from this small snapshot.
Existing citations establish traceability; semantic truth still needs review.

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

Install the existing API/worker dependencies plus `pytest`, `pytest-asyncio`,
`respx`, `fakeredis[lua]` and optionally `pytest-cov` in the clone's virtualenv.
The integration harness accepts only
`127.0.0.1:55434/cf_niche_test` or `localhost:55434/cf_niche_test` and recreates
the scratch schemas. **Never point it at application data.**

```bash
export PATH=/opt/homebrew/bin:$PATH
docker run -d --name cf-scratch-niche -e POSTGRES_HOST_AUTH_METHOD=trust \
  -e POSTGRES_DB=cf_niche_test -p 127.0.0.1:55434:5432 postgres:17-alpine
export DATABASE_URL=postgresql://postgres@127.0.0.1:55434/cf_niche_test
export CLIPFACTORY_TEST_DATABASE_URL=$DATABASE_URL
export OPENAI_API_KEY=fixture
export STORAGE_BACKEND=local
export STORAGE_LOCAL_DIR=$PWD/.briefs/test-storage
PYTHONPATH=apps/api .venv/bin/python -m pytest apps/api/tests -q
PYTHONPATH=apps/worker .venv/bin/python -m pytest apps/worker/tests -q
docker rm -f cf-scratch-niche
```

Integration tests recreate the full migration chain twice from empty schemas,
reapply the new migration twice over existing data, check real PostgreSQL RLS and
concurrent claims, and exercise the API/worker path with all provider HTTP
simulated. The standalone SIGTERM test uses its own Redis Unix socket, never the
host's existing Redis. That lifecycle test requires `redis-server` on PATH.
