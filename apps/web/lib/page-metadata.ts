// Title, description, canonical, language links and share card of a public page.

import type { Metadata } from "next";

import { siteAlternates, type SiteLocale, type SiteRouteKey } from "@/content/pages";
import { SITE } from "@/lib/site";

type Meta = { title: string; description: string };

function metadata(locale: SiteLocale, url: string, meta: Meta, type: "website" | "article", alternates: Metadata["alternates"]): Metadata {
  const title = `${meta.title} · ${SITE.name}`;
  // Page-level openGraph and twitter replace the layout's: the image is restated.
  const image = { url: "/opengraph-image", width: 1200, height: 630, alt: SITE.name };
  return {
    title: meta.title,
    description: meta.description,
    alternates,
    openGraph: {
      type,
      siteName: SITE.name,
      locale: locale === "fr" ? "fr_FR" : "en_US",
      url,
      title,
      description: meta.description,
      images: [image],
    },
    twitter: { card: "summary_large_image", title, description: meta.description, images: [image] },
  };
}

/** A page that exists in both languages (SITE_ROUTES). */
export function siteMetadata(locale: SiteLocale, key: SiteRouteKey, meta: Meta): Metadata {
  const alternates = siteAlternates(key, locale);
  return metadata(locale, alternates.canonical, meta, "website", alternates);
}

/** Any other public page: guides, search pages. */
export function pageMetadata(
  locale: SiteLocale,
  path: string,
  meta: Meta,
  options: { article?: boolean; languages?: Record<string, string> } = {},
): Metadata {
  return metadata(locale, path, meta, options.article ? "article" : "website", {
    canonical: path,
    ...(options.languages ? { languages: options.languages } : {}),
  });
}
