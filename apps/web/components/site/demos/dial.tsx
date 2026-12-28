"use client";

// One number the reader sets by sliding: what it is, its value in big figures, the
// slider, and what stands under it.

import type { CSSProperties } from "react";

import s from "./dial.module.css";

export function Dial({
  label,
  unit,
  note,
  value,
  min,
  max,
  step,
  onChange,
}: {
  label: string;
  unit: string;
  note: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (value: number) => void;
}) {
  return (
    <label className={s.dial} style={{ "--at": (value - min) / (max - min) } as CSSProperties}>
      <span>{label}</span>
      <strong>
        {value} <small>{unit}</small>
      </strong>
      <input type="range" min={min} max={max} step={step} value={value} onChange={(event) => onChange(event.target.valueAsNumber)} />
      <small className={s.note}>{note}</small>
    </label>
  );
}
