begin;
-- Give up rather than block the live tables behind a long transaction; safe to run again.
set local lock_timeout = '5s';
-- Reporting views follow the rights of whoever reads them, like credit_balances. The web
-- app does not use them: they are for the SQL editor.
alter view public.clips_with_context set (security_invoker = true);
alter view public.analytics_daily set (security_invoker = true);
-- "create or replace view" would forget the option above, never the privileges below.
revoke all on public.clips_with_context, public.analytics_daily
  from public, anon, authenticated;
commit;
