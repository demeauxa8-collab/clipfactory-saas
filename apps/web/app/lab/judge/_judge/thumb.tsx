"use client";

import * as React from "react";
import type { Route } from "next";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Button } from "@/components/workspace/ui/button";
import { LEFT_AT } from "../_data/clips";
import { useWords } from "./words";

/** The second each clip lost the thumb; `null` when it was watched to the end. */
export type Left = Record<string, number | null>;
const KEPT = "judge:thumb";

/** The same address, one scene further, with the theme and the language it had. */
export function useScene() {
  const query = useSearchParams();
  return (screen: string, scene?: string, more: Record<string, string> = {}) => {
    const next = new URLSearchParams(query);
    if (scene) next.set("scene", scene);
    else next.delete("scene");
    next.delete("mine");
    for (const [key, value] of Object.entries(more)) next.set(key, value);
    return `/lab/judge/${screen}?${next}` as Route;
  };
}

export const keepThumb = (left: Left) => sessionStorage.setItem(KEPT, JSON.stringify(left));

/** One's own test when one has just been done, the lab's example otherwise. */
export function useThumb(): Left {
  const mine = useSearchParams().get("mine");
  const [left, setLeft] = React.useState<Left>(LEFT_AT);
  React.useEffect(() => {
    const kept = mine ? sessionStorage.getItem(KEPT) : null;
    if (kept) setLeft(JSON.parse(kept) as Left);
  }, [mine]);
  return left;
}

export function ThumbLink() {
  const { w } = useWords();
  const to = useScene();
  return (
    <Button asChild variant="outline" className="h-9">
      <Link href={to("feed", "thumb")}>{w.thumb}</Link>
    </Button>
  );
}
