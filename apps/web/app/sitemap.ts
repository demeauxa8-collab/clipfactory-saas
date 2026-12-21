import type { MetadataRoute } from "next";

import { GUIDES } from "@/content/doc";
import { SEO_ROUTES, SITE_ROUTES, type SiteRouteKey } from "@/content/pages";
import { SITE } from "@/lib/site";

const PRIORITY: Record<SiteRouteKey, number> = {
  home: 1,
  how: 0.9,
  pricing: 0.9,
  who: 0.8,
  compare: 0.8,
  faq: 0.7,
  about: 0.6,
  notice: 0.3,
  terms: 0.3,
  sales: 0.4,
  privacy: 0.3,
};

export default function sitemap(): MetadataRoute.Sitemap {
  const lastModified = new Date();
  // Every public page, in French and in English, each pointing at its twin.
  const pages = (Object.keys(SITE_ROUTES) as SiteRouteKey[]).flatMap((key) =>
    (["fr", "en"] as const).map((locale) => ({
      url: `${SITE.url}${SITE_ROUTES[key][locale]}`,
      lastModified,
      changeFrequency:
        key === "home"
          ? ("weekly" as const)
          : ["notice", "terms", "sales", "privacy"].includes(key)
            ? ("yearly" as const)
            : ("monthly" as const),
      priority: PRIORITY[key],
      alternates: {
        languages: {
          fr: `${SITE.url}${SITE_ROUTES[key].fr}`,
          en: `${SITE.url}${SITE_ROUTES[key].en}`,
        },
      },
    })),
  );
  // SEO pages without an exact twin: French articles, English guides.
  const articles = [
    { path: SEO_ROUTES.clippingIa, priority: 0.7 },
    { path: SEO_ROUTES.clippingTools, priority: 0.7 },
    { path: SEO_ROUTES.guides, priority: 0.6 },
    ...GUIDES.guides.map((guide) => ({ path: `${SEO_ROUTES.guides}/${guide.slug}`, priority: 0.6 })),
  ].map(({ path, priority }) => ({
    url: `${SITE.url}${path}`,
    lastModified,
    changeFrequency: "monthly" as const,
    priority,
  }));
  return [...pages, ...articles];
}
