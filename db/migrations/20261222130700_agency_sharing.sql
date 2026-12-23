begin;
-- Give up rather than block the live tables behind a long transaction; safe to run again.
set local lock_timeout = '5s';
-- Colleagues share the work of their agency. In a campaign of an agency, what a person
-- can do depends on their current role there, never on who launched the video. Anywhere
-- else an account only has its own work, as before. The table: docs/agency-rights.md.
create or replace function public.work_role(p_user uuid, p_author uuid, p_campaign uuid)
returns text language sql stable set search_path = pg_catalog, public as $$
  select case
    when agency.id is not null then
      (select m.role from public.organization_members m
       where m.org_id = agency.id and m.user_id = p_user)
    when p_author = p_user then 'owner'
  end
  from (values (1)) as always
  left join (select o.id from public.campaigns p join public.organizations o on o.id = p.org_id
             where p.id = p_campaign and o.kind = 'agency') as agency on true
$$;
-- It answers about any account, so the API and the worker keep it to themselves.
revoke all on function public.work_role(uuid, uuid, uuid) from public, anon, authenticated;
grant execute on function public.work_role(uuid, uuid, uuid) to service_role;

-- The web app reads campaigns, videos and clips directly: same rule in their policies.
-- These two functions give lists about the caller alone. A policy looks a list up once
-- per query and then uses an index; asking a question about each row instead would make
-- every page of every account go through the whole table.
create or replace function public.agency_campaign_ids()
returns uuid[] language sql stable security definer set search_path = pg_catalog, public as $$
  select coalesce(array_agg(p.id), '{}')
  from public.organization_members m
  join public.organizations o on o.id = m.org_id and o.kind = 'agency'
  join public.campaigns p on p.org_id = o.id
  where m.user_id = (select auth.uid())
$$;
create or replace function public.left_campaign_ids()
returns uuid[] language sql stable security definer set search_path = pg_catalog, public as $$
  select coalesce(array_agg(p.id), '{}')
  from public.campaigns p
  join public.organizations o on o.id = p.org_id and o.kind = 'agency'
  where p.id in (select j.campaign_id from public.jobs j where j.user_id = (select auth.uid()))
    and not exists (select 1 from public.organization_members m
                    where m.org_id = o.id and m.user_id = (select auth.uid()))
$$;
-- The videos the caller launched in those campaigns. A policy on clips cannot look them
-- up in jobs itself: the caller no longer sees those rows there.
create or replace function public.left_job_ids()
returns uuid[] language sql stable security definer set search_path = pg_catalog, public as $$
  select coalesce(array_agg(j.id), '{}')
  from public.jobs j
  where j.user_id = (select auth.uid())
    and j.campaign_id = any (public.left_campaign_ids())
$$;
revoke all on function public.agency_campaign_ids(), public.left_campaign_ids(),
  public.left_job_ids() from public, anon, authenticated;
grant execute on function public.agency_campaign_ids(), public.left_campaign_ids(),
  public.left_job_ids() to authenticated, service_role;

-- The policies of solo accounts stay as they are: these ones only add to them.
drop policy if exists campaigns_select_agency on public.campaigns;
create policy campaigns_select_agency on public.campaigns for select to authenticated
  using (id = any ((select public.agency_campaign_ids())::uuid[]));
drop policy if exists jobs_select_agency on public.jobs;
create policy jobs_select_agency on public.jobs for select to authenticated
  using (campaign_id = any ((select public.agency_campaign_ids())::uuid[]));
create index if not exists idx_clip_series_campaign on public.clip_series(campaign_id);
drop policy if exists clip_series_select_agency on public.clip_series;
create policy clip_series_select_agency on public.clip_series for select to authenticated
  using (campaign_id = any ((select public.agency_campaign_ids())::uuid[]));
drop policy if exists clips_select_agency on public.clips;
create policy clips_select_agency on public.clips for select to authenticated
  using (job_id = any ((select array_agg(j.id) from public.jobs j
    where j.campaign_id = any ((select public.agency_campaign_ids())::uuid[])
      and j.status = 'completed')::uuid[]));

-- A member who leaves loses the videos they launched for the agency, and their clips.
-- The clips have their own rule here: the one that shows an author their clips is not
-- ours and does not always look at the video. "is not true" keeps the videos without a
-- campaign.
drop policy if exists jobs_hide_left_agency on public.jobs;
create policy jobs_hide_left_agency on public.jobs as restrictive for select to authenticated
  using ((campaign_id = any ((select public.left_campaign_ids())::uuid[])) is not true);
drop policy if exists clips_hide_left_agency on public.clips;
create policy clips_hide_left_agency on public.clips as restrictive for select to authenticated
  using ((job_id = any ((select public.left_job_ids())::uuid[])) is not true);
drop policy if exists clip_series_hide_left_agency on public.clip_series;
create policy clip_series_hide_left_agency on public.clip_series
  as restrictive for select to authenticated
  using ((campaign_id = any ((select public.left_campaign_ids())::uuid[])) is not true);

-- Nobody erases a campaign of an agency directly, not even its creator: its links,
-- briefs and client decisions would go, and its videos would fall back to their authors.
drop policy if exists campaigns_delete_personal on public.campaigns;
create policy campaigns_delete_personal on public.campaigns
  as restrictive for delete to authenticated
  using (org_id is null or exists (
    select 1 from public.organizations o where o.id = org_id and o.kind = 'personal'));

-- The team reads the opinions left on its clips: only someone who sees a clip leaves one.
drop policy if exists campaign_feedback_visible_clip on public.campaign_feedback;
create policy campaign_feedback_visible_clip on public.campaign_feedback
  as restrictive for insert to authenticated
  with check (exists (select 1 from public.clips c where c.id = clip_id));
commit;
