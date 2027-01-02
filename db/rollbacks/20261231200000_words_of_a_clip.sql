-- Way back from 20261231200000_words_of_a_clip.sql. Take CORRECTIONS_FOR away from the API, the
-- worker and the site first. Clips keep the film they have, corrected or not. The rushes stay in
-- the storage, under rushes/, and nothing knows them any more: delete that folder by hand. Not a
-- migration: run by hand. Re-runnable, and the migration can be applied again after it.
begin;

drop table if exists public.clip_words;

commit;
