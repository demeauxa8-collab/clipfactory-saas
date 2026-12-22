begin;
-- Give up rather than block the live tables behind a long transaction; safe to run again.
set local lock_timeout = '5s';
create table if not exists public.clients (
  id uuid primary key default uuid_generate_v4(),
  org_id uuid not null references public.organizations(id) on delete cascade,
  name text not null check (char_length(btrim(name)) between 1 and 120),
  notes text not null default '' check (char_length(notes) <= 5000),
  archived_at timestamptz,
  created_at timestamptz not null default now(),
  unique (id, org_id)
);
create index if not exists idx_clients_org_created on public.clients(org_id, created_at desc);
create table if not exists public.brand_kits (
  id uuid primary key default uuid_generate_v4(),
  org_id uuid not null references public.organizations(id) on delete cascade,
  client_id uuid,
  name text not null check (char_length(btrim(name)) between 1 and 120),
  colors jsonb not null default '[]' check (jsonb_typeof(colors) = 'array'),
  caption_theme text not null default 'standard_karaoke'
    check (caption_theme in ('hook_bold','standard_karaoke','proof_clean','reaction_pop','none')),
  font text not null default 'Inter' check (font in ('Inter','Montserrat','Roboto','Arial')),
  logo_key text check (char_length(logo_key) <= 512),
  logo_position text not null default 'top_right'
    check (logo_position in ('top_left','top_right','bottom_left','bottom_right')),
  safe_zone jsonb not null default '{"top":0.1,"bottom":0.2,"left":0.05,"right":0.05}'
    check (jsonb_typeof(safe_zone) = 'object'),
  created_at timestamptz not null default now(),
  unique (id, org_id),
  foreign key (client_id, org_id) references public.clients(id, org_id)
);
create index if not exists idx_brand_kits_org_created on public.brand_kits(org_id, created_at desc);
alter table public.clients enable row level security;
alter table public.brand_kits enable row level security;
revoke all on public.clients, public.brand_kits from public, anon, authenticated;
grant select on public.clients, public.brand_kits to authenticated;
grant all on public.clients, public.brand_kits to service_role;
drop policy if exists clients_read_member on public.clients;
create policy clients_read_member on public.clients for select to authenticated
  using (public.is_org_member(org_id));
drop policy if exists brand_kits_read_member on public.brand_kits;
create policy brand_kits_read_member on public.brand_kits for select to authenticated
  using (public.is_org_member(org_id));

alter table public.campaigns
  add column if not exists org_id uuid references public.organizations(id),
  add column if not exists client_id uuid,
  add column if not exists brand_kit_id uuid;
do $$ begin
  if not exists (select 1 from pg_constraint where conrelid='public.campaigns'::regclass
                 and conname='campaign_client_org_fk') then
    alter table public.campaigns add constraint campaign_client_org_fk
      foreign key (client_id, org_id) references public.clients(id, org_id);
    alter table public.campaigns add constraint campaign_kit_org_fk
      foreign key (brand_kit_id, org_id) references public.brand_kits(id, org_id);
  end if;
end $$;
update public.campaigns c set org_id = o.id from public.organizations o
  where c.org_id is null and o.kind = 'personal' and o.created_by = c.user_id;
create index if not exists idx_campaigns_org_created on public.campaigns(org_id, created_at desc);

-- Preserve future legacy solo inserts without changing their API or RLS.
create or replace function public.campaign_organization_defaults()
returns trigger language plpgsql security definer set search_path = pg_catalog, public as $$
declare kit_client uuid; personal_owner uuid;
begin
  if new.org_id is null then
    select id into new.org_id from public.organizations
      where kind = 'personal' and created_by = new.user_id;
  end if;
  if auth.uid() is not null then
    if not public.is_org_member(new.org_id, 'editor') then
      raise exception 'Organization unavailable' using errcode = '42501';
    end if;
    if tg_op = 'UPDATE' and old.org_id is distinct from new.org_id
      and not public.is_org_member(old.org_id, 'editor') then
      raise exception 'Organization unavailable' using errcode = '42501';
    end if;
  end if;
  select created_by into personal_owner from public.organizations
    where id = new.org_id and kind = 'personal';
  if personal_owner is not null and personal_owner <> new.user_id then
    raise exception 'Personal workspace owner mismatch' using errcode = '23514';
  end if;
  if new.brand_kit_id is not null then
    select client_id into kit_client from public.brand_kits where id = new.brand_kit_id for share;
    if kit_client is not null and kit_client is distinct from new.client_id then
      raise exception 'Brand kit client mismatch' using errcode = '23514';
    end if;
  end if;
  return new;
end $$;
revoke all on function public.campaign_organization_defaults() from public, anon, authenticated;
drop trigger if exists campaigns_organization_defaults on public.campaigns;
create trigger campaigns_organization_defaults before insert or update on public.campaigns
  for each row execute function public.campaign_organization_defaults();
-- Lock the referenced kit while checking its client, including concurrent edits.
create or replace function public.check_brand_kit_client() returns trigger
  language plpgsql security definer set search_path = pg_catalog, public as $$
begin
  if new.client_id is distinct from old.client_id and new.client_id is not null
    and exists (select 1 from public.campaigns c where c.brand_kit_id=new.id
                 and c.client_id is distinct from new.client_id) then
    raise exception 'Brand kit client mismatch' using errcode = '23514';
  end if;
  return new;
end $$;
revoke all on function public.check_brand_kit_client() from public, anon, authenticated;
drop trigger if exists brand_kits_check_client on public.brand_kits;
create trigger brand_kits_check_client before update of client_id on public.brand_kits
  for each row execute function public.check_brand_kit_client();
commit;
