// Every guide and search page, with today's facts already in place.
//
// One page per search, no overlap:
//   /clipping-ia                    « outil de clipping IA »: what it does for you
//   /clipping-tools                 « outil pro de clipping »: which tool, at what real cost
//   /alternative-opusclip           « alternative OpusClip »
//   /guides/<slug>                  one trade question each, in French and in English

import opusclipFr from "./alternative-opusclip.fr.json";
import type { ArticleBlock, ArticleCopy, GuideCopy, GuidesIndexCopy, SearchPageCopy } from "./article";
import { fillPage, siteFacts } from "./fill";
import guidesEn from "./guides.en.json";
import guidesFr from "./guides.fr.json";
import { LIVE } from "./launch";
import { GUIDES_ROUTE, guidePath, SEO_ROUTES, type SeoRouteKey, type SiteLocale } from "./pages";
import seoFr from "./seo.fr.json";

type GuidesCopy = { index: GuidesIndexCopy; guides: GuideCopy[] };

const written: Record<SiteLocale, GuidesCopy> = {
  fr: guidesFr as unknown as GuidesCopy,
  en: guidesEn as unknown as GuidesCopy,
};

export const GUIDES: Record<SiteLocale, GuidesCopy> = {
  fr: fillPage(written.fr, siteFacts("fr"), "fr"),
  en: fillPage(written.en, siteFacts("en"), "en"),
};

/** Pages written for one French search each. */
export const SEARCH_PAGES = fillPage({ ...seoFr, opusclip: opusclipFr } as unknown as Record<SeoRouteKey, SearchPageCopy>, siteFacts("fr"), "fr");

/** Slugs are unique across languages: the guides of both live under /guides. */
export function findGuide(slug: string): { locale: SiteLocale; guide: GuideCopy } | null {
  for (const locale of ["fr", "en"] as const) {
    const guide = GUIDES[locale].guides.find((item) => item.slug === slug);
    if (guide) return { locale, guide };
  }
  return null;
}

/** hreflang links: the same guide in the other language, or none when it has no twin. */
export function guideLanguages(locale: SiteLocale, guide: GuideCopy): Record<string, string> | undefined {
  if (!guide.twin) return undefined;
  const own = guidePath(guide.slug);
  const twin = guidePath(guide.twin);
  const fr = locale === "fr" ? own : twin;
  return { fr, en: locale === "en" ? own : twin, "x-default": fr };
}

export const GUIDES_LANGUAGES = { ...GUIDES_ROUTE, "x-default": GUIDES_ROUTE.fr };

/* ── Every page above, for the sitemap and llms.txt ── */

export type ListedPage = {
  path: string;
  locale: SiteLocale;
  meta: { title: string; description: string };
  /** What the page answers, in its first lines. */
  lead: string;
  updatedIso: string;
  languages?: Record<string, string>;
};

/** The comparison with OpusClip can be withdrawn on its own: one line in launch.ts. */
export const isOpen = (page: SeoRouteKey): boolean => page !== "opusclip" || LIVE.opusclipPage;

export function listedPages(): ListedPage[] {
  const search = (Object.keys(SEO_ROUTES) as SeoRouteKey[]).filter((key) => isOpen(key)).map((key) => {
    const { meta, lead, updatedIso } = SEARCH_PAGES[key];
    return { path: SEO_ROUTES[key], locale: "fr" as const, meta, lead, updatedIso };
  });
  const guides = (["fr", "en"] as const).flatMap((locale) => {
    const { index, guides } = GUIDES[locale];
    const pages = guides.map((guide) => ({
      path: guidePath(guide.slug),
      locale,
      meta: guide.meta,
      lead: guide.lead,
      updatedIso: guide.updatedIso,
      languages: guideLanguages(locale, guide),
    }));
    // The list changes when one of its guides does.
    const updatedIso = pages.map((page) => page.updatedIso).sort().at(-1)!;
    return [{ path: GUIDES_ROUTE[locale] as string, locale, meta: index.meta, lead: index.lead, updatedIso, languages: GUIDES_LANGUAGES }, ...pages];
  });
  return [...search, ...guides];
}

/* ── Reading time ── */

const WORDS_A_MINUTE = 220;

function textOf(node: unknown): string {
  if (typeof node === "string") return node;
  if (Array.isArray(node)) return node.map(textOf).join(" ");
  if (node && typeof node === "object") return Object.entries(node).filter(([key]) => key !== "href").map(([, value]) => textOf(value)).join(" ");
  return "";
}

export function readingMinutes(copy: Pick<ArticleCopy, "lead" | "sections">): number {
  const words = textOf([copy.lead, copy.sections.map((section) => [section.title, section.blocks as ArticleBlock[]])])
    .split(/\s+/)
    .filter(Boolean).length;
  return Math.max(1, Math.round(words / WORDS_A_MINUTE));
}
