"use client";

import * as React from "react";
import { AnimatePresence, motion, useMotionValue, useReducedMotion, useTransform } from "motion/react";
import { CheckIcon, RotateCcwIcon } from "lucide-react";
import { Key } from "@/components/agency/clip-desk";
import { ReasonPad } from "@/components/agency/reason-pad";
import { reasonLabel } from "@/components/agency/reasons";
import { Button } from "@/components/workspace/ui/button";
import { cn } from "@/lib/utils";
import type { JudgeClip } from "../_data/clips";
import { Film, useAhead } from "./film";
import { EASE_OUT, KeyRow, Place, Shelf, StartBars, TOTAL, useWide } from "./pieces";
import { useJudge, useKeys, type Judge } from "./store";
import { ThumbLink } from "./thumb";
import { useWords } from "./words";

const GAP = 8;
/** A refused film closes like a blind: this much stays, with the reason on it. */
const SHUT = 40;

/**
 * Ten films standing side by side, the strongest on the left, each playing its opening.
 * One is open; going to another opens that one. A kept film rises, a refused one closes:
 * what still stands at the end is what the client gets.
 */
export function Wall() {
  const wide = useWide();
  const judge = useJudge();
  useAhead(judge.clip);
  return wide ? <Columns judge={judge} /> : <Palm judge={judge} />;
}

export function useRoom() {
  const ref = React.useRef<HTMLOListElement>(null);
  const [room, setRoom] = React.useState({ width: 1392, film: 540 });
  React.useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () =>
      setRoom({ width: el.clientWidth, film: Math.round(Math.min(680, Math.max(320, window.innerHeight - 392))) });
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    window.addEventListener("resize", measure);
    return () => {
      watch.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, []);
  return { ref, ...room };
}

function Columns({ judge }: { judge: Judge }) {
  const { w } = useWords();
  const { ref, width, film } = useRoom();
  const [asking, setAsking] = React.useState(false);
  const [playing, setPlaying] = React.useState(false);
  const { clips, cursor, verdicts } = judge;
  const done = judge.open.length === 0;
  const opened = done ? -1 : cursor;

  React.useEffect(() => {
    setAsking(false);
    setPlaying(false);
  }, [cursor]);
  useKeys(judge, {
    ArrowRight: () => judge.step(1),
    ArrowLeft: () => judge.step(-1),
    " ": () => setPlaying((on) => !on),
  });

  const full = Math.round((film * 9) / 16);
  const isShut = (index: number) => verdicts[clips[index]!.id]?.state === "refused" && index !== opened;
  const shut = clips.filter((_, index) => isShut(index)).length;
  const standing = clips.length - shut - (opened >= 0 ? 1 : 0);
  const free = width - GAP * (clips.length - 1) - shut * SHUT - (opened >= 0 ? full : 0);
  const slice = standing ? Math.min(full, free / standing) : 0;

  return (
    <div className="flex h-dvh flex-col bg-background text-foreground">
      <header className="flex h-14 shrink-0 items-center justify-between px-6">
        <Place left={judge.open.length} />
        <div className="flex items-center gap-6">
          <KeyRow />
          <ThumbLink />
        </div>
      </header>
      <main id="main-content" className="flex min-h-0 flex-1 flex-col px-6">
        <div aria-hidden="true" className="mb-5 flex items-center gap-4 text-[14px] font-medium">
          <span>{w.most}</span>
          <span className="h-px flex-1 bg-foreground/20" />
          <span className="text-muted-foreground">{w.least}</span>
        </div>
        <ol ref={ref} className="flex" style={{ gap: GAP }}>
          {clips.map((clip, index) => (
            <Column
              key={clip.id}
              clip={clip}
              index={index}
              judge={judge}
              film={film}
              width={index === opened ? full : isShut(index) ? SHUT : slice}
              open={index === opened}
              shut={isShut(index)}
              asking={asking && index === opened}
              playing={playing && index === opened}
              onAsk={setAsking}
              onPlay={() => setPlaying((on) => !on)}
            />
          ))}
        </ol>
      </main>
      <Shelf judge={judge} shape="bar" />
    </div>
  );
}

