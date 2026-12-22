"use client";

import * as React from "react";
import { AnimatePresence, motion, useMotionValue, useReducedMotion, useTransform } from "motion/react";
import { CheckIcon, RotateCcwIcon } from "lucide-react";
import { Key } from "@/components/agency/clip-desk";
import { ReasonPad } from "@/components/agency/reason-pad";
import { FIRST_REASONS, reasonLabel } from "@/components/agency/reasons";
import { Button } from "@/components/workspace/ui/button";
import { cn } from "@/lib/utils";
import type { JudgeClip } from "../_data/clips";
import { Film, useAhead } from "./film";
import { Mark, MarkerText } from "./marker-text";
import { EASE_OUT, KeyRow, Place, Shelf, useWide } from "./pieces";
import { useJudge, useKeys, type Judge } from "./store";
import { useWords } from "./words";

/** The stronger the belief, the larger the sentence: the page is read from its headline down. */
const SIZES = [
  "text-[38px] leading-[1.08] tracking-[-0.03em]",
  "text-[30px] leading-[1.12] tracking-[-0.024em]",
  "text-[27px] leading-[1.14] tracking-[-0.02em]",
  "text-[25px] leading-[1.16] tracking-[-0.018em]",
  "text-[23px] leading-[1.18] tracking-[-0.014em]",
  "text-[22px] leading-[1.18] tracking-[-0.012em]",
  "text-[20px] leading-[1.2] tracking-[-0.01em]",
  "text-[20px] leading-[1.2] tracking-[-0.01em]",
  "text-[20px] leading-[1.2] tracking-[-0.01em]",
  "text-[20px] leading-[1.2] tracking-[-0.01em]",
];

/**
 * Ten first sentences, read like a page. A clip is kept by underlining it and refused by
 * striking it out. Under the sentence one is on, the other ways the same clip could begin.
 */
export function Lines() {
  const wide = useWide();
  const judge = useJudge();
  useAhead(judge.clip);
  return wide ? <Page judge={judge} /> : <Phone judge={judge} />;
}

function Page({ judge }: { judge: Judge }) {
  const { clips, cursor } = judge;
  const done = judge.open.length === 0;
  useKeys(judge, { ArrowDown: () => judge.step(1), ArrowUp: () => judge.step(-1) });
  return (
    <div className="grid h-dvh grid-cols-[minmax(0,1fr)_300px] overflow-hidden bg-background text-foreground">
      <div className="flex min-w-0 flex-col">
        <header className="flex h-14 shrink-0 items-center justify-between pr-10 pl-12">
          <Place left={judge.open.length} />
          <KeyRow />
        </header>
        <main id="main-content" className="flex min-h-0 flex-1 flex-col pr-10 pb-5 pl-12">
          <ol className="flex min-h-0 flex-1 flex-col justify-between">
            {clips.map((clip, index) => (
              <Line key={clip.id} clip={clip} index={index} judge={judge} here={!done && index === cursor} />
            ))}
          </ol>
        </main>
      </div>
      <Shelf judge={judge} shape="column" />
    </div>
  );
}

