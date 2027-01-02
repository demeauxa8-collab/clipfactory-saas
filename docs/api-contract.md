# API contract — ClipFactory V1

Backend : FastAPI, base URL `http://localhost:8000` (dev) → `https://api.clipfactory.app` (prod).

Auth : `Authorization: Bearer <supabase-jwt>` sauf `/health` et `/stripe/webhook`.

Toutes les réponses sont JSON. Erreurs métier renvoient `{ "detail": { "code": "...", "message": "..." } }` avec HTTP 4xx.

---

## Endpoints

### Public (no auth)

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| GET | `/health` | — | `{ "status": "ok" \| "degraded", "worker": "ready" \| "paused" \| "silent", "videos": "ok" \| "failing" \| "late" \| "unknown", "credit": "ok" \| "low" \| "unknown", "minutes": 20 \| null }`. `ok` seulement si les vidéos des clients sont vraiment traitées. `minutes` : durée habituelle d'une vidéo (médiane des 20 dernières livrées sur 7 jours, arrondie aux 5 minutes du dessus), `null` sous 5 vidéos. |
| GET | `/public/stats` | — | `{ clips_generated, hours_processed, creators_active }` |
| POST | `/auth/turnstile/verify` | `{ "token": str }` | `{ "ok": true }` |
| POST | `/stripe/webhook` | Stripe event raw | `{ "received": true }` |

### Authenticated (Bearer Supabase JWT)

Every write has a rate limit, by account: 60/min where the table gives none (`LIMIT_CHANGES`).

| Method | Path | Body | Returns | Rate limit |
| --- | --- | --- | --- | --- |
| GET | `/me` | — | `MeResponse` (profile + sub + credits) | — |
| PUT | `/me/trade` | `{ trade: creator \| agency \| clipper \| unsaid }` | `{ trade }`: what its owner does. It orders what the app shows them, and takes nothing away | 60/min |
| PUT | `/me/here` | `{ "language": "fr" \| "en" }` | 204. A page of their space is in front of them: no e-mail about a video for now | — |
| PUT | `/me/letters` | `{ "wanted": bool }` | the same: whether they want the e-mail that says a video is over | — |
| GET | `/credits` | — | `{ "balance": int }` | — |
| GET | `/campaigns` | — | `Campaign[]` | — |
| POST | `/campaigns` | `CampaignCreate` | `Campaign` | 30/hour |
| GET | `/jobs` | — | `Job[]` (50 last) | — |
| POST | `/jobs` | `JobCreate` (incl. `campaign_id`) | `Job` | 10/min |
| GET | `/jobs/{id}` | — | `JobWithClips` (`clips` déjà prêts pendant le rendu ; `waiting: { ahead, service }` tant que la vidéo attend) | — |
| POST | `/jobs/{id}/cancel` | — | `JobOut` | 409 `not_waiting` dès que le traitement a commencé |
| POST | `/series` | `SeriesCreate` | `SeriesOut` (ordered jobs) | 10/min |
| GET | `/series/{id}` | — | `SeriesOut` (ordered jobs) | — |
| POST | `/clips/{id}/feedback` | `FeedbackCreate` | `Feedback` | 60/min |
| POST | `/reports` | `ReportCreate` | 201 `{ "received": true }` ; 429 `too_many_reports` au-delà de 20 par compte sur 24 heures | 6/min |
| GET | `/clips/posters?ids=…` | — | `{ posters: [{ clip_id, poster_url, other_url }], expires_in_seconds }` (signed stills of up to 100 clips, TTL 1 h; `other_url`: the still of the version that is not in use, `null` when there is one version) | — |
| POST | `/clips/words` | `WordEdits` (`{ edits: [{ clip_id, version, word, was, becomes }] }`, all or none; `becomes: ""` removes the word) | `{ films }` (how many are made again); 404 `clip_not_found` when `CORRECTIONS_FOR` is closed to the account; 409 `words_changed`, `words_closed`, `words_ceiling`, `word_too_long`, `word_unreadable` | 60/min |
| GET | `/clips/{id}/preview` | — | `{ url, poster_url, expires_in_seconds }` (signed URLs, inline playback, TTL 10 min; on the trial, of the marked copy; `poster_url`: the still of that version, to show while the film loads) | — |
| GET | `/clips/{id}/download` | — | `{ url, expires_in_seconds }` (signed URL, attachment `clipsfactory-<campaign>-<NN>-<title>.mp4`, TTL 10 min); 402 `upgrade_required` on the trial | — |
| POST | `/billing/checkout` | `{ "plan_code": "starter" or "pro", "locale": "fr" or "en" }` | `{ "checkout_url": str }` | 20/hour |
| POST | `/billing/portal` | — | `{ "portal_url": str }` | 20/hour |
| POST | `/billing/sync` | — | `{ "active": bool, "changed": bool }` (applies what Stripe has for this account) | 120/hour |

