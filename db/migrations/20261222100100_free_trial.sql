-- Free trial: one video on the house. The pipeline runs in full and every clip
-- can be watched in a marked copy; the files themselves need a paid plan.
--
-- The trial is an entitlement, not a Stripe subscription, so it never blocks a
-- checkout and never looks like a paying customer:
--   * plan_definitions 'trial' carries the limits and cannot be bought (no
--     Stripe price, and checkout only accepts starter or pro). Its is_active
--     flag switches new grants on or off; granted trials keep working;
--   * profiles.trial_granted_at marks the grant; the credits are one
--     'trial_grant' ledger row. The grant waits for a confirmed e-mail address
--     (magic link clicked, or an OAuth provider that verified it), so creating
--     users through the auth API cannot reserve someone else's trial;
--   * trial_claims keeps one trial per normalised e-mail address, stored as a
--     SHA-256 digest, also after the account is deleted;
--   * trial_entitlements is the only definition of "this account is on the
--     trial" and "its free video is used". The API (admission, downloads), the
--     worker (limits) and the web app (state) all read it.
-- A payment ends the trial: the credits of a paid invoice, written with them. The status
-- of a subscription does not: Stripe calls it active before a delayed payment arrives.
-- Requires 20261222100000_credit_reason_trial_and_upgrade.sql. Re-runnable.

-- -------------------------------------------------------------
-- 1. The plan: 15 credits, one source of 15 minutes at most, 3 clips.
-- -------------------------------------------------------------
insert into public.plan_definitions
  (code, name, price_eur_cents, credits_per_period, max_video_minutes,
   max_clips_per_video, max_concurrent_jobs, max_series_sources, stripe_price_id, is_active)
values ('trial', 'Trial', 0, 15, 15, 3, 1, 1, null, true)
on conflict (code) do update
  set price_eur_cents = excluded.price_eur_cents,
      credits_per_period = excluded.credits_per_period,
      max_video_minutes = excluded.max_video_minutes,
      max_clips_per_video = excluded.max_clips_per_video,
      max_concurrent_jobs = excluded.max_concurrent_jobs,
      max_series_sources = excluded.max_series_sources,
      stripe_price_id = null;

-- -------------------------------------------------------------
-- 2. Grant marker. Clients keep update rights on full_name only
--    (20260907150016), so this column is read-only for them.
-- -------------------------------------------------------------
alter table public.profiles add column if not exists trial_granted_at timestamptz;

-- The marked copy the worker makes of each clip of a trial. An account on the trial is
-- given a link to it, never to r2_key.
alter table public.clips add column if not exists preview_r2_key text;

-- -------------------------------------------------------------
-- 3. Domains that never get a trial. Disposable inboxes, plus the reserved
--    example domains (RFC 2606), which cannot receive a sign-in link.
--    Operators may add rows; the API never exposes this table.
-- -------------------------------------------------------------
create table if not exists public.trial_blocked_domains (
  domain text primary key check (domain = lower(domain)),
  reason text not null check (reason in ('disposable', 'reserved'))
);

alter table public.trial_blocked_domains enable row level security;
revoke all on table public.trial_blocked_domains from anon, authenticated;

insert into public.trial_blocked_domains (domain, reason) values
  ('example.com', 'reserved'),
  ('example.net', 'reserved'),
  ('example.org', 'reserved'),
  ('10minutemail.com', 'disposable'),
  ('10minutemail.net', 'disposable'),
  ('burnermail.io', 'disposable'),
  ('cool.fr.nf', 'disposable'),
  ('courriel.fr.nf', 'disposable'),
  ('dispostable.com', 'disposable'),
  ('emailondeck.com', 'disposable'),
  ('fakeinbox.com', 'disposable'),
  ('getnada.com', 'disposable'),
  ('grr.la', 'disposable'),
  ('guerrillamail.com', 'disposable'),
  ('guerrillamail.net', 'disposable'),
  ('guerrillamail.org', 'disposable'),
  ('jetable.fr.nf', 'disposable'),
  ('jetable.org', 'disposable'),
  ('mailinator.com', 'disposable'),
  ('maildrop.cc', 'disposable'),
  ('mailnesia.com', 'disposable'),
  ('mintemail.com', 'disposable'),
  ('moakt.com', 'disposable'),
  ('mohmal.com', 'disposable'),
  ('moncourrier.fr.nf', 'disposable'),
  ('monemail.fr.nf', 'disposable'),
  ('monmail.fr.nf', 'disposable'),
  ('nospam.ze.tc', 'disposable'),
  ('sharklasers.com', 'disposable'),
  ('speed.1s.fr', 'disposable'),
  ('temp-mail.io', 'disposable'),
  ('temp-mail.org', 'disposable'),
  ('tempmail.com', 'disposable'),
  ('tempmail.net', 'disposable'),
  ('tempmailo.com', 'disposable'),
  ('throwawaymail.com', 'disposable'),
  ('tmpmail.org', 'disposable'),
  ('trashmail.com', 'disposable'),
  ('trashmail.de', 'disposable'),
  ('yopmail.com', 'disposable'),
  ('yopmail.fr', 'disposable'),
  ('yopmail.net', 'disposable')
