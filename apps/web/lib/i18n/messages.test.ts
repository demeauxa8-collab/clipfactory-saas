import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fillCopy } from "@/content/fill";
import { LIVE } from "@/content/launch";
import { PLANS } from "@/content/plans";
import { isTwitch, TWITCH_TO_YOUTUBE } from "@/lib/workspace/links";
import { messages } from "./messages/index";
import { en } from "./messages/en";
import { fr } from "./messages/fr";

type Text = [key: string, text: string];

const texts = (node: unknown, key = ""): Text[] =>
  typeof node === "string"
    ? [[key, node]]
    : Object.entries(node as object).flatMap(([name, value]) => texts(value, key ? `${key}.${name}` : name));

const LANGUAGES = [["fr", fr], ["en", en]] as const;
const ALL_OFF = Object.fromEntries(Object.keys(LIVE).map((name) => [name, false]));

test("the switches change what a sentence says, never which sentences exist", () => {
  for (const [locale, written] of LANGUAGES) {
    const keys = texts(written).map(([key]) => key);
    for (const facts of [LIVE, ALL_OFF]) {
      const filled = texts(fillCopy(written, facts));
      assert.deepEqual(filled.map(([key]) => key), keys, locale);
      assert.deepEqual(filled.filter(([, text]) => /\{\{|\}\}/.test(text)), [], `${locale}: a mark is still in a text`);
    }
  }
});

test("a sentence without a switch reaches the app as it was written", () => {
  for (const [locale, written] of LANGUAGES) {
    const shown = new Map(texts(messages[locale]));
    for (const [key, text] of texts(written)) if (!text.includes("{{")) assert.equal(shown.get(key), text, key);
  }
});

test("with one version of each clip, nothing promises two", () => {
  // Said only when there are two of them on the screen, or while the worker makes them.
  const seen = /^(ws\.home\.readyTwice|ws\.bench|ws\.prospects\.(message\.stale|films\.watch)|monitor\.steps\.edit_tell|login\.clips)/;
  const promise = /deux (versions|fois|débuts|textes)|two (versions|openings|texts)|twice|la version|the version/i;
  for (const [locale, written] of LANGUAGES) {
    const left = texts(fillCopy(written, { ...LIVE, twoVersions: false }))
      .filter(([key, text]) => promise.test(text) && !seen.test(key));
    assert.deepEqual(left, [], locale);
  }
});

test("before payments open, nothing sends somebody to pay", () => {
  const pay = /pass(e|er) à starter|vers le paiement|débloquer|tu commences tout de suite|upgrade to starter|to payment|unlock|you start right away/i;
  for (const [locale, written] of LANGUAGES) {
    const said = texts(fillCopy(written, { ...LIVE, payments: true })).filter(([, text]) => pay.test(text));
    assert.ok(said.length >= 4, `${locale}: once they are open, these sentences are there`);
    assert.deepEqual(texts(fillCopy(written, { ...LIVE, payments: false })).filter(([, text]) => pay.test(text)), [], locale);
  }
});

test("whoever asked to be told is found by the words of ops/reports.py", () => {
  const tool = readFileSync("../../ops/reports.py", "utf8");
  for (const locale of ["fr", "en"] as const) {
    const wish = messages[locale].billing.plans.wish.replace("{plan}", PLANS.starter.name);
    assert.ok(tool.includes(`'${wish}'`), wish);
  }
});

test("a replay that is on Twitch is told how to reach YouTube, the only place it is read from", () => {
  assert.deepEqual(TWITCH_TO_YOUTUBE.map(({ step }) => step), ["connect", "verify", "send"]);
  for (const { href } of TWITCH_TO_YOUTUBE) assert.ok(/^https:\/\/(link\.twitch\.tv|www\.youtube\.com)\//.test(href), href);
  assert.ok(isTwitch(TWITCH_TO_YOUTUBE[2].href));
  for (const [locale, { ws }] of LANGUAGES) {
    for (const { step } of TWITCH_TO_YOUTUBE) {
      const { said, link } = ws.launch.fromTwitch[step];
      assert.ok(said.includes("{link}") && link, `${locale}: ${step} has its link in it`);
    }
    assert.match(ws.trade.creator.help, /YouTube/, `${locale}: whoever streams is not invited to paste a Twitch link`);
  }
});
