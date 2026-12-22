"use client";

import * as React from "react";
import type { AgencyData } from "./todo";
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
  discard: (clipId: string) => void;
  /** Back to "à trier": undo of the two above. */
  reset: (clipId: string) => void;
  /** Creates the review link and gives its address. */
  share: (campaignId: string, clipIds: string[]) => string;
  linkOf: (campaignId: string) => string | null;
  nudged: (campaignId: string) => void;
  markFetched: (clipId: string) => void;
  /** The request is handled: approved, then delivered, in one go. */
  settle: (clipId: string) => void;
  unsettle: (clipId: string) => void;
  deliver: (campaignId: string) => void;
  undeliver: (campaignId: string, clipIds: string[]) => void;
  launch: (input: {
    campaignId: string | null;
    client: string;
    brief: string;
    sources: SourcePreview[];
    perVideo: number;
  }) => string;
  unblock: (videoId: string) => void;
  asked: (videoId: string) => void;
  read: (url: string) => Promise<SourcePreview | "invalid" | "private">;
  /** What the client says about a clip. Null takes it back, when it did not go through. */
  answer: (clipId: string, answer: { yes: true } | { yes: false; text: string } | null) => void;
  channel: Channel | null;
  setChannel: (channel: Channel) => void;
};

const AgencyContext = React.createContext<Agency | null>(null);
export const AgencyProvider = AgencyContext.Provider;

export function useAgency(): Agency {
  const agency = React.useContext(AgencyContext);
  if (!agency) throw new Error("useAgency needs an AgencyProvider");
  return agency;
}
