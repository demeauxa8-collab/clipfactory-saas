-- Way back from 20261227160000_clients_only_read.sql: a signed-in browser writes its own events, its
-- own campaigns and its own name again. No row is touched. The API and the worker work the same with
-- or without it, whichever their version. Not a migration: run by hand. Re-runnable, and the
-- migration can be applied again after it.
begin;

grant insert, update, delete, truncate
  on table public.analytics_events, public.campaigns to anon, authenticated;
grant update (full_name) on table public.profiles to authenticated;

drop policy if exists "analytics_events_insert_own" on public.analytics_events;
create policy "analytics_events_insert_own" on public.analytics_events for insert to authenticated
  with check (auth.uid() = user_id or user_id is null);
drop policy if exists "campaigns_insert_own" on public.campaigns;
create policy "campaigns_insert_own" on public.campaigns for insert
  with check (auth.uid() = user_id);
drop policy if exists "campaigns_update_own" on public.campaigns;
create policy "campaigns_update_own" on public.campaigns for update
  using (auth.uid() = user_id);
drop policy if exists "campaigns_delete_own" on public.campaigns;
create policy "campaigns_delete_own" on public.campaigns for delete
  using (auth.uid() = user_id);
drop policy if exists "profiles_update_own" on public.profiles;
create policy "profiles_update_own" on public.profiles for update
  using (auth.uid() = user_id);

commit;