on conflict (domain) do nothing;

-- -------------------------------------------------------------
-- 4. One trial per address. The claim outlives the account (on delete set
--    null), so deleting and recreating an account does not reset the trial.
--    Only a SHA-256 digest of the normalised address is kept, never the address.
-- -------------------------------------------------------------
create table if not exists public.trial_claims (
  email_hash text primary key check (email_hash ~ '^[0-9a-f]{64}$'),
  user_id uuid unique references public.profiles(user_id) on delete set null,
  claimed_at timestamptz not null default now()
);

alter table public.trial_claims enable row level security;
revoke all on table public.trial_claims from anon, authenticated;

-- -------------------------------------------------------------
-- 5. Address normalisation: lower case; any "+suffix" is removed (an alias of
--    the same mailbox at Gmail, Outlook, iCloud, Proton, Fastmail...); for
--    Gmail, dots too, and googlemail.com is the same mailbox.
--    Returns null when the value is not a single local@domain address.
-- -------------------------------------------------------------
create or replace function public.normalize_email(p_email text)
returns text
language plpgsql
immutable
strict
set search_path = ''
as $$
declare
  v_email text := lower(btrim(p_email));
  v_local text;
  v_domain text;
begin
  if v_email !~ '^[^@[:space:]]+@[^@[:space:]]+$' then
    return null;
  end if;
  v_local := split_part(split_part(v_email, '@', 1), '+', 1);
  v_domain := split_part(v_email, '@', 2);
  if v_domain in ('gmail.com', 'googlemail.com') then
    v_local := replace(v_local, '.', '');
    v_domain := 'gmail.com';
  end if;
  if v_local = '' then
    return null;
  end if;
  return v_local || '@' || v_domain;
end;
$$;

revoke all on function public.normalize_email(text) from public, anon, authenticated;

-- -------------------------------------------------------------
-- 6. Grant the trial once, if the account is eligible. Idempotent: the auth
--    triggers, the backfill below and the API's admission retry may all call
--    it. Returns what happened, for logs and tests.
-- -------------------------------------------------------------
create or replace function public.grant_trial(p_user_id uuid)
returns text
language plpgsql
set search_path = ''
as $$
declare
  v_email text;
  v_granted_at timestamptz;
  v_confirmed_at timestamptz;
  v_credits integer;
  v_email_key text;
  v_email_hash text;
  v_domain text;
  v_claimed_by uuid;
begin
  -- Same wallet lock as every credit writer (worker reservations, API admissions).
  -- The address its owner confirmed (auth), not the profile copy, which can lag
  -- behind an address change.
  select coalesce(u.email, p.email), p.trial_granted_at, u.email_confirmed_at
    into v_email, v_granted_at, v_confirmed_at
    from public.profiles p
    join auth.users u on u.id = p.user_id
   where p.user_id = p_user_id
     for update of p;
  if not found then
    return 'no_profile';
  end if;
  if v_granted_at is not null then
    return 'already_granted';
  end if;
  -- An address only reserves a trial once its owner proved they read it.
  if v_confirmed_at is null then
    return 'email_not_confirmed';
  end if;

  select d.credits_per_period into v_credits
    from public.plan_definitions d
   where d.code = 'trial' and d.is_active;
  if not found then
    return 'trial_disabled';
  end if;

  if exists (
    select 1 from public.subscriptions s
     where s.user_id = p_user_id
       and s.status not in ('incomplete', 'incomplete_expired')
  ) then
    return 'paid_customer';
  end if;

  v_email_key := public.normalize_email(v_email);
  if v_email_key is null then
    return 'invalid_email';
  end if;
  v_domain := split_part(v_email_key, '@', 2);
  if v_domain ~ '\.(test|example|invalid|localhost)$'
     or exists (select 1 from public.trial_blocked_domains b where b.domain = v_domain) then
    return 'blocked_domain';
  end if;

  v_email_hash := encode(sha256(convert_to(v_email_key, 'UTF8')), 'hex');
  insert into public.trial_claims (email_hash, user_id)
  values (v_email_hash, p_user_id)
  on conflict do nothing;
  if not found then
    select c.user_id into v_claimed_by
      from public.trial_claims c
     where c.email_hash = v_email_hash;
    if v_claimed_by is distinct from p_user_id then
      return 'email_already_used';
    end if;
  end if;

  insert into public.credit_ledger (user_id, delta, reason, note)
  values (p_user_id, v_credits, 'trial_grant', 'Free trial: one video');
  update public.profiles set trial_granted_at = now() where user_id = p_user_id;
  return 'granted';
