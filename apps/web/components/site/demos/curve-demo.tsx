"use client";

// Which curve looks like yours, and the sentence it falls on. Choices beside the result
// (Dub), four small curves to recognise (Ploy), and one bar whose pale part is who left
// (Mixpanel's funnel): kept references. The bars are drawn by hand: a chart library
// would load an axis nobody reads for five rows.

import { useState, type CSSProperties } from "react";

import type { CurveDemoCopy } from "@/content/article";
import { clock } from "@/lib/cut";

import { Curve } from "./curve";
import s from "./curve-demo.module.css";
import { Presets } from "./presets";
import { Stage } from "./stage";

export function CurveDemo({ copy }: { copy: CurveDemoCopy }) {
  const [id, setId] = useState(copy.shapes[0]!.id);
  const { lines, answer } = copy.shapes.find((shape) => shape.id === id)!;
  let at = 0;
  let before = 100;
  const rows = lines.map((line) => {
    const row = { ...line, at, before };
    at += line.seconds;
    before = line.left;
    return row;
  });

  return (
    <Stage title={copy.title} label={copy.label}>
      <div className={s.table}>
        <div className={s.fields}>
          <div className={s.pick}>
            <span aria-hidden="true">{copy.pickLabel}</span>
            <Presets
              label={copy.pickLabel}
              options={copy.shapes.map((shape) => ({ id: shape.id, label: shape.label, icon: <Curve lines={shape.lines} /> }))}
              value={id}
              onChange={setId}
            />
          </div>
          <p className={s.answer} role="status">
            {answer}
          </p>
        </div>
        <div className={s.clip}>
          <p className={s.key} aria-hidden="true">
            <i /> {copy.here}
            <i /> {copy.gone}
          </p>
          <ol className={s.lines}>
            {rows.map((row) => (
              <li key={row.text} data-cut={row.cut}>
                <span className={s.at}>{clock(row.at)}</span>
                <p>{row.cut ? <del>{row.text}</del> : row.text}</p>
                <div className={s.bar} aria-hidden="true" style={{ "--left": `${row.left}%`, "--gone": `${row.before - row.left}%` } as CSSProperties}>
                  <i />
                  <i />
                </div>
              </li>
            ))}
          </ol>
        </div>
      </div>
    </Stage>
  );
}
