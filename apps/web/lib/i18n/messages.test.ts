import assert from "node:assert/strict";
import { test } from "node:test";
import { fillCopy } from "@/content/fill";
import { LIVE } from "@/content/launch";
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
  const seen = /^(ws\.home\.readyTwice|ws\.bench|monitor\.steps\.edit_tell|login\.clips)/;
  const promise = /deux (versions|fois|débuts|textes)|two (versions|openings|texts)|twice|la version|the version/i;
  for (const [locale, written] of LANGUAGES) {
    const left = texts(fillCopy(written, { ...LIVE, twoVersions: false }))
      .filter(([key, text]) => promise.test(text) && !seen.test(key));
    assert.deepEqual(left, [], locale);
  }
});
