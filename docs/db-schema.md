# DB Schema — ClipFactory SaaS V1

Target: Supabase Postgres 15+.
Migrations (à appliquer dans l'ordre) :
- `db/migrations/0001_init.sql` — base (profiles, subscriptions, credit_ledger, jobs, clips, stripe_events)
- `db/migrations/0002_campaigns_costs_vision.sql` — campagnes, feedback, colonnes coûts / vision
- `db/migrations/0003_story_arcs.sql` — story-first pipeline (video_map, segments multi-fenêtres, fallback tracking)
- `db/migrations/0004_admin_flag.sql` — flag admin + public stats
- `db/migrations/0005_analytics_events.sql` — `analytics_events` + vue `analytics_daily` (appliquée le 2026-06-23)
- `db/migrations/0006_clip_series.sql` — limite de sources par forfait, séries multi-vidéos et ordre de traitement. Appliquée au projet Supabase `jsjaizcnjvghoduvyyea` le 2026-09-25 (`20260925153547 clip_series_pro_plan`). Le `0005_job_leasing.sql` d'une ancienne branche devra porter un numéro ultérieur s'il est repris.
- `db/migrations/20261222100000_credit_reason_trial_and_upgrade.sql` — valeurs `trial_grant`, `upgrade_grant` et `payment_reversed` (remboursement ou litige) de `credit_reason`. Fichier séparé : Postgres refuse d'utiliser une valeur d'enum dans la transaction qui l'ajoute.
- `db/migrations/20261222100100_free_trial.sql` — essai gratuit (voir plus bas).
- `db/migrations/20261222100200_subscription_period_credits.sql` — crédits reçus par période d'abonnement (clé : abonnement + fin de période), pour qu'une période ne reçoive jamais plus que son plan ; `credit_ledger.stripe_invoice_id`, la facture payée derrière un crédit, ou derrière son retrait quand l'argent repart. Les crédits de la version précédente n'ont ni période ni facture : l'API les compte à la date de leur écriture la première fois qu'elle revoit l'abonnement, sans reprise à lancer.
- `db/migrations/20261222130900_reporting_views.sql` — `clips_with_context` et `analytics_daily` suivent les droits de qui les lit, et aucun rôle client ne les lit : elles servent dans l'éditeur SQL. Appliquée le 2026-12-23.
- `db/migrations/20261222150000_ready_clips_visible.sql` — un clip prêt est visible par son propriétaire dès qu'il existe, sans attendre la fin de la vidéo.
- `db/migrations/20261223160000_keep_live_subscriptions.sql` — un abonnement encore vivant chez Stripe garde sa ligne, donc son compte : l'effacer ici n'arrête pas les prélèvements. Annuler d'abord dans Stripe (voir `admin.md`).
- `db/migrations/20261223161000_feedback_through_the_api.sql` — un avis s'écrit par l'API seulement, qui vérifie que le clip est à son auteur ; chacun lit les siens. Appliquée le 2026-12-23.
- `db/migrations/20261223180000_credit_reason_clip_conversion.sql` puis `20261223180100_plans_in_clips.sql` — les plans se comptent en clips : un crédit = un clip livré, 25 anciennes minutes = 1 clip, arrondi au clip supérieur. Arrêter l'API et le worker avant, démarrer les nouvelles versions après. Retour arrière : `db/rollbacks/20261223180100_plans_in_clips.sql`.
- `db/migrations/20261225100000_clip_versions.sql` — un clip garde toutes ses versions et celle que son propriétaire choisit ; sa ligne décrit celle qui sert.
- `db/migrations/20261225110000_campaign_of_each_video.sql` — une campagne est créée avec chaque vidéo envoyée sans campagne ; le titre, la chaîne et le dossier trouvés restent avec la vidéo.
- `db/migrations/20261225230000_look_of_each_video.sql` — `jobs.look`, le style d'écriture choisi pour les clips d'une vidéo (vide : le style par défaut du worker). À jouer avant de démarrer l'API et le worker, qui lisent la colonne. Retour arrière : `db/rollbacks/20261225230000_look_of_each_video.sql`.
- `db/migrations/20261227150000_problem_reports.sql` — `problem_reports`, ce que les clients signalent (`POST /reports`). L'API seule y écrit ; aucun rôle client n'y touche, aucune route ne la relit : `ops/reports.py` la lit sur notre machine. Une ligne part avec son compte, et reste sans lien quand sa vidéo ou son clip part. À jouer avant de démarrer l'API. Revenir à l'API précédente ne demande rien : la table reste, personne ne la lit. Pour l'effacer : `db/rollbacks/20261227150000_problem_reports.sql`.
- `db/migrations/20261227160000_clients_only_read.sql` — un navigateur lit les lignes de son propriétaire et n'écrit nulle part : tout ce qu'un client écrit passe par l'API. Se joue avant ou après l'API et le worker, qui gardent tous leurs droits. Retour arrière : le fichier du même nom dans `db/rollbacks/`.
- `db/migrations/20261229040000_what_each_customer_does.sql` — ce que fait le client (`profiles.trade` : `creator`, `agency`, `clipper`, ou `unsaid` s'il passe la question ; vide tant qu'il n'a rien dit). À jouer avant l'API et le site. Retour arrière : `db/rollbacks/20261229040000_what_each_customer_does.sql`.
- `db/migrations/20261231200000_words_of_a_clip.sql` — `clip_words` : les mots écrits sur chaque version d'un clip, ce que son propriétaire a demandé de corriger et ce qui est déjà fait. Une ligne attend tant que `asked` et `made` diffèrent. À appliquer avant de remplir `CORRECTIONS_FOR`.

## Overview

```
auth.users  (Supabase managed)
   │ 1
   ▼ 1
profiles ────────► subscriptions ──► plan_definitions
   │ 1
   ├──► jobs ──► clips
   └──► credit_ledger  (append-only)

stripe_events  (idempotency, no FK)
```

## Tables

| Table | Purpose | Owner |
| --- | --- | --- |
| `plan_definitions` | Pricing plans + per-plan limits | seeded once, edited rarely |
| `profiles` | App-level user data linked to `auth.users` | auto-created by trigger |
| `subscriptions` | Stripe subscription mirror | written by webhook handler |
| `credit_ledger` | Append-only credit movements | written by webhook + worker |
| `jobs` | Clipping job lifecycle | written by API + worker |
| `clip_series` | Group of 2–5 ordered source jobs for one campaign | written by API |
| `clips` | Rendered output clips | written by worker |
| `stripe_events` | Webhook idempotency | written by webhook handler |

## Key invariants

- **Append-only ledger.** `credit_ledger` never deletes/updates. The balance is `sum(delta)`. View `credit_balances` exposes it. Migrate to a materialized view + incremental refresh if `select balance from credit_balances` ever exceeds 50ms.
- **Idempotent billing.** Every Stripe event is recorded in `stripe_events` BEFORE processing. If the same `event_id` arrives twice, we skip.
- **Job status is a strict ENUM.** Worker transitions must follow `queued -> downloading -> transcribing -> analyzing -> rendering -> completed | failed | canceled`. No skipping.
- **One profile per auth.users.** Created automatically via `on_auth_user_created` trigger.
- **Source URL is required.** V1 does not support uploads. `source_kind` defaults to `'youtube'` for future-proofing.
- **A credit is a clip delivered.** `credits_estimated` is what a video can expect, `credits_charged` what it delivered. Given back = positive ledger entry with `reason = 'job_refund'`.
- **One story = one row of `clips`** (`unique (job_id, idx)`), however many versions of it exist: the row is what the customer pays. A version never adds one.
- **`credit_ledger.unit`** is the unit a line was written in: `minute` before the switch to clips, `clip` since. Each account has one closing line in minutes and one opening line in clips (`clip_conversion`), so `sum(delta)` stays the balance. `in_clips` is what any line is worth in clips: what refunds and upgrades add up, across the switch.
- **Un clip = liste ordonnée de segments** (depuis migration 0003). `clips.segments jsonb` est la source de vérité. `length == 1` = single-window (cas dégénéré, soit pipeline simple soit story-arc à un seul segment). `length > 1` = montage multi-segments. Les champs `start_seconds` / `end_seconds` sont conservés pour compat client mais valent désormais `segments[0].start` / `segments[-1].end` et ne décrivent plus une fenêtre continue dans la source.

## Credit math

A user has clips left if `credit_balances.balance > 0` for that `user_id`. For a job:

```
expected = min(target_clip_count, balance)                               # when it is sent
reserved = min(target_clip_count, balance - series sources still queued) # after the download; none: it stops there
charged  = rows of clips                                                 # at the end, 0 if none
```

The full rule is in `api-contract.md`, « Clips, the unit of a plan ».

## RLS posture

The Next.js client uses the Supabase anon key with the user's JWT. It reads the rows of its owner
(`profiles`, `subscriptions`, `credit_ledger`, `jobs`, `clips`, `clip_series`, `campaigns`,
`campaign_feedback`, `analytics_events`) and the plans, and writes nothing: every write goes
through the API, which checks it and counts it. The exact list is held by
`tests/integration/worker/test_client_permissions.py`.

Series rows are readable by their owner. Only the API inserts series rows and
their jobs. The worker claims one queued series job when all earlier jobs are
terminal; each clip remains attached to the job for its source video.
`plan_definitions.max_series_sources = 1` disables multi-video series for that
plan; higher values permit up to five sources.
Pro is seeded at 79 EUR/month, 36 clips/month and five sources, with
`is_active = false` until its Stripe price is configured. Starter remains at
29 EUR/month, 12 clips/month and one source. The migration grants
authenticated users SELECT on their own series only; creation goes through
the API using the service role.

Everything else (updates to `subscriptions`, `credit_ledger` inserts, `clips` inserts, `stripe_events`) goes through the FastAPI backend using the service_role key, which bypasses RLS.

## Essai gratuit (20261222100100)

L'essai est un droit, pas un abonnement Stripe : il ne bloque jamais un checkout.

| Objet | Rôle |
| --- | --- |
| `plan_definitions` `trial` | Limites : 1 clip au total (`credits_per_period`, le seul réglage de la taille de l'essai : `update plan_definitions set credits_per_period = 3 where code = 'trial'` donne 3 clips aux inscriptions suivantes), 30 min par vidéo, 1 source par série. Pas de prix Stripe, jamais achetable. `is_active = false` arrête les nouveaux essais (ceux accordés restent valables). |
| `profiles.trial_granted_at` | Marque l'accord. Les crédits sont une ligne `credit_ledger` `trial_grant`. |
| `clips.preview_r2_key` | La copie marquée (720 × 1280, notre nom sur l'image) que le worker fabrique pour chaque clip d'un essai : la seule que l'API donne à un compte en essai, jamais `r2_key`. Vide pour un clip fait avec un plan. |
| `trial_claims` | Un essai par adresse normalisée (minuscules, sans `+suffixe` ; Gmail sans points). Ne garde que l'empreinte SHA-256 de l'adresse, jamais l'adresse : conservée si le compte est supprimé, sans donnée personnelle. |
| `trial_blocked_domains` | Domaines sans essai : quelques jetables + domaines réservés (`example.com`…). Les opérateurs peuvent en ajouter. |
| `trial_videos` | Une ligne par vidéo envoyée pendant un essai (`job_id`, `sent_at`), pour le nombre d'essais par jour de tout le produit (`TRIAL_VIDEOS_PER_DAY`, API). Sans clé étrangère : la ligne reste quand le compte et ses vidéos partent. Fermée aux clients. |
| `grant_trial(user_id)` | Accorde l'essai si le compte est éligible et son adresse confirmée (`auth.users.email_confirmed_at`), sinon renvoie la raison (`email_not_confirmed`, `blocked_domain`…) ; idempotente. Appelée à l'inscription si l'adresse arrive déjà confirmée (`handle_new_user`), à la confirmation (`handle_user_email_confirmed`, trigger `on_auth_user_email_confirmed`), par le rattrapage de la migration et par l'API à la première admission. Dans les triggers, un échec est un WARNING dans un savepoint : il ne bloque jamais l'inscription ni la connexion. |
| `trial_entitlements` (vue, `security_invoker`) | Seule définition de « en essai » (essai accordé, aucun paiement gardé : les crédits de ses abonnements dans `credit_ledger`, moins ceux repris ; le statut d'un abonnement ne compte pas, sauf celui d'un plan ouvert à la main, sans abonnement Stripe) et de « vidéo utilisée » (un job non échoué ; ou trois échecs dus à la vidéo : lien, durée, téléchargement, lecture, aucun clip, contrôle du rendu ; ou dix tentatives en tout). Nos pannes (file, worker) ne consomment pas l'essai. Lue par l'API, le worker et l'app ; un client ne voit que sa ligne. |

Les fonctions et tables de l'essai sont fermées à `anon`/`authenticated` (sauf la vue, en lecture pour `authenticated`).

## Migration policy

- Migrations are numbered `0001_*.sql`, `0002_*.sql`, etc.
- Never edit a migration once committed. Add a new one.
- Each migration must be idempotent enough to be reapplied on a fresh DB.
- Apply via Supabase SQL editor (V1) or `supabase migration up` (V2 when we automate).

## Migration 0003 — story-first additions

Appliquée en 2026-05-22, ajoute le support de la pipeline story-first.

### `jobs` — nouvelles colonnes

| Colonne | Type | Rôle |
| --- | --- | --- |
| `video_map` | `jsonb` | Sortie compressée de la vision cheap globale (≥ 5 min) : `{ video_summary, events[] }` avec 20-40 events `{id, start, end, decor, people, objects, action, transcript_summary, visual_importance, narrative_role}`. |
| `eval_secondary` | `jsonb` | Résultat parallèle d'un run sur secondary provider (utilisé quand `EVAL_SAMPLE_RATE > 0` pour A/B benchmark). Null la plupart du temps. |
| `video_map_cost_cents` | `integer` | Coût vision cheap chunked (étape 8 story). |
| `deep_vision_cost_cents` | `integer` | Coût vision deep sur top 5 arcs (étape 11 story). |
| `primary_provider` | `text` | Nom du provider primary utilisé (`openrouter` ou `anthropic` selon config). Sert au tracking marge. |
| `fallback_used` | `boolean` | `true` si le worker a basculé sur fallback (parse error / timeout / 5xx sur primary). Indexé partiel `where fallback_used = true` pour analytics. |

### `clips` — nouvelles colonnes

| Colonne | Type | Rôle |
| --- | --- | --- |
| `segments` | `jsonb` | Liste ordonnée `[{role, start, end, transcript_excerpt}]`. `role ∈ {setup, transition, payoff, single}`. Source de vérité du clip. |
| `rendered_duration_seconds` | `numeric(10, 3)` | Durée du fichier rendu après concat + crossfade. Peut être légèrement < somme des durées des segments à cause du fondu audio. |

Backfill : les clips existants reçoivent automatiquement `segments = [{role: 'single', start: start_seconds, end: end_seconds, transcript_excerpt}]`.

### Vue `clips_with_context`

```sql
create or replace view public.clips_with_context as
  select c.id as clip_id, c.job_id, c.user_id, j.campaign_id,
         c.idx, c.title, c.score_total, c.score_breakdown,
         c.segments, c.rendered_duration_seconds, c.r2_key, c.created_at
    from public.clips c
    join public.jobs j on j.id = c.job_id;
```

Utilisée par les requêtes analytics (taux de feedback par campagne, par mode story vs simple) sans avoir à refaire le join à chaque fois. Depuis l'éditeur SQL : les rôles clients ne la lisent pas.

---

## Migration 0004 — admin flag + public stats

Appliquée en 2026-05-22.

### `profiles.app_theme` (`20261222140000_profile_app_theme.sql`)

`text`, nullable, `blanc | encre | petrole | montage`. `null` : la question n'a jamais été posée.
Lecture par le profil, écriture par `PUT /me/theme` seulement : les clients n'ont aucun droit
d'écriture sur cette colonne. L'app et l'API marchent aussi sans elle.

### `profiles.here_at`, `written_at`, `letters`, `language` (`20261231120000_letter_when_it_is_over.sql`)

L'e-mail qui dit qu'une vidéo est finie (`apps/worker/app/letters.py`). `here_at` : la dernière fois
qu'une page de l'espace était sous les yeux, écrite par `PUT /me/here`. `written_at` : la dernière
lettre, écrite par le worker ; une autre ne part qu'une fois la personne revenue. `letters` : elle en
veut ou non (`PUT /me/letters`). `language` : `fr` ou `en`, celle de ses pages. Lecture par le profil,
aucune écriture par les clients.

### `profiles` — nouvelle colonne

| Colonne | Type | Rôle |
| --- | --- | --- |
| `is_admin` | `boolean not null default false` | Gate l'accès à `/admin/*` côté API (dep `admin_required`) et côté layout Next.js. Index partiel `where is_admin = true`. |

### Donner le rôle d'administrateur

À la main, dans la base (`docs/admin.md`). S'inscrire ne le donne jamais : `handle_new_user` crée le profil et rien de plus de ce côté.

### Vue `public.public_stats`

```sql
create or replace view public.public_stats as
  select
    (select count(*)::bigint from public.clips) as clips_generated,
    (select coalesce(round(sum(duration_seconds) / 3600.0)::bigint, 0)
       from public.jobs where status = 'completed') as hours_processed,
    (select count(distinct user_id)::bigint
       from public.jobs where queued_at >= now() - interval '60 days') as creators_active;

grant select on public.public_stats to anon, authenticated;
```

Lue sans auth via `GET /public/stats`, alimente les compteurs live sur la landing.

---

## Open questions

- **Job cancellation by user :** V1 ship without it (we don't refund running jobs). Add a `POST /jobs/:id/cancel` later if needed.
- **Soft delete vs hard delete :** V1 hard delete on cascade. RGPD compliance to revisit before public launch.
- **Audit log :** out of scope V1.
- **`eval_secondary` cleanup :** si on active `EVAL_SAMPLE_RATE > 0` en V1.1, prévoir un job de purge ou un TTL pour éviter de gonfler la table jobs avec des dumps JSON inutiles après analyse.
