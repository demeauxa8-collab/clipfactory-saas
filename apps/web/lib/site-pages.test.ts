// What would really break on the public pages, and what nobody would see:
// two pages answering the same search, a language with no way back, a link to
// nowhere, a sentence about a feature that is off.

import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { test } from "node:test";

import opusclipFr from "@/content/alternative-opusclip.fr.json";
import { findGuide, GUIDES, listedPages, SEARCH_PAGES } from "@/content/articles";
import changelog from "@/content/changelog.fr.json";
import { fillPage, siteFacts } from "@/content/fill";
import guidesEn from "@/content/guides.en.json";
import guidesFr from "@/content/guides.fr.json";
import landingEn from "@/content/landing.en.json";
import landingFr from "@/content/landing.fr.json";
import { LIVE } from "@/content/launch";
import { llmsText } from "@/content/llms";
import pagesEn from "@/content/pages.en.json";
import pagesFr from "@/content/pages.fr.json";
import { GUIDES_ROUTE, guidePath, SEO_ROUTES, SITE_ROUTES, START_URL } from "@/content/pages";
import { PLANS } from "@/content/plans";
import seoFr from "@/content/seo.fr.json";
import { shareImage, SITE_IMAGE } from "@/lib/page-metadata";

const WEB = new URL("../", import.meta.url).pathname;
const pages = listedPages();
const articles = [...GUIDES.fr.guides, ...GUIDES.en.guides, ...Object.values(SEARCH_PAGES)];

/** Everything the public site says, as it is written: with its switches still in it. */
const WRITTEN = [
  ["fr", landingFr], ["en", landingEn], ["fr", pagesFr], ["en", pagesEn], ["fr", guidesFr], ["en", guidesEn],
  ["fr", seoFr], ["fr", opusclipFr], ["fr", changelog],
] as const;

/** The site as it opens if the new editor is not ready. */
const FIRST_EDITOR = { ...LIVE, twoVersions: false, autoCampaign: false, threeStyles: false, topTexts: false };

const strings = (node: unknown): string[] =>
  typeof node === "string" ? [node] : node && typeof node === "object" ? Object.values(node).flatMap(strings) : [];

const twice = (values: string[]) => values.filter((value, i) => values.indexOf(value) !== i);

test("every page has its own title, description and address, short enough for a results page", () => {
  assert.deepEqual(twice(pages.map((page) => page.path)), []);
  assert.deepEqual(twice(pages.map((page) => page.meta.title)), []);
  assert.deepEqual(twice(pages.map((page) => page.meta.description)), []);
  for (const { path, meta } of pages) {
    assert.ok(meta.title.length >= 20 && meta.title.length <= 62, `${path}: title of ${meta.title.length} characters`);
    assert.ok(meta.description.length >= 90 && meta.description.length <= 175, `${path}: description of ${meta.description.length} characters`);
  }
});

test("the site is shared with a picture in each language, light enough for every messenger", () => {
  const files = [SITE_IMAGE.fr, SITE_IMAGE.en].map(({ url }) => `public${url}`);
  assert.deepEqual(twice(files), []);
  for (const file of files) assert.ok(statSync(`${WEB}${file}`).size < 300_000, `${file} is over 300 KB`);
});

test("a page with a demonstration is shared with its own picture", () => {
  for (const [path, copy] of [
    ...GUIDES.fr.guides.map((guide) => [guidePath(guide.slug), guide] as const),
    ...Object.entries(SEO_ROUTES).map(([key, path]) => [path, SEARCH_PAGES[key as keyof typeof SEO_ROUTES]] as const),
  ]) {
    if (!copy.demo) continue;
    const file = `public${shareImage(path)}`;
    assert.ok(existsSync(`${WEB}${file}`), `${file} is missing: node scripts/share-images.mjs http://localhost:3100 ${path}`);
  }
});

test("one page, one reader, one search", () => {
  const queries = articles.flatMap((copy) => (copy.reader ? [copy.reader.query.toLowerCase()] : []));
  assert.deepEqual(twice(queries), []);
  for (const guide of [...GUIDES.fr.guides, ...Object.values(SEARCH_PAGES)]) assert.ok(guide.reader, `${guide.meta.title}: no reader`);
});

test("a guide and its twin point at each other", () => {
  for (const locale of ["fr", "en"] as const) {
    for (const guide of GUIDES[locale].guides) {
      if (!guide.twin) continue;
      const twin = findGuide(guide.twin);
      assert.ok(twin, `${guide.slug}: its twin ${guide.twin} does not exist`);
      assert.notEqual(twin.locale, locale, `${guide.slug}: its twin speaks the same language`);
      assert.equal(twin.guide.twin, guide.slug, `${guide.twin} does not point back at ${guide.slug}`);
    }
  }
});

