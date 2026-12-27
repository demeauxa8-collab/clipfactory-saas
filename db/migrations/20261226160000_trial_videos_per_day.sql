-- The videos sent on a free trial, one row each: the API takes a number of them a day for the
-- whole product (TRIAL_VIDEOS_PER_DAY), since they share one machine with the customers who pay.
-- What a video cost stays when its account is deleted: a row names nobody, and outlives both.
begin;

create table if not exists public.trial_videos (
  job_id  uuid primary key,
  sent_at timestamptz not null default now()
);
create index if not exists trial_videos_sent_at_idx on public.trial_videos (sent_at);

alter table public.trial_videos enable row level security;
revoke all on table public.trial_videos from anon, authenticated;

comment on table public.trial_videos is
  'Every video sent on a free trial, for the number a day of apps/api (TRIAL_VIDEOS_PER_DAY). '
  'job_id has no foreign key on purpose: the row stays when the account and its videos go.';

commit;
