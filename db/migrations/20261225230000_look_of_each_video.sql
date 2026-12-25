-- The look of a video: how everything is written on its clips. Its owner chooses it when they send
-- the video, or leaves it to the worker. Videos sent before have none.
begin;

alter table public.jobs add column if not exists look text;
alter table public.jobs drop constraint if exists jobs_look_known;
alter table public.jobs
  add constraint jobs_look_known check (look in ('brut', 'etiquettes', 'surligne'));

comment on column public.jobs.look is
  'A row of the table of apps/worker/app/pipeline/tracks/looks.py. Null: nobody chose, and the '
  'worker takes the default written there.';

commit;
