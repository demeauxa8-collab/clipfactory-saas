begin;
create table if not exists public.organizations (
  id uuid primary key default uuid_generate_v4(),
  name text not null check (char_length(btrim(name)) between 1 and 120),
  kind text not null check (kind in ('personal', 'agency')),
  created_by uuid not null references public.profiles(user_id) on delete cascade,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create unique index if not exists idx_personal_org_creator
  on public.organizations(created_by) where kind = 'personal';
create table if not exists public.organization_members (
  org_id uuid not null references public.organizations(id) on delete cascade,
  user_id uuid not null references public.profiles(user_id) on delete cascade,
  role text not null check (role in ('owner', 'admin', 'editor', 'viewer')),
  created_at timestamptz not null default now(),
  primary key (org_id, user_id)
);
create index if not exists idx_org_members_user on public.organization_members(user_id);
create table if not exists public.organization_invites (
  id uuid primary key default uuid_generate_v4(),
  org_id uuid not null references public.organizations(id) on delete cascade,
  email text not null check (char_length(email) between 3 and 254),
  role text not null check (role in ('admin', 'editor', 'viewer')),
  token_hash text not null unique check (token_hash ~ '^[0-9a-f]{64}$'),
  expires_at timestamptz not null,
  accepted_at timestamptz,
  accepted_by uuid references public.profiles(user_id) on delete set null,
  invited_by uuid references public.profiles(user_id) on delete set null,
  created_at timestamptz not null default now()
);
create index if not exists idx_org_invites_org_created
  on public.organization_invites(org_id, created_at desc);

create or replace function public.is_org_member(p_org uuid, p_min text default 'viewer')
returns boolean language sql stable security definer set search_path = pg_catalog, public as $$
  select exists (
    select 1 from public.organization_members m
    where m.org_id = p_org and m.user_id = (select auth.uid())
      and array_position(array['viewer','editor','admin','owner'], m.role)
          >= array_position(array['viewer','editor','admin','owner'], p_min)
  )
$$;
revoke all on function public.is_org_member(uuid, text) from public, anon, authenticated;
grant execute on function public.is_org_member(uuid, text) to authenticated, service_role;

alter table public.organizations enable row level security;
alter table public.organization_members enable row level security;
alter table public.organization_invites enable row level security;
revoke all on public.organizations, public.organization_members, public.organization_invites
  from public, anon, authenticated;
grant select on public.organizations, public.organization_members to authenticated;
grant all on public.organizations, public.organization_members, public.organization_invites
  to service_role;
drop policy if exists orgs_read_member on public.organizations;
create policy orgs_read_member on public.organizations for select to authenticated
  using (public.is_org_member(id));
drop policy if exists org_members_read_member on public.organization_members;
create policy org_members_read_member on public.organization_members for select to authenticated
  using (public.is_org_member(org_id));
commit;
