begin;
-- Give up rather than block the live tables behind a long transaction; safe to run again.
set local lock_timeout = '5s';
create unique index if not exists idx_campaigns_id_org on public.campaigns(id,org_id);
create table if not exists public.review_links (
  id uuid primary key default uuid_generate_v4(),
  org_id uuid not null references public.organizations(id) on delete cascade,
  scope text not null check (scope in ('campaign','job')),
  campaign_id uuid not null,
  job_id uuid references public.jobs(id) on delete cascade,
  token_hash text not null unique check (token_hash ~ '^[0-9a-f]{64}$'),
  expires_at timestamptz not null default now()+interval '14 days',
  revoked_at timestamptz,
  allow_download boolean not null default false,
  created_by uuid references public.profiles(user_id) on delete set null,
  created_at timestamptz not null default now(),
  foreign key(campaign_id,org_id) references public.campaigns(id,org_id) on delete cascade,
  check ((scope='campaign' and job_id is null) or (scope='job' and job_id is not null))
);
create index if not exists idx_review_links_org_campaign on public.review_links(org_id,campaign_id,created_at desc);
create table if not exists public.clip_reviews (
  id uuid primary key default uuid_generate_v4(),
  review_link_id uuid not null references public.review_links(id) on delete cascade,
  clip_id uuid not null references public.clips(id) on delete cascade,
  reviewer_name text not null check (char_length(btrim(reviewer_name)) between 1 and 100),
  status text not null check (status in ('approved','changes')),
  comment text not null default '' check (char_length(comment)<=2000),
  created_at timestamptz not null default now()
);
create index if not exists idx_clip_reviews_link on public.clip_reviews(review_link_id,created_at,id);
create index if not exists idx_clip_reviews_clip on public.clip_reviews(clip_id,created_at desc,id desc);
alter table public.review_links enable row level security;
alter table public.clip_reviews enable row level security;
revoke all on public.review_links, public.clip_reviews from public, anon, authenticated;
grant all on public.review_links, public.clip_reviews to service_role;
commit;
