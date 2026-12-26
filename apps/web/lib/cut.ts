// The cut demo, without its markup: which sentences are kept, and what to say about it.

import type { CutDemoCopy, CutUnit, CutVerdict } from "@/content/article";

export type Edge = "start" | "end";
/** First and last sentence kept, both included. */
export type Cut = { start: number; end: number };
export type IndexedUnit = CutUnit & { index: number; who: string };

export function unitsOf(turns: CutDemoCopy["turns"]): IndexedUnit[] {
  return turns
    .flatMap((turn) => turn.units.map((unit) => ({ ...unit, who: turn.who })))
    .map((unit, index) => ({ ...unit, index }));
}

export function verdictAt(verdicts: CutVerdict[], index: number): CutVerdict {
  const found = verdicts.find((verdict) => index <= verdict.to);
  if (!found) throw new Error(`No verdict covers sentence ${index}`);
  return found;
}

export function lengthOf(units: CutUnit[], cut: Cut): number {
  return Math.round((units[cut.end]?.to ?? 0) - (units[cut.start]?.from ?? 0));
}

/** Moves one edge to a sentence. The two edges never cross. */
export function moveEdge(cut: Cut, edge: Edge, index: number, count: number): Cut {
  return edge === "start"
    ? { start: Math.max(0, Math.min(index, cut.end)), end: cut.end }
    : { start: cut.start, end: Math.min(count - 1, Math.max(index, cut.start)) };
}

/** The sentence whose edge is nearest to a moment of the extract. */
export function sentenceNear(units: CutUnit[], edge: Edge, seconds: number): number {
  let best = 0;
  let distance = Infinity;
  units.forEach((unit, index) => {
    const gap = Math.abs((edge === "start" ? unit.from : unit.to) - seconds);
    if (gap < distance) {
      best = index;
      distance = gap;
    }
  });
  return best;
}

/** Touching a sentence pulls the closest edge onto it. */
export function pullTo(cut: Cut, index: number): Cut {
  const toStart = Math.abs(index - cut.start);
  const toEnd = Math.abs(index - cut.end);
  return index < cut.start || (index <= cut.end && toStart <= toEnd) ? { ...cut, start: index } : { ...cut, end: index };
}

export const clock = (seconds: number) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
