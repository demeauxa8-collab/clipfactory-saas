-- Way back from db/migrations/20261231120000_letter_when_it_is_over.sql. Close the letters first
-- (LETTERS_FOR empty, on the site and on the worker): what notes a presence and what writes need
-- these columns; the site alone lives without them. Who refused the letters is forgotten: do not
-- open them again without asking. Not a migration: run by hand. Re-runnable, and the migration can
-- be applied again after it.
begin;

alter table public.profiles drop constraint if exists profiles_language_known;
alter table public.profiles drop column if exists language;
alter table public.profiles drop column if exists letters;
alter table public.profiles drop column if exists written_at;
alter table public.profiles drop column if exists here_at;

commit;
