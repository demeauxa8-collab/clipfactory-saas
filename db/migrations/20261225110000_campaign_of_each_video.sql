-- Every video has a campaign: nobody has to make one before they paste a link.
--
-- The API makes it with the video, and the worker names it after the page of the video, unless its
-- owner touched it first. What was found about the people in the video stays with the video: shown
-- to its owner, put right by them, and read again for their next one.
begin;

alter table public.campaigns
  add column if not exists origin text not null default 'owner';
alter table public.campaigns drop constraint if exists campaigns_origin_known;
alter table public.campaigns
  add constraint campaigns_origin_known check (origin in ('owner', 'video'));

alter table public.jobs
  add column if not exists source_title text,
  add column if not exists source_channel text,
  add column if not exists dossier jsonb,
  add column if not exists dossier_by_owner jsonb;

comment on column public.campaigns.origin is
  'owner: they made it. video: made for a video sent without one, and named after it.';
comment on column public.jobs.dossier is
  'Who is in the video, whom its clips are for and what already worked, with where it was read.';
comment on column public.jobs.dossier_by_owner is
  'The fields of the dossier its owner put right: each one replaces what was found.';

commit;
