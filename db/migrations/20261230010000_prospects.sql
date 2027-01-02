-- Winning a client. An account gives the profile of somebody it wants to work for and one of their
-- videos: a clip is made, then a message is written that says what happens in it. Nothing leaves
-- from here: the account copies, sends, and says what came of it.
--
-- The API alone writes the first two tables, the worker writes the messages. A browser reads the
-- rows of its owner. A person asked to be left alone goes with what was written to them: the API
-- empties those messages first, and only their date and their cost stay, tied to nobody, for the
-- limit of the day. A deleted account takes everything along. To be applied before the API and the worker. Re-runnable.
begin;

create table if not exists public.prospect_senders (
  user_id    uuid primary key references public.profiles(user_id) on delete cascade,
  name       text not null,
  does       text not null default '',
  offers     text not null default '',
  updated_at timestamptz not null default now(),
  constraint prospect_senders_name_length check (char_length(name) between 1 and 60),
  constraint prospect_senders_does_length check (char_length(does) <= 200),
  constraint prospect_senders_offers_length check (char_length(offers) <= 400)
);

create table if not exists public.prospects (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null references public.profiles(user_id) on delete cascade,
  job_id      uuid references public.jobs(id) on delete set null,
  clip_id     uuid references public.clips(id) on delete set null, -- null: the first of the video
  profile     text not null,                       -- the address of their profile, or an e-mail
  profile_key text not null,                       -- the same person twice is one row
  name        text not null default '',            -- as it is written to them
  close       boolean not null default true,       -- in French: "tu", else "vous"
  alone       boolean not null default false,      -- nobody else speaks in the video
  true_thing  text not null default '',            -- one true thing the sender may say to them
  network     text not null,                       -- where they are written to
  address     text not null default '',            -- their e-mail, when the profile is a channel
  state       text not null default 'open',
  sent_at     timestamptz,                         -- the last message that left
  sent_count  smallint not null default 0,
  remind_on   date,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  constraint prospects_profile_length check (char_length(profile) between 3 and 300),
  constraint prospects_key_length check (char_length(profile_key) between 3 and 200),
  constraint prospects_name_length check (char_length(name) <= 60),
  constraint prospects_true_length check (char_length(true_thing) <= 240),
  constraint prospects_address_length check (char_length(address) <= 200),
  constraint prospects_network_known check
    (network in ('instagram', 'tiktok', 'linkedin', 'discord', 'x', 'email', 'other')),
  constraint prospects_state_known check (state in ('open', 'sent', 'yes', 'no')),
  constraint prospects_once unique (user_id, profile_key)
);
create index if not exists prospects_user_idx on public.prospects (user_id, updated_at desc);
create index if not exists prospects_job_idx on public.prospects (job_id) where job_id is not null;
create index if not exists prospects_clip_idx
  on public.prospects (clip_id) where clip_id is not null;

create table if not exists public.prospect_letters (
  id          uuid primary key default gen_random_uuid(),
  prospect_id uuid references public.prospects(id) on delete set null, -- null: emptied
  user_id     uuid not null references public.profiles(user_id) on delete cascade,
  kind        text not null default 'first',       -- first, clip (they said yes), again, reply
  network     text not null,
  wish        text not null default '',            -- what the sender asked to change
  answer      text not null default '',            -- what they said before it, pasted here
  status      text not null default 'waiting',
  letters     jsonb not null default '[]'::jsonb,  -- [{"text", "subject", "edited", "sent"}],
                                                   -- the best one first
  clip_id     uuid references public.clips(id) on delete set null, -- what it speaks of,
  version     smallint,                            -- and which version goes with it, from 1
  tries       smallint not null default 0,
  claimed_at  timestamptz,
  cost_usd    numeric(10, 6) not null default 0,
  asked_at    timestamptz not null default now(),
  written_at  timestamptz,
  sent_at     timestamptz,                         -- when the account said that it left
  constraint prospect_letters_kind_known check
    (kind in ('first', 'clip', 'again', 'reply')),
  constraint prospect_letters_network_known check
    (network in ('instagram', 'tiktok', 'linkedin', 'discord', 'x', 'email', 'other')),
  constraint prospect_letters_status_known check
    (status in ('waiting', 'writing', 'ready', 'failed')),
  constraint prospect_letters_wish_length check (char_length(wish) <= 300),
  constraint prospect_letters_answer_length check (char_length(answer) <= 800),
  constraint prospect_letters_bounded check
    (jsonb_typeof(letters) = 'array' and octet_length(letters::text) <= 20000)
);
create index if not exists prospect_letters_of_idx
  on public.prospect_letters (prospect_id, asked_at desc);
create index if not exists prospect_letters_user_idx
  on public.prospect_letters (user_id, asked_at desc);
create index if not exists prospect_letters_clip_idx
  on public.prospect_letters (clip_id) where clip_id is not null;
create index if not exists prospect_letters_to_write_idx
  on public.prospect_letters (asked_at) where status in ('waiting', 'writing');

alter table public.prospect_senders enable row level security;
alter table public.prospects enable row level security;
alter table public.prospect_letters enable row level security;
revoke all on table public.prospect_senders, public.prospects, public.prospect_letters
  from anon, authenticated;
grant select on table public.prospect_senders, public.prospects, public.prospect_letters
  to authenticated;

drop policy if exists "prospect_senders_select_own" on public.prospect_senders;
create policy "prospect_senders_select_own" on public.prospect_senders
  for select to authenticated using ((select auth.uid()) = user_id);
drop policy if exists "prospects_select_own" on public.prospects;
create policy "prospects_select_own" on public.prospects
  for select to authenticated using ((select auth.uid()) = user_id);
drop policy if exists "prospect_letters_select_own" on public.prospect_letters;
create policy "prospect_letters_select_own" on public.prospect_letters
  for select to authenticated using ((select auth.uid()) = user_id);

comment on table public.prospects is
  'People who never signed up here: a name and a public address, seen by the account alone.';

commit;
