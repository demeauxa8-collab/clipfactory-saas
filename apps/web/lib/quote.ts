// What a month of clips costs at each seller, in one currency.

import type { Currency, Pack } from "@/content/article";

/** One euro in each currency. */
type Rates = Record<Currency, number>;

export const convert = (amount: number, from: Currency, to: Currency, rates: Rates) => (amount / rates[from]) * rates[to];

/** The cheapest way to buy that many clips from one price list. Packs repeat, and may give more than asked. */
function cheapest(list: Pack[], clips: number, currency: Currency, rates: Rates): number {
  const best = [0];
  for (let count = 1; count <= clips; count++) {
    best.push(Math.min(...list.map((pack) => best[Math.max(0, count - pack.clips)]! + convert(pack.amount, pack.currency, currency, rates))));
  }
  return best[clips]!;
}

/** That month at one seller: a range when several price lists stand under one name. */
export function monthOf(lists: Pack[][], clips: number, currency: Currency, rates: Rates): { from: number; upto: number } {
  const totals = lists.map((list) => cheapest(list, clips, currency, rates));
  return { from: Math.min(...totals), upto: Math.max(...totals) };
}
