-- Way back from 20261225230000_look_of_each_video.sql: the looks people chose are forgotten, their
-- clips stay as they are. Put the previous version of the API and of the worker back first: this
-- one reads the column. Not a migration: run by hand. Re-runnable, and the migration can be applied
-- again after it.
begin;

alter table public.jobs drop column if exists look;

commit;
