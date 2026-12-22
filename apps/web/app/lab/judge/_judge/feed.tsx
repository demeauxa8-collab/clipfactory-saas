"use client";

import * as React from "react";
import {
  animate,
  LayoutGroup,
  motion,
  useMotionValue,
  useReducedMotion,
  useTransform,
} from "motion/react";
import { ArrowDownIcon, CheckIcon, ChevronUpIcon, RotateCcwIcon } from "lucide-react";
import { Key } from "@/components/agency/clip-desk";
import { reasonInline, reasonLabel, type ReasonCode } from "@/components/agency/reasons";
import { Button } from "@/components/workspace/ui/button";
import { cn } from "@/lib/utils";
import { CLIENT, type JudgeClip } from "../_data/clips";
import { Film } from "./film";
import { KeyRow, Place, Shelf, StartBars, TOTAL, useWide } from "./pieces";
import { reasonAt, useJudge, useKeys, type Judge } from "./store";
import { useWords } from "./words";

/** The height left above and below the film: the clip one just left, the clip that comes. */
const SLIT = 44;

/**
 * One film, as tall as the window, met the way a viewer meets it. Down leaves it, and
 * the second one leaves at says why: before three seconds, the start did not hook.
 * Sideways, the same clip starts otherwise.
 */
export function Feed() {
  const wide = useWide();
  const judge = useJudge();
  return <div data-judge="feed">{wide ? <Desk judge={judge} /> : <Phone judge={judge} />}</div>;
}

/** Where the film is, for the button that says what leaving now would mean. */
function useClock(clip: JudgeClip, start: number) {
  const total = clip.starts[start]!.seconds + clip.bodySeconds;
  const now = React.useRef(0);
  const fill = useMotionValue(0);
  const [reason, setReason] = React.useState<ReasonCode>("accroche_faible");
  const onTime = React.useCallback(
    (seconds: number) => {
      now.current = seconds;
      fill.set(Math.min(1, seconds / total));
      setReason(reasonAt(seconds, total));
    },
    [fill, total],
  );
  return { now, fill, reason, total, onTime };
}

function Desk({ judge }: { judge: Judge }) {
  const { w, locale } = useWords();
  const reduced = useReducedMotion();
  const { clip, clips, cursor, verdicts, last } = judge;
  const start = judge.startOf(clip);
  const opening = clip.starts[start]!;
  const clock = useClock(clip, start);
  const leave = () => judge.refuse(clock.reason, clip.id, clock.now.current);
  const turn = (by: number) => judge.other(clip, (start + by + clip.starts.length) % clip.starts.length);
  useKeys(judge, { ArrowDown: leave, ArrowRight: () => turn(1), ArrowLeft: () => turn(-1) });

  const before = last ? clips.find((one) => one.id === last) : undefined;
  const after = judge.open.find((one) => one.id !== clip.id);
  const others = [1, 2].map((step) => (start + step) % clip.starts.length);
  const move = reduced ? { duration: 0 } : ({ type: "spring", duration: 0.42, bounce: 0 } as const);

  return (
    <LayoutGroup>
      <main
        id="main-content"
        className="grid h-dvh grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] overflow-hidden bg-background text-foreground"
      >
        <section className="flex min-w-0 flex-col justify-between py-6 pr-12 pl-12">
          <Place line={<p className="text-[15px] text-muted-foreground">{w.rank(cursor, TOTAL)}</p>} />
          <div aria-live="polite" className="max-w-[420px]">
            <h2 className="text-[42px] leading-[1.06] font-[650] tracking-[-0.03em]">{opening.say}</h2>
            <p className="mt-5 text-[19px] leading-[1.42] text-foreground/80">{clip.why}</p>
          </div>
          <div className="max-w-[420px]">
            <p className="mb-2 text-[14px] text-muted-foreground">
              {w.leaveNow} <strong className="font-semibold text-foreground">{reasonInline(clock.reason, locale)}</strong>
            </p>
            <div className="grid grid-cols-2 gap-2">
              <Button variant="outline" className="h-14 text-[17px]" onClick={leave}>
                {w.leave}
                <ArrowDownIcon aria-hidden="true" className="size-5!" />
              </Button>
              <Button className="h-14 text-[17px]" onClick={() => judge.keep()}>
                {w.keep}
                <Key className="size-6 text-[12px]">G</Key>
              </Button>
            </div>
          </div>
        </section>

        <section
          className="relative grid gap-2"
          style={{
            gridTemplateRows: `${SLIT}px minmax(0,1fr) ${SLIT}px`,
            width: `calc((100dvh - ${SLIT * 2 + 16}px) * 9 / 16)`,
          }}
        >
          <Slit clip={before} start={before ? judge.startOf(before) : 0} edge="bottom">
            {before ? <Receipt judge={judge} id={before.id} /> : null}
          </Slit>
          <div className="relative">
            <motion.div
              key={`${clip.id}-${start}`}
              layoutId={`${clip.id}-${start}`}
              transition={move}
              className="absolute inset-0"
            >
              <Film clip={clip} start={start} full captions onTime={clock.onTime} className="size-full rounded-md" />
            </motion.div>
            <Track clock={clock} />
          </div>
          <Slit clip={after} start={after ? judge.startOf(after) : 0} edge="top">
            {after ? (
              <span className="flex min-w-0 items-center gap-2">
                <ArrowDownIcon aria-hidden="true" className="size-4 shrink-0" />
                <span className="truncate">{after.starts[judge.startOf(after)]!.say}</span>
              </span>
            ) : null}
          </Slit>
        </section>

        <section className="flex min-w-0 flex-col justify-between py-6 pr-12 pl-10">
          <div className="flex justify-end">
            <Shelf judge={judge} shape="corner" />
          </div>
          <div>
            <h3 className="flex items-center gap-2 text-[16px] font-semibold">
              {w.others}
              <Key>→</Key>
            </h3>
            <ol className="mt-3 flex items-start gap-4">
              {others.map((index, place) => (
                <li key={index} className={place ? "w-[156px]" : "w-[212px]"}>
                  <button
                    type="button"
                    onClick={() => judge.other(clip, index)}
                    className="group block w-full rounded-md text-left outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-4 focus-visible:ring-offset-background"
                  >
                    <motion.span layoutId={`${clip.id}-${index}`} transition={move} className="block aspect-[9/16] w-full">
                      <Film clip={clip} start={index} className="size-full rounded-md" />
                    </motion.span>
                    <span
                      className={cn(
                        "mt-2.5 block font-semibold group-hover:underline group-hover:underline-offset-4",
                        place ? "text-[15px] leading-[1.25]" : "text-[18px] leading-[1.22] tracking-[-0.01em]",
                      )}
                    >
                      {clip.starts[index]!.say}
                    </span>
                  </button>
                </li>
              ))}
            </ol>
          </div>
          <KeyRow leave className="justify-end" />
        </section>
      </main>
    </LayoutGroup>
  );
}

