-- Credits granted to a subscription for one billing period: the plan grant at
-- checkout or renewal, plus the difference granted when the plan is upgraded
-- inside the period (Starter -> Pro from the Stripe portal, reason
-- 'upgrade_grant'). An upgrade tops the period up to the new plan's credits and
-- never beyond, however often Stripe replays events or the plan goes back and
-- forth. Written by the API's webhook handlers only. Re-runnable.
create table if not exists public.subscription_period_credits (
  subscription_id uuid not null references public.subscriptions(id) on delete cascade,
  period_start timestamptz not null,
  credits_granted integer not null check (credits_granted >= 0),
  updated_at timestamptz not null default now(),
  primary key (subscription_id, period_start)
);

alter table public.subscription_period_credits enable row level security;
revoke all on table public.subscription_period_credits from anon, authenticated;
