import { cache } from "react";
import {
  readClip,
  readClipDetail,
  type ClipDetail,
  type ClipRow,
  type StoredClip,
  type Vote,
} from "@/lib/workspace/clip";
import { readDossier, type Dossier } from "@/lib/workspace/dossier";
import { createSupabaseServerClient } from "@/lib/supabase/server";

// Server reads of the signed-in app, under the caller's RLS. A failed read
// throws: app/app/error.tsx says so and offers a retry. An outage must never
// look like an empty account or a missing page.

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const CLIPS_PER_PAGE = 50;
const LIST_MAX = 1000; // PostgREST's own cap

type Result<T> = { data: T | null; error: { message: string } | null };

function read<T>(result: Result<unknown>): T {
  if (result.error) throw new Error(`workspace_read_failed: ${result.error.message}`);
  return result.data as T;
}

export type Campaign = {
  id: string;
  name: string;
  audience: string;
  niche: string;
  tone: string;
  goal: string;
  avoid_topics: string[] | null;
  example_hooks: string[] | null;
  created_at: string;
  /** "video": made for the only video it holds, by the link that was pasted. */
  origin: CampaignOrigin;
};

export type CampaignOrigin = "owner" | "video";

export type Video = {
  id: string;
  campaign_id: string | null;
  source_url: string;
  /** What the site it comes from says; null until the video was read. */
  source_title: string | null;
  source_channel: string | null;
  status: string;
  current_step: string | null;
  target_clip_count: number;
  duration_seconds: number | null;
  credits_charged: number | null;
  error_code: string | null;
  error_message: string | null;
  queued_at: string;
  series_id: string | null;
  series_position: number | null;
  clips: Array<{ count: number }> | null;
};

export type NumberedVideo = Video & {
  /** Order in which the campaign received its videos, from 1. */
  number: number;
};

export type CampaignSummary = {
  id: string;
  name: string;
  goal: string;
  created_at: string;
  jobs: Array<Pick<Video, "id" | "status" | "queued_at" | "clips">> | null;
};

const VIDEO_COLUMNS =
  "id, campaign_id, source_url, source_title, source_channel, status, current_step, target_clip_count, duration_seconds, credits_charged, error_code, error_message, queued_at, series_id, series_position, clips(count)";
const CLIP_COLUMNS =
  "id, job_id, idx, title, hook_text, start_seconds, end_seconds, duration_seconds, rendered_duration_seconds, segments, chosen_version";
const CLIP_ORDER = [
  ["jobs(queued_at)", false],
  ["jobs(series_position)", true],
  ["job_id", true],
  ["idx", true],
] as const;

export const listCampaigns = cache(async (): Promise<CampaignSummary[]> => {
  const supabase = await createSupabaseServerClient();
  return read(
    await supabase
      .from("campaigns")
      .select("id, name, goal, created_at, jobs(id, status, queued_at, clips(count))")
      .order("created_at", { ascending: false })
      .limit(200),
  );
});

export const getCampaign = cache(async (id: string): Promise<Campaign | null> => {
  if (!UUID.test(id)) return null;
  const supabase = await createSupabaseServerClient();
  return read(
    await supabase
      .from("campaigns")
      .select("id, name, audience, niche, tone, goal, avoid_topics, example_hooks, created_at, origin")
      .eq("id", id)
      .maybeSingle(),
  );
});

/** Every video of a campaign, most recent first, numbered in order of arrival. */
export const listVideos = cache(async (campaignId: string): Promise<NumberedVideo[]> => {
  const supabase = await createSupabaseServerClient();
  const videos = read<Video[]>(
    await supabase
      .from("jobs")
      .select(VIDEO_COLUMNS)
      .eq("campaign_id", campaignId)
      .order("queued_at", { ascending: false })
      // Videos of a series arrive together: the last one first, like the rest.
      .order("series_position", { ascending: false, nullsFirst: false })
      .limit(LIST_MAX),
  );
  return videos.map((video, index) => ({ ...video, number: videos.length - index }));
});

