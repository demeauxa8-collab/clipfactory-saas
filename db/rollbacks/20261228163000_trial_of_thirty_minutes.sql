-- Way back from db/migrations/20261228163000_trial_of_thirty_minutes.sql. The site says the length
-- too: PLANS.trial in apps/web/content/plans.ts.
update public.plan_definitions set max_video_minutes = 15 where code = 'trial';
