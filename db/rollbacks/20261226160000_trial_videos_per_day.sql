-- Way back from 20261226160000_trial_videos_per_day.sql: the day's count of free trials is forgotten.
-- Put the previous version of the API back first: this one writes the table. Not a migration: run
-- by hand. Re-runnable, and the migration can be applied again after it.
begin;

drop table if exists public.trial_videos;

commit;
