-- Extend only the isolated research tables. Existing campaign/signup RLS is untouched.
alter table public.niche_research_runs
  add column if not exists inspiration_urls text[] not null default array[]::text[];
do $$ begin
  if not exists (select 1 from pg_constraint where conname = 'niche_inspiration_count'
                 and conrelid = 'public.niche_research_runs'::regclass) then
    alter table public.niche_research_runs add constraint niche_inspiration_count
      check (cardinality(inspiration_urls) = 0 or cardinality(inspiration_urls) between 3 and 10);
  end if;
end $$;

alter table public.niche_evidence
  add column if not exists source text not null default 'youtube_api',
  add column if not exists provider text not null default 'youtube_data_api',
  add column if not exists analysis jsonb not null default '{}'::jsonb;
update public.niche_evidence set source = 'exa', provider = 'exa'
  where kind = 'web_page' and source = 'youtube_api';
alter table public.niche_evidence drop constraint if exists niche_evidence_kind_check;
alter table public.niche_evidence add constraint niche_evidence_kind_check
  check (kind in ('youtube_video', 'youtube_short', 'tiktok_video', 'instagram_reel', 'web_page'));
do $$ begin
  if not exists (select 1 from pg_constraint where conname = 'niche_evidence_source_check'
                 and conrelid = 'public.niche_evidence'::regclass) then
    alter table public.niche_evidence add constraint niche_evidence_source_check
      check (source in ('youtube_api', 'exa', 'client_inspiration', 'third_party'));
    alter table public.niche_evidence add constraint niche_evidence_analysis_check
      check (jsonb_typeof(analysis) = 'object' and octet_length(analysis::text) <= 65536);
    alter table public.niche_evidence add constraint niche_evidence_provider_check
      check (char_length(provider) between 1 and 80);
  end if;
end $$;

-- Raw API data, copied observations and input URLs share the retention deadline.
create or replace function public.purge_expired_niche_data()
returns void language plpgsql set search_path = public, pg_temp as $$
begin
  delete from public.niche_profiles p where p.expires_at <= now() or exists (
    select 1 from public.niche_evidence e where e.run_id = p.run_id and e.expires_at <= now()
  );
  delete from public.niche_evidence where expires_at <= now();
  update public.niche_research_runs set inspiration_urls = array[]::text[]
    where expires_at <= now() and cardinality(inspiration_urls) > 0;
  update public.niche_research_runs set status = 'expired', current_step = 'expired'
    where expires_at <= now() and status in ('queued', 'completed', 'partial');
end;
$$;
revoke all on function public.purge_expired_niche_data() from public, anon, authenticated;
grant execute on function public.purge_expired_niche_data() to service_role;