/** Time runs down the edge of the film; the notch at three seconds is where a start has won or lost. */
function Track({ clock }: { clock: ReturnType<typeof useClock> }) {
  const { w } = useWords();
  const notch = (3 / clock.total) * 100;
  return (
    <div aria-hidden="true" className="absolute inset-y-0 -left-4 w-1">
      <span className="absolute inset-0 rounded-full bg-foreground/15" />
      <motion.span style={{ scaleY: clock.fill }} className="absolute inset-0 origin-top rounded-full bg-primary" />
      <span className="absolute right-0 h-px w-3 bg-foreground/60" style={{ top: `${notch}%` }} />
      <span
        className="absolute right-5 -translate-y-1/2 text-[13px] whitespace-nowrap text-muted-foreground tabular-nums"
        style={{ top: `${notch}%` }}
      >
        {w.seconds(3)}
      </span>
    </div>
  );
}

/** The edge of the film before, or of the film after. */
function Slit({
  clip,
  start,
  edge,
  children,
}: {
  clip: JudgeClip | undefined;
  start: number;
  edge: "top" | "bottom";
  children: React.ReactNode;
}) {
  return (
    <div className={cn("relative overflow-hidden", edge === "top" ? "rounded-t-md" : "rounded-b-md", clip && "bg-film")}>
      {clip ? (
        // eslint-disable-next-line @next/next/no-img-element -- lab pictures, served by the lab
        <img
          src={clip.starts[start]!.poster}
          alt=""
          width={540}
          height={960}
          className={cn("size-full object-cover opacity-45", edge === "top" ? "object-top" : "object-bottom")}
        />
      ) : null}
      <div className="absolute inset-0 flex items-center px-4 text-[14px] font-medium text-film-foreground">{children}</div>
    </div>
  );
}

/** What was just answered, on the edge of the film that left, and the way back. */
function Receipt({ judge, id }: { judge: Judge; id: string }) {
  const { w, locale } = useWords();
  const verdict = judge.verdicts[id];
  if (!verdict) return null;
  return (
    <div className="flex min-w-0 flex-1 items-center justify-between gap-3">
      <span className="flex min-w-0 items-center gap-2">
        {verdict.state === "kept" ? (
          <>
            <CheckIcon aria-hidden="true" className="size-4 shrink-0" strokeWidth={3} />
            {w.kept}
          </>
        ) : (
          <span className="truncate">
            {verdict.left === undefined ? w.refused : w.left_at(w.seconds(verdict.left))} · {reasonLabel(verdict.reason, locale)}
          </span>
        )}
      </span>
      <button
        type="button"
        onClick={() => judge.undo(id)}
        className="-mr-2 flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2 outline-none hover:bg-film-foreground/15 focus-visible:ring-2 focus-visible:ring-film-foreground"
      >
        {w.undo}
        <Key>Z</Key>
      </button>
    </div>
  );
}

