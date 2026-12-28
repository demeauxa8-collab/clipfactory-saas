// The legal pages say who runs the site. What only somebody who sells has to say
// (legal form, share capital, registration, VAT, mediator) comes the day something is on sale:
// until then nobody reads an empty box, and nobody is told that a sale is possible.

import assert from "node:assert/strict";
import { test } from "node:test";

import { legalCopy } from "@/content/doc";
import { siteFacts } from "@/content/fill";
import { LIVE } from "@/content/launch";
import { PLANS } from "@/content/plans";
import { IDENTITY_KEYS, identityValue, type IdentityKey } from "@/lib/legal-identity";

const SELLER_ONLY: IdentityKey[] = ["legalForm", "shareCapital", "registration", "vatNumber", "mediatorName", "mediatorAddress", "mediatorWebsite"];
const NOTHING_ON_SALE = { fr: /Aucun abonnement n’est en vente aujourd’hui/g, en: /No plan is on sale today/g };

const read = (locale: "fr" | "en", payments: boolean) => JSON.stringify(legalCopy(locale, siteFacts(locale, PLANS, { ...LIVE, payments })));
const asked = (text: string) => new Set([...text.matchAll(/\{\{(\w+)\}\}/g)].map(([, key]) => key));

for (const locale of ["fr", "en"] as const) {
  test(`${locale}: while nothing is on sale, the pages ask for no seller's number and say so`, () => {
    const text = read(locale, false);
    for (const key of SELLER_ONLY) assert.ok(!asked(text).has(key), key);
    assert.equal(text.match(NOTHING_ON_SALE[locale])?.length, 2, "once in the legal notice, once in the terms of sale");
  });

  test(`${locale}: once a plan is on sale, every field is there and nothing says the contrary`, () => {
    const text = read(locale, true);
    assert.deepEqual([...asked(text)].sort(), [...IDENTITY_KEYS].sort());
    assert.doesNotMatch(text, NOTHING_ON_SALE[locale]);
  });

  test(`${locale}: no switch is left in the text`, () => {
    for (const payments of [true, false]) assert.doesNotMatch(read(locale, payments), /\{\{[#^/]/);
  });
}

test("a field answers in the language of the page, or shows that it is still empty", () => {
  for (const key of IDENTITY_KEYS) {
    const [fr, en] = [identityValue(key, "fr"), identityValue(key, "en")];
    assert.equal(fr.filled, en.filled, key);
    if (!fr.filled) assert.match(fr.marker, /^\[À COMPLÉTER : .+\]$/);
    if (!en.filled) assert.match(en.marker, /^\[TO COMPLETE: .+\]$/);
  }
});
