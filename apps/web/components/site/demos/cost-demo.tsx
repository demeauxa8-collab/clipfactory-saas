"use client";

// What a posted clip costs, with the reader's own numbers. Fields left and result
// right like incident.io's and beehiiv's calculators (kept references); the row of
// small vertical frames is the site's own: in ink, a clip that went out.

import { useState, type CSSProperties } from "react";

import type { CostDemoCopy } from "@/content/article";
import type { SiteLocale } from "@/content/pages";

import s from "./cost-demo.module.css";
import { NumberField } from "./fields";
import { Stage } from "./stage";

/** Past this many, one small frame stands for several clips. */
const FRAMES = 60;

export function CostDemo({ copy, locale }: { copy: CostDemoCopy; locale: SiteLocale }) {
  const [values, setValues] = useState(copy.values);
  const set = (field: keyof typeof values) => (value: number) =>
    setValues((now) => {
      const next = { ...now, [field]: value };
      return { ...next, posted: Math.min(next.posted, Number.isFinite(next.received) ? Math.max(1, next.received) : 1) };
    });
  const money = (value: number) =>
    Number.isFinite(value)
      ? new Intl.NumberFormat(locale === "fr" ? "fr-FR" : "en-IE", { style: "currency", currency: "EUR" }).format(value)
      : "–";

  const { price, received, posted, minutes, hourly } = values;
  const shown = received > 0 ? price / received : NaN;
  const hours = (posted * (minutes || 0)) / 60;
  const real = posted > 0 ? (price + hours * (hourly || 0)) / posted : NaN;
  const frames = Math.min(FRAMES, Math.max(1, Math.round(received) || 1));
  const lit = Math.max(1, Math.round((posted / Math.max(1, received || 1)) * frames));

  return (
    <Stage title={copy.title} label={copy.label}>
      <div className={s.table}>
        <div className={s.fields}>
          <NumberField label={copy.fields.price} unit="€" value={price} onChange={set("price")} />
          <NumberField label={copy.fields.received} unit="" min={1} max={1000} value={received} onChange={set("received")} />
          <NumberField label={copy.fields.minutes} unit="min" value={minutes} onChange={set("minutes")} />
          <NumberField label={copy.fields.hourly} unit="€" value={hourly} onChange={set("hourly")} />
        </div>
        <div className={s.result}>
          <label className={s.posted}>
            <span>{copy.postedLabel}</span>
            <strong>
              {posted} <small>{copy.postedUnit.replace("{received}", String(received || 0))}</small>
            </strong>
            <span className={s.frames} aria-hidden="true" style={{ gridTemplateColumns: `repeat(${Math.min(frames, 20)}, minmax(0, 1fr))` }}>
              {Array.from({ length: frames }, (_, i) => (
                <i key={i} data-lit={i < lit || undefined} />
              ))}
            </span>
            <input
              type="range"
              min={1}
              max={Math.max(1, received || 1)}
              value={posted}
              style={{ "--posted": posted, "--received": received || 1 } as CSSProperties}
              onChange={(event) => set("posted")(event.target.valueAsNumber)}
            />
          </label>
          <dl className={s.prices}>
            <div>
              <dt>{copy.shown}</dt>
              <dd>{money(shown)}</dd>
            </div>
            <div data-real>
              <dt>{copy.real}</dt>
              <dd>{money(real)}</dd>
            </div>
          </dl>
          <p className={s.time} role="status">
            {copy.time.replace("{hours}", new Intl.NumberFormat(locale === "fr" ? "fr-FR" : "en-GB", { maximumFractionDigits: 1 }).format(hours))}
          </p>
        </div>
      </div>
    </Stage>
  );
}
