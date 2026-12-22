"use client";

import * as React from "react";
import { motion, useReducedMotion } from "motion/react";
import { RotateCcwIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { cn } from "@/lib/utils";
import { CLIPS, type JudgeClip } from "../_data/clips";
import { lengthOf } from "./back";
import { Film } from "./film";
import { EASE_OUT, Place, Shelf } from "./pieces";
import { useJudge, type Judge } from "./store";
import { useRoom } from "./wall";
import { useThumb } from "./thumb";
import { useWords } from "./words";

const GAP = 8;
/** A film the thumb left early gets room for its other start; the others give it up, down to 84. */
const LOST = 196;
const LEAST = 84;
/** The first three seconds take this share of the height: that is where a clip is won or lost. */
const HOOK = 0.36;

/** How much of a film was still being watched, as a share of the wall's height. */
const reach = (seconds: number | null, total: number) =>
  seconds === null ? 1 : seconds <= 3 ? (seconds / 3) * HOOK : HOOK + ((seconds - 3) / (total - 3)) * (1 - HOOK);

/**
 * The thumb test, back on the wall. The ten clips were just watched as a feed, and each
 * film now stops where the thumb left it. Above the line, the start lost them: the
 * editor's next start hangs under the cut, one click away.
 */
export function WallThumb() {
  const { w } = useWords();
  const judge = useJudge();
  const { ref, width, film } = useRoom();
  const left = useThumb();
  const lost = CLIPS.filter((clip) => (left[clip.id] ?? 99) < 3);
  const room = width - GAP * (CLIPS.length - 1);
  const held = CLIPS.length - lost.length;
  const wide = lost.length ? Math.min(LOST, (room - LEAST * held) / lost.length) : 0;
  const rest = held ? (room - wide * lost.length) / held : 0;
  const again = () => lost.forEach((clip) => judge.other(clip, 1));

  return (
    <div className="flex h-dvh flex-col bg-background text-foreground">
      <header className="flex h-14 shrink-0 items-center px-6">
        <Place line={<p className="text-[15px] text-muted-foreground">{w.thumb}</p>} />
      </header>
      <main id="main-content" className="flex min-h-0 flex-1 flex-col px-6">
        <div className="flex items-end justify-between gap-10 pt-3 pb-7">
          <div>
            <h2 className="text-[30px] leading-[1.12] font-[650] tracking-[-0.026em]">
              {lost.length ? (
                <>
                  {w.thumbResult(lost.length)}
                  <br />
                  {w.thumbSo}
                </>
              ) : (
                w.thumbGood
              )}
            </h2>
            <p className="mt-2.5 text-[15px] text-muted-foreground">{w.thumbNote}</p>
          </div>
          {lost.length ? (
            <Button className="h-12 px-5 text-[16px]" onClick={again}>
              <RotateCcwIcon aria-hidden="true" />
              {w.thumbAgain(lost.length)}
            </Button>
          ) : null}
        </div>
        <div className="relative">
          <ol ref={ref} className="flex" style={{ gap: GAP }}>
            {CLIPS.map((clip) => (
              <Seen
                key={clip.id}
                clip={clip}
                judge={judge}
                at={left[clip.id] ?? null}
                height={film - 6}
                width={lost.includes(clip) ? wide : rest}
                lost={lost.includes(clip)}
              />
            ))}
          </ol>
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -inset-x-6 border-t-2 border-dashed border-foreground"
            style={{ top: (film - 6) * HOOK }}
          >
            <span className="absolute top-0 right-0 -translate-y-1/2 rounded-l-md bg-foreground px-2 py-1 text-[13px] font-semibold text-background">
              {w.seconds(3)}
            </span>
          </div>
        </div>
      </main>
      <Shelf judge={judge} shape="bar" />
    </div>
  );
}

function Seen({
  clip,
  judge,
  at,
  height,
  width,
  lost,
}: {
  clip: JudgeClip;
  judge: Judge;
  /** The second the thumb left it; `null` when it stayed to the end. */
  at: number | null;
  height: number;
  width: number;
  lost: boolean;
}) {
  const { w } = useWords();
  const reduced = useReducedMotion();
  const start = judge.startOf(clip);
  const seen = Math.round(reach(at, lengthOf(clip)) * height);
  const next = clip.starts[1]!;
  return (
    <li className="min-w-0 shrink-0" style={{ width }}>
      <div className="flex flex-col" style={{ height }}>
        <motion.div
          initial={reduced ? false : { height }}
          animate={{ height: seen }}
          transition={{ duration: 0.45, ease: EASE_OUT }}
          className="relative shrink-0 overflow-hidden rounded-md"
        >
          <Film clip={clip} start={0} className="size-full" />
        </motion.div>
        <p className={cn("mt-1.5 text-[15px] leading-tight", lost ? "font-semibold" : "text-muted-foreground")}>
          {at === null ? "" : w.seconds(at)}
        </p>
        {lost ? (
          <button
            type="button"
            aria-pressed={start === 1}
            onClick={() => judge.other(clip, start === 1 ? 0 : 1)}
            className="group relative mt-auto block overflow-hidden rounded-md text-left outline-none focus-visible:ring-3 focus-visible:ring-ring"
            style={{ height: height * (1 - HOOK) - 14 }}
          >
            <Film clip={clip} start={1} className="size-full" />
            <span className="absolute inset-x-0 bottom-0 bg-linear-to-t from-film via-film/80 to-transparent px-3 pt-16 pb-3 text-film-foreground">
              <span className="flex items-center gap-1.5 text-[14px]">
                <RotateCcwIcon aria-hidden="true" className="size-4" />
                {w.tryThis}
              </span>
              <span className="mt-1 block text-[17px] leading-[1.18] font-semibold tracking-[-0.01em]">{next.say}</span>
            </span>
          </button>
        ) : null}
      </div>
      <p className="line-clamp-5 pt-3 text-[14px] leading-[1.24] font-semibold">{clip.starts[0]!.say}</p>
    </li>
  );
}
