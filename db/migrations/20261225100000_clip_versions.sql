-- A story is delivered in two versions, and its owner keeps the one they like.
--
-- The row of a clip always describes the version in use, the first one until its owner chooses:
-- whoever lists, plays or downloads a clip has nothing to know about the others. Each entry of
-- `versions` holds what changes with it (its files, its text, its passages, its length); the API
-- copies it over the row when it is chosen. Clips made before have no versions.
begin;

alter table public.clips
  add column if not exists versions jsonb not null default '[]'::jsonb,
  add column if not exists chosen_version smallint,
  add column if not exists version_chosen_at timestamptz;

comment on column public.clips.versions is
  'Every version of the clip, the recommended one first. The row itself describes the one in use.';
comment on column public.clips.chosen_version is
  'The version its owner chose, from 1. Null while they have not: the first one is in use.';

alter table public.clips drop constraint if exists clips_chosen_version_exists;
alter table public.clips add constraint clips_chosen_version_exists check (
  chosen_version is null or chosen_version between 1 and jsonb_array_length(versions)
);

commit;
