import { cache } from "react";
import { DISPLAY_TIME_ZONE } from "@/lib/i18n/format";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { createSupabaseServerClient } from "@/lib/supabase/server";
import { getClip } from "@/lib/workspace/queries";
import type { ClipDetail, ClipRow } from "@/lib/workspace/clip";
import {
  byTurn,
  dayIn,
  readLetter,
  turnOf,
  YOURS,
  type Letter,
  type Prospect,
  type Sender,
  type Standing,
} from "@/lib/workspace/prospects";

// Server reads of the people an account wants to win, under its own RLS. As for videos, a failed
// read throws: an outage must never look like an empty list.

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
/** More people than anybody writes to in a season. */
const LIST_MAX = 300;

const PROSPECT =
  "id, profile, name, close, alone, true_thing, network, address, state, clip_id, sent_at, sent_count, remind_on";
const LETTER = "id, kind, network, status, letters, answer, clip_id, version, asked_at, sent_at";

type Result = { data: unknown; error: { message: string } | null };
function read<T>(result: Result): T {
  if (result.error) throw new Error(`workspace_read_failed: ${result.error.message}`);
  return result.data as T;
}

/** The video the clip comes from, with what the page says of it while it is made. */
export type ProspectVideo = {
  id: string;
  source_url: string;
  source_title: string | null;
  source_channel: string | null;
  status: string;
  current_step: string | null;
  duration_seconds: number | null;
  error_code: string | null;
  error_message: string | null;
};
const VIDEO =
  "id, source_url, source_title, source_channel, status, current_step, duration_seconds, error_code, error_message";

type ListClip = Pick<ClipRow, "id" | "idx" | "title">;
type Clips = { clips: ListClip[] };
export type ProspectLine = Prospect & {
  jobs: (ProspectVideo & Clips) | null;
  prospect_letters: Letter[];
};
const LINE = `${PROSPECT}, jobs(${VIDEO}, clips(id, idx, title)), prospect_letters(${LETTER})`;

/** Is the clip there? null: it will not come. */
export function clipOf(video: (Pick<ProspectVideo, "status"> & { clips: unknown[] }) | null): Standing["clip"] {
  if (video && video.clips.length > 0) return true;
  return video && RUNNING_STATUSES.has(video.status) ? false : null;
}

/** The list and the menu are drawn on the server: the day is the one of our customers. */
export const today = () => dayIn(new Date(), DISPLAY_TIME_ZONE);

const oldestFirst = <T extends { asked_at: string }>(letters: T[]) =>
  [...letters].sort((a, b) => a.asked_at.localeCompare(b.asked_at));

const inOrder = (row: ProspectLine): ProspectLine => ({
  ...row,
  jobs: row.jobs && { ...row.jobs, clips: [...row.jobs.clips].sort((a, b) => a.idx - b.idx) },
  prospect_letters: oldestFirst(row.prospect_letters).map(readLetter),
});

/** Everybody this account wants to win: what waits for it first, then whoever moved last. */
export const listByTurn = cache(async () => {
  const supabase = await createSupabaseServerClient();
  const rows = read<ProspectLine[]>(
    await supabase.from("prospects").select(LINE).order("updated_at", { ascending: false }).limit(LIST_MAX),
  );
  const day = today();
  return byTurn(
    rows.map(inOrder).map((row) => ({
      ...row,
      turn: turnOf({ prospect: row, letters: row.prospect_letters, clip: clipOf(row.jobs) }, day),
    })),
  );
});

/** How many wait for the account: the menu says it on every page, so nothing heavy is read. */
export const countYours = cache(async (): Promise<number> => {
  const supabase = await createSupabaseServerClient();
  const rows = read<
    Array<
      Standing["prospect"] & {
        jobs: { status: string; clips: Array<{ id: string }> } | null;
        prospect_letters: Standing["letters"];
      }
    >
  >(
    await supabase
      .from("prospects")
      .select("state, remind_on, jobs(status, clips(id)), prospect_letters(status, asked_at, sent_at)")
      .neq("state", "no")
      .limit(LIST_MAX),
  );
  const day = today();
  return rows.filter((row) =>
    YOURS.has(turnOf({ prospect: row, letters: oldestFirst(row.prospect_letters), clip: clipOf(row.jobs) }, day)),
  ).length;
});

export type ProspectDetail = {
  prospect: Prospect;
  video: ProspectVideo | null;
  letters: Letter[];
  /** The one that goes with the messages. */
  clip: ClipDetail | null;
  /** Every clip of the same video, this one included. */
  clips: ListClip[];
};

export const getProspect = cache(async (id: string): Promise<ProspectDetail | null> => {
  if (!UUID.test(id)) return null;
  const supabase = await createSupabaseServerClient();
  const row = read<ProspectLine | null>(await supabase.from("prospects").select(LINE).eq("id", id).maybeSingle());
  if (!row) return null;
  const { jobs, prospect_letters: letters, ...prospect } = inOrder(row);
  const { clips = [], ...video } = jobs ?? {};
  const chosen = clips.find((clip) => clip.id === prospect.clip_id) ?? clips[0];
  return {
    prospect,
    video: jobs && (video as ProspectVideo),
    letters,
    clip: chosen ? await getClip(chosen.id) : null,
    clips,
  };
});

/** Who writes, as this account said it once. */
export const getSender = cache(async (): Promise<Sender | null> => {
  const supabase = await createSupabaseServerClient();
  return read<Sender | null>(
    await supabase.from("prospect_senders").select("name, does, offers").maybeSingle(),
  );
});
