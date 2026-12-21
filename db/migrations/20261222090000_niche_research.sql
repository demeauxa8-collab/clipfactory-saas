-- Isolated niche research. No changes to existing tables, policies or signup.
create table if not exists public.niche_research_runs (
  id uuid primary key default uuid_generate_v4(),
  campaign_id uuid not null references public.campaigns(id) on delete cascade,
  niche_key text not null check (char_length(niche_key) between 1 and 120),
  lang text not null check (lang in ('fr', 'en')),
  status text not null default 'queued' check (status in
    ('queued', 'collecting', 'synthesizing', 'completed', 'partial', 'failed', 'interrupted', 'expired')),
  current_step text not null default 'queued',
  cost_usd numeric(12,8) not null default 0 check (cost_usd >= 0),
  max_cost_usd numeric(12,8) not null check (max_cost_usd > 0 and cost_usd <= max_cost_usd),
  youtube_quota_units integer not null default 0 check (youtube_quota_units >= 0),
  error_code text,
  error_message text,
  audit jsonb not null default '{}'::jsonb check (jsonb_typeof(audit) = 'object'),
  cache_hit boolean not null default false,
  created_at timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz,
  expires_at timestamptz not null,
  unique (id, campaign_id)
);
create index if not exists idx_niche_runs_cache
  on public.niche_research_runs(niche_key, lang, expires_at desc) where status = 'completed';
create index if not exists idx_niche_runs_queue
  on public.niche_research_runs(created_at) where status = 'queued';
create index if not exists idx_niche_runs_campaign
  on public.niche_research_runs(campaign_id, created_at desc);
create unique index if not exists idx_niche_runs_active_campaign
  on public.niche_research_runs(campaign_id) where status in ('queued', 'collecting', 'synthesizing');

create table if not exists public.niche_evidence (
  id uuid primary key default uuid_generate_v4(),
  run_id uuid not null references public.niche_research_runs(id) on delete cascade,
  kind text not null check (kind in ('youtube_video', 'web_page')),
  url text not null check (url like 'https://%'),
  title text not null check (char_length(title) <= 500),
  channel text check (char_length(channel) <= 200),
  published_at timestamptz,
  metrics jsonb not null default '{}'::jsonb check (jsonb_typeof(metrics) = 'object'),
  fetched_at timestamptz not null,
  expires_at timestamptz not null check (expires_at > fetched_at and expires_at <= fetched_at + interval '30 days'),
  excerpt text not null check (char_length(excerpt) <= 500),
  content_hash text not null check (content_hash ~ '^[a-f0-9]{64}$'),
  unique(run_id, url)
);
create index if not exists idx_niche_evidence_run on public.niche_evidence(run_id);
create index if not exists idx_niche_evidence_expiry on public.niche_evidence(expires_at);

create table if not exists public.niche_profiles (
  id uuid primary key default uuid_generate_v4(),
  run_id uuid not null unique,
  campaign_id uuid not null,
  profile jsonb not null check (jsonb_typeof(profile) = 'object'
    and jsonb_typeof(profile->'items') is not distinct from 'array'),
  decisions jsonb not null default '{}'::jsonb check (jsonb_typeof(decisions) = 'object'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  expires_at timestamptz not null,
  foreign key (run_id, campaign_id) references public.niche_research_runs(id, campaign_id) on delete cascade
);

-- Service writes are validated again at the database boundary.
create or replace function public.validate_niche_profile()
returns trigger language plpgsql set search_path = public, pg_temp as $$
declare item jsonb; eid text; decision record;
begin
  for item in select value from jsonb_array_elements(new.profile->'items') loop
    if jsonb_typeof(item->'evidence_ids') is distinct from 'array'
       or jsonb_array_length(item->'evidence_ids') = 0
       or coalesce(item->>'id', '') = '' then
      raise exception 'Niche profile item requires evidence and an id' using errcode = '23514';
    end if;
    for eid in select jsonb_array_elements_text(item->'evidence_ids') loop
      if not exists (select 1 from public.niche_evidence e
                     where e.id::text = eid and e.run_id = new.run_id and e.expires_at > now()) then
        raise exception 'Niche profile has an unknown or expired citation' using errcode = '23514';
      end if;
    end loop;
  end loop;
  for decision in select key, value from jsonb_each_text(new.decisions) loop
    if decision.value not in ('accepted', 'rejected') or not exists (
      select 1 from jsonb_array_elements(new.profile->'items') i where i->>'id' = decision.key
    ) then
      raise exception 'Invalid niche item decision' using errcode = '23514';
    end if;
  end loop;
  new.updated_at = now();
  return new;
end;
$$;
do $$ begin
  if not exists (select 1 from pg_trigger where tgname = 'trg_validate_niche_profile' and tgrelid = 'public.niche_profiles'::regclass) then
    create trigger trg_validate_niche_profile before insert or update on public.niche_profiles
      for each row execute function public.validate_niche_profile();
  end if;
end $$;

alter table public.niche_research_runs enable row level security;
alter table public.niche_evidence enable row level security;
alter table public.niche_profiles enable row level security;
revoke all on public.niche_research_runs, public.niche_evidence, public.niche_profiles from public, anon, authenticated;
grant select on public.niche_research_runs, public.niche_evidence, public.niche_profiles to authenticated;
grant all on public.niche_research_runs, public.niche_evidence, public.niche_profiles to service_role;
do $$ begin
  if not exists (select 1 from pg_policies where schemaname = 'public' and tablename = 'niche_research_runs' and policyname = 'niche_runs_select_own') then
    create policy niche_runs_select_own on public.niche_research_runs for select to authenticated using (
      exists (select 1 from public.campaigns c where c.id = campaign_id and c.user_id = (select auth.uid()))
    );
  end if;
  if not exists (select 1 from pg_policies where schemaname = 'public' and tablename = 'niche_evidence' and policyname = 'niche_evidence_select_own') then
    create policy niche_evidence_select_own on public.niche_evidence for select to authenticated using (
      expires_at > now() and exists (select 1 from public.niche_research_runs r where r.id = run_id)
    );
  end if;
  if not exists (select 1 from pg_policies where schemaname = 'public' and tablename = 'niche_profiles' and policyname = 'niche_profiles_select_own') then
    create policy niche_profiles_select_own on public.niche_profiles for select to authenticated using (
      expires_at > now() and exists (select 1 from public.niche_research_runs r where r.id = run_id)
      and not exists (select 1 from public.niche_evidence e where e.run_id = niche_profiles.run_id and e.expires_at <= now())
    );
  end if;
end $$;

-- Called regularly by the separate research process, including when idle.
-- Profiles duplicate API titles/metrics, so delete them as well as raw evidence.
create or replace function public.purge_expired_niche_data()
returns void language plpgsql set search_path = public, pg_temp as $$
begin
  delete from public.niche_profiles p where p.expires_at <= now() or exists (
    select 1 from public.niche_evidence e where e.run_id = p.run_id and e.expires_at <= now()
  );
  delete from public.niche_evidence where expires_at <= now();
  update public.niche_research_runs set status = 'expired', current_step = 'expired'
    where expires_at <= now() and status in ('queued', 'completed', 'partial');
end;
$$;
revoke all on function public.purge_expired_niche_data() from public, anon, authenticated;
grant execute on function public.purge_expired_niche_data() to service_role;
