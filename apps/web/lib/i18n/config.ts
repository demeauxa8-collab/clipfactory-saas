// Languages of the signed-in app. French is the default; a visitor gets English
// when the locale cookie says so, or when their browser prefers it to French.

export const LOCALES = ["fr", "en"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "fr";

/** Written by the middleware for whoever signs in from a page that is not in their browser's language. */
export const LOCALE_COOKIE = "cf_locale";

export function isLocale(value: unknown): value is Locale {
  return LOCALES.includes(value as Locale);
}

export function resolveLocale({
  cookie,
  acceptLanguage,
}: {
  cookie?: string | null;
  acceptLanguage?: string | null;
}): Locale {
  if (isLocale(cookie)) return cookie;
  for (const tag of preferredLanguages(acceptLanguage)) {
    const base = tag.split("-")[0];
    if (isLocale(base)) return base;
  }
  return DEFAULT_LOCALE;
}

/** Guides share /guides/ whatever their language. Named here so that the middleware does not load their texts. */
const ENGLISH_GUIDES = [
  "find-twitch-vod-highlights",
  "how-clipping-campaigns-work",
  "how-many-shorts-per-day",
  "how-to-become-a-clipper",
  "podcast-clipping-agency",
  "podcast-clips-for-social-media",
  "twitch-clips-to-tiktok",
  "video-clipping-campaign-brief",
  "youtube-video-to-shorts",
];

/** The language of a public page, told by its address; null for the pages that follow their visitor's. */
export function localeOfPage(path: string): Locale | null {
  const [, section = "", slug = ""] = path.split("/");
  if (section === "en" || (section === "guides" && ENGLISH_GUIDES.includes(slug))) return "en";
  return ["app", "auth", "login"].includes(section) ? null : "fr";
}

/** Accept-Language tags, most preferred first (q weights, then header order). */
function preferredLanguages(header?: string | null): string[] {
  return (header ?? "")
    .split(",")
    .map((part, index) => {
      const [tag = "", ...params] = part.trim().toLowerCase().split(";");
      const q = params.map((param) => param.trim()).find((p) => p.startsWith("q="));
      const weight = q ? Number(q.slice(2)) : 1;
      return { tag: tag.trim(), weight: Number.isFinite(weight) ? weight : 0, index };
    })
    .filter((entry) => entry.tag && entry.tag !== "*" && entry.weight > 0)
    .sort((a, b) => b.weight - a.weight || a.index - b.index)
    .map((entry) => entry.tag);
}