function Line({ clip, index, judge, here }: { clip: JudgeClip; index: number; judge: Judge; here: boolean }) {
  const { w, locale } = useWords();
  const reduced = useReducedMotion();
  const start = judge.startOf(clip);
  const opening = clip.starts[start]!;
  const verdict = judge.verdicts[clip.id];
  const settled = verdict && !here;
  const [pull, setPull] = React.useState<{ from: number; to: number; y: number } | null>(null);

  return (
    <li className="relative">
      <div
        className="grid grid-cols-[104px_minmax(0,1fr)] items-center gap-5"
        // Draw across the sentence and it is struck out, like a line on paper.
        onPointerDown={(event) => {
          if (event.pointerType !== "mouse" || event.button || (event.target as HTMLElement).closest("button")) return;
          const box = event.currentTarget.getBoundingClientRect();
          event.currentTarget.setPointerCapture(event.pointerId);
          setPull({ from: event.clientX - box.left, to: event.clientX - box.left, y: event.clientY - box.top });
        }}
        onPointerMove={(event) => {
          if (!pull) return;
          const box = event.currentTarget.getBoundingClientRect();
          setPull({ ...pull, to: event.clientX - box.left });
        }}
        onPointerUp={() => {
          if (!pull) return;
          if (Math.abs(pull.to - pull.from) > 180) judge.refuse("accroche_faible", clip.id);
          else judge.go(index);
          setPull(null);
        }}
      >
        <Film
          clip={clip}
          start={start}
          captions={here}
          offset={index * 0.5}
          className={cn(
            "rounded-sm transition-opacity duration-150",
            here ? "aspect-[9/16] w-[104px]" : settled ? "ml-auto h-8 w-12" : "ml-auto h-14 w-[74px]",
            settled && verdict.state === "refused" && "opacity-35 grayscale",
          )}
        />
        <div className="min-w-0 select-none">
          <div className={cn(settled && "flex items-center gap-3")}>
            <MarkerText
              show={Boolean(verdict)}
              className={cn(
                "font-semibold",
                settled ? "w-fit max-w-[70%] text-[18px] leading-[1.25]" : SIZES[here ? Math.min(index, 2) : index],
                settled && verdict.state === "refused" && "text-muted-foreground",
              )}
            >
              <AnimatePresence initial={false} mode="popLayout">
                <motion.span
                  key={start}
                  className={cn("block", settled && "truncate")}
                  initial={reduced ? { opacity: 0 } : { opacity: 0, y: "60%" }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={reduced ? { opacity: 0 } : { opacity: 0, y: "-60%" }}
                  transition={{ duration: 0.2, ease: EASE_OUT }}
                >
                  {verdict ? <Mark type={verdict.state === "kept" ? "underline" : "strike"}>{opening.say}</Mark> : opening.say}
                </motion.span>
              </AnimatePresence>
            </MarkerText>
            {settled ? (
              <span className="flex shrink-0 items-center gap-3 text-[14px]">
                <span className="flex items-center gap-1.5 text-foreground/80">
                  {verdict.state === "kept" ? (
                    <>
                      <CheckIcon aria-hidden="true" className="size-4 text-primary" strokeWidth={3} />
                      {w.kept}
                    </>
                  ) : (
                    reasonLabel(verdict.reason, locale)
                  )}
                </span>
                <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => judge.undo(clip.id)}>
                  {w.undo}
                </Button>
              </span>
            ) : null}
          </div>
          {settled ? null : (
            <p className={cn("text-foreground/80", here ? "mt-1.5 text-[17px] leading-[1.4]" : "mt-0.5 text-[15px] leading-[1.35]")}>
              {opening.why}
            </p>
          )}
          {here ? (
            <>
              <ul className="mt-3 space-y-1">
                {clip.starts.map((other, at) =>
                  at === start ? null : (
                    <li key={other.say}>
                      <button
                        type="button"
                        onClick={() => judge.other(clip, at)}
                        className="-mx-2 flex items-center gap-2 rounded-md px-2 py-0.5 text-left text-[17px] leading-[1.35] outline-none hover:bg-foreground/6 focus-visible:ring-2 focus-visible:ring-ring"
                      >
                        <RotateCcwIcon aria-hidden="true" className="size-4 shrink-0 text-primary" />
                        <span className="shrink-0 text-muted-foreground">{w.orElse}</span>
                        <span className="font-medium">{other.say}</span>
                      </button>
                    </li>
                  ),
                )}
              </ul>
              <div className="mt-3 flex items-start gap-3">
                <Button className="h-10 shrink-0 text-[15px]" onClick={() => judge.keep(clip.id)}>
                  {w.keep}
                  <Key>G</Key>
                </Button>
                <ul aria-label={w.refuse} className="flex flex-wrap gap-x-1 gap-y-0.5 pt-1.5">
                  {FIRST_REASONS.map((code, digit) => (
                    <li key={code}>
                      <button
                        type="button"
                        onClick={() => judge.refuse(code, clip.id)}
                        className="flex h-7 items-center gap-1.5 rounded-md px-2 text-[14px] outline-none hover:bg-destructive-soft hover:text-destructive focus-visible:ring-2 focus-visible:ring-ring"
                      >
                        <Key>{digit + 1}</Key>
                        {reasonLabel(code, locale)}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            </>
          ) : null}
        </div>
      </div>
      {pull ? (
        <span
          aria-hidden="true"
          className="pointer-events-none absolute z-20 h-1 rounded-full bg-destructive"
          style={{ left: Math.min(pull.from, pull.to), width: Math.abs(pull.to - pull.from), top: pull.y }}
        />
      ) : null}
    </li>
  );
}

const COMMIT = 96;
const PULL = 0.16;

/** On a phone the finger draws: to the right it underlines, to the left it strikes. */
function Phone({ judge }: { judge: Judge }) {
  const { clips } = judge;
  useKeys(judge, { ArrowDown: () => judge.step(1), ArrowUp: () => judge.step(-1) });
  return (
    <div className="flex h-dvh flex-col bg-background text-foreground">
      <header className="flex h-13 shrink-0 items-center px-4">
        <Place left={judge.open.length} />
      </header>
      <main id="main-content" className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
        <ol className="space-y-4">
          {clips.map((clip, index) => (
            <Strip key={clip.id} clip={clip} index={index} judge={judge} />
          ))}
        </ol>
      </main>
      <Shelf judge={judge} shape="bar" />
    </div>
  );
}

function Strip({ clip, index, judge }: { clip: JudgeClip; index: number; judge: Judge }) {
  const { w, locale } = useWords();
  const [asking, setAsking] = React.useState(false);
  const start = judge.startOf(clip);
  const opening = clip.starts[start]!;
  const verdict = judge.verdicts[clip.id];
  const here = !verdict && index === judge.cursor;
  const x = useMotionValue(0);
  // The row barely gives: what follows the finger is the line it draws, from word to word.
  const struck = useTransform(x, [-COMMIT * PULL * 1.7, -3], [100, 0], { clamp: true });
  const under = useTransform(x, [3, COMMIT * PULL * 1.7], [0, 100], { clamp: true });
  const strokes = useTransform([struck, under], ([a, b]: number[]) => `${a}% 3px, ${b}% 3px`);
  React.useEffect(() => {
    if (!here) setAsking(false);
  }, [here]);

  if (verdict)
    return (
      <li className="grid min-h-11 grid-cols-[52px_minmax(0,1fr)_auto] items-center gap-3">
        <Film
          clip={clip}
          start={start}
          className={cn("ml-auto h-9 w-9 rounded-sm", verdict.state === "refused" && "opacity-35 grayscale")}
        />
        <div className="min-w-0">
          <MarkerText show className="w-fit max-w-full text-[15px] leading-tight font-semibold">
            <Mark
              type={verdict.state === "kept" ? "underline" : "strike"}
              className={cn("block truncate", verdict.state === "refused" && "text-muted-foreground")}
            >
              {opening.say}
            </Mark>
          </MarkerText>
          <p className="mt-1 text-[13px] leading-tight text-foreground/75">
            {verdict.state === "kept" ? w.kept : reasonLabel(verdict.reason, locale)}
          </p>
        </div>
        <Button variant="ghost" size="sm" className="-mr-2 text-muted-foreground" onClick={() => judge.undo(clip.id)}>
          {w.undo}
        </Button>
      </li>
    );

  return (
    <li>
      <motion.div
        drag="x"
        dragDirectionLock
        dragConstraints={{ left: 0, right: 0 }}
        dragElastic={PULL}
        style={{ x, touchAction: "pan-y" }}
        onTap={() => judge.go(index)}
        onDragEnd={(_, info) => {
          if (info.offset.x > COMMIT || info.velocity.x > 600) judge.keep(clip.id);
          else if (info.offset.x < -COMMIT || info.velocity.x < -600) {
            judge.go(index);
            setAsking(true);
          }
        }}
        className={cn("grid items-start gap-3", here ? "grid-cols-[96px_minmax(0,1fr)]" : "grid-cols-[52px_minmax(0,1fr)]")}
      >
        <Film
          clip={clip}
          start={start}
          captions={here}
          offset={here ? 0 : index * 0.5}
          className={cn("rounded-sm", here ? "aspect-[9/16] w-24" : "aspect-[3/4] w-13")}
        />
        <div className="min-w-0">
          <p
            className={cn(
              "font-semibold",
              here
                ? "text-[25px] leading-[1.1] tracking-[-0.024em]"
                : index < 4
                  ? "text-[18px] leading-[1.2] tracking-[-0.012em]"
                  : "text-[16px] leading-[1.22] tracking-[-0.008em]",
            )}
          >
            <motion.span className="judge-stroke" style={{ backgroundSize: strokes }}>
              {opening.say}
            </motion.span>
          </p>
          <p className={cn("text-foreground/80", here ? "mt-2 text-[15px] leading-[1.35]" : "mt-0.5 text-[14px] leading-[1.35]")}>
            {opening.why}
          </p>
        </div>
      </motion.div>
      {here ? (
        asking ? (
          <ReasonPad
            dense
            className="mt-3"
            onPick={(code) => code && judge.refuse(code, clip.id)}
            onCancel={() => setAsking(false)}
          />
        ) : (
          <>
            <ul className="mt-2">
              {clip.starts.map((other, at) =>
                at === start ? null : (
                  <li key={other.say}>
                    <button
                      type="button"
                      onClick={() => judge.other(clip, at)}
                      className="flex min-h-11 w-full items-center gap-2.5 rounded-md text-left text-[16px] leading-[1.25] outline-none active:bg-foreground/6 focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      <RotateCcwIcon aria-hidden="true" className="size-4 shrink-0 text-primary" />
                      <span>
                        <span className="text-muted-foreground">{w.orElse}</span> <span className="font-medium">{other.say}</span>
                      </span>
                    </button>
                  </li>
                ),
              )}
            </ul>
            <div className="mt-2 grid grid-cols-2 gap-2">
              <Button variant="outline" className="h-12 text-[16px] max-md:h-12" onClick={() => setAsking(true)}>
                {w.strike}
              </Button>
              <Button className="h-12 text-[16px] max-md:h-12" onClick={() => judge.keep(clip.id)}>
                {w.keep}
              </Button>
            </div>
          </>
        )
      ) : null}
    </li>
  );
}
