"use client";

import * as React from "react";
import { motion, useReducedMotion } from "motion/react";
import { CheckIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { ANSWERS, type JudgeClip } from "../_data/clips";
import { useBack, useDoneKey, type Back } from "./back";
import { Bench } from "./bench";
import { Film } from "./film";
import { Place } from "./pieces";
import { Return, State } from "./return";
import { useRoom } from "./wall";
import { useWords } from "./words";

const GAP = 8;
const SHUT = 40;
const BENCH = 452;

/**
 * The wall after the client has seen it. What they took stands high, what they refused is
 * closed, and the clip they want changed opens with the bench beside it: the film never
 * leaves the wall to be corrected.
 */
export function WallBack() {
  const { w } = useWords();
  const back = useBack();
  const { ref, width, film } = useRoom();
  const { sent, clip } = back;
  const full = Math.round((film * 9) / 16);
  const shut = sent.filter((one) => ANSWERS[one.id]!.state === "no").length;
  const slice = (width - GAP * sent.length - shut * SHUT - full - BENCH) / (sent.length - shut - 1);
  useDoneKey(back);
  return (
    <div className="flex h-dvh flex-col bg-background text-foreground">
      <header className="flex h-14 shrink-0 items-center px-6">
        <Place line={<p className="text-[15px] text-muted-foreground">{w.sent(back.sent.length)}</p>} />
      </header>
      <main id="main-content" className="flex min-h-0 flex-1 flex-col px-6 pt-10">
        <ol ref={ref} className="flex" style={{ gap: GAP }}>
          {sent.map((one) => (
            <React.Fragment key={one.id}>
              <Standing
                clip={one.id === clip.id ? back.now : one}
                back={back}
                film={film}
                width={one.id === clip.id ? full : ANSWERS[one.id]!.state === "no" ? SHUT : slice}
              />
              {one.id === clip.id ? (
                <li className="shrink-0" style={{ width: BENCH, height: film }}>
                  <Bench back={back} className="h-full px-7" />
                </li>
              ) : null}
            </React.Fragment>
          ))}
        </ol>
      </main>
      <Return back={back} shape="bar" />
    </div>
  );
}

function Standing({ clip, back, film, width }: { clip: JudgeClip; back: Back; film: number; width: number }) {
  const { w } = useWords();
  const reduced = useReducedMotion();
  const answer = ANSWERS[clip.id]!;
  const open = clip.id === back.clip.id;
  const shut = answer.state === "no";
  const good = answer.state === "ok" || back.fixes[clip.id]?.done;
  const place = back.todo.findIndex((one) => one.id === clip.id);
  return (
    <motion.li
      initial={false}
      animate={{ width, y: good && !open ? -12 : 0 }}
      transition={reduced ? { duration: 0 } : { type: "spring", duration: 0.34, bounce: 0 }}
      className="relative min-w-0 shrink-0"
    >
      <button
        type="button"
        disabled={place < 0}
        aria-label={clip.starts[0]!.say}
        onClick={() => back.go(place)}
        className="relative block w-full overflow-hidden rounded-md bg-film outline-none focus-visible:ring-3 focus-visible:ring-ring"
        style={{ height: film }}
      >
        <Film
          key={open ? "open" : "slice"}
          clip={clip}
          start={0}
          full={open}
          captions={open}
          around={open ? answer.at : undefined}
          className={cn("size-full", shut && "opacity-30 grayscale")}
        />
        {shut ? (
          <span className="absolute inset-0 flex items-end justify-center pb-4">
            <span className="rotate-180 text-[14px] font-medium whitespace-nowrap text-film-foreground [text-orientation:sideways] [writing-mode:vertical-rl]">
              {w.refused} : {answer.note}
            </span>
          </span>
        ) : null}
        {good && !open ? (
          <span className="absolute top-2.5 left-2.5 flex size-7 items-center justify-center rounded-full bg-action text-action-foreground">
            <CheckIcon aria-hidden="true" className="size-4" strokeWidth={3} />
          </span>
        ) : null}
      </button>
      {shut ? null : (
        <div className="pt-3" style={{ width }}>
          <State clip={clip} back={back} className="text-[14px]" />
          <p
            className={cn(
              "mt-1 font-semibold",
              open ? "text-[19px] leading-[1.18] tracking-[-0.015em]" : "line-clamp-4 text-[15px] leading-[1.24]",
            )}
          >
            {clip.starts[0]!.say}
          </p>
          {place >= 0 && !open && !good ? (
            <p className="mt-1.5 line-clamp-4 text-[13px] leading-[1.38] text-foreground/80">{answer.note}</p>
          ) : null}
        </div>
      )}
    </motion.li>
  );
}
