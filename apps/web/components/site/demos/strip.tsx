"use client";

// A strip with one or two handles: seconds of an extract, views of a clip.
// Mechanics from KokonutUI's Clip Trimmer (MIT): the pointer is captured on the
// strip, a press anywhere takes the nearest handle, arrow keys, Home and End step
// it, a ruler runs under it and what is left out stays dimmed.

import { useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";

import s from "./strip.module.css";

export type Grip = {
  id: string;
  /** Position on the strip, 0 to 100. */
  at: number;
  label: string;
  /** What a screen reader says for this position. */
  text: string;
  chip: string;
  now: number;
  min: number;
  max: number;
};

export function Strip({
  grips,
  lit,
  ticks,
  onDrag,
  onStep,
  children,
}: {
  grips: Grip[];
  /** The part that counts, from and to, 0 to 100. */
  lit: [number, number];
  ticks: { at: number; label?: string }[];
  onDrag: (id: string, at: number) => void;
  onStep: (id: string, step: number | "first" | "last") => void;
  children?: ReactNode;
}) {
  const strip = useRef<HTMLDivElement>(null);
  const [held, setHeld] = useState<string | null>(null);

  const place = (clientX: number) => {
    const box = strip.current?.getBoundingClientRect();
    return box ? Math.min(100, Math.max(0, ((clientX - box.left) / box.width) * 100)) : 0;
  };
  const onDown = (event: PointerEvent<HTMLDivElement>) => {
    if (!event.isPrimary || event.button !== 0) return;
    const grip = (event.target as HTMLElement).closest<HTMLElement>("[data-grip]");
    const at = place(event.clientX);
    const id = grip?.dataset.grip ?? grips.reduce((near, item) => (Math.abs(item.at - at) < Math.abs(near.at - at) ? item : near)).id;
    event.currentTarget.setPointerCapture(event.pointerId);
    grip?.focus({ preventScroll: true });
    setHeld(id);
    if (!grip) onDrag(id, at);
  };
  const onKey = (id: string) => (event: KeyboardEvent) => {
    const step = ({ ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, Home: "first", End: "last" } as const)[event.key as "Home"];
    if (step === undefined) return;
    event.preventDefault();
    onStep(id, step);
  };
  const release = () => setHeld(null);

  return (
    <div className={s.wrap}>
      <div
        ref={strip}
        className={s.strip}
        data-held={held ?? undefined}
        style={{ "--from": lit[0], "--to": lit[1] } as CSSProperties}
        onPointerDown={onDown}
        onPointerMove={(event) => {
          if (held) onDrag(held, place(event.clientX));
        }}
        onPointerUp={release}
        onPointerCancel={release}
        onLostPointerCapture={release}
      >
        {children}
        <span className={s.lit} aria-hidden="true" />
        {grips.map((grip) => (
          <span key={grip.id} className={s.grip} style={{ "--at": grip.at } as CSSProperties}>
            <span
              className={s.handle}
              data-grip={grip.id}
              role="slider"
              tabIndex={0}
              aria-label={grip.label}
              aria-valuemin={grip.min}
              aria-valuemax={grip.max}
              aria-valuenow={grip.now}
              aria-valuetext={grip.text}
              onKeyDown={onKey(grip.id)}
            >
              <span className={s.chip} aria-hidden="true">
                {grip.chip}
              </span>
            </span>
          </span>
        ))}
      </div>
      <div className={s.ruler} aria-hidden="true">
        {ticks.map((tick) => (
          <span key={tick.at} data-end={tick.at > 96 || undefined} style={{ left: `${tick.at}%` }}>
            {tick.label}
          </span>
        ))}
      </div>
    </div>
  );
}
