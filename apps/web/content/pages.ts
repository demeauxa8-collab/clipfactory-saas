import landingEn from "./landing.en.json";
import landingFr from "./landing.fr.json";
import pagesEn from "./pages.en.json";
import pagesFr from "./pages.fr.json";

export type SiteLocale = "fr" | "en";
export type PagesCopy = typeof pagesFr;
export type LandingJson = typeof landingFr;

const PAGES: Record<SiteLocale, PagesCopy> = { fr: pagesFr, en: pagesEn as PagesCopy };
const LANDING: Record<SiteLocale, LandingJson> = { fr: landingFr, en: landingEn as LandingJson };

export function getPages(locale: SiteLocale): PagesCopy {
  return PAGES[locale];
}

export function getLandingJson(locale: SiteLocale): LandingJson {
  return LANDING[locale];
}

/** Public URL of every marketing page, per language. French lives at the root. */
export const SITE_ROUTES = {
  home: { fr: "/", en: "/en" },
  how: { fr: "/fonctionnement", en: "/en/how-it-works" },
  who: { fr: "/pour-qui", en: "/en/who-its-for" },
  pricing: { fr: "/tarifs", en: "/en/pricing" },
  compare: { fr: "/comparatif", en: "/en/compare" },
  faq: { fr: "/faq", en: "/en/faq" },
  about: { fr: "/a-propos", en: "/en/about" },
} as const;

export type SiteRouteKey = keyof typeof SITE_ROUTES;

export const LOGIN_URL = "/login";
export const START_URL = "/login?next=/app/campaigns/new";
export const TERMS_URL = "/legal/terms";
export const PRIVACY_URL = "/legal/privacy";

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
