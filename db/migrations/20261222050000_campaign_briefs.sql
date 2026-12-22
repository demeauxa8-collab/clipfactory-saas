begin;
create table if not exists public.campaign_briefs (
  id uuid primary key default uuid_generate_v4(),
  org_id uuid not null references public.organizations(id) on delete cascade,
  campaign_id uuid not null,
  version integer not null check (version>0),
  rules jsonb not null check (jsonb_typeof(rules)='object'),
  created_by uuid references public.profiles(user_id) on delete set null,
  created_at timestamptz not null default now(),
  unique(campaign_id,version),
  foreign key(campaign_id,org_id) references public.campaigns(id,org_id) on delete cascade
);
create index if not exists idx_briefs_org_campaign on public.campaign_briefs(org_id,campaign_id,version desc);
alter table public.campaign_briefs enable row level security;
revoke all on public.campaign_briefs from public, anon, authenticated;
grant select on public.campaign_briefs to authenticated;
grant all on public.campaign_briefs to service_role;
drop policy if exists campaign_briefs_read_member on public.campaign_briefs;
create policy campaign_briefs_read_member on public.campaign_briefs for select to authenticated
  using (public.is_org_member(org_id));
commit;
