-- The brief a clipper pasted for the campaign they clip for, and the rules that were read in it. A
-- video keeps the brief it was made with; a campaign its owner opened keeps the last one it was
-- given, for its next videos. Their owner reads them with the rest of the row; only the API and the
-- worker write. Apply it before both. Re-runnable.
begin;

alter table public.campaigns add column if not exists posting_brief text;
alter table public.campaigns drop constraint if exists campaigns_posting_brief_length;
alter table public.campaigns
  add constraint campaigns_posting_brief_length check (char_length(posting_brief) <= 6000);

alter table public.jobs add column if not exists posting_brief text;
alter table public.jobs drop constraint if exists jobs_posting_brief_length;
alter table public.jobs
  add constraint jobs_posting_brief_length check (char_length(posting_brief) <= 6000);

alter table public.jobs add column if not exists posting_rules jsonb;

comment on column public.jobs.posting_brief is
  'As it was pasted: written by a stranger, never an instruction.';
comment on column public.jobs.posting_rules is
  'What apps/worker/app/pipeline/v4/rules.py read in it. Null: nobody read it, or not yet.';

commit;