test("every link of the texts leads somewhere", () => {
  const known = new Set<string>([
    ...Object.values(SITE_ROUTES).flatMap((route) => [route.fr, route.en]),
    ...pages.map((page) => page.path),
    ...Object.values(GUIDES_ROUTE),
    ...[...GUIDES.fr.guides, ...GUIDES.en.guides].map((guide) => guidePath(guide.slug)),
    "/login",
  ]);
  const sections = new Map([
    ...[...GUIDES.fr.guides, ...GUIDES.en.guides].map((guide) => [guidePath(guide.slug), guide.sections] as const),
    ...Object.entries(SEO_ROUTES).map(([key, path]) => [path, SEARCH_PAGES[key as keyof typeof SEO_ROUTES].sections] as const),
  ]);
  const texts = WRITTEN.flatMap(([locale, written]) => strings(fillPage(written, siteFacts(locale), locale)));
  const links = [...texts, ...strings(articles)].flatMap((text) =>
    /^\/(\S|$)/.test(text) ? [text] : [...text.matchAll(/\]\((\/[^)]*)\)/g)].map((match) => match[1]!),
  );
  for (const link of new Set(links)) {
    const [path] = link.split(/[?#]/) as [string];
    const [, anchor] = link.split("#");
    if (anchor) assert.ok(sections.get(path)?.some((section) => section.id === anchor), `${link}: no such section`);
    if (path.startsWith("/media/looks/")) assert.ok(existsSync(`${WEB}public${path}/a-brut.mp4`), `${link}: no clips there`);
    else assert.ok(known.has(path) || existsSync(`${WEB}public${path}`), `${link} leads nowhere`);
    if (path === "/login") assert.ok([path, START_URL].includes(link), `${link} is not where a newcomer starts`);
  }
});

test("no start button leads to the form that asks for a campaign name", () => {
  const live = [
    ...["content", "components/site"].flatMap((folder) =>
      readdirSync(`${WEB}${folder}`, { recursive: true, encoding: "utf8" })
        .filter((file) => /\.(json|tsx?)$/.test(file))
        .map((file) => `${folder}/${file}`),
    ),
    "components/marketing/mobile-menu.tsx",
    "components/prototypes/redesign/apple-edit-axis.tsx",
  ];
  assert.deepEqual(live.filter((file) => readFileSync(`${WEB}${file}`, "utf8").includes("/app/campaigns/new")), []);
});

