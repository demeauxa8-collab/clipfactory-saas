-- A video over the limit no longer counts against a free trial. Its length is read before anything
-- is downloaded, and somebody who did not know the limit loses nothing by trying: before, three of
-- them closed the trial of an account that never saw a clip. Ten attempts in all still end it.
-- Same view as in 20261223180100_plans_in_clips.sql otherwise. Before or after the API and the
-- worker, which only read trial_used.
begin;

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
               and j.error_code in ('invalid_url', 'download_failed', 'probe_failed',
                                    'no_speech', 'no_clips_selected',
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
