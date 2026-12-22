begin;
-- Give up rather than block the live tables behind a long transaction; safe to run again.
set local lock_timeout = '5s';
-- An agency outlives the accounts of its members. campaigns, jobs, clips and
-- organizations.created_by are deleted with the account they point to, so deleting
-- an employee took their campaigns, clips and client decisions away, and deleting
-- the founder took the whole agency. Before a profile goes, its delivered work
-- passes to another owner, or to the longest-standing admin, who becomes owner.
-- Personal workspaces and one-person agencies still go with the account.
create or replace function public.hand_over_agency_work() returns trigger
  language plpgsql security definer set search_path = pg_catalog, public as $$
declare agency uuid; heir uuid;
begin
  for agency in
    select o.id from public.organizations o
    where o.kind = 'agency' and (
      o.created_by = old.user_id
      or exists (select 1 from public.organization_members m
                 where m.org_id = o.id and m.user_id = old.user_id)
      or exists (select 1 from public.campaigns p join public.jobs j on j.campaign_id = p.id
                 where p.org_id = o.id and j.user_id = old.user_id))
    order by o.id for update
  loop
    select m.user_id into heir from public.organization_members m
      where m.org_id = agency and m.user_id <> old.user_id and m.role in ('owner', 'admin')
      order by m.role = 'owner' desc, m.created_at, m.user_id limit 1;
    if heir is null then
      -- Never make an editor or a viewer the owner of the clients' data by accident.
      if exists (select 1 from public.organization_members m
                 where m.org_id = agency and m.user_id <> old.user_id) then
        raise exception 'Name another owner or remove the members of agency % before deleting this account', agency;
      end if;
      continue;
    end if;
    update public.organization_members set role = 'owner' where org_id = agency and user_id = heir;
    update public.organizations set created_by = heir
      where id = agency and created_by = old.user_id;
    update public.campaigns set user_id = heir where org_id = agency and user_id = old.user_id;
    update public.jobs j set user_id = heir from public.campaigns p
      where p.id = j.campaign_id and p.org_id = agency
        and j.user_id = old.user_id and j.status = 'completed';
    update public.clips c set user_id = heir
      from public.jobs j join public.campaigns p on p.id = j.campaign_id
      where j.id = c.job_id and p.org_id = agency
        and c.user_id = old.user_id and j.status = 'completed';
  end loop;
  return old;
end $$;
revoke all on function public.hand_over_agency_work() from public, anon, authenticated;
drop trigger if exists profiles_hand_over_agency_work on public.profiles;
create trigger profiles_hand_over_agency_work before delete on public.profiles
  for each row execute function public.hand_over_agency_work();
commit;
