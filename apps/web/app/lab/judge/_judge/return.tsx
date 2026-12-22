"use client";

import * as React from "react";
import { CheckIcon, SendIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { cn } from "@/lib/utils";
import { ANSWERS, type JudgeClip } from "../_data/clips";
import type { Back } from "./back";
import { Mini } from "./pieces";
import { clock } from "./trimmer";
import { useWords } from "./words";

/** What the client said of a clip, in one word. Refused is not "to change", nor the reverse. */
export function State({ clip, back, className }: { clip: JudgeClip; back: Back; className?: string }) {
  const { w } = useWords();
  const { state, at } = ANSWERS[clip.id]!;
  const fixed = back.fixes[clip.id]?.done;
  const good = state === "ok" || fixed;
  return (
    <span className={cn("inline-flex items-center gap-1.5 font-medium", className)}>
      {good ? <CheckIcon aria-hidden="true" className="size-4 shrink-0 text-primary" strokeWidth={3} /> : null}
      {fixed ? w.fixed : state === "ok" ? w.approved : state === "no" ? w.refused : `${w.toChange} ${w.at(clock(at ?? 0))}`}
    </span>
  );
}

/**
 * The shelf, once the client has answered: one person, one line, and the way back to them.
 * The same link shows the new version, so there is nothing to send again but the news.
 */
export function Return({ back, shape }: { back: Back; shape: "bar" | "corner" | "column" }) {
  const { w } = useWords();
  const { count, todo, ready } = back;
  const all = ready === todo.length;
  const button = (
    <Button
      className={cn(
        "h-10 px-4 text-[15px] max-md:h-11",
        all
          ? "bg-rail-primary text-rail hover:bg-rail-foreground"
          : "bg-rail-foreground/12 text-rail-foreground hover:bg-rail-foreground/20",
      )}
      // Never dead: while something waits, it takes one there.
      onClick={() => !all && back.go(todo.findIndex((one) => !back.fixes[one.id]!.done))}
    >
      {all ? <SendIcon aria-hidden="true" /> : null}
      {all ? w.resend(todo.length) : w.stillTo(todo.length - ready)}
    </Button>
  );
  const line = (
    <div className="min-w-0">
      <p className="text-[16px] leading-tight font-semibold">{w.answered}</p>
      <p className="mt-0.5 text-[14px] text-muted-foreground tabular-nums">{w.answer(count.ok, count.change, count.no)}</p>
    </div>
  );
  const link = <p className="text-[14px] text-muted-foreground">{w.sameLink}</p>;

  if (shape === "column")
    return (
      <aside className="flex min-h-0 flex-col bg-rail p-6 text-foreground">
        {line}
        <ol className="mt-6 flex min-h-0 flex-1 flex-col gap-4">
          {todo.map((clip) => (
            <li key={clip.id} className="flex items-center gap-3 text-[15px] leading-snug">
              <Mini clip={clip} start={0} className="h-16 shrink-0" />
              <State clip={clip} back={back} />
            </li>
          ))}
        </ol>
        <div className="grid gap-3">
          {link}
          {button}
        </div>
      </aside>
    );
  if (shape === "corner")
    return (
      <aside className="grid gap-3 rounded-lg bg-rail p-5 text-foreground">
        {line}
        {button}
        {link}
      </aside>
    );
  return (
    <aside className="flex h-19 items-center justify-between gap-6 bg-rail px-6 text-foreground max-md:h-auto max-md:px-4 max-md:pt-2.5 max-md:pb-[max(0.625rem,env(safe-area-inset-bottom))]">
      {line}
      <div className="flex shrink-0 items-center gap-5">
        <div className="max-lg:hidden">{link}</div>
        {button}
      </div>
    </aside>
  );
}
