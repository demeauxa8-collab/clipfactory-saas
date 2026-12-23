-- The ledger reason of 20261223180100_plans_in_clips.sql. In its own file: Postgres refuses
-- to use an enum value inside the transaction that adds it.
alter type public.credit_reason add value if not exists 'clip_conversion';
