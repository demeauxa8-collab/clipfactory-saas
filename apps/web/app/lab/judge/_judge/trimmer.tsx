"use client";

/**
 * Clip Trimmer, by @dorianbaffier for KokonutUI (MIT, https://kokonutui.com), from
 * `npx shadcn@latest add @kokonutui/clip-trimmer`. Kept: the handles, the snap to whole
 * seconds, the keys. Changed: real frames of the clip, room on both sides taken from the
 * episode, a pin where the client spoke, the theme's colours, and a vertical one that
 * runs along the film.
 */
import * as React from "react";
import { cn } from "@/lib/utils";
import { useWords } from "./words";

/** What the episode still has before and after the clip, within reach of a handle. */
const BEFORE = 2;
const AFTER = 4;
const SHORTEST = 3;
const SNAP_PX = 5;
/** Pictures in the strip that ops/agency-lab/openings.mjs makes of each clip. */
const FRAMES = 12;

export type Cut = { start: number; end: number };
const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

export const clock = (seconds: number) => {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
};

export function Trimmer({
  seconds,
  cut,
  onCut,
  strip,
  pin,
  axis = "x",
  className,
}: {
  seconds: number;
  /** In seconds of the clip as it was sent: a start below 0 reaches back into the episode. */
  cut: Cut;
  onCut: (cut: Cut) => void;
  strip?: string;
  pin?: number;
  axis?: "x" | "y";
  className?: string;
}) {
  const { w, locale } = useWords();
  const room = BEFORE + seconds + AFTER;
  const box = React.useRef<HTMLDivElement>(null);
  const held = React.useRef<{ part: keyof Cut; at: number; from: Cut } | null>(null);
  const [active, setActive] = React.useState<keyof Cut | null>(null);
  const across = axis === "x";

  const perSecond = () => {
    const rect = box.current?.getBoundingClientRect();
    return ((across ? rect?.width : rect?.height) || 1) / room;
  };
  const place = (part: keyof Cut, to: number, from = cut) => {
    const whole = Math.round(to);
    const snapped = Math.abs(whole - to) * perSecond() < SNAP_PX ? whole : Math.round(to * 10) / 10;
    onCut(
      part === "start"
        ? { ...from, start: clamp(snapped, -BEFORE, from.end - SHORTEST) }
        : { ...from, end: clamp(snapped, from.start + SHORTEST, seconds + AFTER) },
    );
  };
  const share = (at: number) => `${((at + BEFORE) / room) * 100}%`;
  const gain = (part: keyof Cut) => (part === "start" ? -cut.start : cut.end - seconds);
  const label = (part: keyof Cut) => {
    const value = Math.round(gain(part) * 10) / 10;
    return value ? `${value > 0 ? "+" : "−"} ${w.seconds(Math.abs(value))}` : "";
  };

  return (
    <div ref={box} className={cn("relative touch-none select-none", across ? "h-16" : "w-12", className)}>
      <div className="absolute inset-0 overflow-hidden rounded-md bg-track">
        {strip ? (
          <div
            aria-hidden="true"
            className={cn("absolute flex", across ? "inset-y-0" : "inset-x-0 flex-col")}
            style={across ? { left: share(0), width: `${(seconds / room) * 100}%` } : { top: share(0), height: `${(seconds / room) * 100}%` }}
          >
            {Array.from({ length: FRAMES }, (_, frame) => (
              <span key={frame} className="relative flex-1 overflow-hidden">
                <span
                  className={cn("absolute aspect-[9/16]", across ? "left-1/2 h-full -translate-x-1/2" : "-top-1/4 w-full")}
                  style={{
                    backgroundImage: `url(${strip})`,
                    backgroundSize: `${FRAMES * 100}% 100%`,
                    backgroundPosition: `${(frame / (FRAMES - 1)) * 100}% 0`,
                  }}
                />
              </span>
            ))}
          </div>
        ) : null}
      </div>
      {/* What the cut leaves out is veiled. */}
      {(["start", "end"] as const).map((part) => (
        <div
          key={part}
          className={cn("absolute bg-background/75", across ? "inset-y-0" : "inset-x-0")}
          style={
            across
              ? part === "start"
                ? { left: 0, width: share(cut.start) }
                : { right: 0, left: share(cut.end) }
              : part === "start"
                ? { top: 0, height: share(cut.start) }
                : { bottom: 0, top: share(cut.end) }
          }
        />
      ))}
      <div
        className={cn("absolute border-action", across ? "inset-y-0 border-y-3" : "inset-x-0 border-x-3")}
        style={
          across
            ? { left: share(cut.start), right: `calc(100% - ${share(cut.end)})` }
            : { top: share(cut.start), bottom: `calc(100% - ${share(cut.end)})` }
        }
      >
        {(["start", "end"] as const).map((part) => (
          <div
            key={part}
            role="slider"
            tabIndex={0}
            data-own-keys
            aria-label={part === "start" ? w.cutStart : w.cutEnd}
            aria-orientation={across ? "horizontal" : "vertical"}
            aria-valuemin={-BEFORE}
            aria-valuemax={Math.round(seconds + AFTER)}
            aria-valuenow={Math.round(cut[part] * 10) / 10}
            aria-valuetext={`${cut[part].toLocaleString(locale, { maximumFractionDigits: 1 })} s`}
            onPointerDown={(event) => {
              if (!event.isPrimary || event.button !== 0) return;
              event.currentTarget.setPointerCapture(event.pointerId);
              held.current = { part, at: across ? event.clientX : event.clientY, from: cut };
              setActive(part);
            }}
            onPointerMove={(event) => {
              const hold = held.current;
              if (!hold) return;
              const by = ((across ? event.clientX : event.clientY) - hold.at) / perSecond();
              place(hold.part, hold.from[hold.part] + by, hold.from);
            }}
            onLostPointerCapture={() => {
              held.current = null;
              setActive(null);
            }}
            onKeyDown={(event) => {
              const by = event.shiftKey ? 1 : 0.1;
              const move = { ArrowLeft: -by, ArrowUp: -by, ArrowRight: by, ArrowDown: by }[event.key];
              if (move === undefined) return;
              event.preventDefault();
              place(part, cut[part] + move);
            }}
            className={cn(
              "absolute flex items-center justify-center bg-action outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background",
              // The strip is the handle's size to see; the finger gets a wider one.
              "after:absolute after:-inset-3",
              across ? "-inset-y-1 w-4 cursor-ew-resize" : "-inset-x-1 h-4 cursor-ns-resize",
              across
                ? part === "start"
                  ? "-left-4 rounded-l-md"
                  : "-right-4 rounded-r-md"
                : part === "start"
                  ? "-top-4 rounded-t-md"
                  : "-bottom-4 rounded-b-md",
            )}
          >
            <span className={cn("rounded-full bg-action-foreground/80", across ? "h-5 w-[3px]" : "h-[3px] w-4")} />
            {label(part) ? (
              <span
                className={cn(
                  "absolute rounded-sm bg-action px-1.5 py-0.5 text-[13px] font-medium whitespace-nowrap text-action-foreground tabular-nums",
                  across ? "-top-8" : "right-full mr-2",
                  active === part && "font-semibold",
                )}
              >
                {label(part)}
              </span>
            ) : null}
          </div>
        ))}
      </div>
      {pin !== undefined ? (
        <span
          aria-hidden="true"
          className={cn("absolute bg-foreground", across ? "-inset-y-2 w-0.5" : "-inset-x-1.5 h-0.5")}
          style={across ? { left: share(pin) } : { top: share(pin) }}
        >
          <span
            className={cn(
              "absolute size-2.5 rounded-full bg-foreground",
              across ? "-top-1 left-1/2 -translate-x-1/2" : "top-1/2 -left-1 -translate-y-1/2",
            )}
          />
        </span>
      ) : null}
    </div>
  );
}
