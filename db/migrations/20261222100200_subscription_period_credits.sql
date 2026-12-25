-- Credits granted to a subscription for one billing period. Credits are only
-- granted when an invoice is paid (creation, renewal, or the prorated invoice
-- of an upgrade), and each paid invoice tops the period up to its plan's
-- credits, never beyond: a period renewed on Pro is never topped up again, and
-- an upgrade paid before the period's renewal does not add the renewal on top.
-- A period is identified by its end, which a renewal line and a proration line
-- of the same period share (a proration line starts at the upgrade).
-- Written by the API's billing service only. Re-runnable.
create table if not exists public.subscription_period_credits (
  subscription_id uuid not null references public.subscriptions(id) on delete cascade,
  period_end timestamptz not null,
  credits_granted integer not null check (credits_granted >= 0),
  updated_at timestamptz not null default now(),
  primary key (subscription_id, period_end)
);

alter table public.subscription_period_credits enable row level security;
revoke all on table public.subscription_period_credits from anon, authenticated;

-- The paid invoice behind a credit. Empty on the grants of the version that did not
-- record periods either. It never stored when they end, so the API counts them by date
-- when it first meets their subscription (services/billing.py).
alter table public.credit_ledger add column if not exists stripe_invoice_id text;
create index if not exists idx_credit_ledger_stripe_invoice
  on public.credit_ledger(stripe_invoice_id) where stripe_invoice_id is not null;