export async function getVideo(id: string): Promise<(Video & { dossier: Dossier | null }) | null> {
  if (!UUID.test(id)) return null;
  const supabase = await createSupabaseServerClient();
  const video = read<(Video & { dossier: unknown; dossier_by_owner: unknown }) | null>(
    await supabase
      .from("jobs")
      .select(`${VIDEO_COLUMNS}, dossier, dossier_by_owner`)
      .eq("id", id)
      .maybeSingle(),
  );
  if (!video) return null;
  const { dossier, dossier_by_owner, ...row } = video;
  return { ...row, dossier: readDossier(dossier, dossier_by_owner) };
}

export async function getSeries(
  id: string,
): Promise<{ id: string; campaign_id: string; created_at: string } | null> {
  if (!UUID.test(id)) return null;
  const supabase = await createSupabaseServerClient();
  return read(
    await supabase
      .from("clip_series")
      .select("id, campaign_id, created_at")
      .eq("id", id)
      .maybeSingle(),
  );
}

export type ClipScope =
  | { campaignId: string; vote?: Vote }
  | { jobIds: string[]; vote?: Vote };

function clipQuery(
  supabase: Awaited<ReturnType<typeof createSupabaseServerClient>>,
  scope: ClipScope,
  columns: string,
  options?: { count: "exact"; head?: boolean },
) {
  const feedback = scope.vote ? "campaign_feedback!inner(kind, note)" : "campaign_feedback(kind, note)";
  let query = supabase
    .from("clips")
    .select(`${columns}, ${feedback}, jobs!inner(campaign_id)`, options);
  query =
    "campaignId" in scope
      ? query.eq("jobs.campaign_id", scope.campaignId)
      : query.in("job_id", scope.jobIds);
  if (scope.vote) query = query.eq("campaign_feedback.kind", scope.vote);
  for (const [column, ascending] of CLIP_ORDER) query = query.order(column, { ascending });
  return query;
}

export async function listClips(
  scope: ClipScope,
  page = 1,
): Promise<{ clips: ClipRow[]; total: number }> {
  if ("jobIds" in scope && scope.jobIds.length === 0) return { clips: [], total: 0 };
  const supabase = await createSupabaseServerClient();
  const from = (page - 1) * CLIPS_PER_PAGE;
  const columns = `${CLIP_COLUMNS}, second_version:versions->1->start_seconds`;
  const result = await clipQuery(supabase, scope, columns, { count: "exact" }).range(
    from,
    from + CLIPS_PER_PAGE - 1,
  );
  // 416: the page is past the end (clips filtered away since the link was made).
  if (result.status === 416) return { clips: [], total: 0 };
  return { clips: read<ClipRow[]>(result).map(readClip), total: result.count ?? 0 };
}

/** The same order as the table, light enough to walk a whole campaign. */
export async function listClipIds(
  scope: ClipScope,
): Promise<Array<{ id: string; job_id: string; idx: number; title: string | null }>> {
  const supabase = await createSupabaseServerClient();
  return read(await clipQuery(supabase, scope, "id, job_id, idx, title").limit(LIST_MAX));
}

export async function countVotes(campaignId: string): Promise<Record<Vote, number>> {
  const supabase = await createSupabaseServerClient();
  const count = async (kind: Vote) => {
    const result = await supabase
      .from("campaign_feedback")
      .select("id", { count: "exact", head: true })
      .eq("campaign_id", campaignId)
      .eq("kind", kind);
    read(result);
    return result.count ?? 0;
  };
  const [good, bad] = await Promise.all([count("good"), count("bad")]);
  return { good, bad };
}

export async function getClip(id: string): Promise<ClipDetail | null> {
  if (!UUID.test(id)) return null;
  const supabase = await createSupabaseServerClient();
  const clip = read<StoredClip | null>(
    await supabase
      .from("clips")
      .select(`${CLIP_COLUMNS}, versions, rationale, transcript_excerpt, campaign_feedback(kind, note)`)
      .eq("id", id)
      .maybeSingle(),
  );
  return clip && readClipDetail(clip);
}

export function clipCount(video: Pick<Video, "clips">): number {
  return video.clips?.[0]?.count ?? 0;
}
