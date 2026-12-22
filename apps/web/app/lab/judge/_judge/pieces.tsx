"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { ChevronsUpDownIcon, SendIcon } from "lucide-react";
import { Key } from "@/components/agency/clip-desk";
import { Button } from "@/components/workspace/ui/button";
import { Input } from "@/components/workspace/ui/input";
import { cn } from "@/lib/utils";
import { CLIENT, CLIPS, type JudgeClip } from "../_data/clips";
import type { Judge } from "./store";
import { useWords } from "./words";

export const EASE_OUT = [0.23, 1, 0.32, 1] as const;

export function useWide() {
  return React.useSyncExternalStore(
    (tell) => {
      const query = matchMedia("(min-width: 48rem)");
      query.addEventListener("change", tell);
      return () => query.removeEventListener("change", tell);
    },
    () => matchMedia("(min-width: 48rem)").matches,
    () => true,
  );
}

/** Whose clips these are, and how many wait. It stands where a menu, a trail and a page title would. */
export function Place({ left, line, className }: { left?: number; line?: React.ReactNode; className?: string }) {
  const { w } = useWords();
  return (
    <div className={cn("flex items-baseline gap-3 whitespace-nowrap", className)}>
      <h1>
        <button
          type="button"
          aria-label={`${CLIENT.name}, ${w.switchClient}`}
          className="-mx-2 flex h-9 items-center gap-1.5 rounded-md px-2 text-[17px] font-semibold tracking-[-0.01em] outline-none hover:bg-foreground/6 focus-visible:ring-2 focus-visible:ring-ring max-md:h-11"
        >
          {CLIENT.name}
          <ChevronsUpDownIcon aria-hidden="true" className="size-4 text-muted-foreground" />
        </button>
      </h1>
      {line !== undefined ? line : <p className="text-[15px] text-muted-foreground">{w.left(left ?? 0)}</p>}
    </div>
  );
}

/** The gestures, by key. On a phone the finger has them; the row is not there. */
export function KeyRow({ leave = false, className }: { leave?: boolean; className?: string }) {
  const { w } = useWords();
  const rows: [string, string][] = [
    ["G", w.keys.keep],
    ...(leave ? ([["↓", w.keys.leave]] as [string, string][]) : ([["1–7", w.keys.refuse]] as [string, string][])),
    [leave ? "→" : "D", w.keys.other],
    ["Z", w.keys.undo],
  ];
  return (
    <ul className={cn("flex items-center gap-4 text-[13px] text-muted-foreground max-lg:hidden", className)}>
      {rows.map(([key, label]) => (
        <li key={key} className="flex items-center gap-1.5">
          <Key className={key.length > 1 ? "w-auto px-1.5" : undefined}>{key}</Key>
          {label}
        </li>
      ))}
    </ul>
  );
}

/** Which of the prepared openings plays: Kibo UI's reel progress, one bar per opening. */
export function StartBars({ total, index, className }: { total: number; index: number; className?: string }) {
  return (
    <div aria-hidden="true" className={cn("flex gap-1", className)}>
      {Array.from({ length: total }, (_, i) => (
        <span
          key={i}
          className={cn("h-[3px] flex-1 rounded-full", i === index ? "bg-film-foreground" : "bg-film-foreground/35")}
        />
      ))}
    </div>
  );
}

export function Mini({ clip, start, className }: { clip: JudgeClip; start: number; className?: string }) {
  const opening = clip.starts[start]!;
  return (
    // eslint-disable-next-line @next/next/no-img-element -- lab pictures, served by the lab
    <img
      src={opening.poster}
      alt={opening.say}
      width={540}
      height={960}
      className={cn("aspect-[9/16] w-auto shrink-0 rounded-sm object-cover", className)}
      style={{ objectPosition: opening.focus }}
    />
  );
}

/**
 * What the client will receive, and to whom it goes. The only strong colour of the
 * screen: judging is filling it.
 */
