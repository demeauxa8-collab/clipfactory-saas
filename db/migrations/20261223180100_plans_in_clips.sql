-- Plans are sold in clips: a credit is one clip delivered. It was one minute of source.
--
-- Requires 20261223180000_credit_reason_clip_conversion.sql.
-- Stop the API and the worker first: the previous version of both writes minutes.
-- Way back: db/rollbacks/20261223180100_plans_in_clips.sql.
--
-- All or nothing, and re-runnable: accounts are converted by the run that adds
-- credit_ledger.unit, never again.

begin;

do $$
begin
  if exists (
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

  -- A video the worker was stopped in the middle of: its minutes go back now, its next
  -- attempt reserves clips.
  insert into public.credit_ledger (user_id, delta, reason, job_id, note)
  select l.user_id, -sum(l.delta), 'job_refund', l.job_id, 'plans now count clips'
    from public.credit_ledger l
    join public.jobs j on j.id = l.job_id
   where j.status in ('queued', 'downloading', 'transcribing', 'analyzing', 'rendering')
     and l.reason in ('job_debit', 'job_refund')
   group by l.user_id, l.job_id
  having sum(l.delta) < 0;

  -- Every line keeps the unit it was written in, and says what it is worth in clips: a
  -- payment made in minutes can still be refunded, or upgraded, once plans count clips.
  alter table public.credit_ledger
    add column unit text not null default 'minute' check (unit in ('minute', 'clip'));
  alter table public.credit_ledger
    alter column unit set default 'clip',
    add column in_clips integer generated always as (
      case unit when 'minute' then ceil(delta / 25.0)::integer else delta end
    ) stored;

  -- Each account closes in minutes and opens in clips, rounded up. The balance stays the
  -- sum of the ledger.
  with accounts as (
    select user_id, sum(delta) as minutes
      from public.credit_ledger
     group by user_id
    having sum(delta) <> 0
  )
  insert into public.credit_ledger (user_id, delta, unit, reason, note)
  select a.user_id, line.delta, line.unit, 'clip_conversion',
         format('%s minutes, 25 for a clip', a.minutes)
    from accounts a
   cross join lateral (
     values (-a.minutes, 'minute'), (ceil(a.minutes / 25.0), 'clip')
   ) as line (delta, unit);

  update public.subscription_period_credits
     set credits_granted = ceil(credits_granted / 25.0);

  -- What a video cost, and what it can expect: shown to customers.
  update public.jobs
     set credits_charged = ceil(credits_charged / 25.0),
         credits_estimated = target_clip_count;

  -- Clips per plan and billing period. The trial's is the only setting of the free trial's
  -- size: set it to 3 in this table and new accounts are given three clips.
  update public.plan_definitions p
     set credits_per_period = plan.clips
    from (values ('trial', 1), ('starter', 12), ('pro', 36)) as plan (code, clips)
   where p.code = plan.code;
end;
$$;

-- An account is converted once, whatever runs.
create unique index if not exists idx_credit_ledger_one_clip_conversion
  on public.credit_ledger (user_id, unit) where reason = 'clip_conversion';

-- Same view as in 20261222100100_free_trial.sql, with payments counted in clips: a sum of
-- minutes and clips would find a payment kept where all of it was refunded.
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
   and (select coalesce(sum(l.in_clips), 0) from public.credit_ledger l
         where l.user_id = p.user_id and l.subscription_id is not null) <= 0
   -- Nor a plan opened by hand, which Stripe does not know.
   and not exists (
     select 1 from public.subscriptions s
      where s.user_id = p.user_id
        and s.stripe_subscription_id is null
        and s.status not in ('incomplete', 'incomplete_expired'));

commit;