function Column({
  clip,
  index,
  judge,
  film,
  width,
  open,
  shut,
  asking,
  playing,
  onAsk,
  onPlay,
}: {
  clip: JudgeClip;
  index: number;
  judge: Judge;
  film: number;
  width: number;
  open: boolean;
  shut: boolean;
  asking: boolean;
  playing: boolean;
  onAsk: (on: boolean) => void;
  onPlay: () => void;
}) {
  const { w, locale } = useWords();
  const reduced = useReducedMotion();
  const verdict = judge.verdicts[clip.id];
  const kept = verdict?.state === "kept";
  const start = judge.startOf(clip);
  const opening = clip.starts[start]!;
  const wait = React.useRef(0);
  const spring = reduced ? { duration: 0 } : ({ type: "spring", duration: 0.34, bounce: 0 } as const);

  return (
    <motion.li
      initial={false}
      animate={{ width, y: kept ? -12 : 0 }}
      transition={spring}
      className="relative min-w-0 shrink-0"
      // Only a pointer that really moves opens a film, not a film that slides under it.
      onPointerMove={(event) => {
        if (open || asking || event.pointerType !== "mouse" || (!event.movementX && !event.movementY)) return;
        window.clearTimeout(wait.current);
        wait.current = window.setTimeout(() => judge.go(index), 90);
      }}
      onPointerLeave={() => window.clearTimeout(wait.current)}
    >
      <div className="relative overflow-hidden rounded-md bg-film" style={{ height: film }}>
        <button
          type="button"
          aria-pressed={open}
          aria-label={`${opening.say} ${kept ? w.kept : ""}`}
          onClick={() => (open ? onPlay() : judge.go(index))}
          onFocus={(event) => event.currentTarget.matches(":focus-visible") && judge.go(index)}
          className="absolute inset-0 rounded-md outline-none focus-visible:ring-3 focus-visible:ring-ring focus-visible:ring-inset"
        >
          <AnimatePresence initial={false} mode="popLayout">
            <motion.span
              key={start}
              className="absolute inset-0"
              initial={reduced ? { opacity: 0 } : { y: "100%" }}
              animate={{ y: 0, opacity: 1 }}
              exit={reduced ? { opacity: 0 } : { y: "-100%" }}
              transition={{ duration: 0.26, ease: EASE_OUT }}
            >
              <Film
                clip={clip}
                start={start}
                full={playing}
                captions={open}
                offset={open ? 0 : index * 0.55}
                className={cn("size-full transition-opacity duration-200", shut && "opacity-30 grayscale")}
              />
            </motion.span>
          </AnimatePresence>
        </button>
        {shut && verdict?.state === "refused" ? (
          <span className="pointer-events-none absolute inset-0 flex items-end justify-center pb-4">
            <span className="rotate-180 text-[14px] font-medium whitespace-nowrap text-film-foreground [text-orientation:sideways] [writing-mode:vertical-rl]">
              {reasonLabel(verdict.reason, locale)}
            </span>
          </span>
        ) : null}
        {kept ? (
          <span className="absolute top-2.5 left-2.5 flex size-7 items-center justify-center rounded-full bg-action text-action-foreground">
            <CheckIcon aria-hidden="true" className="size-4" strokeWidth={3} />
          </span>
        ) : null}
        {open ? (
          <div className="absolute inset-x-0 top-0 bg-linear-to-b from-film/75 to-transparent px-3 pt-3 pb-10 text-film-foreground">
            <StartBars total={clip.starts.length} index={start} className={kept ? "ml-9" : undefined} />
            <button
              type="button"
              onClick={() => judge.other(clip)}
              className="mt-2.5 ml-auto flex h-9 items-center gap-2 rounded-md bg-film/70 px-3 text-[14px] font-medium outline-none hover:bg-film focus-visible:ring-2 focus-visible:ring-film-foreground"
            >
              <RotateCcwIcon aria-hidden="true" className="size-4" />
              {w.other}
              <Key>D</Key>
            </button>
          </div>
        ) : null}
        <AnimatePresence>
          {asking ? (
            <motion.div
              initial={reduced ? { opacity: 0 } : { y: "100%" }}
              animate={{ y: 0, opacity: 1 }}
              exit={reduced ? { opacity: 0 } : { y: "100%" }}
              transition={{ duration: 0.22, ease: EASE_OUT }}
              className="absolute inset-x-0 bottom-0 bg-popover p-3"
            >
              <ReasonPad dense columns={1} onPick={(code) => code && judge.refuse(code, clip.id)} onCancel={() => onAsk(false)} />
            </motion.div>
          ) : null}
        </AnimatePresence>
      </div>

      {shut ? null : (
        <div className="pt-3" style={{ width }}>
          <p
            className={cn(
              "font-semibold",
              open
                ? "text-[23px] leading-[1.16] tracking-[-0.02em]"
                : "line-clamp-5 text-[15px] leading-[1.24] tracking-[-0.005em]",
            )}
          >
            {opening.say}
          </p>
          <p className={cn("mt-1.5 text-foreground/80", open ? "text-[16px] leading-[1.4]" : "text-[13px] leading-[1.38]")}>
            {opening.why}
          </p>
          {open ? (
            <div className="mt-3 flex gap-2">
              <Button
                variant="outline"
                className="h-10 flex-1 text-[15px]"
                aria-expanded={asking}
                // Press, slide to the reason, let go: one gesture. A plain click works too.
                onPointerDown={(event) => {
                  if (event.pointerType !== "mouse" || asking) return;
                  onAsk(true);
                  const release = (up: PointerEvent) => {
                    const under = document.elementFromPoint(up.clientX, up.clientY)?.closest("button");
                    if (under?.closest("[data-reasons]")) under.click();
                  };
                  window.addEventListener("pointerup", release, { once: true });
                }}
                onClick={(event) => event.detail === 0 && onAsk(!asking)}
              >
                {w.refuse}
              </Button>
              <Button className="h-10 flex-1 text-[15px]" onClick={() => judge.keep(clip.id)}>
                {w.keep}
                <Key>G</Key>
              </Button>
            </div>
          ) : null}
        </div>
      )}
    </motion.li>
  );
}