### Admin (Bearer + profiles.is_admin = true)

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| GET | `/admin/space?among=&people=&videos=` | — | `Space`: how far people went (`path`), the money, what waits for an answer (`reports`, `left_empty`, `stuck`), the last people and videos. `among`: `signed`, `sent`, `received`, `kept`, `wanting`, `unpaid` or `ending`, the people behind that number |
| PATCH | `/admin/reports/{id}` | `{ "status": "new", "working", "fixed" or "closed" }` | 204; 404 `report_not_found` |
| PUT | `/admin/videos/{job_id}/settled` | `{ "settled": bool }` | 204: a failed video the administrator has dealt with; 404 `job_not_found` |

Non-admin users hitting `/admin/*` get HTTP 403 `{ detail: "admin_required" }`.

---

## Payload shapes

### CampaignCreate

```json
{
  "name": "string (max 80)",
  "audience": "string (max 200)",
  "niche": "string (max 80)",
  "tone": "string (max 80)",
  "goal": "string (max 200)",
  "avoid_topics": ["string", "..."],
  "example_hooks": ["string", "..."]
}
```

### Campaign

```json
{
  "id": "uuid",
  "name": "string",
  "audience": "string",
  "niche": "string",
  "tone": "string",
  "goal": "string",
  "avoid_topics": ["string"],
  "example_hooks": ["string"],
  "created_at": "iso8601"
}
```

### JobCreate

```json
{
  "campaign_id": "uuid",
  "source_url": "https://...",
  "target_clip_count": 3,
  "look": "brut" | "etiquettes" | "surligne"
}
```

`look` is optional, here and in `SeriesCreate`, where it is the one of every video: how
everything is written on the clips, in all their versions. An unknown one is refused with
422 before the video exists. Without it, `Job.look` is null and the worker takes its
default, `DEFAULT` in `apps/worker/app/pipeline/tracks/looks.py`: send the look that is
shown as chosen. Only the editor (`SELECTION_METHOD=v4`) writes in a look.

### ReportCreate

« Signaler un problème ». Anything else is refused with 422.

```json
{
  "message": "string (3 to 2000 characters, blanks around it not counted)",
  "page": "/app/jobs/… (the path alone, max 200: no '?' and no '#')",
  "clip_id": "uuid, optional",
  "job_id": "uuid, optional",
  "seen": {
    "width": 390, "height": 844, "locale": "fr", "theme": "blanc",
    "error": "string (max 200)", "version": "string (max 40)"
  }
}
```

`seen` and each of its fields are optional. The browser is read in the request's header. A clip
brings its video. A clip or a video that does not exist, or belongs to somebody else, is left out:
the report is kept and the answer does not say so. No route reads a report back: `ops/reports.py`
lists the new ones on the machine that runs the service.

### SeriesCreate

```json
{
  "campaign_id": "uuid",
  "source_urls": ["https://www.youtube.com/watch?v=...", "https://youtu.be/..."],
  "target_clip_count": 3,
  "look": "brut" | "etiquettes" | "surligne"
}
```

