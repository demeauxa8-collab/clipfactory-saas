"use client";

// A campaign page, read before editing: under how many views it pays nothing,
// past how many it pays nothing more. The three ready-made sheets are public
// pages, copied with their date. Fields left, result right, like the cost
// calculators kept as references; the strip is the site's own (strip.tsx).

import { Check, X } from "lucide-react";
import { useState } from "react";

import type { CampaignDemoCopy } from "@/content/article";
import type { SiteLocale } from "@/content/pages";
import { paidFrom, paidUntil, payout, placeToViews, stepViews, VIEWS, viewsToPlace, type Terms } from "@/lib/campaign";

import s from "./campaign-demo.module.css";
import { NumberField } from "./fields";
import { Presets } from "./presets";
import { Stage } from "./stage";
import { Strip } from "./strip";

const FIELDS = ["rate", "min", "max"] as const;
const MARKS = [100, 1_000, 10_000, 100_000, 1_000_000];

export function CampaignDemo({ copy, locale }: { copy: CampaignDemoCopy; locale: SiteLocale }) {
  const [terms, setTerms] = useState<Terms>(copy.presets[0]!);
  const [views, setViews] = useState(copy.views);

  const number = (value: number, digits = 0) =>
    new Intl.NumberFormat(locale === "fr" ? "fr-FR" : "en-US", { maximumFractionDigits: digits }).format(value);
  const dollars = (value: number) => {
    const amount = number(value, value < 10 ? 2 : 0);
    return locale === "fr" ? `${amount}\u00a0$` : `$${amount}`;
  };

  const complete = FIELDS.every((field) => terms[field] >= 0) && terms.rate > 0;
  const from = paidFrom(terms);
  const until = Math.max(from, paidUntil(terms));
  const zone = views < from ? "under" : views > until ? "over" : "paid";
  const sheet = copy.presets.find((item) => FIELDS.every((field) => item[field] === terms[field]));
  const verdict = copy.verdicts[zone]
    .replace("{views}", number(views))
    .replace("{missing}", number(from - views))
    .replace("{cap}", number(until))
    .replace("{amount}", dollars(payout(views, terms)));
  const lit: [number, number] = complete ? [viewsToPlace(from), viewsToPlace(until)] : [0, 0];

  return (
    <Stage
      title={copy.title}
      label={copy.label}
      controls={
        <Presets
          label={copy.presetsLabel}
          options={copy.presets}
          value={sheet?.id}
          onChange={(id) => {
            const chosen = copy.presets.find((item) => item.id === id);
            if (chosen) setTerms(chosen);
          }}
        />
      }
    >
      <div className={s.table}>
        <div className={s.sheet}>
          {FIELDS.map((field) => (
            <NumberField
              key={field}
              label={copy.fields[field]}
              unit="$"
              step={field === "rate" ? 0.1 : 1}
              value={terms[field]}
              onChange={(value) => setTerms({ rate: terms.rate, min: terms.min, max: terms.max, [field]: value })}
            />
          ))}
          {sheet ? (
            <div className={s.facts}>
              <p>
                <span>{copy.spent}</span>
                <strong>
                  {dollars(sheet.paid)} / {dollars(sheet.budget)}
                </strong>
              </p>
              <span className={s.budget} aria-hidden="true">
                <i style={{ width: `${(sheet.paid / sheet.budget) * 100}%` }} />
              </span>
              <p>
                <span>{copy.average.replace("{clippers}", number(sheet.clippers))}</span>
                <strong>{dollars(Math.round(sheet.paid / sheet.clippers))}</strong>
              </p>
              <a href={sheet.href} target="_blank" rel="noopener noreferrer">
                {copy.sheetLink}
              </a>
            </div>
          ) : (
            <p className={s.edited}>{copy.edited}</p>
          )}
        </div>

        <div className={s.result}>
          <dl className={s.limits}>
            <div>
              <dt>{copy.from}</dt>
              <dd>
                {complete ? number(from) : "–"} <small>{copy.viewsUnit}</small>
              </dd>
            </div>
            <div>
              <dt>{copy.until}</dt>
              <dd>
                {complete ? number(until) : "–"} <small>{copy.viewsUnit}</small>
              </dd>
            </div>
          </dl>
          <p className={s.verdict} role="status" data-ok={zone !== "under"}>
            {zone === "under" ? <X aria-hidden="true" /> : <Check aria-hidden="true" />}
            {complete ? verdict : null}
          </p>
        </div>

        <div className={s.scale}>
          <p>{copy.viewsLabel}</p>
          <Strip
            lit={lit}
            grips={[
              {
                id: "views",
                at: viewsToPlace(views),
                label: copy.viewsLabel,
                text: `${number(views)} ${copy.viewsUnit}. ${verdict}`,
                chip: `${number(views)} ${copy.viewsUnit}`,
                now: views,
                min: VIEWS.from,
                max: VIEWS.to,
              },
            ]}
            ticks={MARKS.map((mark) => ({ at: viewsToPlace(mark), label: number(mark) }))}
            onDrag={(_, place) => setViews(placeToViews(place))}
            onStep={(_, step) => setViews(step === "first" ? VIEWS.from : step === "last" ? VIEWS.to : stepViews(views, step))}
          >
            <span className={s.zone} style={{ left: 0, width: `${lit[0]}%` }}>
              {copy.zones.under}
            </span>
            <span className={s.zone} data-paid style={{ left: `${lit[0]}%`, width: `${lit[1] - lit[0]}%` }}>
              {copy.zones.paid}
            </span>
            <span className={s.zone} style={{ left: `${lit[1]}%`, width: `${100 - lit[1]}%` }}>
              {copy.zones.over}
            </span>
          </Strip>
        </div>
      </div>
    </Stage>
  );
}
