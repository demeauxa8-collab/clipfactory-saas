"use client";

// The same video, billed by the minute and billed by the clip. Fields left, result
// right like incident.io's and beehiiv's calculators (kept references); each month
// is drawn as what it holds: lit is what this video takes.

import { useState } from "react";

import type { VersusDemoCopy } from "@/content/article";
import type { SiteLocale } from "@/content/pages";
import { costOf, crossing, VIDEO, type Month } from "@/lib/versus";

import { Stage } from "./stage";
import s from "./versus-demo.module.css";

/** Under this gap, neither is called cheaper. */
const CLOSE = 0.05;

export function VersusDemo({ copy, locale }: { copy: VersusDemoCopy; locale: SiteLocale }) {
  const [minutes, setMinutes] = useState(copy.values.minutes);
  const [clips, setClips] = useState(copy.values.clips);

  // Prices in euros on both sides: the other one is converted at the rate stated under the result.
  const theirs: Month = { price: copy.theirs.price / copy.rate, units: copy.theirs.units };
  const ours: Month = { price: Number(copy.ours.price), units: Number(copy.ours.units) };
  const money = (value: number) =>
    new Intl.NumberFormat(locale === "fr" ? "fr-FR" : "en-IE", { style: "currency", currency: "EUR" }).format(value);

  const rows = [
    { ...copy.theirs, month: theirs, used: minutes },
    { ...copy.ours, month: ours, used: clips },
  ];
  const [a, b] = rows.map((row) => costOf(row.month, row.used)) as [number, number];
  const verdict = Math.abs(a - b) / Math.max(a, b) < CLOSE ? copy.even : (a < b ? copy.cheaper.theirs : copy.cheaper.ours);

  return (
    <Stage title={copy.title} label={copy.label}>
      <div className={s.table}>
        <div className={s.fields}>
          <label>
            <span>{copy.minutesLabel}</span>
            <strong>
              {minutes} <small>{copy.minutesUnit}</small>
            </strong>
            <input
              type="range"
              min={VIDEO.min}
              max={VIDEO.max}
              step={VIDEO.step}
              value={minutes}
              onChange={(event) => setMinutes(event.target.valueAsNumber)}
            />
          </label>
          <label>
            <span>{copy.clipsLabel}</span>
            <strong>
              {clips} <small>{clips > 1 ? copy.clipsUnit.many : copy.clipsUnit.one}</small>
            </strong>
            <input type="range" min={1} max={ours.units} value={clips} onChange={(event) => setClips(event.target.valueAsNumber)} />
          </label>
        </div>
        <div className={s.result}>
          {rows.map((row, i) => {
            const share = Math.min(100, (row.used / row.month.units) * 100);
            return (
              <div key={row.name} className={s.tool}>
                <h3>
                  {row.name} <span>{row.plan}</span>
                </h3>
                <p className={s.cost}>{money(i ? b : a)}</p>
                <span className={s.month} aria-hidden="true">
                  <i style={{ width: `${share}%` }} />
                </span>
                <p>{(row.used > row.month.units ? row.over : row.left).replace("{left}", String(row.month.units - row.used)).replace("{all}", String(row.month.units))}</p>
              </div>
            );
          })}
          <p className={s.verdict} role="status">
            {verdict} <span>{copy.crossing.replace("{minutes}", String(Math.round(crossing(theirs, ours))))}</span>
          </p>
        </div>
      </div>
    </Stage>
  );
}