The request accepts 2–5 distinct YouTube URLs. `target_clip_count` applies to
each video, within the plan's per-video limit. The active plan's
`max_series_sources` must allow the requested source count. `SeriesOut.jobs` keeps
the source order and exposes each job's `series_id` and `series_position`. Sources
run one after another; a failed video does not block later videos. The clip's `job_id`
identifies its source. A series does not combine footage from different videos into one
clip.

### Clips, the unit of a plan

One credit is one clip delivered: one story, one row of `clips`, however many versions
of it exist. The length of the source changes nothing to the price, only plans' maximum
durations apply.

- When a video is sent, `credits_estimated` is what it can expect: `target_clip_count`,
  or what the account has left when that is less. Nothing is taken yet.
- The worker reserves once the source is downloaded and known to be usable, before any
  paid analysis, and corrects `credits_estimated` when the balance changed meanwhile.
- At the end, however it ends, the video is charged what it delivered
  (`credits_charged`) and the rest is given back. No clip, no charge. A clip delivered
  before a failure of ours stays with its owner, and stays charged.
- Series: every source reserves when its turn comes and leaves one clip to each source
  still waiting (4 clips left for three videos of 3: 2, 1, 1). What a source does not
  use goes to the next ones. A series with more sources than clips left is refused.
- Five videos that gave no clip in 24 hours (`no_speech`, `no_clips_selected`,
  `render_qc_failed`) ask for a pause: `too_many_empty_videos`, with `retry_at`, the time
  the next video will be accepted (ISO 8601). So do ten videos that were analyzed and then failed,
  whatever stopped them. Our outages and links that lead nowhere never count.
- An account sends 50 videos in 24 hours at most, canceled ones included: `too_many_videos`.
- Free trials: `TRIAL_VIDEOS_PER_DAY` videos in 24 hours (25) for the whole product, since they
  share one machine with the customers who pay, and 3 for one e-mail domain, the large mail
  services aside. Beyond, 429 `trials_full`, with `retry_at`, the
  time a place opens; without it when the number is 0 (no trial). Nothing is created and the
  trial stays unused. A video canceled while it waited, one that failed because of us and a link
  that leads nowhere give their place back; deleting the account does not.

Free trial: an account that never paid gets one clip once, when its email
address is confirmed (`credits_per_period` of the plan `trial`), and may run one video
of 30 minutes at most, with one source per series (`trial_entitlements`, see
`db-schema.md`). A
video that fails because of the video itself gives the trial back, within three
attempts; our own failures (queue, worker) never use it. Its clips play through
`/clips/{id}/preview`, in a copy the worker makes of each one (720 x 1280, our name
across the picture, `clips.preview_r2_key`): until a plan is paid no link to the
file itself is ever signed, and `/clips/{id}/download` answers 402
`upgrade_required`. `/clips/{id}/preview` answers the same for a clip without
that copy, made on a plan whose payment went back. Only the signed `dl` name of a
download URL makes the media an attachment: a preview URL always plays inline.

A trial account can open a checkout. `/billing/checkout` answers 422
`subscription_exists` (manage it in `/billing/portal`) while the account has a
subscription that is trialing, active, past due, unpaid or paused, and 422
`payment_received` when Stripe has a paid subscription this database does not know
yet: `/billing/sync` applies it, the billing page calls it by itself. The token of an
account deleted meanwhile gets 422 `account_not_found`. Checkouts of
one account are serialised by a lock, and each new one expires the account's
Checkout sessions still open, so two tabs can never both be paid, and a refused
card or an abandoned 3-D Secure (an `incomplete` subscription) can be tried again
at once.

Pro costs 79 EUR/month, grants 36 clips per billing period and allows up
to five sources per series. Starter costs 29 EUR/month, grants 12 clips and
allows up to three sources per series. Pro checkout is unavailable while its
dedicated Stripe price is missing or the plan is inactive. Existing subscribers
manage their subscription through `/billing/portal`.

### TurnstileVerifyRequest

```json
{
  "token": "cf-turnstile-response-token"
}
```

