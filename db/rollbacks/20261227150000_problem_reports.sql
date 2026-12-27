-- Way back from 20261227150000_problem_reports.sql: what customers reported is deleted for good.
-- Putting the previous API back does not need it: that one never looks at this table. Read what is
-- still new before (ops/reports.py). Not a migration: run by hand. Re-runnable, and the migration
-- can be applied again after it.
begin;

drop table if exists public.problem_reports;

commit;
