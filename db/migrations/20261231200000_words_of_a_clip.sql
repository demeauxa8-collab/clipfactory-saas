-- The words a clip writes on its pictures, for its owner to put one right, and what they asked for.
-- One row per version of a clip, written when the clip is delivered to an account that may correct
-- (CORRECTIONS_FOR). The API writes in "asked" what words become, by their number in "words"; the
-- worker makes the film again from its rushes and copies "asked" to "made". The two differ while a
-- correction is on its way. A clip made before this has no row and cannot be corrected: the video
-- it comes from is gone. Apply before the API and the worker are given CORRECTIONS_FOR.
-- Re-runnable.
begin;

create table if not exists public.clip_words (
  clip_id uuid not null references public.clips(id) on delete cascade,
  version int not null check (version > 0),
  user_id uuid not null references auth.users(id) on delete cascade,
  job_id uuid not null references public.jobs(id) on delete cascade,
  words jsonb not null check (jsonb_typeof(words) = 'array'),          -- [{kind, at, text}]
  asked jsonb not null default '{}' check (jsonb_typeof(asked) = 'object'),
  made jsonb not null default '{}' check (jsonb_typeof(made) = 'object'),
  corrections int not null default 0,   -- times its owner asked
  renders int not null default 0,       -- times the film was made again
  asked_at timestamptz,
  failed_at timestamptz,                -- the last correction could not be made: "asked" went back
  claimed_at timestamptz,
  tries int not null default 0,
  rushes_key text,                      -- null once they are deleted
  manifest_key text not null,           -- of the clip as it was delivered
  replaced text[] not null default '{}',  -- films a correction took the place of
  kept_until timestamptz not null default now() + interval '30 days',
  primary key (clip_id, version)
);

create index if not exists clip_words_by_video on public.clip_words (job_id);
create index if not exists clip_words_by_owner on public.clip_words (user_id);
create index if not exists clip_words_waiting on public.clip_words (asked_at) where asked <> made;

alter table public.clip_words enable row level security;
drop policy if exists "clip_words_select_own" on public.clip_words;
create policy "clip_words_select_own" on public.clip_words for select to authenticated
  using ((select auth.uid()) = user_id);

-- Where the files are is nobody's business but ours.
revoke all on table public.clip_words from anon, authenticated;
grant select (clip_id, version, user_id, job_id, words, asked, made, corrections, renders,
              failed_at, kept_until)
  on table public.clip_words to authenticated;

commit;
