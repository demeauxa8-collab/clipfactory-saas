import type { SiteLocale } from "@/content/pages";

/** "27 décembre 2026", "27 December 2026". */
export const longDate = (iso: string, locale: SiteLocale) =>
  new Intl.DateTimeFormat(locale === "fr" ? "fr-FR" : "en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(
    new Date(`${iso}T12:00:00Z`),
  );
