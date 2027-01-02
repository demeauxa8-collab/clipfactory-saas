import type { Look } from "./looks";

export type Launch = {
  urls: string[];
  clipCount: number;
  look: Look | null;
  /** Left out: the one the campaign, or this same video, had last time. Empty: none. */
  brief?: string;
  /** Left out: the API gives the video a campaign of its own. */
  campaign?: string;
};

/** What the API is asked for one video, or for several that leave together. */
export function launchRequest({ urls, clipCount, look, brief, campaign }: Launch) {
  const shared = {
    ...(campaign ? { campaign_id: campaign } : {}),
    target_clip_count: clipCount,
    look,
    ...(brief === undefined ? {} : { posting_brief: brief }),
  };
  return urls.length === 1
    ? ({ path: "/jobs", page: "jobs", json: { ...shared, source_url: urls[0] } } as const)
    : ({ path: "/series", page: "series", json: { ...shared, source_urls: urls } } as const);
}
