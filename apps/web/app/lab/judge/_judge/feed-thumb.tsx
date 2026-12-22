"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { animate, motion, useMotionValue, useReducedMotion } from "motion/react";
import { ArrowDownIcon, ChevronUpIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { CLIPS } from "../_data/clips";
import { lengthOf } from "./back";
import { Film } from "./film";
import { TOTAL, useWide } from "./pieces";
import { keepThumb, useScene, type Left } from "./thumb";
import { useWords } from "./words";

/**
 * The ten clips as a stranger meets them: no sentence, no reason, no button but leaving.
 * The screen only remembers the second one leaves, and the wall shows it afterwards.
 */
export function FeedThumb() {
  const { w } = useWords();
  const wide = useWide();
  const router = useRouter();
  const to = useScene();
  const reduced = useReducedMotion();
  const [index, setIndex] = React.useState(0);
  const left = React.useRef<Left>({});
  const now = React.useRef(0);
  const y = useMotionValue(0);
  const clip = CLIPS[index]!;
  const next = CLIPS[index + 1];

  const go = React.useRef<(at: number | null) => void>(() => undefined);
  go.current = async (at) => {
    left.current[clip.id] = at === null ? null : Math.round(at * 10) / 10;
    if (!reduced) await animate(y, -window.innerHeight, { type: "spring", duration: 0.34, bounce: 0 });
    if (next) {
      setIndex(index + 1);
      y.jump(0);
    } else {
      keepThumb(left.current);
      router.push(to("wall", "thumb", { mine: "1" }));
    }
  };

  React.useEffect(() => {
    const listen = (event: KeyboardEvent) => {
      if (event.key !== "ArrowDown" || event.repeat) return;
      event.preventDefault();
      go.current(now.current);
    };
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);

  const total = lengthOf(clip);
  return (
    <main id="main-content" className="relative h-dvh overflow-hidden bg-film text-film-foreground">
      <motion.div
        drag="y"
        dragConstraints={{ top: 0, bottom: 0 }}
        dragElastic={{ top: 1, bottom: 0.1 }}
        style={{ y, touchAction: "none" }}
        onDragEnd={(_, info) => {
          if (info.offset.y < -90 || info.velocity.y < -500) go.current(now.current);
        }}
        className="absolute inset-0"
      >
        {[clip, next].map((one, place) =>
          one ? (
            <div key={one.id} className="absolute inset-x-0 flex h-full justify-center" style={{ top: `${place * 100}%` }}>
              <Film
                clip={one}
                start={0}
                full={place === 0}
                captions={place === 0}
                onTime={
                  place === 0
                    ? (seconds) => {
                        // The body has played out: nobody left this one.
                        if (seconds < now.current - 3 && now.current > total - 1) go.current(null);
                        now.current = seconds;
                      }
                    : undefined
                }
                className={wide ? "aspect-[9/16] h-full" : "size-full"}
              />
            </div>
          ) : null,
        )}
      </motion.div>
      <header className="pointer-events-none absolute inset-x-0 top-0 flex items-start justify-between gap-4 bg-linear-to-b from-film/80 to-transparent px-4 pt-[max(0.75rem,env(safe-area-inset-top))] pb-10 md:px-6 md:pt-5">
        <div>
          <p className="text-[16px] font-semibold">
            {w.thumb} <span className="ml-1 font-normal">{w.place(index, TOTAL)}</span>
          </p>
          <p className="mt-1 max-w-[30ch] text-[15px] leading-snug text-pretty">{w.thumbHow}</p>
        </div>
        <Link
          href={to("wall")}
          className="pointer-events-auto -mt-2.5 flex h-11 shrink-0 items-center rounded-md px-3 text-[15px] outline-none hover:bg-film-foreground/12 focus-visible:ring-2 focus-visible:ring-film-foreground max-md:-mr-3"
        >
          {w.pause}
        </Link>
      </header>
      {wide ? (
        <Button
          variant="outline"
          className="absolute bottom-8 left-1/2 ml-[calc(50dvh*9/16+2rem)] h-12 border-film-foreground/30 bg-film px-5 text-[16px] text-film-foreground hover:bg-film-foreground/12"
          onClick={() => go.current(now.current)}
        >
          {w.thumbLeave}
          <ArrowDownIcon aria-hidden="true" />
        </Button>
      ) : (
        <p className="pointer-events-none absolute inset-x-0 bottom-0 flex items-center justify-center gap-1.5 bg-linear-to-t from-film/80 to-transparent pt-10 pb-[max(1.25rem,env(safe-area-inset-bottom))] text-[15px]">
          <ChevronUpIcon aria-hidden="true" className="size-4" />
          {w.scroll}
        </p>
      )}
    </main>
  );
}
