# Analytics & tracking

ClipFactory captures product + behaviour data first-party (in our own Supabase) and
optionally mirrors it to PostHog. First-party always works with zero external setup;
PostHog turns on the moment a key is present.

## Architecture

```
Web (Next.js)  ─┬─ pageviews + clicks ─────────► PostHog (autocapture, optional)
                └─ track() ──► POST /events ──┐
API (FastAPI)  ── middleware + domain events ─┼─► analytics_events (Supabase)  ← source of truth
Worker         ── pipeline stage events ──────┘        │
                                                       └─► PostHog mirror (optional, server-side)
```

- **First-party sink**: table `public.analytics_events` (migration `0005`). One row per
  event, `source in ('web','api','worker')`, free-form `properties jsonb`.
- **PostHog mirror**: enabled per surface by a key. Empty key = no-op.
  - Web: `NEXT_PUBLIC_POSTHOG_KEY` / `NEXT_PUBLIC_POSTHOG_HOST`
  - API: `POSTHOG_API_KEY` / `POSTHOG_HOST`
  - Worker: `POSTHOG_API_KEY` / `POSTHOG_HOST`

## Guarantees

- Analytics **never breaks a request or a job** — every path swallows its own errors.
- Analytics **never adds latency** — events are scheduled fire-and-forget on their own
  DB connection, never inside a domain transaction.
- **No raw PII** in `analytics_events`: we store `user_id` (FK) but never email/name.
- Analytics **stays small** — the API writes at most 1,000 lines a day for one account, and
  nothing for somebody who is not signed in. An event of the site holds 1,500 letters at most, and
  an address is cut at 300. A browser cannot write to the table by itself, and can only tell the
  events that the site has (`SiteEvent` in `apps/api/app/schemas.py`: a new one goes there too).
  With `VISITS_KEPT_DAYS`, the worker forgets what browsers told longer ago than that.

## Event taxonomy

| Event | Source | Key properties |
| --- | --- | --- |
| `pageview` | web | `path`, and `de` for a visitor who came from a link we posted: `tiktok`, `discord`, `createur`, `agence` (`lib/origin.ts`) |
| `login_attempt` | web | `method` (`magic_link` \| `google`) |
| `upgrade_clicked` | web | `has_active` |
| `job_submit_clicked` | web | `campaign_id`, `target_clip_count` |
| `clip_download_clicked` | web | `clip_id` |
| `clip_feedback_clicked` | web | `clip_id`, `kind` |
| `api_request` | api | `method`, `route` (template), `status` — **auto**, once an hour for each account, route and status: who uses what, not how many calls |
| `job_created` | api | `job_id`, `campaign_id`, `target_clip_count`, `source_host` |
| `campaign_created` | api | `campaign_id`, `niche`, `tone` |
| `checkout_started` | api | `plan_code` |
| `billing_webhook` | api | `type` (Stripe event type) |
| `clip_download` | api | `clip_id` |
| `failed_video_settled` | api | `job_id` (an administrator dealt with it, `docs/admin.md`) |
| `app_theme_shown` | api | `theme`: the first-visit question appeared |
| `app_theme_chosen` | api | `theme`, `from` (`first_run` \| `dismissed` \| `menu`) |
| `clip_feedback` | api | `clip_id`, `kind` |
| `job_started` | worker | `job_id`, `target_clip_count`, `primary_provider` |
| `job_completed` | worker | `clips`, `mode`, `duration_seconds`, `credits_charged`, `fallback_used` |
| `job_failed` | worker | `code`, `step` |
| `letter_sent` | worker | `videos`, `clips`: the e-mail that says a video is over, to somebody who had left. Counted for the ceiling of the day too |

Plus PostHog **autocapture** (every click / input / pageview) when the web key is set —
that is the "track everything" layer with no manual instrumentation.

## Reading the data

- SQL: query `public.analytics_events` or the `public.analytics_daily` rollup view.
- Which theme wins: `select app_theme, count(*) from profiles group by 1` for what people
  use; `app_theme_chosen` with `from <> 'dismissed'` for what they picked. The default is
  stored when the question is shown, so a closed question counts as `blanc` in the first.
- What the e-mail is worth: people who came back within a day of one, `select count(*) filter (where p.here_at
  between p.written_at and p.written_at + interval '1 day'), count(*) from profiles p where p.written_at is not null`.
- Which of our links brings people: post `https://www.clipsfactory.app/?de=tiktok`, and the word follows
  the visitor from that page to sign-in, by Google or by e-mail, into the app. Nothing is stored on their
  device, so it is lost when they open another page of the site first. The first word each person came
  with, and how many of them started a video:

  ```sql
  select de, count(*) as people, count(*) filter (where started) as started_a_video
    from (select distinct on (e.user_id) e.properties->>'de' as de,
                 exists (select 1 from public.jobs j where j.user_id = e.user_id) as started
            from public.analytics_events e
           where e.event_name = 'pageview' and e.properties ? 'de' and e.user_id is not null
           order by e.user_id, e.created_at) as first_visit
   group by de order by people desc;
  ```
- PostHog: funnels, retention, session replay (when the key is configured).

## Activation checklist

1. Apply migration `db/migrations/0005_analytics_events.sql` to Supabase.
2. (Optional) Create a PostHog project (EU) and set the three keys above.
3. Deploy. First-party events flow immediately; PostHog the moment the key lands.
