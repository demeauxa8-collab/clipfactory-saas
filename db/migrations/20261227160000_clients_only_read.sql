-- What a customer writes goes through the API, which checks it and counts it. A browser reads the
-- rows of its owner, and that is all: no page of the site writes to these tables by itself. The API
-- and the worker connect with their own role and keep every right. Can be applied before or after
-- them. Re-runnable.
begin;

drop policy if exists "analytics_events_insert_own" on public.analytics_events;
drop policy if exists "campaigns_insert_own" on public.campaigns;
drop policy if exists "campaigns_update_own" on public.campaigns;
drop policy if exists "campaigns_delete_own" on public.campaigns;
drop policy if exists "profiles_update_own" on public.profiles;

revoke insert, update, delete, truncate
  on table public.analytics_events, public.campaigns from anon, authenticated;
revoke update (full_name) on table public.profiles from anon, authenticated;

commit;
