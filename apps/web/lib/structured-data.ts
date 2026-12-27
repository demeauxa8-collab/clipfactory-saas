// What search engines are told about a page, beside its text. Everything here is
// also visible on the page it describes.

import type { ArticleCopy } from "@/content/article";
import { SITE_ROUTES, type SiteLocale } from "@/content/pages";
import { shareImage, SITE_IMAGE } from "@/lib/page-metadata";
import { SITE } from "@/lib/site";

const organization = { "@type": "Organization", name: SITE.name, url: SITE.url };

export function articleData(locale: SiteLocale, path: string, copy: ArticleCopy) {
  return {
    "@context": "https://schema.org",
    "@type": "Article",
    headline: copy.meta.title,
    description: copy.meta.description,
    mainEntityOfPage: `${SITE.url}${path}`,
    inLanguage: locale,
    datePublished: copy.publishedIso,
    dateModified: copy.updatedIso,
    image: `${SITE.url}${copy.demo ? shareImage(path) : SITE_IMAGE[locale].url}`,
    author: { ...organization, url: `${SITE.url}${SITE_ROUTES.about[locale]}` },
    publisher: organization,
  };
}
