import type { SiteLocale } from "@/content/pages";

/** "27 décembre 2026", "27 December 2026". */
export const longDate = (iso: string, locale: SiteLocale) =>
  new Intl.DateTimeFormat(locale === "fr" ? "fr-FR" : "en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(
    new Date(`${iso}T12:00:00Z`),
  );

/** "24 et 27 décembre 2026": every day once, the month written once when it is the same. */
export function longDates(isos: string[], locale: SiteLocale): string {
  const days = [...new Set(isos)].sort();
  const written = days.map((iso, i) => (days[i + 1]?.startsWith(iso.slice(0, 7)) ? String(Number(iso.slice(8))) : longDate(iso, locale)));
  return new Intl.ListFormat(locale === "fr" ? "fr-FR" : "en-GB").format(written);
}
