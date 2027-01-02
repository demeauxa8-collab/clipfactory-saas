-- What a person said they do, the only question of their first visit: it puts forward what serves
-- them. "unsaid": asked, not answered. null: never asked. No backfill: an account that already has
-- a video is not asked, and can say it from its menu.
--
-- Clients read it with their own profile (profiles_select_own). They cannot write it: a new column
-- inherits no column grant (20260907150016). PUT /me/trade is the way in. Re-runnable.
begin;

alter table public.profiles add column if not exists trade text;
alter table public.profiles drop constraint if exists profiles_trade_known;
alter table public.profiles
  add constraint profiles_trade_known
  check (trade in ('creator', 'agency', 'clipper', 'unsaid'));

commit;
