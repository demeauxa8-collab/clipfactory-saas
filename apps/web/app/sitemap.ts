import type { MetadataRoute } from "next";

import { SITE_ROUTES, type SiteRouteKey } from "@/content/pages";
import { SITE } from "@/lib/site";

const PRIORITY: Record<SiteRouteKey, number> = {
  home: 1,
  how: 0.9,
  pricing: 0.9,
  who: 0.8,
  compare: 0.8,
  faq: 0.7,
  about: 0.6,
};

export default function sitemap(): MetadataRoute.Sitemap {
  const lastModified = new Date();
  // Every public page, in French and in English, each pointing at its twin.
  const pages = (Object.keys(SITE_ROUTES) as SiteRouteKey[]).flatMap((key) =>
    (["fr", "en"] as const).map((locale) => ({
      url: `${SITE.url}${SITE_ROUTES[key][locale]}`,
      lastModified,
      changeFrequency: key === "home" ? ("weekly" as const) : ("monthly" as const),
      priority: PRIORITY[key],
      alternates: {
        languages: {
          fr: `${SITE.url}${SITE_ROUTES[key].fr}`,
          en: `${SITE.url}${SITE_ROUTES[key].en}`,
        },
      },
    })),
  );
  const legal = ["/legal/terms", "/legal/privacy"].map((path) => ({
    url: `${SITE.url}${path}`,
    lastModified,
    changeFrequency: "yearly" as const,
    priority: 0.3,
  }));
  return [...pages, ...legal];
}
