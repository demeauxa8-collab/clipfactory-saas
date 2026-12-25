-- A clip row only exists once its file is rendered, checked and stored, and a ready
-- clip is no longer taken back when its video fails. Its owner sees it at once, not
-- when the last clip of the video is done.
drop policy if exists "clips_select_own" on public.clips;
create policy "clips_select_own" on public.clips for select
  using (auth.uid() = user_id);
