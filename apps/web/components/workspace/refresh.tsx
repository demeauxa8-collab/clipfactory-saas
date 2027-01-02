"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { askUntilStopped } from "@/lib/workspace/follow";

const EVERY_MS = 10_000;
const LOOK_EVERY_MS = 1000;
const LOOKS = 10;

/** Nobody is waiting behind another tab, and offline the router leaves the page for the browser's own error. */
const watched = () => document.visibilityState === "visible" && navigator.onLine;

/**
 * router.refresh(), for a page that is watched and not touched. React can receive the new page and
 * leave the old one on screen until anything else on it changes, which then never comes: counting
 * the seconds that follow is that change.
 */
export function useRefresh(): () => void {
  const router = useRouter();
  const [, look] = React.useReducer((looks: number) => looks + 1, 0);
  const looking = React.useRef<ReturnType<typeof setInterval>>(undefined);
  React.useEffect(() => () => clearInterval(looking.current), []);
  return React.useCallback(() => {
    router.refresh();
    let left = LOOKS;
    clearInterval(looking.current);
    looking.current = setInterval(() => {
      look();
      if (--left === 0) clearInterval(looking.current);
    }, LOOK_EVERY_MS);
  }, [router]);
}

/** Goes up each time somebody comes back: behind another app, a phone stops everything the page was doing. */
export function useReturns(): number {
  const [returns, count] = React.useReducer((total: number) => total + 1, 0);
  React.useEffect(() => {
    const seen = () => {
      if (document.visibilityState === "visible") count();
    };
    const restored = (event: PageTransitionEvent) => {
      if (event.persisted) count();
    };
    document.addEventListener("visibilitychange", seen);
    window.addEventListener("pageshow", restored);
    return () => {
      document.removeEventListener("visibilitychange", seen);
      window.removeEventListener("pageshow", restored);
    };
  }, []);
  return returns;
}

/**
 * Brings the page up to what was last read, with one request per reading, and asks again as long
 * as it has not come. True when it did not: the page then needs another way out.
 */
export function useCatchUp(behind: boolean, reading: string): boolean {
  const refresh = useRefresh();
  const turn = `${reading} ${useReturns()}`;
  const [missed, setMissed] = React.useState<string | null>(null);
  React.useEffect(() => {
    if (!behind) return;
    return askUntilStopped(
      () => {
        if (watched()) refresh();
      },
      () => setMissed(turn),
    );
  }, [behind, turn, refresh]);
  return behind && missed === turn;
}

/** Reads the page again while something on it is still moving, and at once when somebody comes back. */
export function RefreshWhile({ moving, every = EVERY_MS }: { moving: boolean; every?: number }) {
  const refresh = useRefresh();
  const returns = useReturns();
  React.useEffect(() => {
    if (!moving) return;
    if (returns > 0) refresh();
    const timer = setInterval(() => {
      if (watched()) refresh();
    }, every);
    return () => clearInterval(timer);
  }, [moving, every, returns, refresh]);
  return null;
}
