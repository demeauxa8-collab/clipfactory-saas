"use client";

// A row of examples to switch between. Behaviour from Arc UI's Segmented Control
// (MIT): one tab stop, arrow keys, Home and End. Its gliding highlight needs an
// animation library; here the pressed segment simply lights up.

import type { KeyboardEvent } from "react";

import s from "./stage.module.css";

export function Presets({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { id: string; label: string }[];
  /** Undefined once the reader has moved away from every example. */
  value: string | undefined;
  onChange: (id: string) => void;
}) {
  const current = options.findIndex((option) => option.id === value);
  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const last = options.length - 1;
    const next = {
      ArrowRight: current >= last ? 0 : current + 1,
      ArrowLeft: current <= 0 ? last : current - 1,
      Home: 0,
      End: last,
    }[event.key];
    const option = next === undefined ? undefined : options[next];
    if (!option) return;
    event.preventDefault();
    onChange(option.id);
    event.currentTarget.querySelectorAll("button")[next!]?.focus();
  };
  return (
    <div className={s.presets} role="group" aria-label={label} onKeyDown={onKey}>
      {options.map((option, i) => (
        <button
          key={option.id}
          type="button"
          aria-pressed={i === current}
          tabIndex={i === Math.max(0, current) ? 0 : -1}
          onClick={() => onChange(option.id)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
