"use client";

import * as React from "react";
import { useReturns } from "@/components/workspace/refresh";
import { apiFetch } from "@/lib/api";
import type { Locale } from "@/lib/i18n/config";

/** The worker waits a few minutes after a video ended: whoever is still here says so in between. */
const EVERY_MS = 60_000;

/**
 * Says that somebody is looking at their space. The e-mail about a video that is over goes to those
 * who are not: said at each visit, as long as a video is being made, and once more when it ends.
 */
export function Here({ running, language }: { running: boolean; language: Locale }) {
  const returns = useReturns();
  React.useEffect(() => {
    const say = () => {
      if (document.visibilityState !== "visible") return;
      // Nothing to tell when it fails: at worst, one e-mail about something they have seen.
      void apiFetch("/me/here", { method: "PUT", json: { language }, keepalive: true }).catch(() => undefined);
    };
    say();
    if (!running) return;
    const timer = setInterval(say, EVERY_MS);
    return () => clearInterval(timer);
  }, [running, language, returns]);
  return null;
}
