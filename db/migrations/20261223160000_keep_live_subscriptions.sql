-- A subscription alive at Stripe keeps its row, and so its account: deleting either here
-- does not stop Stripe from charging. Cancel it in Stripe first; the webhook writes
-- 'canceled', and the account can then be deleted. Re-runnable.
create or replace function public.keep_live_subscription()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  raise exception 'subscription % is % at Stripe', old.stripe_subscription_id, old.status
    using errcode = 'restrict_violation',
          hint = 'Cancel it in Stripe, immediately, then delete the account.';
end;
$$;

drop trigger if exists trg_subscriptions_keep_live on public.subscriptions;
create trigger trg_subscriptions_keep_live
  before delete on public.subscriptions
  for each row
  when (old.stripe_subscription_id is not null
        and old.status not in ('canceled', 'incomplete_expired'))
  execute function public.keep_live_subscription();
