// The prices people read, the prices given to search engines and the prices in the
// database are the same numbers, or somebody pays for something else than they read.

import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { fillPage, rhythm, siteFacts } from "@/content/fill";
import landingEn from "@/content/landing.en.json";
import landingFr from "@/content/landing.fr.json";
import { LIVE } from "@/content/launch";
import legalFr from "@/content/legal.fr.json";
import { getLandingJson, getPages } from "@/content/pages";
import { PLANS } from "@/content/plans";
import { planOffers } from "@/lib/plan-offers";

const WEB = new URL("../", import.meta.url).pathname;
const MIGRATIONS = `${WEB}../../db/migrations/`;

const strings = (node: unknown): string[] =>
  typeof node === "string" ? [node] : node && typeof node === "object" ? Object.values(node).flatMap(strings) : [];

const written = readdirSync(`${WEB}content`)
  .filter((name) => name.endsWith(".json") && !name.startsWith("legal."))
  .map((name) => ({ name, texts: strings(JSON.parse(readFileSync(`${WEB}content/${name}`, "utf8"))) }));

test("one place gives the prices: no text writes ours by hand", () => {
  const ours = new RegExp(
    [PLANS.starter, PLANS.pro]
      .flatMap(({ price, clips }) => [`\\b${price}[\\s\\u00a0]?€`, `€${price}\\b`, `\\b${clips} clips\\b`])
      .join("|"),
  );
  for (const { name, texts } of written) {
    assert.deepEqual(texts.filter((text) => ours.test(text)), [], `content/${name}: write {{starterPrice}} or {{starterClips}}`);
  }
});

test("nothing is sold in minutes or credits any more", () => {
  const old = /cr[ée]dits?\b|minutes? (?:de vidéo|of video)|video minutes?|\/\s?100\b|sur 100\b|out of 100\b/i;
  for (const locale of ["fr", "en"] as const) {
    const page = strings([getLandingJson(locale), getPages(locale)]).filter((text) => old.test(text));
    assert.deepEqual(page, [], `${locale}: the plans are counted in clips`);
  }
});

test("a plan that is not open is announced, never offered", () => {
  const offered = planOffers().map(({ name, price }) => [name, price]);
  const open = [PLANS.starter, PLANS.pro].filter((plan) => plan.open).map(({ name, price }) => [name, String(price)]);
  assert.deepEqual(offered, open);
  for (const offer of planOffers(undefined, false)) assert.ok(!("availability" in offer), "nothing is in stock while payments are closed");
  for (const offer of planOffers(undefined, true)) assert.ok("availability" in offer);

  const opened = siteFacts("fr", { ...PLANS, pro: { ...PLANS.pro, open: true } });
  assert.equal(siteFacts("fr").proOpen, PLANS.pro.open);
  assert.equal(opened.proOpen, true);
});

test("before payments open, the home page announces the plan and sends nobody to buy it", () => {
  const buy = /choisir starter|tu prends un plan|pour télécharger|tu télécharges, tu postes|télécharge le fichier|paiement par carte|choose starter|take a plan|to download:|you download, you post|download the file|paid by card/i;
  for (const [locale, landing] of [["fr", landingFr], ["en", landingEn]] as const) {
    const said = (payments: boolean) =>
      strings(fillPage(landing, siteFacts(locale, PLANS, { ...LIVE, trial: true, payments }), locale)).filter((text) => buy.test(text));
    assert.equal(said(true).length, 6, locale);
    assert.deepEqual(said(false), [], locale);
  }
});

test("a month of clips is said the way somebody posts", () => {
  assert.equal(rhythm(12, "fr"), "environ 3 clips par semaine");
  assert.equal(rhythm(36, "en"), "more than a clip a day");
  assert.equal(rhythm(4, "fr"), "environ 1 clip par semaine");
});

test("the longest video is said before anyone pays, and the terms of sale agree", () => {
  const plans = { ...PLANS, starter: { ...PLANS.starter, videoMinutes: 45 } };
  const { pricing, faq } = fillPage(landingFr, siteFacts("fr", plans), "fr");
  for (const place of [pricing.plans[1], faq.items[0]]) assert.match(strings(place).join("\n"), /45\sminutes au plus/);

  const terms = strings(legalFr).join("\n");
  for (const { videoMinutes } of [PLANS.trial, PLANS.starter, PLANS.pro]) {
    assert.match(terms, new RegExp(`\\b${videoMinutes}[\\s\\u00a0]minutes`), "the terms of sale give another limit");
  }
});

test("the site and the database sell the same thing", () => {
  const sql = readdirSync(MIGRATIONS).sort().map((name) => readFileSync(`${MIGRATIONS}${name}`, "utf8")).join("\n");
  for (const [code, plan] of [["starter", PLANS.starter], ["pro", PLANS.pro]] as const) {
    // code, name, price in cents, clips or former credits, longest video in minutes
    const inserted = new RegExp(`\\('${code}', '[^']+', (\\d+), \\d+, (\\d+),`).exec(sql);
    assert.equal(Number(inserted?.[1]), plan.price * 100, `${code}: price in plan_definitions`);
    assert.equal(Number(inserted?.[2]), plan.videoMinutes, `${code}: longest video in plan_definitions`);
  }
  const trialMinutes = [...sql.matchAll(/set max_video_minutes = (\d+) where code = 'trial'/g)].at(-1);
  assert.equal(Number(trialMinutes?.[1]), PLANS.trial.videoMinutes, "trial: longest video in plan_definitions");
  // Written by the migration that turns credits into clips, once it is merged.
  const inClips = `${MIGRATIONS}20261223180100_plans_in_clips.sql`;
  if (!existsSync(inClips)) return;
  const clips = Object.fromEntries([...readFileSync(inClips, "utf8").matchAll(/\('(trial|starter|pro)', (\d+)\)/g)].map(([, code, count]) => [code, Number(count)]));
  assert.deepEqual(clips, { trial: PLANS.trial.clips, starter: PLANS.starter.clips, pro: PLANS.pro.clips });
});
