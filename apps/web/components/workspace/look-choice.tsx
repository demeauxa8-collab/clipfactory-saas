"use client";

import * as React from "react";
import { RadioMark } from "@/components/workspace/ui/radio-mark";
import { useI18n } from "@/lib/i18n/client";
import { LOOKS, type Look } from "@/lib/workspace/looks";

/**
 * The same picture written three ways: chosen by looking, not by reading.
 * Native radios, as in Segmented. After @uiarc/radio-cards.
 */
export function LookChoice({
  name,
  value,
  onChange,
}: {
  name: string;
  value: Look;
  onChange: (look: Look) => void;
}) {
  const { t } = useI18n();
  return (
    <fieldset className="min-w-0 max-md:w-full">
      <legend className="mb-1.5 text-[14px] font-medium">{t("ws.launch.look")}</legend>
      <div className="grid grid-cols-[repeat(3,132px)] gap-2.5 max-md:grid-cols-3 max-md:gap-2">
        {LOOKS.map((look) => (
          <LookTile key={look} look={look} name={name} checked={look === value} onChange={() => onChange(look)} />
        ))}
      </div>
    </fieldset>
  );
}

function LookTile({
  look,
  name,
  checked,
  onChange,
}: {
  look: Look;
  name: string;
  checked: boolean;
  onChange: () => void;
}) {
  const { t } = useI18n();
  const film = React.useRef<HTMLVideoElement>(null);
  /** Shows how the words arrive: as long as it is pointed at, once when it is chosen. */
  function play(again: boolean) {
    const video = film.current;
    if (!video || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    video.loop = again;
    // Refused or interrupted by a pause: the still picture already says it.
    video.play().catch(() => {});
  }
  return (
    <label
      className="relative block"
      onPointerEnter={(event) => {
        if (event.pointerType === "mouse") play(true);
      }}
      onPointerLeave={() => {
        if (film.current) film.current.loop = false;
      }}
    >
      <input
        type="radio"
        name={name}
        value={look}
        checked={checked}
        onChange={() => {
          onChange();
          play(false);
        }}
        className="peer absolute inset-0 z-10 size-full cursor-pointer opacity-0"
      />
      <span className="relative block overflow-hidden rounded-md ring-1 ring-input transition-shadow duration-150 peer-checked:ring-2 peer-checked:ring-primary peer-focus-visible:ring-2 peer-focus-visible:ring-ring peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-surface">
        <video
          ref={film}
          src={`/media/looks/${look}.mp4`}
          poster={`/media/looks/${look}.webp`}
          width={480}
          height={272}
          muted
          playsInline
          preload="none"
          aria-hidden="true"
          tabIndex={-1}
          className="block h-auto w-full"
        />
      </span>
      <span className="mt-2 flex items-center gap-1.5 text-[13px] text-muted-foreground peer-checked:font-medium peer-checked:text-foreground">
        <RadioMark checked={checked} />
        {t(`ws.launch.looks.${look}`)}
      </span>
    </label>
  );
}
