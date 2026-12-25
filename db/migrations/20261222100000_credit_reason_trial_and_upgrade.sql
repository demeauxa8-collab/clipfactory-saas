-- Ledger reasons used by the free trial, by mid-period plan upgrades, and by a refund or
-- a dispute ('payment_reversed': negative, then positive if the dispute is won).
--
-- Postgres refuses to use an enum value inside the transaction that adds it
-- ("unsafe use of new value"), and the Supabase SQL editor runs a whole file as
-- one transaction. The values therefore ship in their own file, applied before
-- 20261222100100_free_trial.sql, whose backfill writes 'trial_grant' rows.
alter type public.credit_reason add value if not exists 'trial_grant';
alter type public.credit_reason add value if not exists 'upgrade_grant';
alter type public.credit_reason add value if not exists 'payment_reversed';
