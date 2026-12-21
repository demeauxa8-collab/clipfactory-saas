// Language of a page, decided from its URL. French is the master language and
// lives at the root; the English site lives under /en. The clipping guides at
// /guides are written in English too.

export type PageLocale = "fr" | "en";

/** Request header set by middleware.ts and read by the root layout. */
export const LANG_HEADER = "x-cf-lang";

const ENGLISH_PREFIXES = ["/en", "/guides"];

export function localeForPath(pathname: string): PageLocale {
  const english = ENGLISH_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
  return english ? "en" : "fr";
}

export function parseLocale(value: string | null | undefined): PageLocale {
  return value === "en" ? "en" : "fr";
}
