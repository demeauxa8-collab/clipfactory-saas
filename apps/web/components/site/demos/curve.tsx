// A retention curve: of a hundred people who started the clip, how many are still there
// at the end of each sentence. The one that loses them can take another colour.

import type { CurveLine } from "@/content/article";

import s from "./curve.module.css";

export function Curve({ lines }: { lines: CurveLine[] }) {
  const total = lines.reduce((sum, line) => sum + line.seconds, 0);
  const points = ["0,0"];
  let at = 0;
  for (const { seconds, left } of lines) points.push(`${((at += seconds) / total) * 100},${100 - left}`);
  const drop = lines.findIndex((line) => line.cut);
  return (
    <svg className={s.curve} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
      <polyline points={points.join(" ")} />
      {drop < 0 ? null : <polyline points={points.slice(drop, drop + 2).join(" ")} />}
    </svg>
  );
}