Notes :
- Used by `/login` before Supabase magic-link or Google OAuth.
- The endpoint validates the token against Cloudflare Turnstile with `TURNSTILE_SECRET_KEY`.
- If `NEXT_PUBLIC_TURNSTILE_SITE_KEY` is missing client-side, local dev skips Turnstile.

### Job

See `apps/api/app/schemas.py::JobOut` — adds `campaign_id`, `current_step`, cost columns once T12 migration ships.

### ClipSegment

```json
{
  "role": "setup" | "transition" | "payoff" | "single",
  "start": 118.4,
  "end": 135.0,
  "transcript_excerpt": "string"
}
```

`role = "single"` correspond au cas dégénéré single-window (pipeline simple ou clip story-arc à un seul segment).

### Clip

```json
{
  "id": "uuid",
  "job_id": "uuid",
  "idx": 0,
  "title": "string|null",
  "hook_text": "string|null",
  "rationale": "string|null",
  "visual_summary": "string|null",
  "transcript_excerpt": "string|null",
  "start_seconds": 12.34,
  "end_seconds": 42.5,
  "duration_seconds": 30.16,
  "rendered_duration_seconds": 30.05,
  "segments": [
    {
      "role": "setup",
      "start": 118.4,
      "end": 135.0,
      "transcript_excerpt": "il vient d'acheter cette Lamborghini"
    },
    {
      "role": "payoff",
      "start": 752.0,
      "end": 779.0,
      "transcript_excerpt": "et il a tout détruit en sortant du parking"
    }
  ],
  "score_total": 87,
  "score_breakdown": {
    "payoff_strength": 88,
    "setup_clarity": 82,
    "visual_proof": 90,
    "retention": 84,
    "campaign_fit": 80,
    "editing_continuity": 70
  },
  "width": 1080,
  "height": 1920
}
```

Notes :
- `segments` est la source de vérité. `start_seconds` = `segments[0].start`, `end_seconds` = `segments[-1].end`. Ces deux champs sont conservés pour compat client mais ne décrivent plus une fenêtre continue dans la source.
- `rendered_duration_seconds` est la durée du fichier rendu (peut être légèrement < somme des durées des segments à cause du crossfade audio 150 ms).
- `score_breakdown` a deux schémas possibles selon le chemin emprunté par le worker :
  - **Story arc** : `{ payoff_strength, setup_clarity, visual_proof, retention, campaign_fit, editing_continuity }`
  - **Simple single-window** : `{ hook, emotion, visual, campaign_fit, editing_difficulty }`
  Le client doit afficher les clés présentes, pas en deviner.

### FeedbackCreate

```json
{
  "kind": "good" | "bad",
  "note": "string (optional, max 500)"
}
```

### Feedback

```json
{
  "id": "uuid",
  "clip_id": "uuid",
  "kind": "good" | "bad",
  "note": "string|null",
  "created_at": "iso8601"
}
```

---

## Stripe webhook events handled

Every handled event leads to a subscription. Under a per-subscription lock, the
API reads that subscription from Stripe as it is now and writes it: plan (from
the billed price), status and period. An event delivered late, out of order or
replayed can therefore never bring back an older state.

| Event | Effect |
| --- | --- |
| `checkout.session.completed` | Links the subscription to the account (`client_reference_id`) and writes its current state. No credits: a payment may still be pending. |
| `customer.subscription.created`, `.updated`, `.deleted` | Writes the subscription's current state. Ending a plan takes no credits back. |
| `invoice.paid` | Writes the state, then grants credits for the period the invoice paid, from its lines: `subscription_create` -> `subscription_grant`, `subscription_cycle` -> `subscription_renewal`, `subscription_update` (prorated upgrade) -> `upgrade_grant`. A period (subscription, period end) is topped up to its plan's credits and never beyond (`subscription_period_credits`): an upgrade and the renewal of the same period, in any order, add up to the higher plan only. |
| `charge.refunded`, `charge.dispute.created`, `.funds_withdrawn`, `.funds_reinstated`, `.closed` | Finds the invoice of the payment, reads at Stripe what has been refunded and what the bank has taken back, and keeps the credits that invoice brought in proportion to the money kept (`payment_reversed`). A dispute won gives them back, a dispute lost also cancels the subscription. An inquiry (`warning_…`) takes no money, so it changes nothing. |

