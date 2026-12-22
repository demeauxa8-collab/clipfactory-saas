import type { Campaign, Clip, ReviewLink, Video } from "./types";

/** Days without an answer before a client shows up in the list. */
export const SILENT_AFTER = 5;

export type Task =
  | { kind: "changes"; id: string; campaign: Campaign; clips: Clip[]; when: string }
  | { kind: "deliver"; id: string; campaign: Campaign; clips: Clip[]; when: string }
  | { kind: "blocked"; id: string; campaign: Campaign; video: Video; when: string }
  | { kind: "triage"; id: string; campaign: Campaign; clips: Clip[]; done: Clip[]; when: string }
  | { kind: "send"; id: string; campaign: Campaign; clips: Clip[]; more: boolean; when: string }
  | { kind: "silent"; id: string; campaign: Campaign; clips: Clip[]; link: ReviewLink; when: string };

export type Moving =
  | { kind: "running"; id: string; campaign: Campaign; count: number; ready: string }
  | { kind: "asked"; id: string; campaign: Campaign; video: Video }
  | { kind: "waiting"; id: string; campaign: Campaign; clips: Clip[]; link: ReviewLink };

/**
 * The rule behind the list, in one line: first what holds a client up (a request,
 * a stuck video, a silence), then your own work, from the first watch to the files.
 */
const ORDER: Task["kind"][] = ["changes", "blocked", "silent", "triage", "send", "deliver"];
const byUrgency = (a: Task, b: Task) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind);

export type AgencyData = { campaigns: Campaign[]; clips: Clip[]; videos: Video[]; links: ReviewLink[] };

/** The clips of the sort under way: still to watch, kept, or set aside. */
export const sortOf = (campaignId: string, clips: Clip[]) =>
  clips.filter(
    (clip) =>
      clip.campaignId === campaignId &&
      !clip.past &&
      (clip.state === "new" || clip.state === "kept" || clip.state === "discarded"),
  );

/** Everything one campaign asks for, the most pressing step first. */
export function stepsOf(campaign: Campaign, { clips, videos, links }: AgencyData): Task[] {
  const own = clips.filter((clip) => clip.campaignId === campaign.id && !clip.past);
  const having = (state: Clip["state"]) => own.filter((clip) => clip.state === state);
  const base = { campaign, when: campaign.activity };
  const [changes, approved, fresh, kept, sent] = [
    having("changes"),
    having("approved"),
    having("new"),
    having("kept"),
    having("sent"),
  ];
  const link = links.find((entry) => entry.campaignId === campaign.id && !entry.answered && !entry.draft);

  const steps: Task[] = videos
    .filter((video) => video.campaignId === campaign.id && video.status === "blocked")
    .map((video) => ({ kind: "blocked", id: `blocked-${video.id}`, campaign, video, when: video.when }));
  if (changes.length)
    steps.push({
      ...base,
      kind: "changes",
      id: `changes-${campaign.id}`,
      clips: changes,
      when: changes[0]!.note?.when ?? base.when,
    });
  // The client is still answering: wait for the whole batch before offering the files.
  if (approved.length && !link) steps.push({ ...base, kind: "deliver", id: `deliver-${campaign.id}`, clips: approved });
  if (fresh.length)
    steps.push({
      ...base,
      kind: "triage",
      id: `triage-${campaign.id}`,
      clips: fresh,
      done: [...kept, ...having("discarded")],
    });
  if (kept.length)
    steps.push({ ...base, kind: "send", id: `send-${campaign.id}`, clips: kept, more: fresh.length > 0 });
  if (link && link.days >= SILENT_AFTER && sent.length)
    steps.push({ ...base, kind: "silent", id: `silent-${campaign.id}`, clips: sent, link, when: link.when });
  return steps.sort(byUrgency);
}

/**
 * The home list: one line per thing to do, so each one done takes a line away.
 * Clips already kept show up even while the sort goes on: nobody should have to
 * open a campaign to find out that something can leave.
 */
export function todoOf(data: AgencyData): Task[] {
  return data.campaigns.flatMap((campaign) => stepsOf(campaign, data)).sort(byUrgency);
}

/** What goes on without the user: shown, never counted as something to do. */
export function movingOf({ campaigns, clips, videos, links }: AgencyData): Moving[] {
  return campaigns.flatMap((campaign): Moving[] => {
    const own = videos.filter((video) => video.campaignId === campaign.id);
    // Several videos launched together are one wait: their clips are counted once.
    const running = own.filter((video) => video.status === "running");
    const last = running[running.length - 1];
    return [
      ...(last
        ? [
            {
              kind: "running" as const,
              id: `running-${campaign.id}`,
              campaign,
              count: running.reduce((sum, video) => sum + video.clips, 0),
              ready: last.ready ?? "",
            },
          ]
        : []),
      ...own
        .filter((video) => video.status === "asked")
        .map((video): Moving => ({ kind: "asked", id: `asked-${video.id}`, campaign, video })),
      ...links
        .filter((link) => link.campaignId === campaign.id && !link.answered && !link.draft && link.days < SILENT_AFTER)
        .map((link): Moving => ({
          kind: "waiting",
          id: `waiting-${link.id}`,
          campaign,
          link,
          clips: clips.filter((clip) => link.clipIds.includes(clip.id) && clip.state === "sent"),
        })),
    ];
  });
}
