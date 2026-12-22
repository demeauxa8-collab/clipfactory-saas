begin;
-- Give up rather than block the live tables behind a long transaction; safe to run again.
set local lock_timeout = '5s';
create or replace function public.create_personal_organization()
returns trigger language plpgsql security definer set search_path = pg_catalog, public as $$
declare personal_id uuid;
begin
  insert into public.organizations (name, kind, created_by)
    values ('Personal workspace', 'personal', new.user_id)
    on conflict (created_by) where kind = 'personal' do update set created_by = excluded.created_by
    returning id into personal_id;
  insert into public.organization_members (org_id, user_id, role)
    values (personal_id, new.user_id, 'owner') on conflict do nothing;
  return new;
end;
$$;
revoke all on function public.create_personal_organization() from public, anon, authenticated;
drop trigger if exists profiles_create_personal_org on public.profiles;
create trigger profiles_create_personal_org after insert on public.profiles
  for each row execute function public.create_personal_organization();
insert into public.organizations (name, kind, created_by)
  select 'Personal workspace', 'personal', user_id from public.profiles
  on conflict (created_by) where kind = 'personal' do nothing;
insert into public.organization_members (org_id, user_id, role)
  select id, created_by, 'owner' from public.organizations where kind = 'personal'
  on conflict do nothing;
commit;
