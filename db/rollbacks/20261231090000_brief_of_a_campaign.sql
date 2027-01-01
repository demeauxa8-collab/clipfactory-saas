-- Way back from 20261231090000_brief_of_a_campaign.sql: the pasted briefs are forgotten, the clips
-- keep what was checked. Put the previous version of the API and of the worker back first: this one
-- reads the columns. Not a migration: run by hand. Re-runnable, and the migration can be applied
-- again after it.
begin;

alter table public.jobs drop column if exists posting_rules;
alter table public.jobs drop column if exists posting_brief;
alter table public.campaigns drop column if exists posting_brief;

commit;
