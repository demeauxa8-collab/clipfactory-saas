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

/** The language of a public page, told by its address; null when the address does not say. */
export function localeOfPage(path: string): Locale | null {
  if (/^\/en(\/|$)/.test(path)) return "en";
  // A guide keeps one address whatever its language, and these pages follow the visitor's.
  return /^\/(guides\/|(app|admin|auth|login)(\/|$))/.test(path) ? null : "fr";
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
