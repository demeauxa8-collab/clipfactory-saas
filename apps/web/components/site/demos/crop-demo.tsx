"use client";

// Drag a vertical frame over a wide image and see what the phone gets. Mechanics
// from KokonutUI's Focal Point Picker (MIT): a window over the picture, a huge
// shadow that dims what is lost, arrow keys, a preview fed by the same image.
// The people in the photograph are not ClipFactory customers: no name, no quote.

import { Check, X } from "lucide-react";
import Image from "next/image";
import { useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from "react";

import type { CropDemoCopy } from "@/content/article";
import { clampCentre, KEPT } from "@/lib/crop";

import s from "./crop-demo.module.css";
import { Presets } from "./presets";
import { Stage } from "./stage";

const PHOTO = "/media/podcast/stage-wide.jpg";
const SIZES = "(min-width: 980px) 940px, 100vw";
const STEP = 0.02;

export function CropDemo({ copy }: { copy: CropDemoCopy }) {
  const start = copy.presets[0]?.at ?? 0.5;
  const [centre, setCentre] = useState(start);
  const [whole, setWhole] = useState(false);
  const [held, setHeld] = useState(false);
  const picture = useRef<HTMLDivElement>(null);

  const zone = copy.zones.find((item) => centre <= item.to) ?? copy.zones.at(-1)!;
  const verdict = whole ? { ok: true, text: copy.whole } : zone;
  const preset = whole ? copy.presets.find((item) => item.at === undefined) : copy.presets.find((item) => item.at === centre);

  const place = (value: number) => {
    setWhole(false);
    setCentre(clampCentre(value));
  };
  const follow = (event: PointerEvent) => {
    const box = picture.current?.getBoundingClientRect();
    if (box) place((event.clientX - box.left) / box.width);
  };
  const onKey = (event: KeyboardEvent) => {
    const next = { ArrowLeft: centre - STEP, ArrowDown: centre - STEP, ArrowRight: centre + STEP, ArrowUp: centre + STEP, Home: 0, End: 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    place(next);
  };

  return (
    <Stage
      title={copy.title}
      label={copy.label}
      controls={
        <Presets
          label={copy.presetsLabel}
          options={copy.presets}
          value={preset?.id}
          onChange={(id) => {
            const chosen = copy.presets.find((item) => item.id === id);
            if (chosen?.at === undefined) setWhole(true);
            else place(chosen.at);
          }}
        />
      }
    >
      <div className={s.table} data-whole={whole || undefined} style={{ "--centre": centre, "--kept": KEPT } as CSSProperties}>
        <div
          ref={picture}
          className={s.picture}
          data-held={held || undefined}
          onPointerDown={(event) => {
            if (!event.isPrimary || event.button !== 0) return;
            event.currentTarget.setPointerCapture(event.pointerId);
            setHeld(true);
            follow(event);
          }}
          onPointerMove={(event) => {
            if (held) follow(event);
          }}
          onPointerUp={() => setHeld(false)}
          onPointerCancel={() => setHeld(false)}
          onLostPointerCapture={() => setHeld(false)}
        >
          <Image src={PHOTO} alt={copy.alt} fill sizes={SIZES} draggable={false} priority />
          <span
            className={s.window}
            role="slider"
            tabIndex={0}
            aria-label={copy.handle}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(((centre - KEPT / 2) / (1 - KEPT)) * 100)}
            aria-valuetext={verdict.text}
            onKeyDown={onKey}
          />
        </div>
        <div className={s.side}>
          <div className={s.phone}>
            <p>{copy.screen}</p>
            <div className={s.screen}>
              <span className={s.kept}>
                <Image src={PHOTO} alt="" fill sizes={SIZES} draggable={false} />
              </span>
            </div>
          </div>
          <p className={s.verdict} role="status" data-ok={verdict.ok}>
            {verdict.ok ? <Check aria-hidden="true" /> : <X aria-hidden="true" />}
            {verdict.text}
          </p>
        </div>
      </div>
    </Stage>
  );
}
