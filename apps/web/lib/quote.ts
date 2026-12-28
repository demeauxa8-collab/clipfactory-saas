// What a month of clips comes to, at the price each seller prints on their own page.

import type { AskingPrice, Currency } from "@/content/article";

type Rates = Record<Currency, number>;

export const convert = (amount: number, from: Currency, to: Currency, rates: Rates) => (amount / rates[from]) * rates[to];

/** The lowest and the highest total for this many clips, in one currency. */
export function monthOf(asks: AskingPrice[], clips: number, currency: Currency, rates: Rates): { from: number; upto: number } {
  const totals = asks.map((ask) => convert(ask.per === "clip" ? ask.amount * clips : ask.amount, ask.currency, currency, rates));
  return { from: Math.min(...totals), upto: Math.max(...totals) };
}
