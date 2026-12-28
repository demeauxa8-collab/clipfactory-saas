"use client";

// One month of clips, at the price each seller prints. The number of clips on the left,
// every total on one scale on the right: the structure of Vercel's sandbox calculator,
// and the sentence that closes Baked's (kept references). The scale and the order of the
// rows never change while the slider moves: only the bars do.

import { useState, type CSSProperties } from "react";

import type { QuoteDemoCopy } from "@/content/article";
import { rhythm } from "@/content/fill";
import type { SiteLocale } from "@/content/pages";
import { convert, monthOf } from "@/lib/quote";

import { Dial } from "./dial";
import { Presets } from "./presets";
import s from "./quote-demo.module.css";
import { Stage } from "./stage";

/** A month, for somebody who posts. */
const WEEKS = 4;
const times = (count: number) => Array.from({ length: count }, (_, i) => i);

type Length = keyof QuoteDemoCopy["lengths"];
type Row = { name: string; trade: string; total: string; note: string; from: number; upto: number; state?: "ours" | "out" };

export function QuoteDemo({ copy, locale }: { copy: QuoteDemoCopy; locale: SiteLocale }) {
  const [clips, setClips] = useState(copy.clips.value);
  const [length, setLength] = useState<Length>("short");
  const { sellers, ours, currency, rates, totals, verdicts } = copy;

  const money = (value: number) =>
    new Intl.NumberFormat(locale === "fr" ? "fr-FR" : "en-US", { style: "currency", currency, maximumFractionDigits: 0 }).format(value);
  const most = Math.max(...sellers.map(({ asks }) => monthOf(asks, copy.clips.max, currency, rates).upto));
  const month = convert(Number(ours.amount), "EUR", currency, rates);
  const out = length === "long" ? "long" : clips > Number(ours.units) ? "many" : null;

  const rows: Row[] = sellers.map(({ asks, least, ...seller }) => {
    const { from, upto } = monthOf(asks, clips, currency, rates);
    const total = upto > from ? totals.range : least ? totals.least : "{from}";
    return { ...seller, from, upto, total: total.replace("{from}", money(from)).replace("{upto}", money(upto)) };
  });
  const rival = Math.min(...rows.map(({ from }) => from));
  rows.push({
    ...(out ? { ...ours[out], from: 0, upto: 0, state: "out" } : { total: ours.total, note: ours.note.replace("{price}", money(month)), from: month, upto: month, state: "ours" }),
    name: ours.name,
    trade: ours.trade,
  });

  return (
    <Stage title={copy.title} label={copy.label}>
      <div className={s.table}>
        <div className={s.fields}>
          <Dial label={copy.clipsLabel} unit={copy.clipsUnit} note={rhythm(clips, locale)} {...copy.clips} value={clips} onChange={setClips} />
          <div className={s.weeks} aria-hidden="true">
            {times(WEEKS).map((week) => (
              <span key={week}>
                {times(copy.clips.max / WEEKS).map((i) => (
                  <i key={i} data-on={i < clips / WEEKS || undefined} />
                ))}
              </span>
            ))}
          </div>
          <div className={s.length}>
            <span aria-hidden="true">{copy.lengthLabel}</span>
            <Presets
              label={copy.lengthLabel}
              options={(["short", "long"] as const).map((id) => ({ id, label: copy.lengths[id] }))}
              value={length}
              onChange={(id) => setLength(id as Length)}
            />
          </div>
        </div>
        <div className={s.result}>
          <ul className={s.rows}>
            {rows.map((row) => (
              <li key={row.name} data-state={row.state}>
                <h3>
                  {row.name} <span>{row.trade}</span>
                </h3>
                <p className={s.total}>{row.total}</p>
                <div className={s.bar} aria-hidden="true" style={{ "--from": row.from / most, "--upto": row.upto / most } as CSSProperties}>
                  <i />
                  <i />
                </div>
                <p className={s.note}>{row.note}</p>
              </li>
            ))}
          </ul>
          <p className={s.verdict} role="status">
            {verdicts[out ?? (rival <= month ? "equal" : "ours")]}
          </p>
        </div>
      </div>
    </Stage>
  );
}
