import { notFound } from "next/navigation";
import { ClipBench } from "@/components/workspace/clip-bench";
import { getI18n } from "@/lib/i18n/server";
import { requireAccount } from "@/lib/workspace/account";
import type { Vote } from "@/lib/workspace/clip";
import { shortSource } from "@/lib/workspace/video";
import {
  CLIPS_PER_PAGE,
  getCampaign,
  getClip,
  getVideo,
  listClipIds,
  listClips,
  listWords,
} from "@/lib/workspace/queries";

type Props = { params: Promise<{ id: string }>; searchParams: Promise<{ verdict?: string }> };

export async function generateMetadata({ params }: Props) {
  const { id } = await params;
  const [{ t }, clip] = await Promise.all([getI18n(), getClip(id).catch(() => null)]);
  return { title: clip?.title ?? t("clip.fallbackTitle", { index: (clip?.idx ?? 0) + 1 }) };
}

/** One clip on the bench. Its address is its own: it survives a deleted campaign. */
export default async function ClipPage({ params, searchParams }: Props) {
  const [{ id }, { verdict }] = await Promise.all([params, searchParams]);
  const vote: Vote | undefined = verdict === "good" || verdict === "bad" ? verdict : undefined;
  const [{ t }, account, clip] = await Promise.all([getI18n(), requireAccount(), getClip(id)]);
  if (!clip) notFound();
  const video = await getVideo(clip.job_id);
  if (!video) notFound();

  const campaignId = video.campaign_id;
  const scope = campaignId ? { campaignId, vote } : { jobIds: [video.id], vote };
  const [campaign, siblings, filtered, words] = await Promise.all([
    campaignId ? getCampaign(campaignId) : null,
    listClips({ jobIds: [video.id] }),
    listClipIds(scope),
    account.corrections ? listWords(video.id) : null,
  ]);

  // Changing the verdict can take the clip out of the list it was opened from.
  let list = filtered;
  let query = vote ? `?verdict=${vote}` : "";
  if (vote && !filtered.some((entry) => entry.id === id)) {
    list = await listClipIds({ ...scope, vote: undefined });
    query = "";
  }
  const index = list.findIndex((entry) => entry.id === id);
  const page = Math.floor(Math.max(0, index) / CLIPS_PER_PAGE) + 1;
  const back = new URLSearchParams(query);
  if (page > 1) back.set("page", String(page));
  const search = back.size ? `?${back}` : "";
  const href = (entry: { id: string } | undefined) => (entry ? `/app/clips/${entry.id}${query}` : null);

  const group = campaign?.origin === "owner" ? campaign : null;
  return (
    <ClipBench
      key={clip.id}
      clip={clip}
      title={clip.title || t("clip.fallbackTitle", { index: clip.idx + 1 })}
      video={{
        name: video.source_title ?? shortSource(video.source_url),
        url: video.source_url,
        duration: Number(video.duration_seconds) || null,
      }}
      clips={siblings.clips}
      campaign={group && { id: group.id, name: group.name }}
      briefUnread={Boolean(video.posting_brief) && video.posting_rules === null}
      nav={{
        back: group ? `/app/campaigns/${group.id}${search}` : `/app/jobs/${video.id}`,
        previous: href(list[index - 1]),
        next: href(list[index + 1]),
        position: index + 1,
        total: list.length,
      }}
      locked={account.downloadsLocked}
      plan={account.starter}
      words={words}
    />
  );
}
