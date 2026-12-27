-- The colour theme a person chose for the signed-in app. null: never asked yet.
-- No default and no backfill: existing accounts are asked once, like new ones.
--
-- Clients read it with their own profile (profiles_select_own). They cannot
-- write it: 20260907150016 left them full_name only, and a new column inherits
-- no column grant. PUT /me/theme is the way in.
alter table public.profiles
  add column if not exists app_theme text;

alter table public.profiles
  drop constraint if exists profiles_app_theme_known;
alter table public.profiles
  add constraint profiles_app_theme_known
  check (app_theme in ('blanc', 'encre', 'petrole', 'montage'));
