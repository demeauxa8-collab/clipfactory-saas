-- The e-mail that says a video is over, for somebody who left the site while it was made.
-- The site says when its owner is looking (here_at) and in which language; the worker, when it last
-- wrote to them (written_at). Nobody is written to twice before they came back, and the owner can
-- refuse these letters. An account that has not come since this migration is never written to.
-- To be applied before the site, the API and the worker that use it. Re-runnable.
begin;

alter table public.profiles add column if not exists here_at timestamptz;
alter table public.profiles add column if not exists written_at timestamptz;
alter table public.profiles add column if not exists letters boolean not null default true;
alter table public.profiles add column if not exists language text;
alter table public.profiles drop constraint if exists profiles_language_known;
alter table public.profiles
  add constraint profiles_language_known check (language in ('fr', 'en'));

comment on column public.profiles.here_at is 'The last time a page of their space was in front of them.';
comment on column public.profiles.written_at is
  'The last letter about a finished video. Older than here_at: they came back, another may leave.';

commit;
