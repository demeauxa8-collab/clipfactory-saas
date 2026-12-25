-- Way back from 20261223180100_plans_in_clips.sql: a credit is a minute of source again,
-- 25 for a clip. Stop the API and the worker first, then start the previous version of both.
-- Every clip is worth its 25 minutes at every level (account, invoice, video), so refunds and
-- upgrades keep working; what was rounded up in the customer's favour stays theirs.
-- Not a migration: run by hand. All or nothing, re-runnable, and the migration can be applied
-- again after it.

begin;

do $$
begin
  if not exists (
    select 1 from information_schema.columns
     where table_schema = 'public' and table_name = 'credit_ledger' and column_name = 'unit'
  ) then
    return;
  end if;

  lock table public.credit_ledger, public.jobs in exclusive mode;

  if exists (
    select 1 from public.jobs
     where status in ('downloading', 'transcribing', 'analyzing', 'rendering')
       and updated_at > now() - interval '2 minutes'
  ) then
    raise exception 'A video is being made. Stop the worker, wait two minutes, run this again.';
  end if;

  insert into public.credit_ledger (user_id, delta, reason, job_id, note)
  select l.user_id, -sum(l.delta), 'job_refund', l.job_id, 'plans count minutes again'
    from public.credit_ledger l
    join public.jobs j on j.id = l.job_id
   where j.status in ('queued', 'downloading', 'transcribing', 'analyzing', 'rendering')
     and l.reason in ('job_debit', 'job_refund')
   group by l.user_id, l.job_id
  having sum(l.delta) < 0;

  -- The conversion becomes a plain adjustment first: an account has only one per unit, and
  -- the migration must be able to run again.
  update public.credit_ledger set reason = 'manual_adjustment' where reason = 'clip_conversion';
  update public.credit_ledger set delta = delta * 25, unit = 'minute' where unit = 'clip';
  update public.subscription_period_credits set credits_granted = credits_granted * 25;
  update public.jobs set credits_charged = credits_charged * 25, credits_estimated = 1;
  update public.plan_definitions p
     set credits_per_period = plan.minutes
    from (values ('trial', 15), ('starter', 300), ('pro', 1000)) as plan (code, minutes)
   where p.code = plan.code;
end;
$$;

create or replace view public.trial_entitlements
with (security_invoker = true) as
select p.user_id,
       plan.code as plan_code,
       plan.max_video_minutes,
       plan.max_clips_per_video,
       plan.max_concurrent_jobs,
       plan.max_series_sources,
       p.trial_granted_at,
       (exists (select 1 from public.jobs j
                 where j.user_id = p.user_id
                   and j.status not in ('failed', 'canceled'))
        or (select count(*) from public.jobs j
             where j.user_id = p.user_id
               and j.status = 'failed'
               and j.error_code in ('invalid_url', 'video_too_long', 'download_failed',
                                    'probe_failed', 'no_speech', 'no_clips_selected',
                                    'render_qc_failed')) >= 3
        or (select count(*) from public.jobs j where j.user_id = p.user_id) >= 10
       ) as trial_used
  from public.profiles p
  join public.plan_definitions plan on plan.code = 'trial'
 where p.trial_granted_at is not null
   -- No payment kept: the credits of its subscriptions, less those taken back.
   and (select coalesce(sum(l.delta), 0) from public.credit_ledger l
         where l.user_id = p.user_id and l.subscription_id is not null) <= 0
   -- Nor a plan opened by hand, which Stripe does not know.
   and not exists (
     select 1 from public.subscriptions s
      where s.user_id = p.user_id
        and s.stripe_subscription_id is null
        and s.status not in ('incomplete', 'incomplete_expired'));

drop index if exists public.idx_credit_ledger_one_clip_conversion;
alter table public.credit_ledger drop column if exists in_clips, drop column if exists unit;

commit;
