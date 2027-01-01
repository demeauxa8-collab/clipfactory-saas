-- Takes back 20261230010000_prospects.sql, with every prospect and every message in it.
begin;
drop table if exists public.prospect_letters;
drop table if exists public.prospects;
drop table if exists public.prospect_senders;
commit;
