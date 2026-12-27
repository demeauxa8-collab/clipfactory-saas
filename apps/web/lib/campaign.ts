// What a per-view campaign pays, from the three numbers on its page.

export type Terms = {
  /** Dollars for 1,000 views. */
  rate: number;
  /** A clip is paid once it has earned this much. */
  min: number;
  /** A clip never earns more than this. */
  max: number;
};

/** Views under which a clip earns nothing. */
export const paidFrom = ({ rate, min }: Terms) => (rate > 0 ? Math.ceil(round((min / rate) * 1000)) : Infinity);
/** Views past which a clip earns nothing more. */
export const paidUntil = ({ rate, max }: Terms) => (rate > 0 ? Math.floor(round((max / rate) * 1000)) : Infinity);

/** Before the platform's fee. */
export function payout(views: number, terms: Terms): number {
  return views < paidFrom(terms) ? 0 : Math.min((views / 1000) * terms.rate, terms.max);
}

const round = (value: number) => Math.round(value * 1e6) / 1e6;

/* ── The scale of views: every tenfold takes the same width ── */

export const VIEWS = { from: 100, to: 1_000_000 };
const DECADES = Math.log10(VIEWS.to / VIEWS.from);

export const viewsToPlace = (views: number) =>
  Math.min(100, Math.max(0, (Math.log10(Math.max(views, VIEWS.from) / VIEWS.from) / DECADES) * 100));

/** Two significant figures: 1,200, never 1,213. */
export function placeToViews(place: number): number {
  const exact = VIEWS.from * 10 ** ((place / 100) * DECADES);
  const unit = 10 ** (Math.floor(Math.log10(exact) + 1e-9) - 1);
  return Math.min(VIEWS.to, Math.max(VIEWS.from, Math.round(exact / unit) * unit));
}

/** One key press: the next round number of views. */
export function stepViews(views: number, step: number): number {
  const down = step < 0;
  const unit = 10 ** (Math.floor(Math.log10(down ? views - 1 : views) + 1e-9) - 1);
  return Math.min(VIEWS.to, Math.max(VIEWS.from, Math.round((views + step * unit) / unit) * unit));
}
