-- Daily ceilings of niche research. This ledger deliberately has no link to campaigns or
-- runs: an owner may delete their campaigns, which deletes the runs, and a ceiling
-- counted on runs would start again from zero.
create table if not exists public.niche_research_usage (
  run_id uuid primary key,
  user_id uuid references public.profiles(user_id) on delete set null,
  reserved_usd numeric(12,8) not null check (reserved_usd >= 0),
  admitted_at timestamptz not null default now()
);
create index if not exists idx_niche_usage_admitted
  on public.niche_research_usage(admitted_at);

-- Internal accounting: no client access at all, not even to one's own rows.
alter table public.niche_research_usage enable row level security;
revoke all on public.niche_research_usage from public, anon, authenticated;
grant all on public.niche_research_usage to service_role;
