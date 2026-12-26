// What would really break on the public pages, and what nobody would see:
// two pages answering the same search, a language with no way back, a link to
// nowhere, a sentence about a feature that is off.

import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { findGuide, GUIDES, listedPages, SEARCH_PAGES } from "@/content/articles";
import { fillPage, siteFacts } from "@/content/fill";
import guidesEn from "@/content/guides.en.json";
import guidesFr from "@/content/guides.fr.json";
import landingEn from "@/content/landing.en.json";
import landingFr from "@/content/landing.fr.json";
import { LIVE } from "@/content/launch";
import pagesEn from "@/content/pages.en.json";
import pagesFr from "@/content/pages.fr.json";
import { GUIDES_ROUTE, guidePath, SEO_ROUTES, SITE_ROUTES, START_URL } from "@/content/pages";
import { PLANS } from "@/content/plans";
import seoFr from "@/content/seo.fr.json";
import { shareImage } from "@/lib/page-metadata";

const WEB = new URL("../", import.meta.url).pathname;
const pages = listedPages();
const articles = [...GUIDES.fr.guides, ...GUIDES.en.guides, ...Object.values(SEARCH_PAGES)];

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
  const links = articles.flatMap((copy) =>
    strings(copy).flatMap((text) => (text.startsWith("/") ? [text] : [...text.matchAll(/\]\((\/[^)]*)\)/g)].map((match) => match[1]!))),
  );
  for (const link of new Set(links)) {
    const [path] = link.split(/[?#]/) as [string];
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
  const texts = [["fr", guidesFr], ["en", guidesEn], ["fr", seoFr], ["fr", pagesFr], ["en", pagesEn], ["fr", landingFr], ["en", landingEn]] as const;
  for (const [name, words] of traces) {
    const off = { ...LIVE, [name]: false };
    for (const [locale, written] of texts) {
      const left = strings(fillPage(written, siteFacts(locale, PLANS, off), locale)).filter((text) => words.test(text));
      assert.deepEqual(left, [], `${name} is off and still written`);
    }
  }
});
