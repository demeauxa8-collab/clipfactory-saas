"use client";

import * as React from "react";
import { useRouter } from "next/navigation";

const EVERY_MS = 10_000;

/** Reads the page again while something on it is still moving, and somebody is looking. */
export function RefreshWhile({ moving }: { moving: boolean }) {
  const router = useRouter();
  React.useEffect(() => {
    if (!moving) return;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") router.refresh();
    }, EVERY_MS);
    return () => clearInterval(timer);
  }, [moving, router]);
  return null;
}
