"use client";

// One month of clips, at what each seller really sells. The settings and the answer on
// one side, every total on one scale on the other: the structure of Vercel's sandbox
// calculator, and the sentence that sums up Baked's (kept references). The scale and the
// order of the rows never change while the slider moves: only the bars do.

import { useState, type CSSProperties } from "react";

import type { QuoteDemoCopy, Seller } from "@/content/article";
import { rhythm } from "@/content/fill";
import type { SiteLocale } from "@/content/pages";
import { convert, monthOf } from "@/lib/quote";

import { Dial } from "./dial";
import { Presets } from "./presets";
import s from "./quote-demo.module.css";
import { Stage } from "./stage";

type Length = keyof QuoteDemoCopy["lengths"];

/** Two prices this close are the same price: the rates move by more in a season. */
const CLOSE = 1.1;

export function QuoteDemo({ copy, locale }: { copy: QuoteDemoCopy; locale: SiteLocale }) {
  const [clips, setClips] = useState(copy.clips.value);
  const [length, setLength] = useState<Length>("short");
  const { sellers, ours, currency, rates } = copy;

  const money = (value: number) =>
    new Intl.NumberFormat(locale === "fr" ? "fr-FR" : "en-US", { style: "currency", currency, maximumFractionDigits: 0 }).format(value);
  const most = Math.max(...sellers.map(({ lists }) => monthOf(lists, copy.clips.max, currency, rates).upto));

  const others = sellers.map(({ lists, ...seller }) => {
    const { from, upto } = monthOf(lists, clips, currency, rates);
    return { ...seller, from, upto, total: upto > from ? copy.range.replace("{from}", money(from)).replace("{upto}", money(upto)) : money(from) };
  });
  const lowest = (who: Seller["who"]) => Math.min(...others.filter((seller) => seller.who === who).map(({ from }) => from));

  const month = convert(Number(ours.amount), "EUR", currency, rates);
  const out = length === "long" ? "long" : clips > Number(ours.units) ? "many" : undefined;
  const own = { name: ours.name, trade: ours.trade, note: ours.note, from: out ? 0 : month, upto: out ? 0 : month, total: out ? ours[out] : money(month) };
  const answer = out ?? (lowest("freelancer") < month * CLOSE ? "equal" : "fits");

  return (
    <Stage title={copy.title} label={copy.label}>
      <div className={s.table}>
        <div className={s.fields}>
          <Dial label={copy.clipsLabel} unit={copy.clipsUnit} note={rhythm(clips, locale)} {...copy.clips} value={clips} onChange={setClips} />
          <div className={s.length}>
            <span aria-hidden="true">{copy.lengthLabel}</span>
            <Presets
              label={copy.lengthLabel}
              options={(["short", "long"] as const).map((id) => ({ id, label: copy.lengths[id] }))}
              value={length}
              onChange={(id) => setLength(id as Length)}
            />
          </div>
          <p className={s.answer} role="status">
            {copy.answers[answer].replace("{freelancer}", money(lowest("freelancer"))).replace("{agency}", money(lowest("agency")))}
          </p>
        </div>
        <ul className={s.rows}>
          {[...others, own].map((row) => (
            <li key={row.name} data-state={row === own ? (out ? "out" : "ours") : undefined}>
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
      </div>
    </Stage>
  );
}
