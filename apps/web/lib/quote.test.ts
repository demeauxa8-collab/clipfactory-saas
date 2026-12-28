// The guide on agencies says in words what its chart adds up: the two must not part.

import assert from "node:assert/strict";
import { test } from "node:test";

import { findGuide } from "@/content/articles";

import { monthOf } from "./quote";

const RATES = { EUR: 1, USD: 1.25, GBP: 0.8 };

test("a month adds up by the clip or as a whole, in one currency", () => {
  const byClip = { amount: 50, currency: "USD", per: "clip" } as const;
  const pounds = { amount: 8, currency: "GBP", per: "clip" } as const;
  const plan = { amount: 100, currency: "EUR", per: "month" } as const;
  assert.deepEqual(monthOf([byClip], 12, "USD", RATES), { from: 600, upto: 600 });
  assert.deepEqual(monthOf([plan], 24, "USD", RATES), { from: 125, upto: 125 });
  assert.deepEqual(monthOf([byClip, pounds], 4, "USD", RATES), { from: 50, upto: 200 });
});

test("the lead gives the lowest and the highest agency of its own chart", () => {
  const { lead, demo } = findGuide("podcast-clipping-agency")!.guide;
  assert.ok(demo?.kind === "quote");
  const agencies = demo.sellers.filter(({ trade }) => trade === "agency");
  const totals = agencies.map(({ asks }) => monthOf(asks, demo.clips.value, demo.currency, demo.rates).from);
  assert.match(lead, /three agencies .* twelve/);
  assert.deepEqual([agencies.length, demo.clips.value], [3, 12]);
  for (const total of [Math.min(...totals), Math.max(...totals)]) assert.ok(lead.includes(`$${total.toLocaleString("en-US")}`), `$${total} is not in the lead`);
});