end;
$$;

revoke all on function public.grant_trial(uuid) from public, anon, authenticated;

-- -------------------------------------------------------------
-- 7. Signup creates the profile (as in 0001) and, when the address is already
--    confirmed (OAuth), grants the trial; a magic-link account gets it when its
--    owner clicks the link (trigger below). A failing grant never blocks auth:
--    it is rolled back to its savepoint and logged as a WARNING, and the API
--    grants it again when the account first starts a video.
-- -------------------------------------------------------------
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.profiles (user_id, email)
  values (new.id, new.email)
  on conflict (user_id) do nothing;

  begin
    perform public.grant_trial(new.id);
  exception when others then
    raise warning 'free trial grant failed for user %: % (SQLSTATE %)',
      new.id, sqlerrm, sqlstate;
  end;

  return new;
end;
$$;

create or replace function public.handle_user_email_confirmed()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  begin
    perform public.grant_trial(new.id);
  exception when others then
    raise warning 'free trial grant failed for user %: % (SQLSTATE %)',
      new.id, sqlerrm, sqlstate;
  end;
  return new;
end;
$$;

revoke all on function public.handle_user_email_confirmed() from public, anon, authenticated;

drop trigger if exists on_auth_user_email_confirmed on auth.users;
create trigger on_auth_user_email_confirmed
  after update of email_confirmed_at on auth.users
  for each row
  when (old.email_confirmed_at is null and new.email_confirmed_at is not null)
  execute function public.handle_user_email_confirmed();

-- -------------------------------------------------------------
-- 8. Who is on the trial, with its limits. security_invoker: a signed-in
--    client sees its own row only, through the RLS of the underlying tables.
--    The free video is used once a job did not fail. A failed attempt gives it
--    back. Failures caused by the video itself (wrong link, over the limit,
--    unreadable, nobody speaking, nothing worth clipping) count: three end the
--    trial. Failures on our side (queue down, worker restart, internal error)
--    do not; ten attempts in all is the outer bound.
-- -------------------------------------------------------------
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

revoke all on table public.trial_entitlements from anon, authenticated;
grant select on table public.trial_entitlements to authenticated;

-- -------------------------------------------------------------
-- 9. An earlier design that was never merged (branch
--    worktree-free-trial-paywall) stored the trial as a 'trialing'
--    subscription without a Stripe id. If it ever reached this database, turn
--    those rows into the entitlement above: left alone they would block
--    checkout and read as a paid plan. No row matches anywhere else.
-- -------------------------------------------------------------
update public.profiles p
   set trial_granted_at = coalesce(p.trial_granted_at, s.created_at)
  from public.subscriptions s
 where s.user_id = p.user_id
   and s.plan_code = 'trial'
   and s.stripe_subscription_id is null;

insert into public.trial_claims (email_hash, user_id)
select distinct on (public.normalize_email(p.email))
       encode(sha256(convert_to(public.normalize_email(p.email), 'UTF8')), 'hex'),
       p.user_id
  from public.profiles p
  join public.subscriptions s on s.user_id = p.user_id
 where s.plan_code = 'trial'
   and s.stripe_subscription_id is null
   and public.normalize_email(p.email) is not null
 order by public.normalize_email(p.email), p.created_at
on conflict do nothing;

delete from public.subscriptions
 where plan_code = 'trial'
   and stripe_subscription_id is null;

-- -------------------------------------------------------------
-- 10. Catch-up: confirmed accounts that signed up before this migration and
--     never paid get the trial now. Oldest account first, so it keeps a shared
--     address.
-- -------------------------------------------------------------
do $$
declare
  r record;
  v_granted integer := 0;
  v_skipped integer := 0;
begin
  for r in
    select user_id from public.profiles
     where trial_granted_at is null
     order by created_at, user_id
  loop
    if public.grant_trial(r.user_id) = 'granted' then
      v_granted := v_granted + 1;
    else
      v_skipped := v_skipped + 1;
    end if;
  end loop;
  raise notice 'free trial catch-up: % granted, % not eligible', v_granted, v_skipped;
end;
$$;
