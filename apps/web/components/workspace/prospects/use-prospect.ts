"use client";

import * as React from "react";
import { useRefresh } from "@/components/workspace/refresh";
import { apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { dayIn, type LetterKind, type Network, type Prospect, type Sender } from "@/lib/workspace/prospects";

type Corrections = Partial<
  Pick<Prospect, "name" | "close" | "alone" | "true_thing" | "network" | "address" | "state" | "clip_id">
>;

export const introduce = (sender: Sender) => apiFetch("/prospects/sender", { method: "PUT", json: sender });

/** What the account does about somebody. One thing at a time, and nothing here writes to them. */
export function useProspect(id: string) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const [reading, startReading] = React.useTransition();
  const [sending, setSending] = React.useState(false);
  const [what, setWhat] = React.useState<string | null>(null);
  const [error, setError] = React.useState<DescribedError | null>(null);
  const at = `/prospects/${id}`;
  const busy = sending || reading;

  return {
    /** What was pressed, until the page says it too: its button waits, the others stay as they are. */
    doing: busy ? what : null,
    busy,
    error,
    async run(name: string, ...steps: Array<() => Promise<unknown>>): Promise<boolean> {
      if (busy) return false;
      setWhat(name);
      setSending(true);
      setError(null);
      try {
        for (const step of steps) await step();
        startReading(refresh);
        return true;
      } catch (caught) {
        setError(describeApiError(caught, t));
        return false;
      } finally {
        setSending(false);
      }
    },
    change: (json: Corrections) => apiFetch(at, { method: "PATCH", json }),
    write: (json: { kind: LetterKind; network: Network; wish?: string; answer?: string }) =>
      apiFetch(`${at}/letters`, { method: "POST", json }),
    sent: (json: { network: Network; letter_id: string; at: number }) =>
      apiFetch(`${at}/sent`, { method: "POST", json: { ...json, today: dayIn(new Date()) } }),
    notSent: (letter: string) => apiFetch(`${at}/sent/${letter}`, { method: "DELETE" }),
    another: (video: string) => apiFetch(`${at}/video`, { method: "PUT", json: { video } }),
    forget: () => apiFetch(at, { method: "DELETE" }),
  };
}

export type ActOnProspect = ReturnType<typeof useProspect>;
