-- Way back from 20261229040000_what_each_customer_does.sql: the answers are deleted for good, and
-- the question can be asked again. The site and the API do without the column. Not a migration: run
-- by hand. Re-runnable, and the migration can be applied again after it.
begin;

alter table public.profiles drop constraint if exists profiles_trade_known;
alter table public.profiles drop column if exists trade;

commit;
