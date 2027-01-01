// Turns the written texts into what is true today.
//
//   {{#trial}}…{{/trial}}     kept while the fact is true
//   {{^trial}}…{{/trial}}     kept while it is not
//   {{starterPrice}}          replaced by its value
//   { "if": "trial", … }      a whole block, list item, row or section
//
// A sentence that loses its fact disappears, and so does whatever held only that
// sentence: a list item, a table row, a section.

import { LIVE } from "./launch";
import type { SiteLocale } from "./pages";
import { PLANS, type PaidPlan, type Plans } from "./plans";

export type Facts = Record<string, string | number | boolean>;

const SECTION = /\{\{([#^])(\w+)\}\}([\s\S]*?)\{\{\/\2\}\}/g;
const VALUE = /\{\{(\w+)\}\}/g;
/** Lists whose items are rows: a row with a missing cell goes away whole. */
const ROWS = new Set(["rows", "kv", "pairs"]);

const holds = (facts: Facts, name: string): boolean => {
  if (!(name in facts)) throw new Error(`Unknown fact: ${name}`);
  return facts[name] !== false && facts[name] !== "";
};

/** One string with its facts in place, or null when nothing is left to say. */
export function fillText(text: string, facts: Facts): string | null {
  let out = text;
  while (SECTION.test(out)) {
    SECTION.lastIndex = 0;
    out = out.replace(SECTION, (_, sign: string, name: string, inside: string) =>
      holds(facts, name) === (sign === "#") ? inside : "",
    );
  }
  out = out.replace(VALUE, (_, name: string) => {
    if (!holds(facts, name)) throw new Error(`{{${name}}} has no value here: write its sentence inside {{#${name}}}…{{/${name}}}`);
    return String(facts[name]);
  });
  const clean = out.replace(/ {2,}/g, " ").trim();
  return clean === "" ? null : clean;
}

const isOff = (node: unknown, facts: Facts) =>
  node !== null && typeof node === "object" && "if" in node && typeof node.if === "string" && !holds(facts, node.if);

function fillNode(node: unknown, facts: Facts, key?: string): unknown {
  if (typeof node === "string") return node === "" ? "" : fillText(node, facts);
  if (Array.isArray(node)) {
    const items = node
      .filter((item) => !isOff(item, facts))
      .map((item) => {
        const filled = fillNode(item, facts);
        const isRow = key !== undefined && ROWS.has(key) && Array.isArray(item);
        return isRow && (filled as unknown[]).length !== item.length ? null : filled;
      })
      .filter((item) => item !== null);
    return items.length === 0 && node.length > 0 ? null : items;
  }
  if (node && typeof node === "object") {
    const out: Record<string, unknown> = {};
    for (const [name, value] of Object.entries(node)) {
      // An optional part that is off leaves the rest in place; a text left empty takes its owner with it.
      if (name === "if" || isOff(value, facts)) continue;
      const filled = fillNode(value, facts, name);
      if (filled === null) return null;
      out[name] = filled;
    }
    return out;
  }
  return node;
}

/** French spacing, so a line never starts with « ? » and a number never leaves its unit. */
export function frenchSpaces(text: string): string {
  return text
    .replace(/ ([:;?!»%€$])/g, "\u00a0$1")
    .replace(/« /g, "«\u00a0")
    .replace(/(\d) × (?=\d)/g, "$1\u00a0×\u00a0")
    .replace(/(\d) (?=\d{3}(?!\d))/g, "$1\u00a0")
    .replace(/(\d) (?=(?:s|h|min|secondes?|minutes?|heures?|jours?|vues?|clips?)(?![\p{L}\d]))/gu, "$1\u00a0");
}

function spaced(node: unknown): unknown {
  if (typeof node === "string") return frenchSpaces(node);
  if (Array.isArray(node)) return node.map(spaced);
  if (node && typeof node === "object") return Object.fromEntries(Object.entries(node).map(([key, value]) => [key, spaced(value)]));
  return node;
}

/** Written copy with its facts in place, and nothing else touched. */
export function fillCopy<T>(copy: T, facts: Facts): T {
  const filled = fillNode(copy, facts);
  if (filled === null) throw new Error("A page lost its title or all of its text");
  return filled as T;
}

/** A page with its facts in place, spaced the way its language is printed. */
export function fillPage<T>(page: T, facts: Facts, locale: SiteLocale): T {
  const filled = fillCopy(page, facts);
  return (locale === "fr" ? spaced(filled) : filled) as T;
}

/* ── What the texts may state about ClipFactory ── */

const PRINTED = { fr: "fr-FR", en: "en-IE" } as const;

/** « 29 € », « 2,42 € »; "€29", "€2.42". */
export function euros(amount: number, locale: SiteLocale): string {
  const digits = Number.isInteger(amount) ? 0 : 2;
  return new Intl.NumberFormat(PRINTED[locale], {
    style: "currency",
    currency: "EUR",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(amount);
}

/** One euro in dollars: European Central Bank, 24 December 2026. The pages that use it give that date. */
const EURO_IN_DOLLARS = 1.0695;

/** Views that pay a month back at $1 per thousand, after a 10% platform fee. Thousands, rounded down: "more than 34,000". */
const viewsFor = (price: number, locale: SiteLocale) =>
  new Intl.NumberFormat(PRINTED[locale]).format(Math.floor((price * EURO_IN_DOLLARS) / 0.9) * 1000).replace(/\u202f/g, "\u00a0");

/** The free trial in two words, in one breath and in one sentence: its size is one number in plans.ts. */
const trialWords = (clips: number, minutes: string, locale: SiteLocale): Facts =>
  locale === "fr"
    ? {
        trialCount: clips > 1 ? `${clips} clips` : "1 clip",
        trialSeen: clips > 1 ? `Tu les vois en entier, avec notre nom sur l’image` : "Tu le vois en entier, avec notre nom sur l’image",
        trialWatch: clips > 1 ? "Tu regardes tes clips en entier, avec notre nom sur l’image." : "Tu regardes ton clip en entier, avec notre nom sur l’image.",
        trialOffer: clips > 1 ? `${clips} clips offerts, sans carte` : "Un clip offert, sans carte",
        trialLine: clips > 1 ? `Les ${clips} premiers clips sont offerts, sans carte, sur une vidéo de ${minutes} au plus.` : `Le premier clip est offert, sans carte, sur une vidéo de ${minutes} au plus.`,
      }
    : {
        trialCount: clips > 1 ? `${clips} clips` : "1 clip",
        trialSeen: clips > 1 ? "You watch them in full, with our name on the picture" : "You watch it in full, with our name on the picture",
        trialWatch: clips > 1 ? "Watch your clips in full, with our name on the picture." : "Watch your clip in full, with our name on the picture.",
        trialOffer: clips > 1 ? `${clips} free clips, no card` : "One free clip, no card",
        trialLine: clips > 1 ? `Your first ${clips} clips are free, no card needed, on a video of ${minutes} at most.` : `Your first clip is free, no card needed, on a video of ${minutes} at most.`,
      };

const cents = (amount: number) => Math.round(amount * 100) / 100;

const WEEKS_A_MONTH = 52 / 12;

/** What a month of clips means for somebody who posts: "about 3 clips a week". */
export function rhythm(clips: number, locale: SiteLocale): string {
  const perWeek = clips / WEEKS_A_MONTH;
  if (perWeek > 7) return locale === "fr" ? "plus d’un clip par jour" : "more than a clip a day";
  const count = Math.max(1, Math.round(perWeek));
  return locale === "fr"
    ? `environ ${count} clip${count > 1 ? "s" : ""} par semaine`
    : `about ${count} clip${count > 1 ? "s" : ""} a week`;
}

const planFacts = (name: string, plan: PaidPlan, locale: SiteLocale): Facts => ({
  [`${name}Name`]: plan.name,
  [`${name}Price`]: euros(plan.price, locale),
  [`${name}Clips`]: plan.clips,
  [`${name}Rhythm`]: rhythm(plan.clips, locale),
  [`${name}Videos`]: plan.videosAtOnce,
  [`${name}Longest`]: `${plan.videoMinutes} minutes`,
  [`${name}PerClip`]: euros(cents(plan.price / plan.clips), locale),
  [`${name}Open`]: plan.open,
});

export function siteFacts(
  locale: SiteLocale,
  plans: Plans = PLANS,
  live: Record<string, boolean> = LIVE,
): Facts {
  return {
    ...live,
    // The first editor has one way of writing: white, the spoken word in green. The looks came with the new one.
    karaoke: !live.twoVersions && !live.threeStyles,
    trialClips: plans.trial.clips,
    trialLongest: `${plans.trial.videoMinutes} minutes`,
    ...trialWords(plans.trial.clips, `${plans.trial.videoMinutes} minutes`, locale),
    ...planFacts("starter", plans.starter, locale),
    starterAmount: plans.starter.price,
    starterViews: viewsFor(plans.starter.price, locale),
    euroRate: new Intl.NumberFormat(PRINTED[locale], { maximumFractionDigits: 4 }).format(EURO_IN_DOLLARS),
    ...planFacts("pro", plans.pro, locale),
  };
}
