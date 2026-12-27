import type { MetadataRoute } from "next";

import { listedPages } from "@/content/articles";
import { LEGAL, type LegalKey } from "@/content/doc";
import { siteAlternates, SITE_ROUTES, type SiteLocale, type SiteRouteKey } from "@/content/pages";
import { SITE } from "@/lib/site";

const absolute = (languages: Record<string, string>) =>
  Object.fromEntries(Object.entries(languages).map(([language, path]) => [language, `${SITE.url}${path}`]));

/** Every public page. A date is given only where the page itself states one. */
export default function sitemap(): MetadataRoute.Sitemap {
  const pages = (Object.keys(SITE_ROUTES) as SiteRouteKey[]).flatMap((key) =>
    (["fr", "en"] as SiteLocale[]).map((locale) => {
      const { canonical, languages } = siteAlternates(key, locale);
      const legal = LEGAL[locale][key as LegalKey];
      return {
        url: `${SITE.url}${canonical}`,
        ...(legal ? { lastModified: legal.updatedIso } : {}),
        alternates: { languages: absolute(languages) },
      };
    }),
  );
  const articles = listedPages().map(({ path, updatedIso, languages }) => ({
    url: `${SITE.url}${path}`,
    lastModified: updatedIso,
    ...(languages ? { alternates: { languages: absolute(languages) } } : {}),
  }));
  return [...pages, ...articles];
}