A refund does not cancel the plan: do that in the Dashboard at the same time, or the
next month is charged. Credits already spent when the money goes back leave a negative
balance, which the next payment settles; the clips lock again like those of a trial
once every credit paid for has gone back.

Credits therefore arrive only once a payment has succeeded (a SEPA debit, for
instance, credits when it clears), and the plan opens with them: until the first
credits of a subscription, a status Stripe calls `active` is written `incomplete`
here. The trial ends in that same transaction. The plan is found by price, then by product
(`clipfactory_starter`, `clipfactory_pro`): after a price change, subscribers who
keep the previous price keep being credited. Anything else sold on the same invoice
is ignored, whatever period it covers. An invoice where no price is a ClipFactory
plan never blocks: the subscription keeps its known plan, the invoice grants
nothing yet, and the event stays open with the reason in `stripe_events.error`.

The endpoint subscribes to exactly `billing.HANDLED_EVENT_TYPES` on
`billing.STRIPE_API_VERSION` (2025-04-30.basil); `ops/stripe/bootstrap.py`
creates it that way.

Checkout sessions require consent to the terms (`consent_collection.terms_of_service`,
with a sentence in the `locale` of the app, linking to the terms of sale in that
language (`${WEB_BASE_URL}/cgv`, or `/en/legal/sales` in English), in which the
buyer asks for immediate access and waives the withdrawal right),
collect the billing address and a business tax ID, save them on the Stripe
customer (`customer_update`), accept promotion codes, and take cards only
(`payment_method_types`; Apple Pay and Google Pay are cards).

Idempotency and failures: every event and its business changes are committed in
one database transaction; a processed event delivered again is a no-op (200).
A transient failure (Stripe or the database unreachable or restarting, a lock
conflict) returns 503 and Stripe retries. Any other failure is stored in
`stripe_events` (`error` set, `processed_at` empty), logged as
`stripe.webhook.failed`, and answered 200, so it does not loop for three days.
An event that needs a person (an unknown price or account, a second live
subscription) is stored the same way and logged as
`stripe.webhook.needs_attention`; what could be applied is kept. Once the cause is
fixed, "Resend" in the Stripe Dashboard applies either kind again. Open events:
`select event_id, event_type, error from stripe_events where processed_at is null;`
(`ops/macos/doctor.sh` fails while there is one).

`POST /billing/checkout` refuses a second subscription even before its webhook has
arrived: under the account's lock it also asks Stripe for the customer's
subscriptions. `POST /billing/sync` applies such a payment without waiting for the
webhook, under the same per-subscription lock and with the same top-up per billing
period: whichever comes second adds nothing. It also reads again the subscriptions
believed live here, which may have ended. `POST /jobs` and `POST /series` do the same
first, for at most six seconds, when this database may be behind Stripe: no plan
although the account opened Checkout, a period that is over, or one not credited yet.
Without an answer from Stripe they decide with what is known here. A Stripe that
hangs answers 502 and never holds more than four database connections. With
`ENV=prod` and a Stripe **test** key, only administrators can open a Checkout: test
cards must not buy real credits on the public site.

Signature replay window: `apps/api/app/services/billing.py::construct_event()` uses `stripe.Webhook.construct_event(...)` without overriding the SDK tolerance, so Stripe's default 5-minute timestamp tolerance applies. This is acceptable for V1 because webhook payloads are only accepted over HTTPS and duplicate events are rejected by the `stripe_events.event_id` primary key before business logic runs.

---

## Error codes (stable)

