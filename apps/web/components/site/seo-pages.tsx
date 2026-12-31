// Guides and search pages: which text goes with which address, title and links.
// The texts are in content/, the frame in article-page.tsx.

import type { Metadata } from "next";
import { notFound } from "next/navigation";

import type { GuideCopy, Reader } from "@/content/article";
import { findGuide, guideLanguages, GUIDES, GUIDES_LANGUAGES, isOpen, SEARCH_PAGES } from "@/content/articles";
import { getPages, GUIDES_ROUTE, guidePath, SEO_ROUTES, SITE_ROUTES, type SeoRouteKey, type SiteLocale } from "@/content/pages";
import { pageMetadata } from "@/lib/page-metadata";
import { SITE } from "@/lib/site";

import { ArticlePage, type NextRead } from "./article-page";
import { GuidesIndex } from "./guides-index";

const HOME = (locale: SiteLocale) => ({ name: SITE.name, href: SITE_ROUTES.home[locale] });
const ALL_GUIDES = (locale: SiteLocale) => ({ name: "Guides", href: GUIDES_ROUTE[locale] });

const asNext = (guide: GuideCopy): NextRead => ({ href: guidePath(guide.slug), ...guide.card });

/** What to read next: the slug of a guide, or the address of a search page. */
const nextReads = (locale: SiteLocale, names: string[]) =>
  names.map((name): NextRead => {
    const guide = GUIDES[locale].guides.find((item) => item.slug === name);
    if (guide) return asNext(guide);
    const key = (Object.keys(SEO_ROUTES) as SeoRouteKey[]).find((item) => SEO_ROUTES[item] === name);
    if (!key || locale !== "fr") throw new Error(`Nothing to read next at: ${name}`);
    return { href: name, ...SEARCH_PAGES[key].card };
  });

/** The page written for the reader of a guide. A creator has the home, which every page leads to. */
function pageForReader(locale: SiteLocale, reader?: Reader): NextRead[] {
  const key = reader?.who === "agency" ? "agencies" : reader?.who === "clipper" ? "clippers" : null;
  if (!key) return [];
  const { titleA, titleB, meta } = getPages(locale)[key];
  return [{ href: SITE_ROUTES[key][locale], title: `${titleA} ${titleB}`, text: meta.description }];
}

/* ── A guide ── */

export const guideSlugs = () => [...GUIDES.fr.guides, ...GUIDES.en.guides].map((guide) => guide.slug);

export function guideMetadata(slug: string): Metadata {
  const found = findGuide(slug);
  if (!found) return {};
  const { locale, guide } = found;
  const path = guidePath(slug);
  return pageMetadata(locale, path, guide.meta, {
    article: true,
    languages: guideLanguages(locale, guide),
  });
}

export function GuidePage({ slug }: { slug: string }) {
  const found = findGuide(slug);
  if (!found) notFound();
  const { locale, guide } = found;
  const { index } = GUIDES[locale];
  const other = locale === "fr" ? "en" : "fr";
  return (
    <ArticlePage
      locale={locale}
      path={guidePath(slug)}
      copy={guide}
      labels={index.labels}
      switchHref={guide.twin ? guidePath(guide.twin) : GUIDES_ROUTE[other]}
      crumbs={[HOME(locale), ALL_GUIDES(locale), { name: guide.meta.title, href: guidePath(slug) }]}
      next={[...pageForReader(locale, guide.reader), ...nextReads(locale, guide.next)]}
    />
  );
}

/* ── A search page, French only ── */

export const seoMetadata = (key: SeoRouteKey): Metadata =>
  pageMetadata("fr", SEO_ROUTES[key], SEARCH_PAGES[key].meta, { article: true });

export function SeoArticlePage({ page }: { page: SeoRouteKey }) {
  if (!isOpen(page)) notFound();
  const copy = SEARCH_PAGES[page];
  return (
    <ArticlePage
      locale="fr"
      path={SEO_ROUTES[page]}
      copy={copy}
      labels={GUIDES.fr.index.labels}
      switchHref={SITE_ROUTES.home.en}
      crumbs={[HOME("fr"), { name: copy.meta.title, href: SEO_ROUTES[page] }]}
      next={[...pageForReader("fr", copy.reader), ...nextReads("fr", copy.next)]}
    />
  );
}

/* ── The list of guides ── */

export const guidesIndexMetadata = (locale: SiteLocale) =>
  pageMetadata(locale, GUIDES_ROUTE[locale], GUIDES[locale].index.meta, { languages: GUIDES_LANGUAGES });

export function GuidesIndexPage({ locale }: { locale: SiteLocale }) {
  const { index, guides } = GUIDES[locale];
  return (
    <GuidesIndex
      locale={locale}
      copy={index}
      guides={guides}
      rows={guides.map(asNext)}
      switchHref={GUIDES_ROUTE[locale === "fr" ? "en" : "fr"]}
      crumbs={[HOME(locale), ALL_GUIDES(locale)]}
    />
  );
}
