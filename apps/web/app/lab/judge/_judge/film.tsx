"use client";

import * as React from "react";
import { useReducedMotion } from "motion/react";
import { cn } from "@/lib/utils";
import type { JudgeClip } from "../_data/clips";
import { captionLines, timeWords, type Word } from "../_data/timing";

/** The lab's camera asks every film to hold one moment: `dispatchEvent(new CustomEvent("judge:freeze", { detail: 1.4 }))`. */
const FREEZE = "judge:freeze";

/**
 * A film that leaves the screen lets go of its download. A removed <video> keeps its
 * connection until the browser collects it: after five quick answers there is none left,
 * and the next films stay black.
 */
function useRelease(film: React.RefObject<HTMLVideoElement | null>, src: string) {
  React.useEffect(() => {
    const el = film.current;
    if (!el) return;
    if (!el.hasAttribute("src")) el.src = src;
    return () => {
      el.pause();
      el.removeAttribute("src");
      el.load();
    };
  }, [film, src]);
}

/** The other openings of the clip one is on, fetched before they are asked for: the change has to be instant. */
export function useAhead(clip: JudgeClip) {
  React.useEffect(() => {
    const stop = new AbortController();
    const wait = window.setTimeout(() => {
      for (const one of clip.starts) void fetch(one.film, { signal: stop.signal }).catch(() => undefined);
    }, 400);
    return () => {
      window.clearTimeout(wait);
      stop.abort();
    };
  }, [clip]);
}

/**
 * A clip as it is posted. At rest its opening plays by itself, again and again; `full`
 * goes on with the body, which is the same film whatever the opening. The parent sets
 * the size: a 9:16 box shows the whole frame, a narrower one keeps the face.
 */
export function Film({
  clip,
  start,
  full = false,
  captions = false,
  offset = 0,
  around,
  onTime,
  className,
}: {
  clip: JudgeClip;
  start: number;
  full?: boolean;
  /** The words, as burned in the clip. Off in a slice, where they would be cut. */
  captions?: boolean;
  /** Seconds already played on arrival, so ten films do not cut together. */
  offset?: number;
  /** Plays two seconds either side of this one, again and again: the moment a client spoke about. */
  around?: number;
  onTime?: (seconds: number) => void;
  className?: string;
}) {
  const reduced = useReducedMotion();
  const opening = clip.starts[start]!;
  const head = React.useRef<HTMLVideoElement>(null);
  const body = React.useRef<HTMLVideoElement>(null);
  const [inBody, setInBody] = React.useState(false);
  const [line, setLine] = React.useState<{ words: Word[]; now: number } | null>(null);
  const tell = React.useRef(onTime);
  tell.current = onTime;
  useRelease(head, opening.film);
  useRelease(body, clip.body);

  const lines = React.useMemo(
    () => captionLines([...timeWords(opening.say), ...timeWords(clip.rest, opening.seconds + 0.1)]),
    [opening, clip.rest],
  );

  // Another opening, or the end of a full viewing: back to the first second.
  React.useEffect(() => setInBody(around !== undefined && around > opening.seconds), [opening, full, around]);

  React.useEffect(() => {
    const first = head.current;
    if (!first) return;
    if (reduced) return first.pause();
    if (inBody) {
      first.pause();
      const from = around === undefined ? 0 : Math.max(0, around - 2 - opening.seconds);
      if (body.current) body.current.currentTime = from;
      void body.current?.play().catch(() => undefined);
    } else {
      body.current?.pause();
      if (full) first.currentTime = 0;
      void first.play().catch(() => undefined);
    }
  }, [inBody, full, opening, reduced, around]);

  React.useEffect(() => {
    const film = body.current;
    if (!film || around === undefined) return;
    const again = () => {
      if (film.currentTime > around + 2 - opening.seconds) film.currentTime = Math.max(0, around - 2 - opening.seconds);
    };
    film.addEventListener("timeupdate", again);
    return () => film.removeEventListener("timeupdate", again);
  }, [around, opening]);

  // One clock for the captions and for whoever asks what second it is.
  React.useEffect(() => {
    if (!captions && !tell.current) return;
    let frame = 0;
    let shown = "";
    const tick = () => {
      const at = inBody ? opening.seconds + (body.current?.currentTime ?? 0) : (head.current?.currentTime ?? 0);
      tell.current?.(at);
      if (captions) {
        const words = lines.find((entry) => at >= entry[0]!.from - 0.05 && at < entry.at(-1)!.to + 0.12);
        const now = words ? words.findLastIndex((word) => at >= word.from) : -1;
        const id = words ? `${words[0]!.from}-${now}` : "";
        if (id !== shown) {
          shown = id;
          setLine(words ? { words, now: Math.max(0, now) } : null);
        }
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [captions, inBody, lines, opening]);

  React.useEffect(() => {
    const hold = (event: Event) => {
      const at = (event as CustomEvent<number>).detail;
      const first = head.current;
      if (!first) return;
      first.pause();
      body.current?.pause();
      if (full && at > opening.seconds) {
        setInBody(true);
        requestAnimationFrame(() => {
          body.current?.pause();
          if (body.current) body.current.currentTime = at - opening.seconds;
        });
      } else first.currentTime = at % opening.seconds;
    };
    window.addEventListener(FREEZE, hold);
    return () => window.removeEventListener(FREEZE, hold);
  }, [full, opening]);

  const media = "absolute inset-0 size-full object-cover";
  const style = { objectPosition: opening.focus };
  return (
    <div
      className={cn("judge-film relative overflow-hidden bg-film bg-cover", className)}
      // The first picture holds the place while the film loads.
      style={{ backgroundImage: `url(${opening.poster})`, backgroundPosition: opening.focus }}
    >
      <video
        key={opening.film}
        ref={head}
        src={opening.film}
        poster={opening.poster}
        muted
        playsInline
        autoPlay={!reduced}
        loop={!full}
        preload="auto"
        aria-label={opening.say}
        onLoadedMetadata={(event) => {
          if (offset && !full) event.currentTarget.currentTime = offset % opening.seconds;
        }}
        onEnded={() => setInBody(true)}
        className={media}
        style={style}
      />
      {full ? (
        <video
          key={clip.body}
          ref={body}
          src={clip.body}
          muted
          playsInline
          preload="auto"
          aria-hidden="true"
          onEnded={(event) => {
            if (around === undefined) return setInBody(false);
            event.currentTarget.currentTime = Math.max(0, around - 2 - opening.seconds);
            void event.currentTarget.play().catch(() => undefined);
          }}
          className={cn(media, !inBody && "opacity-0")}
          style={style}
        />
      ) : null}
      {captions && line ? (
        <p aria-hidden="true" className="judge-caption">
          {line.words.map((word, index) => (
            <span key={word.from} data-said={index === line.now ? "" : undefined}>
              {word.text}{" "}
            </span>
          ))}
        </p>
      ) : null}
    </div>
  );
}
