"use client";

// The same link given to two tools: what it costs, and what comes out of it. Fields
// left, result right, two costs on one scale: the structure of beehiiv's and
// incident.io's calculators (kept references) and of Deliver Website's savings
// calculator. The frames are drawn here: one per clip, filled when somebody keeps it.

import { useState, type CSSProperties } from "react";

import type { VersusDemoCopy } from "@/content/article";
import { LIVE } from "@/content/launch";
import type { SiteLocale } from "@/content/pages";
import { PLANS } from "@/content/plans";
import { costOf, crossing, given, VIDEO, type Month } from "@/lib/versus";

import { Presets } from "./presets";
import { Stage } from "./stage";
import s from "./versus-demo.module.css";

/** Under this gap, neither is called cheaper. */
const CLOSE = 0.05;
const LONGEST = PLANS.starter.videoMinutes;

const times = (count: number) => Array.from({ length: count }, (_, i) => i);

export function VersusDemo({ copy, locale }: { copy: VersusDemoCopy; locale: SiteLocale }) {
  const [minutes, setMinutes] = useState(Math.min(copy.values.minutes, LONGEST));
  const [clips, setClips] = useState(copy.values.clips);

  // Prices in euros on both sides: the other one is converted at the rate stated under the table.
  const theirs: Month = { price: copy.theirs.price / copy.rate, units: copy.theirs.units };
  const ours: Month = { price: Number(copy.ours.price), units: Number(copy.ours.units) };
  const cost = { theirs: costOf(theirs, minutes), ours: costOf(ours, clips) };
  const gives = given(copy.theirs.gives, minutes);
  const room = given(copy.theirs.gives, LONGEST).upto;

  const money = (value: number) =>
    new Intl.NumberFormat(locale === "fr" ? "fr-FR" : "en-IE", { style: "currency", currency: "EUR" }).format(value);
  const month = (tool: { left: string; over: string }, { units }: Month, used: number) =>
    (used > units ? tool.over : tool.left).replace("{left}", String(units - used)).replace("{all}", String(units));
  const { cheaper } = copy;
  const verdict = !cheaper
    ? null
    : Math.abs(cost.theirs - cost.ours) / Math.max(cost.theirs, cost.ours) < CLOSE
      ? cheaper.even
      : cost.theirs < cost.ours
        ? cheaper.theirs
        : cheaper.ours;

  return (
    <Stage title={copy.title} label={copy.label}>
      <div className={s.table}>
        <div className={s.fields}>
          <label className={s.length} style={{ "--at": (minutes - VIDEO.min) / (LONGEST - VIDEO.min) } as CSSProperties}>
            <span>{copy.minutesLabel}</span>
            <strong>
              {minutes} <small>{copy.minutesUnit}</small>
            </strong>
            <input
              type="range"
              min={VIDEO.min}
              max={LONGEST}
              step={VIDEO.step}
              value={minutes}
              onChange={(event) => setMinutes(event.target.valueAsNumber)}
            />
            <small className={s.longer}>{copy.longer}</small>
          </label>
          <div className={s.count}>
            <span aria-hidden="true">{copy.clipsLabel}</span>
            <Presets
              label={copy.clipsLabel}
              options={times(copy.most).map((i) => ({ id: String(i + 1), label: String(i + 1) }))}
              value={String(clips)}
              onChange={(id) => setClips(Number(id))}
            />
          </div>
        </div>

        <div className={s.result}>
          <section className={s.tool}>
            <h3>
              {copy.theirs.name} <span>{copy.theirs.plan}</span>
            </h3>
            {cheaper ? <p className={s.cost}>{money(cost.theirs)}</p> : null}
            <div className={s.frames} aria-hidden="true">
              {times(room).map((i) => (
                <i key={i} data-state={i < gives.from ? "sure" : i < gives.upto ? "maybe" : "none"} />
              ))}
            </div>
            <p className={s.gives}>{copy.theirs.clips.replace("{from}", String(gives.from)).replace("{upto}", String(gives.upto))}</p>
            <p>{month(copy.theirs, theirs, minutes)}</p>
          </section>

          <section className={s.tool}>
            <h3>
              {copy.ours.name} <span>{copy.ours.plan}</span>
            </h3>
            {cheaper ? <p className={s.cost}>{money(cost.ours)}</p> : null}
            <div className={s.frames} aria-hidden="true">
              {times(copy.most).map((i) =>
                LIVE.twoVersions ? (
                  <span key={i} className={s.pair}>
                    <i data-state={i < clips ? "kept" : "none"} />
                    <i data-state={i < clips ? "sure" : "none"} />
                  </span>
                ) : (
                  <i key={i} data-state={i < clips ? "kept" : "none"} />
                ),
              )}
            </div>
            <p className={s.gives}>{(clips > 1 ? copy.ours.clips.many : copy.ours.clips.one).replace("{count}", String(clips))}</p>
            <p>{month(copy.ours, ours, clips)}</p>
          </section>

          <p className={s.verdict} role="status">
            {verdict} <span className={verdict ? s.aside : undefined}>{copy.closing.replace("{minutes}", String(Math.round(crossing(theirs, ours))))}</span>
          </p>
        </div>
      </div>
    </Stage>
  );
}
