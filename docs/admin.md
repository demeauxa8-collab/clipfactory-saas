# The page of the person who runs ClipFactory

`/app/admin`, in the app, under the name « Mon SaaS » in the menu. Only an account with
`profiles.is_admin = true` has it. It answers one question: where do people stop, between signing up
and paying?

## Who has access

Signing up never makes anybody an administrator. It is given by hand, in the database, and the
address of the account stays out of this repository:

```sql
update public.profiles set is_admin = true where email = 'someone@example.com';
```

2FA on Supabase is **required** before giving it to a second person (security audit L6).

Two checks: the page is not found for anybody else (`account.admin`), and the API asks the database
again on every request (`admin_required`, 403). The first one is a courtesy, the second one the lock.

## What it shows

| Part | Where it comes from |
| --- | --- |
| The machine has stopped | a video that waits for 30 minutes while none is being made, or one that takes 2 hours |
| Waiting for your answer | `problem_reports` still `new` or `working`, and the people whose last video failed in the last 14 days |
| Where people stop | the rows of each person: signed up, sent a video, got a clip, kept a version, pays |
| Money | `subscriptions` × `plan_definitions.price_eur_cents`; `total_cost_estimate_cents` of this month's videos and `prospect_letters.cost_usd` (dollars, an estimate) |
| People, videos | the 100 and the 20 most recent |

- A version is kept when it was chosen, when the clip was said good, or when its file was taken. A clip
  refused afterwards is not kept.
- « Préviens-moi quand Starter ouvre » is sent as a report by the button of a plan: it counts as
  somebody who waits for a plan, never as a problem.
- Administrators are counted nowhere, except in what the machines cost: that is paid all the same.
- The visits of the site are not in it: PostHog has them.

A number opens on the people behind it, and « Écrire » opens a letter already begun in the mail app:
nothing leaves without being read and sent by hand.

« C'est réglé » is the only thing the page writes: the `status` of a report, or for a video that
failed an event of the administrator, `failed_video_settled`. `ops/reports.py` reads the same reports
from a terminal, with the screen and the browser they came from.

## By hand, in the database

- Give clips: `insert into credit_ledger (user_id, delta, reason) values (…, …, 'manual_adjustment')`.
- Suspend somebody: cancel their subscription in Stripe, then take back the clips that are left.
- Delete an account: cancel its subscription in Stripe first, **immediately** (not at the period end),
  wait until it reads `canceled` here, then delete the user in Supabase. The database refuses to delete
  an account, or a `subscriptions` row, that Stripe could still charge (`trg_subscriptions_keep_live`).
