import type { ReasonCode } from "./reasons";
import type { EditSheet } from "./sheet";

/**
 * What the agency screens need to know. The comments give the value the agency
 * API uses today (apps/api/app/agency), so each screen can be wired without
 * inventing a status.
 */
export type ClipState =
  | "new" // new
  | "kept" // shortlisted
  | "discarded" // rejected: the review link already hides it
  | "sent" // shortlisted, inside an open review link
  | "approved" // approved, after the client said yes
  | "changes" // changes_requested, with the client's comment
  | "delivered"; // delivered: files downloaded, or corrected clip back with the client

export type Clip = {
  id: string;
  campaignId: string;
  title: string;
  hook: string;
  seconds: number;
  /** Title of the long video, and where the clip starts in it. */
  video: string;
  at: number;
  /** The long video, opened at that second. The export already writes this address. */
  source?: string;
  src: string;
  poster: string;
  state: ClipState;
  /** What the client wrote, and when. */
  note?: { text: string; when: string };
  /** The agency already downloaded it to work on the request. */
  fetched?: boolean;
  /** Set aside before the last sending: it no longer counts in the sort under way. */
  past?: boolean;
  /** Why it was set aside: a code of the closed list, read by the editor before the next video. */
  reason?: ReasonCode;
  /** What is said, as the captions write it. */
  said?: string;
  /** Length of the long video, in seconds: places the clip on its line. */
  videoSeconds?: number;
  /** Why this clip exists, written by the editor. */
  sheet?: EditSheet;
};

export type Campaign = {
  id: string;
  client: string;
  /** Null when the client has one campaign: the client's name is enough. */
  name: string | null;
  contact: { first: string; full: string };
  /** One sentence, written from the brief of the campaign. */
  brief: string;
  /** YouTube channel of the last video: recognises the client from a link. */
  channel: string;
  activity: string;
};

export type Video = {
  id: string;
  campaignId: string;
  title: string;
  clips: number;
  /** "asked": the client has been told, the video waits for them. */
  status: "running" | "blocked" | "asked";
  ready?: string;
  reason?: BlockReason;
  when: string;
};

export type BlockReason = "private" | "deleted" | "too_long";

export type ReviewLink = {
  id: string;
  campaignId: string;
  clipIds: string[];
  days: number;
  when: string;
  answered: boolean;
  /** The link works, but the agency has not said yet that its message is gone. */
  draft?: boolean;
};

export type Channel = "whatsapp" | "email" | "copy";

export type SourcePreview = {
  url: string;
  title: string;
  channel: string;
  minutes: number;
  poster: string;
};
