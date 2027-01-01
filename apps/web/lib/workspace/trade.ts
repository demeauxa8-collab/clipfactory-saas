// What a person says they do. It orders what the app shows them, and takes nothing away.

/** In the order they are offered. */
export const TRADES = ["creator", "agency", "clipper"] as const;
export type Trade = (typeof TRADES)[number];

export function isTrade(value: unknown): value is Trade {
  return TRADES.includes(value as Trade);
}

const NAME_MAX = 80;

/** What a launch files the video under, when it is not a campaign that exists. */
export type NewCampaign = { name: string };

/** A pasted brief has no name: its first line is what its owner will recognise. When it was pasted in one
 *  piece, the first sentence. */
export function campaignOfBrief(brief: string): NewCampaign {
  const line = brief.trim().split("\n")[0]!.replace(/\s+/g, " ").trim();
  if (line.length <= NAME_MAX) return { name: line };
  const sentence = line.match(/^.{8,}?(?=[.!?] )/)?.[0];
  if (sentence && sentence.length <= NAME_MAX) return { name: sentence };
  const cut = `${line.slice(0, line.lastIndexOf(" ", NAME_MAX - 1) || NAME_MAX - 1)}…`;
  return { name: cut.slice(0, NAME_MAX) };
}

/**
 * What an agency wrote as a brief goes with the client it was written for: under the name of another one, that one
 * keeps its own. Written before any name, it is for whoever is named next. Null: nothing was written for this one.
 */
export function briefForClient(
  written: { text: string; campaign: string; client: string } | null,
  campaign: string,
): string | null {
  if (!written) return null;
  return written.campaign === campaign || (!written.campaign && !written.client.trim()) ? written.text : null;
}

/**
 * The campaign the next video goes to until its owner picks one: for a clipper, the one of their last video. Left
 * without it, the clips are not held against any brief. `pasted`: what the brief field was changed to; under another
 * first line it is the brief of another campaign, and this one keeps its own.
 */
export function campaignToGoOnWith(
  trade: Trade | null,
  campaigns: Array<{ id: string; brief: string | null }>,
  last: string | null | undefined,
  pasted: string | null,
): string {
  const same = trade === "clipper" ? campaigns.find(({ id }) => id === last) : undefined;
  if (!same) return "";
  const replaced = pasted !== null && same.brief && campaignOfBrief(pasted).name !== campaignOfBrief(same.brief).name;
  return replaced ? "" : same.id;
}
