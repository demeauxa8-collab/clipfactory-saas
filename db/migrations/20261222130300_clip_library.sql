begin;
-- Give up rather than block the live tables behind a long transaction; safe to run again.
set local lock_timeout = '5s';
alter table public.clips
  add column if not exists workflow_status text not null default 'new'
    check (workflow_status in ('new','shortlisted','approved','changes_requested','delivered','published','rejected')),
  add column if not exists assignee_user_id uuid references public.profiles(user_id) on delete set null,
  add column if not exists tags text[] not null default array[]::text[],
  add column if not exists internal_note text not null default '' check (char_length(internal_note) <= 5000);
create index if not exists idx_clips_library_date on public.clips(created_at desc, id desc);
create index if not exists idx_clips_library_score on public.clips(coalesce(score_total,-1) desc,created_at desc,id desc);
create index if not exists idx_clips_library_tags on public.clips using gin(tags);
create index if not exists idx_clips_library_assignee on public.clips(assignee_user_id);
create table if not exists public.clip_status_events (
  id uuid primary key default uuid_generate_v4(),
  clip_id uuid not null references public.clips(id) on delete cascade,
  old_status text,
  new_status text not null,
  author_user_id uuid references public.profiles(user_id) on delete set null,
  reason text not null default '' check (char_length(reason) <= 500),
  details jsonb not null default '{}',
  created_at timestamptz not null default now()
);
create index if not exists idx_clip_status_history on public.clip_status_events(clip_id,created_at,id);
alter table public.clip_status_events enable row level security;
revoke all on public.clip_status_events from public, anon, authenticated;
grant select on public.clip_status_events to authenticated;
grant all on public.clip_status_events to service_role;
drop policy if exists clip_events_read_member on public.clip_status_events;
create policy clip_events_read_member on public.clip_status_events for select to authenticated using (
  exists (select 1 from public.clips c join public.jobs j on j.id=c.job_id
    join public.campaigns p on p.id=j.campaign_id
    where c.id=clip_id and j.status='completed' and public.is_org_member(p.org_id))
);
-- Initial events preserve historical clip creation dates.
insert into public.clip_status_events(clip_id,old_status,new_status,author_user_id,created_at)
  select c.id,null,c.workflow_status,c.user_id,c.created_at from public.clips c
  where not exists (select 1 from public.clip_status_events e where e.clip_id=c.id);
create or replace function public.record_new_library_clip() returns trigger
  language plpgsql security definer set search_path = pg_catalog, public as $$
begin
  insert into public.clip_status_events(clip_id,new_status,author_user_id,created_at)
    values(new.id,new.workflow_status,new.user_id,new.created_at);
  return new;
end $$;
revoke all on function public.record_new_library_clip() from public, anon, authenticated;
drop trigger if exists clips_library_created on public.clips;
create trigger clips_library_created after insert on public.clips
  for each row execute function public.record_new_library_clip();
create table if not exists public.library_exports (
  id uuid primary key default uuid_generate_v4(),
  org_id uuid not null references public.organizations(id) on delete cascade,
  created_by uuid references public.profiles(user_id) on delete set null,
  clip_ids uuid[] not null,
  status text not null default 'queued' check (status in ('queued','processing','ready','failed','expired')),
  storage_key text,
  bytes bigint,
  error_code text,
  attempt_id uuid,
  started_at timestamptz,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null
);
create index if not exists idx_library_exports_queue on public.library_exports(status,created_at);
create index if not exists idx_library_exports_expiry on public.library_exports(expires_at);
alter table public.library_exports enable row level security;
revoke all on public.library_exports from public, anon, authenticated;
grant all on public.library_exports to service_role;
commit;
