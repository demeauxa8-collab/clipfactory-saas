import { fillPage, siteFacts } from "./fill";
import landingEn from "./landing.en.json";
import landingFr from "./landing.fr.json";
import pagesEn from "./pages.en.json";
import pagesFr from "./pages.fr.json";

export type SiteLocale = "fr" | "en";
export type PagesCopy = typeof pagesFr;
export type LandingJson = typeof landingFr;

/** The written texts, once each, with the prices and features of today in place. */
function withFacts<T>(written: Record<SiteLocale, T>) {
  const ready: Partial<Record<SiteLocale, T>> = {};
  return (locale: SiteLocale): T => (ready[locale] ??= fillPage(written[locale], siteFacts(locale), locale));
}

// Typed on purpose: tsc fails here when an English file drifts from the French one.
export const getPages = withFacts<PagesCopy>({ fr: pagesFr, en: pagesEn });
export const getLandingJson = withFacts<LandingJson>({ fr: landingFr, en: landingEn });

/** Public URL of every marketing page, per language. French lives at the root. */
export const SITE_ROUTES = {
  home: { fr: "/", en: "/en" },
  how: { fr: "/fonctionnement", en: "/en/how-it-works" },
  who: { fr: "/pour-qui", en: "/en/who-its-for" },
  agencies: { fr: "/agences", en: "/en/agencies" },
  clippers: { fr: "/clippeurs", en: "/en/clippers" },
  pricing: { fr: "/tarifs", en: "/en/pricing" },
  compare: { fr: "/comparatif", en: "/en/compare" },
  faq: { fr: "/faq", en: "/en/faq" },
  about: { fr: "/a-propos", en: "/en/about" },
  // Legal pages: French is the master text, the English one is a translation.
  notice: { fr: "/mentions-legales", en: "/en/legal/notice" },
  terms: { fr: "/cgu", en: "/en/legal/terms" },
  sales: { fr: "/cgv", en: "/en/legal/sales" },
  privacy: { fr: "/confidentialite", en: "/en/legal/privacy" },
} as const;

/** Legal pages, in the order the footer lists them. */
export const LEGAL_ROUTE_KEYS = ["notice", "terms", "sales", "privacy"] as const;

/** Search pages written for French readers only. */
export const SEO_ROUTES = {
  clippingIa: "/clipping-ia",
  clippingTools: "/clipping-tools",
  opusclip: "/alternative-opusclip",
} as const;

/** The list of guides, per language. A guide keeps one address whatever its language. */
export const GUIDES_ROUTE = { fr: "/guides", en: "/en/guides" } as const;
export const guidePath = (slug: string) => `/guides/${slug}`;

export type SiteRouteKey = keyof typeof SITE_ROUTES;

/** The day the facts of a product page were last read over. The page shows it, and the sitemap gives the same one. */
export const PAGES_UPDATED = {
  how: "2027-01-01",
  who: "2027-01-01",
  agencies: "2027-01-01",
  clippers: "2027-01-01",
  pricing: "2026-12-27",
  compare: "2026-12-27",
  faq: "2026-12-27",
  about: "2026-12-27",
} as const satisfies Partial<Record<SiteRouteKey, string>>;
export type DatedPage = keyof typeof PAGES_UPDATED;
export type SeoRouteKey = keyof typeof SEO_ROUTES;

export const LOGIN_URL = "/login";
/** Where every start button leads: the app opens on “paste a video”. */
export const START_URL = "/login?next=/app";

export function otherSiteLocale(locale: SiteLocale): SiteLocale {
  return locale === "fr" ? "en" : "fr";
}

/** `metadata.alternates` for a page: canonical plus hreflang links. */
export function siteAlternates(key: SiteRouteKey, locale: SiteLocale) {
  return {
    canonical: SITE_ROUTES[key][locale],
    languages: {
      fr: SITE_ROUTES[key].fr,
      en: SITE_ROUTES[key].en,
      "x-default": SITE_ROUTES[key].fr,
    },
  };
}
