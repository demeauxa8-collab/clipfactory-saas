"use client";

import * as React from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { CheckIcon, RotateCcwIcon } from "lucide-react";
import { Key } from "@/components/agency/clip-desk";
import { ReasonPad } from "@/components/agency/reason-pad";
import { reasonLabel } from "@/components/agency/reasons";
import { Button } from "@/components/workspace/ui/button";
import { cn } from "@/lib/utils";
import type { JudgeClip } from "../_data/clips";
import { Film } from "./film";
import { EASE_OUT, KeyRow, Place, Shelf, StartBars, useWide } from "./pieces";
import { useJudge, useKeys, type Judge } from "./store";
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
  return (
    <div data-judge="wall">
      {wide ? <Columns judge={judge} /> : <p>…</p>}
    </div>
  );
}

function useRoom() {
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
        <KeyRow />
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
            <span className="rotate-180 text-[14px] font-medium whitespace-nowrap text-film-foreground [writing-mode:vertical-rl]">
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
            {clip.why}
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
