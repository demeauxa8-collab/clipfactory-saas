"use client";

// A number the reader can change: its label on the left, the field on the right.
// Native fields: they bring the phone's number pad and need no library.

import { useId } from "react";

import s from "./fields.module.css";

export function NumberField({
  label,
  unit,
  unitFirst = false,
  value,
  min = 0,
  max,
  step = 1,
  onChange,
}: {
  label: string;
  unit: string;
  /** English writes $5 where French writes 5 $. */
  unitFirst?: boolean;
  value: number;
  min?: number;
  max?: number;
  step?: number;
  onChange: (value: number) => void;
}) {
  const id = useId();
  const sign = <span aria-hidden="true">{unit}</span>;
  return (
    <div className={s.field}>
      <label htmlFor={id}>{label}</label>
      <span className={s.box} data-unit-first={unitFirst || undefined}>
        {unitFirst ? sign : null}
        <input
          id={id}
          type="number"
          inputMode="decimal"
          min={min}
          max={max}
          step={step}
          value={Number.isNaN(value) ? "" : value}
          onChange={(event) => onChange(event.target.valueAsNumber)}
          onFocus={(event) => event.target.select()}
        />
        {unitFirst ? null : sign}
      </span>
    </div>
  );
}