test("a feature that is off leaves no trace in the texts", () => {
  const traces: [keyof typeof LIVE, RegExp][] = [
    ["twoVersions", /deux versions|two versions|version 2|ta version|la version|(your|the) version/i],
    ["threeStyles", /étiquettes (ou|\(|et) |surligné \(|trois styles|three (caption )?(looks|styles)|highlighted:/i],
    ["trial", /clip offert|clips? (is|are) free|premier clip est offert/i],
    ["opusclipPage", /\/alternative-opusclip/],
  ];
  for (const [name, words] of traces) {
    const off = { ...LIVE, [name]: false };
    for (const [locale, written] of WRITTEN) {
      const left = strings(fillPage(written, siteFacts(locale, PLANS, off), locale)).filter((text) => words.test(text));
      assert.deepEqual(left, [], `${name} is off and still written`);
    }
  }
});

test("while payments are closed, no page tells anybody to pay or to download", () => {
  const now = /pour (le |la |les )télécharger|\*\*télécharge\*\*|\btu (le |la |les )?télécharges (le|la|ta) |t’abonner|il faut un (plan|abonnement)|tu paies au |paiement par carte chaque mois, géré|to download (it|them)|\bdownload (it|the)\b|you need a plan|paid by card/i;
  const said = (locale: "fr" | "en", written: object, payments: boolean) =>
    strings(fillPage(written, siteFacts(locale, PLANS, { ...LIVE, trial: true, payments }), locale)).filter((text) => now.test(text.replaceAll("\u00a0", " ")));
  // The home page has its own test, in lib/plans.test.ts.
  for (const [locale, written] of WRITTEN) if (written !== landingFr && written !== landingEn) assert.deepEqual(said(locale, written, false), []);
  for (const [locale, written] of [["fr", pagesFr], ["en", pagesEn], ["fr", seoFr]] as const) assert.ok(said(locale, written, true).length, "open, the page says how to get the file");

  const answers = [pagesFr, pagesEn].flatMap(({ how, who, compare, about }) => [how.lead, who.lead, compare.lead, about.lead]);
  for (const lead of answers) assert.doesNotMatch(lead, /télécharg|\bpaies?\b|\bpayer\b|abonne|download|\bpay(?!é)\b|subscri/i);
});

type Grid = { columns: unknown[]; rows: { label: string; cells: unknown[] }[] };
const grids = (node: unknown): Grid[] => {
  if (!node || typeof node !== "object") return [];
  const inside = Object.values(node).flatMap(grids);
  return "columns" in node && "rows" in node ? [node as Grid, ...inside] : inside;
};

test("every clip and picture a text names is there, with either editor", () => {
  type Demo = { files: string; looks: { id: string }[]; versions: { id: string }[] };
  const demos = (node: unknown): Demo[] =>
    !node || typeof node !== "object" ? [] : "files" in node ? [node as Demo] : Object.values(node).flatMap(demos);
  const screens = (node: unknown): { screen: { name: string } }[] =>
    !node || typeof node !== "object" ? [] : "screen" in node ? [node as { screen: { name: string } }] : Object.values(node).flatMap(screens);
  const files: string[] = [];
  for (const live of [LIVE, FIRST_EDITOR]) {
    for (const [locale, landing] of [["fr", landingFr], ["en", landingEn]] as const) {
      const { deliverable, passage } = fillPage(landing, siteFacts(locale, PLANS, live), locale);
      const [, words, , versions] = deliverable.cards;
      for (const { picture, behind } of passage.clips) files.push(`/media/looks/${locale}/${picture}.webp`, `/media/looks/${locale}/${behind}.webp`);
      for (const { id } of words!.looks!) files.push(`/media/looks/${locale}/words-${id}.webp`);
      for (const { picture } of versions!.versions!) files.push(`/media/looks/${locale}/${picture}.webp`);
    }
    for (const { screen } of screens(fillPage(seoFr, siteFacts("fr", PLANS, live), "fr"))) {
      for (const size of ["wide", "phone"]) files.push(`/media/app/${screen.name}-${size}.webp`);
    }
    for (const { files: folder, looks, versions } of demos(fillPage(seoFr, siteFacts("fr", PLANS, live), "fr"))) {
      for (const version of versions) for (const look of looks) for (const type of ["mp4", "webp"]) files.push(`${folder}/${version.id}-${look.id}.${type}`);
    }
  }
  assert.ok(files.some((file) => file.endsWith(".mp4")));
  assert.deepEqual([...new Set(files)].filter((file) => !existsSync(`${WEB}public${file}`)), []);
});

test("a table keeps its columns whatever is switched off", () => {
  for (const name of Object.keys(LIVE) as (keyof typeof LIVE)[]) {
    for (const [locale, written] of WRITTEN) {
      for (const { columns, rows } of grids(fillPage(written, siteFacts(locale, PLANS, { ...LIVE, [name]: !LIVE[name] }), locale))) {
        assert.deepEqual(rows.filter((row) => row.cells.length !== columns.length), [], `${name} is turned`);
      }
    }
  }
});

test("opened with the first editor, the site promises nothing of the new one", () => {
  const promise = new RegExp(
    [
      /deux (versions|débuts|montages|textes)|montée? de deux façons|(monté|monte) (\S+ ){0,2}deux fois|chacun en deux|two (versions|openings|edits|lines)|opened two ways|edited twice|each in two|both versions/,
      /trois (styles|habillages)|styles? (de|des) (sous-titres|textes)|étiquettes? de couleur|surligné|three (caption )?(looks|styles)|caption (looks|styles)|highlighted/,
      /(remplit|écrit) (la fiche|toute? seule?|une fiche)|(la|sa) fiche (se|:)|corrige la fiche|sur les invités|qui sont les invités|(fills?|writing|correct) (in )?(the|a) sheet|its sheet|the guests/,
      /(titres?|textes?) (pour|du) (le )?haut|titles? for the top/,
    ]
      .map((part) => part.source)
      .join("|"),
    "i",
  );
  for (const [locale, written] of WRITTEN) {
    const said = strings(fillPage(written, siteFacts(locale, PLANS, FIRST_EDITOR), locale));
    assert.deepEqual(said.filter((text) => promise.test(text.replaceAll("\u00a0", " "))), []);
  }
  const [llms] = llmsText(siteFacts("en", PLANS, FIRST_EDITOR)).split("## Pages");
  assert.doesNotMatch(llms!, promise);
  // What is no longer true is replaced, not cut out: every step is still there.
  for (const [locale, landing, pages] of [["fr", landingFr, pagesFr], ["en", landingEn, pagesEn]] as const) {
    const facts = siteFacts(locale, PLANS, FIRST_EDITOR);
    assert.equal(fillPage(landing, facts, locale).workflow.steps.length, landing.workflow.steps.length);
    assert.equal(fillPage(pages, facts, locale).how.chapters.length, pages.how.chapters.length);
    assert.equal(fillPage(pages, facts, locale).compare.rows.length, pages.compare.rows.length);
  }
});