export function Shelf({ judge, shape }: { judge: Judge; shape: "bar" | "corner" | "column" }) {
  const { w } = useWords();
  const reduced = useReducedMotion();
  const { kept, startOf } = judge;
  const unknown = useSearchParams().get("contact") === "none";
  const pop = {
    initial: reduced ? { opacity: 0 } : { opacity: 0, y: 14 },
    animate: { opacity: 1, y: 0 },
    exit: { opacity: 0, transition: { duration: 0.12 } },
    transition: { duration: 0.24, ease: EASE_OUT },
  };
  const send = (
    <Button type="submit" className="h-10 bg-rail-primary px-4 text-[15px] text-rail hover:bg-rail-foreground max-md:h-11">
      <SendIcon aria-hidden="true" />
      {w.send(kept.length)}
    </Button>
  );
  const name = (
    <div className="shrink-0">
      <p className="text-[16px] leading-tight font-semibold">{unknown ? w.whoMissing : w.shelf}</p>
      <p className="mt-0.5 text-[13px] text-muted-foreground">{unknown ? w.whoWhy : w.via}</p>
    </div>
  );

  if (shape === "column")
    return (
      <aside className="flex min-h-0 flex-col bg-rail p-6 text-foreground">
        {name}
        <ol className="mt-6 flex min-h-0 flex-1 flex-col gap-4 overflow-hidden">
          {!kept.length ? <li className="text-[15px] leading-relaxed text-muted-foreground">{w.shelfEmpty}</li> : null}
          <AnimatePresence initial={false} mode="popLayout">
            {kept.map((clip) => (
              <motion.li key={clip.id} layout={!reduced} {...pop} className="flex items-center gap-3">
                <Mini clip={clip} start={startOf(clip)} className="h-16 shrink-0" />
                <span className="line-clamp-3 text-[15px] leading-snug">{clip.starts[startOf(clip)]!.say}</span>
              </motion.li>
            ))}
          </AnimatePresence>
        </ol>
        {kept.length ? <div className="mt-6 *:w-full">{send}</div> : null}
      </aside>
    );

  const row = (
    <ol className="flex min-w-0 flex-1 items-center gap-1.5">
      <AnimatePresence initial={false} mode="popLayout">
        {kept.map((clip) => (
          <motion.li key={clip.id} layout={!reduced} {...pop} className="shrink-0">
            <Mini clip={clip} start={startOf(clip)} className={shape === "bar" ? "h-13 max-md:h-11" : "h-12"} />
          </motion.li>
        ))}
      </AnimatePresence>
    </ol>
  );
  if (shape === "corner")
    return (
      <aside className="w-full max-w-[400px] rounded-md bg-rail p-4 pl-5 text-foreground">
        <div className="flex min-h-10 items-center justify-between gap-4">
          {name}
          {kept.length ? send : <p className="max-w-[22ch] text-[14px] leading-snug text-muted-foreground">{w.shelfEmpty}</p>}
        </div>
        {kept.length ? <div className="mt-3 flex">{row}</div> : null}
      </aside>
    );
  if (unknown && kept.length)
    return (
      <aside className="bg-rail px-6 py-3.5 text-foreground max-md:px-4 max-md:pb-[max(0.875rem,env(safe-area-inset-bottom))]">
        <form className="flex items-end gap-6 max-md:grid max-md:gap-3" onSubmit={(event) => event.preventDefault()}>
          <div className="self-center">{name}</div>
          <div className="flex flex-1 items-end gap-3 max-md:grid max-md:grid-cols-[2fr_3fr]">
            <Field label={w.whoFirst} autoComplete="given-name" className="w-40 max-md:w-auto" />
            <Field label={w.whoAt} autoComplete="email" inputMode="email" className="w-72 max-md:w-auto" />
          </div>
          {send}
        </form>
      </aside>
    );
  return (
    <aside className="flex h-19 items-center gap-6 bg-rail px-6 text-foreground max-md:h-auto max-md:gap-3 max-md:px-4 max-md:pt-2.5 max-md:pb-[max(0.625rem,env(safe-area-inset-bottom))]">
      {name}
      {kept.length ? row : <p className="text-[15px] text-muted-foreground max-md:text-[14px]">{w.shelfEmpty}</p>}
      {kept.length ? send : null}
    </aside>
  );
}

/** A label above its field: nothing leaves without someone to receive it. */
function Field({ label, className, ...props }: { label: string } & React.ComponentProps<"input">) {
  const id = React.useId();
  return (
    <div className={className}>
      <label htmlFor={id} className="text-[13px] text-muted-foreground">
        {label}
      </label>
      <Input id={id} required className="mt-1 h-10 border-rail-foreground/30 bg-rail-foreground/8 text-[15px]" {...props} />
    </div>
  );
}

export const TOTAL = CLIPS.length;