const BAND = 132;

/** On a phone, the feed itself: the thumb leaves, and the gap it opens says what it means. */
function Phone({ judge }: { judge: Judge }) {
  const { w, locale } = useWords();
  const reduced = useReducedMotion();
  const { clip, cursor } = judge;
  const start = judge.startOf(clip);
  const opening = clip.starts[start]!;
  const clock = useClock(clip, start);
  const after = judge.open.find((one) => one.id !== clip.id);
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const chrome = useTransform(y, [-120, -24], [0, 1]);
  const [left, setLeft] = React.useState<{ at: number; reason: ReasonCode } | null>(null);

  React.useLayoutEffect(() => {
    x.jump(0);
    y.jump(0);
    setLeft(null);
  }, [clip.id, start, x, y]);

  const leave = async () => {
    const at = left ?? { at: clock.now.current, reason: clock.reason };
    if (!reduced) await animate(y, -(window.innerHeight + BAND), { type: "spring", duration: 0.34, bounce: 0 });
    judge.refuse(at.reason, clip.id, at.at);
  };

  return (
    <main id="main-content" className="relative h-dvh overflow-hidden bg-background text-film-foreground">
      <motion.div
        drag
        dragDirectionLock
        dragConstraints={{ left: 0, right: 0, top: 0, bottom: 0 }}
        dragElastic={{ left: 0.5, right: 0.5, top: 1, bottom: 0.1 }}
        style={{ x, y, touchAction: "none" }}
        // The second counts when the thumb starts to go, not when it lifts.
        onDragStart={() => setLeft({ at: clock.now.current, reason: clock.reason })}
        onDragEnd={(_, info) => {
          if (info.offset.y < -110 || info.velocity.y < -500) void leave();
          else if (Math.abs(info.offset.x) > 64) judge.other(clip, (start + (info.offset.x < 0 ? 1 : 2)) % 3);
          else setLeft(null);
        }}
        className="absolute inset-0"
      >
        <Film clip={clip} start={start} full captions onTime={clock.onTime} className="size-full [--caption-top:47%]" />
        <div className="absolute inset-x-0 top-0 h-32 bg-linear-to-b from-film/70 to-transparent" />
        <div className="absolute inset-x-0 bottom-0 h-[46%] bg-linear-to-t from-film/90 via-film/60 to-transparent" />
        <div
          aria-live="polite"
          className="absolute inset-x-0 top-full flex flex-col items-center justify-center gap-1 text-center text-foreground"
          style={{ height: BAND }}
        >
          <p className="text-[15px] text-muted-foreground">{left ? w.left_at(w.seconds(left.at)) : ""}</p>
          <p className="text-[22px] font-semibold tracking-[-0.015em]">{reasonLabel(left?.reason ?? clock.reason, locale)}</p>
        </div>
        {after ? (
          <div className="absolute inset-x-0 h-full" style={{ top: `calc(100% + ${BAND}px)` }}>
            <Film clip={after} start={judge.startOf(after)} className="size-full" />
          </div>
        ) : null}
      </motion.div>

      <motion.div style={{ opacity: chrome }} className="pointer-events-none absolute inset-0 flex flex-col justify-between">
        <header className="px-4 pt-[max(0.75rem,env(safe-area-inset-top))]">
          <StartBars total={clip.starts.length} index={start} />
          <div className="mt-2 flex items-center justify-between text-[15px]">
            <p className="font-semibold">
              {CLIENT.name} <span className="ml-1 font-normal">{w.place(cursor, TOTAL)}</span>
            </p>
            <p className="tabular-nums">
              {w.shelf} · {judge.kept.length}
            </p>
          </div>
        </header>
        <div className="px-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
          <h2 className="text-[27px] leading-[1.12] font-[650] tracking-[-0.022em]">{opening.say}</h2>
          <p className="mt-2 text-[16px] leading-[1.4]">{clip.why}</p>
          <div className="pointer-events-auto mt-4 grid grid-cols-[auto_1fr] gap-2">
            <Button
              variant="outline"
              className="h-13 border-film-foreground/30 bg-film/60 px-4 text-[16px] text-film-foreground hover:bg-film max-md:h-13"
              onClick={() => judge.other()}
            >
              <RotateCcwIcon aria-hidden="true" />
              {w.other}
            </Button>
            <Button className="h-13 text-[17px] max-md:h-13" onClick={() => judge.keep()}>
              {w.keep}
            </Button>
          </div>
          <p className="mt-3 flex items-center justify-center gap-1.5 text-[14px]">
            <ChevronUpIcon aria-hidden="true" className="size-4" />
            {w.scroll}
          </p>
        </div>
      </motion.div>
    </main>
  );
}