const ANSWER = 88;

/**
 * The same wall in the palm: ten slices under the thumb, one film above. Sliding along
 * the slices opens each film in turn; the film is pushed up to keep, pulled down to refuse.
 */
function Palm({ judge }: { judge: Judge }) {
  const { w } = useWords();
  const reduced = useReducedMotion();
  const [asking, setAsking] = React.useState(false);
  const { clip, cursor } = judge;
  const start = judge.startOf(clip);
  const opening = clip.starts[start]!;
  const y = useMotionValue(0);
  const up = useTransform(y, [-ANSWER, -20], [1, 0], { clamp: true });
  const down = useTransform(y, [20, ANSWER], [0, 1], { clamp: true });
  React.useEffect(() => {
    setAsking(false);
    y.jump(0);
  }, [cursor, y]);
  useKeys(judge, { ArrowRight: () => judge.step(1), ArrowLeft: () => judge.step(-1) });

  return (
    <div className="flex h-dvh flex-col bg-background text-foreground">
      <header className="flex h-13 shrink-0 items-center px-4">
        <Place left={judge.open.length} />
      </header>
      <main id="main-content" className="flex min-h-0 flex-1 flex-col">
        <div className="relative min-h-0 flex-1 overflow-hidden">
          {/* What the finger is about to answer waits behind the film. */}
          <motion.p
            style={{ opacity: up }}
            className="absolute inset-x-0 bottom-0 flex h-22 items-center justify-center gap-2 text-[20px] font-semibold text-primary"
          >
            <CheckIcon aria-hidden="true" className="size-6" strokeWidth={3} />
            {w.keep}
          </motion.p>
          <motion.p
            style={{ opacity: down }}
            className="absolute inset-x-0 top-0 flex h-22 items-center justify-center text-[20px] font-semibold text-destructive"
          >
            {w.refuse}
          </motion.p>
          <motion.div
            drag="y"
            dragConstraints={{ top: 0, bottom: 0 }}
            dragElastic={0.6}
            style={{ y, touchAction: "none" }}
            onDragEnd={(_, info) => {
              if (info.offset.y < -ANSWER || info.velocity.y < -600) judge.keep();
              else if (info.offset.y > ANSWER || info.velocity.y > 600) setAsking(true);
            }}
            className="absolute inset-0 overflow-hidden bg-film"
          >
            <Film key={clip.id} clip={clip} start={start} captions className="size-full [--caption-top:72%]" />
            <div className="absolute inset-x-0 top-0 flex items-center gap-4 bg-linear-to-b from-film/70 to-transparent px-4 pt-3 pb-8 text-film-foreground">
              <StartBars total={clip.starts.length} index={start} className="flex-1" />
              <button
                type="button"
                onClick={() => judge.other()}
                className="flex h-11 items-center gap-2 rounded-md bg-film/70 px-3.5 text-[15px] font-medium outline-none focus-visible:ring-2 focus-visible:ring-film-foreground"
              >
                <RotateCcwIcon aria-hidden="true" className="size-4" />
                {w.other}
              </button>
            </div>
          </motion.div>
          <AnimatePresence>
            {asking ? (
              <motion.div
                initial={reduced ? { opacity: 0 } : { y: "100%" }}
                animate={{ y: 0, opacity: 1 }}
                exit={reduced ? { opacity: 0 } : { y: "100%" }}
                transition={{ duration: 0.24, ease: EASE_OUT }}
                className="absolute inset-x-0 bottom-0 z-10 bg-popover px-4 pt-3 pb-2"
              >
                {/* The sheet already frames the question: a second frame around it would be cut by its edge. */}
                <ReasonPad
                  dense
                  className="ring-offset-0 focus-visible:ring-0"
                  onPick={(code) => code && judge.refuse(code)}
                  onCancel={() => setAsking(false)}
                />
              </motion.div>
            ) : null}
          </AnimatePresence>
        </div>
        <div aria-live="polite" className="min-h-32 shrink-0 px-4 pt-3">
          <h2
            className={cn(
              "font-[650] tracking-[-0.018em]",
              opening.say.length > 90 ? "text-[19px] leading-[1.16]" : "text-[23px] leading-[1.14]",
            )}
          >
            {opening.say}
          </h2>
          <p className="mt-1.5 text-[15px] leading-[1.35] text-foreground/80">{opening.why}</p>
        </div>
        <div className="grid shrink-0 grid-cols-2 gap-2 px-4 pt-2">
          <Button variant="outline" className="h-12 text-[16px] max-md:h-12" aria-expanded={asking} onClick={() => setAsking(!asking)}>
            {w.refuse}
          </Button>
          <Button className="h-12 text-[16px] max-md:h-12" onClick={() => judge.keep()}>
            {w.keep}
          </Button>
        </div>
        <Strip judge={judge} />
      </main>
      <Shelf judge={judge} shape="bar" />
    </div>
  );
}

