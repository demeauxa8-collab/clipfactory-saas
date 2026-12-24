-- Feedback is written by the API only, which checks that the clip is its author's, like
-- every other write. Clients keep reading their own. Re-runnable.
drop policy if exists "campaign_feedback_insert_own" on public.campaign_feedback;
revoke insert, update, delete, truncate on table public.campaign_feedback from anon, authenticated;
