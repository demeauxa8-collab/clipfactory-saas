// The guide on agencies says in words what its chart adds up: the two must not part.

import assert from "node:assert/strict";
import { test } from "node:test";

import { findGuide } from "@/content/articles";

import { monthOf } from "./quote";

const RATES = { EUR: 1, USD: 1.25, GBP: 0.8 };

test("a month is the cheapest purchase that can really be made, in one currency", () => {
  const list = [
    { clips: 1, amount: 50, currency: "USD" },
    { clips: 15, amount: 700, currency: "USD" },
    { clips: 25, amount: 1000, currency: "USD" },
  ] as const;
  const month = (clips: number) => monthOf([[...list]], clips, "USD", RATES).from;
  assert.deepEqual([12, 14, 16, 24].map(month), [600, 700, 750, 1000]);
  // A pack of five is bought three times for twelve clips, not two times and a bit.
  const pounds = [{ clips: 5, amount: 8, currency: "GBP" as const }];
  assert.deepEqual(monthOf([pounds, [...list]], 12, "USD", RATES), { from: 37.5, upto: 600 });
});

test("the lead gives what the chart adds up for agencies and for freelancers", () => {
  const { lead, demo } = findGuide("podcast-clipping-agency")!.guide;
  assert.ok(demo?.kind === "quote");
  assert.match(lead, /\btwelve\b/i);
  assert.equal(demo.clips.value, 12);
  for (const who of ["agency", "freelancer"] as const) {
    const totals = demo.sellers.filter((seller) => seller.who === who).map(({ lists }) => monthOf(lists, 12, demo.currency, demo.rates));
    assert.ok(totals.length > 0, who);
    for (const total of [Math.min(...totals.map(({ from }) => from)), Math.max(...totals.map(({ upto }) => upto))]) {
      assert.ok(lead.includes(`$${Math.round(total).toLocaleString("en-US")}`), `$${total} (${who}) is not in the lead`);
    }
  }
});