/** The ten slices, small enough for one thumb to cross them in one move. */
function Strip({ judge }: { judge: Judge }) {
  const { w } = useWords();
  const reduced = useReducedMotion();
  const { clip, clips, cursor, verdicts } = judge;
  const pick = (event: React.PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const index = Math.floor(((event.clientX - box.left) / box.width) * TOTAL);
    const next = Math.min(TOTAL - 1, Math.max(0, index));
    if (next !== cursor) judge.go(next);
  };
  return (
    <div
      role="slider"
      tabIndex={0}
      data-own-keys
      aria-label={w.strip}
      aria-valuemin={1}
      aria-valuemax={TOTAL}
      aria-valuenow={cursor + 1}
      aria-valuetext={clip.starts[judge.startOf(clip)]!.say}
      onKeyDown={(event) => {
        if (event.key === "ArrowRight") judge.step(1);
        else if (event.key === "ArrowLeft") judge.step(-1);
      }}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        pick(event);
      }}
      onPointerMove={(event) => event.currentTarget.hasPointerCapture(event.pointerId) && pick(event)}
      className="mt-2 flex h-27 shrink-0 touch-none items-end gap-1 px-4 pb-3 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
    >
      {clips.map((one, index) => {
        const verdict = verdicts[one.id];
        const here = index === cursor;
        const gone = verdict?.state === "refused";
        return (
          <motion.span
            key={one.id}
            initial={false}
            animate={{ flexGrow: here ? 1.8 : gone ? 0.42 : 1, y: verdict?.state === "kept" ? -10 : 0 }}
            transition={reduced ? { duration: 0 } : { type: "spring", duration: 0.26, bounce: 0 }}
            className={cn(
              "relative h-20 min-w-0 basis-0 overflow-hidden rounded-sm bg-film",
              here && "z-10 outline-2 outline-offset-2 outline-foreground",
            )}
          >
            <Film
              clip={one}
              start={judge.startOf(one)}
              offset={index * 0.55}
              className={cn("pointer-events-none size-full", gone && "opacity-30 grayscale")}
            />
            {verdict?.state === "kept" ? (
              <span className="absolute inset-x-0 top-1 flex justify-center">
                <span className="flex size-5 items-center justify-center rounded-full bg-action text-action-foreground">
                  <CheckIcon aria-hidden="true" className="size-3" strokeWidth={3.5} />
                </span>
              </span>
            ) : null}
          </motion.span>
        );
      })}
    </div>
  );
}
