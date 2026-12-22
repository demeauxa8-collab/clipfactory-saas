"use client";

import * as React from "react";
import type { AgencyData } from "./todo";
import type { ReasonCode } from "./reasons";
import type { Angle, Form, Lesson } from "./sheet";
import type { Channel, SourcePreview } from "./types";

/**
 * The seam between the agency screens and what feeds them. The lab fills it
 * with invented data; wired to the API, only the provider changes.
 */
export type Agency = AgencyData & {
  name: string;
  email: string;
  plan: string;
  credits: number;
  status: "loading" | "ready" | "failed";
  /** Where the screens live: /app once wired, /lab/agency in the lab. */
  base: string;
  reload: () => void;
  keep: (clipId: string) => void;
  /** With the reason when one was given: POST /clips/{id}/status keeps it in clip_status_events. */
  discard: (clipId: string, reason?: ReasonCode) => void;
  /** Back to "à trier": undo of the two above. */
  reset: (clipId: string) => void;
  /** Gives the address of the review link for these clips, and creates it the first time. */
  share: (campaignId: string, clipIds: string[]) => string;
  /** The message is gone: from now on the clips are with the client. Gives back the way to take it back. */
  confirm: (campaignId: string) => () => void;
  linkOf: (campaignId: string) => string | null;
  nudged: (campaignId: string) => () => void;
  markFetched: (clipIds: string[]) => void;
  /** The corrected clips went back to the client: approved, then delivered, in one go. */
  settle: (clipIds: string[]) => void;
  /** The client does not want this one: it leaves their page. */
  withdraw: (clipId: string) => void;
  /** Undo of the two above. */
  unsettle: (clipIds: string[]) => void;
  /** Puts these clips in one file and saves it. */
  save: (clipIds: string[]) => Promise<void>;
  deliver: (campaignId: string) => void;
  undeliver: (campaignId: string, clipIds: string[]) => void;
  launch: (input: { campaignId: string | null; client: string; brief: string; sources: SourcePreview[] }) => string;
  /** When clips from so many minutes of video would be ready, from the last ones. Null when nobody knows. */
  readyAt: (minutes: number) => string | null;
  unblock: (videoId: string) => void;
  asked: (videoId: string) => void;
  read: (url: string) => Promise<SourcePreview | "invalid" | "private">;
  /** What the client says about a clip. Null takes it back, when it did not go through. */
  answer: (clipId: string, answer: { yes: true } | { yes: false; text: string } | null) => void;
  channel: Channel | null;
  setChannel: (channel: Channel) => void;
  /** The campaign file of the second brain, as the agency may read it. Null before the first one. */
  fileOf: (campaignId: string) => { angles: Angle[]; forms: Form[]; lessons: Lesson[] } | null;
};

const AgencyContext = React.createContext<Agency | null>(null);
export const AgencyProvider = AgencyContext.Provider;

export function useAgency(): Agency {
  const agency = React.useContext(AgencyContext);
  if (!agency) throw new Error("useAgency needs an AgencyProvider");
  return agency;
}
