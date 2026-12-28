"use client";

// What the reader offers, set among the listings read that day, and the first message
// to a clipper with that price already in it. Scale after the cost calculators kept as
// references; hand-written, because the libraries have mail blocks but none that
// fills a message while you set it.

import { useState, type CSSProperties } from "react";

import type { OfferDemoCopy } from "@/content/article";
import type { SiteLocale } from "@/content/pages";

import { CopyButton } from "./copy-button";
import { Dial } from "./dial";
import s from "./offer-demo.module.css";
import { Presets } from "./presets";
import { Stage } from "./stage";

export function OfferDemo({ copy, locale }: { copy: OfferDemoCopy; locale: SiteLocale }) {
  const [price, setPrice] = useState(copy.price.value);
  const [who, setWho] = useState(copy.presets[0]!.id);
  const { price: range, asks } = copy;

  const money = (value: number) =>
    new Intl.NumberFormat(locale === "fr" ? "fr-FR" : "en-IE", {
      style: "currency",
      currency: "EUR",
      minimumFractionDigits: Number.isInteger(value) ? 0 : 2,
    }).format(value);
  const place = (value: number) => (value - range.min) / (range.max - range.min);
  const [lowest, highest] = [Math.min(...asks), Math.max(...asks)];

  const { message } = copy.presets.find(({ id }) => id === who)!;
  const fill = (line: string) => line.replaceAll("{price}", money(price));

  return (
    <Stage title={copy.title} label={copy.label}>
      <div className={s.table}>
        <div className={s.fields}>
          <Dial label={copy.priceLabel} unit={copy.priceUnit} note={copy.trial.replace("{total}", money(price * copy.people))} {...range} value={price} onChange={setPrice} />
          <div className={s.market} style={{ "--low": place(lowest), "--high": place(highest), "--at": place(price) } as CSSProperties}>
            <h3>{copy.asksLabel}</h3>
            <div className={s.track} aria-hidden="true">
              {[...new Set(asks)].map((ask) => (
                <i key={ask} style={{ "--ask": place(ask) } as CSSProperties} />
              ))}
              <b />
            </div>
            <span>{money(lowest)}</span>
            <span>{money(highest)}</span>
          </div>
          <p className={s.verdict} role="status">
            {fill(copy.verdicts[asks.filter((ask) => ask < price).length]!)}
          </p>
        </div>
        <div className={s.message}>
          <h3>{copy.messageTitle}</h3>
          <div className={s.who}>
            <span aria-hidden="true">{copy.presetsLabel}</span>
            <Presets label={copy.presetsLabel} options={copy.presets} value={who} onChange={setWho} />
          </div>
          {message.map((line) => (
            <p key={line}>
              {line.split(/(\{price\})|(\[[^\]]+\])/).map((part, i) =>
                i % 3 === 0 ? part : i % 3 === 1 ? part && <strong key={i}>{fill(part)}</strong> : part && <mark key={i}>{part}</mark>,
              )}
            </p>
          ))}
          <div className={s.copy}>
            <CopyButton text={message.map(fill).join("\n\n")} labels={copy.copy} />
          </div>
        </div>
      </div>
    </Stage>
  );
}