| Code | HTTP | Reason |
| --- | ---: | --- |
| `missing_authorization` | 401 | no Authorization header |
| `invalid_token` | 401 | JWT invalid |
| `token_expired` | 401 | JWT expired |
| `turnstile_not_configured` | 503 | Turnstile secret missing on API |
| `turnstile_unavailable` | 502 | Cloudflare verification endpoint unavailable |
| `turnstile_failed` | 403 | Turnstile token invalid |
| `no_active_subscription` | 422 | user has no active sub and no trial when creating a job |
| `trial_used` | 422 | trial account whose free video is used (a non-failed job exists, or three attempts) |
| `upgrade_required` | 402 | `GET /clips/{id}/download` on a trial account; `GET /clips/{id}/preview` too when the clip has no marked copy |
| `insufficient_credits` | 422 | no clip left, or fewer clips than videos in a series |
| `too_many_empty_videos` | 422 | five videos gave no clip in the last 24 hours; `retry_at` says when the next one is accepted |
| `too_many_videos` | 422 | 50 videos sent in the last 24 hours; `retry_at` says when the next one is accepted |
| `too_many_campaigns` | 409 | `POST /campaigns`: the account has as many campaigns as one may have (`CAMPAIGNS_PER_ACCOUNT`, 500) |
| `trials_full` | 429 | trial account, once the free trials of the last 24 hours are all taken; `retry_at` says when a place opens (absent when trials are closed) |
| `clip_count_exceeded` | 422 | target_clip_count > plan max |
| `concurrent_jobs_exceeded` | 422 | user has too many running jobs |
| `campaign_not_found` | 404 | invalid campaign_id on POST /jobs |
| `job_not_found` | 404 | |
| `clip_not_found` | 404 | |
| `invalid_url` | 422 | source_url scheme/host not allowed |
| `admin_required` | 403 | endpoint /admin/* without profiles.is_admin = true |
| `rate_limit_exceeded` | 429 | per-user or per-IP slowapi limit hit |
| `request_too_large` | 413 | body over 1 MB, on any route, refused before it is read |

---

## Pagination

V1 = aucune pagination explicite. `GET /jobs` retourne les 50 derniers par défaut. `GET /campaigns` retourne celles que le compte a ouvertes, puis celles de ses vidéos, `CAMPAIGNS_PER_ACCOUNT` au plus. `GET /admin/space` accepte `people` (défaut 100, 500 au plus) et `videos` (défaut 20, 100 au plus).

---

## Admin payload shapes

### AdminOverview

```json
{
  "mrr_cents": 8700,
  "active_subscriptions": 3,
  "users_total": 12,
  "users_new_30d": 5,
  "jobs_total": 142,
  "jobs_running": 1,
  "jobs_failed_30d": 4,
  "clips_generated": 312,
  "fallback_used_30d": 7,
  "credits_outstanding": 58
}
```

### AdminUserRow

```json
{
  "user_id": "uuid",
  "email": "user@example.com",
  "full_name": "string|null",
  "is_admin": false,
  "plan_code": "starter|null",
  "sub_status": "active|trialing|past_due|canceled|null",
  "credits_balance": 9,
  "jobs_total": 14,
  "created_at": "iso8601"
}
```

### AdminJobRow

```json
{
  "job_id": "uuid",
  "user_id": "uuid",
  "user_email": "...",
  "campaign_id": "uuid|null",
  "source_url": "https://...",
  "status": "queued|...|completed|failed",
  "current_step": "video_map|story_arcs|deep_vision|render|...",
  "duration_seconds": 1230,
  "credits_charged": 3,
  "total_cost_estimate_cents": 18,
  "fallback_used": false,
  "error_code": "string|null",
  "queued_at": "iso8601"
}
```

### FinanceMonth

```json
{
  "month": "2026-05",
  "revenue_cents": 8700,
  "transcription_cost_cents": 63,
  "video_map_cost_cents": 31,
  "deep_vision_cost_cents": 92,
  "text_analysis_cost_cents": 18,
  "storage_bytes": 4823910000,
  "jobs_completed": 21,
  "jobs_failed": 1
}
```

### PublicStats

```json
{
  "clips_generated": 312,
  "hours_processed": 87,
  "creators_active": 4
}
```
