begin;
-- Give up rather than block the live tables behind a long transaction; safe to run again.
set local lock_timeout = '5s';
-- An invitation can be taken back or sent again. Its row stays, with what happened to it.
alter table public.organization_invites add column if not exists canceled_at timestamptz;
-- One open invitation per address: with two links around, canceling one of them would
-- leave the door open.
create unique index if not exists idx_org_invites_one_open
  on public.organization_invites(org_id, email)
  where accepted_at is null and canceled_at is null;

create table if not exists public.organization_invite_events (
  id uuid primary key default uuid_generate_v4(),
  invite_id uuid not null references public.organization_invites(id) on delete cascade,
  kind text not null check (kind in ('sent', 'resent', 'canceled', 'accepted')),
  actor_user_id uuid references public.profiles(user_id) on delete set null,
  -- Written under the lock of the invitation: the order is the real one.
  created_at timestamptz not null default clock_timestamp()
);
create index if not exists idx_org_invite_events_invite
  on public.organization_invite_events(invite_id, created_at);

-- Addresses of people who are not members yet: the API alone reads this, for administrators.
alter table public.organization_invite_events enable row level security;
revoke all on public.organization_invite_events from public, anon, authenticated;
grant all on public.organization_invite_events to service_role;
commit;
