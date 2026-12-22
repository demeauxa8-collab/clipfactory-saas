import type { Locale } from "./config";

/** Pages render on the server too (in UTC on Vercel): pin the zone of our customers,
 * so a time reads the same on the server and in the browser. */
export const DISPLAY_TIME_ZONE = "Europe/Paris";

export function formatDate(
  value: string | number | Date,
  locale: Locale,
  options: Intl.DateTimeFormatOptions = { dateStyle: "long" },
): string {
  return new Intl.DateTimeFormat(locale, { timeZone: DISPLAY_TIME_ZONE, ...options }).format(
    new Date(value),
  );
}

export function formatDateTime(value: string | number | Date, locale: Locale): string {
  return formatDate(value, locale, { dateStyle: "medium", timeStyle: "short" });
}

/** "il y a 5 min" / "5 min. ago". */
export function formatRelative(value: string | number | Date, locale: Locale): string {
  const elapsedMinutes = Math.max(
    1,
    Math.round((Date.now() - new Date(value).getTime()) / 60_000),
  );
  const relative = new Intl.RelativeTimeFormat(locale, { numeric: "always", style: "short" });
  if (elapsedMinutes < 60) return relative.format(-elapsedMinutes, "minute");
  const hours = Math.round(elapsedMinutes / 60);
  if (hours < 24) return relative.format(-hours, "hour");
  return relative.format(-Math.round(hours / 24), "day");
}

export function formatSeconds(seconds: number, locale: Locale): string {
  const value = new Intl.NumberFormat(locale, {
    maximumFractionDigits: 1,
    minimumFractionDigits: 1,
  }).format(Number(seconds) || 0);
  return `${value} s`;
}

export function formatEuros(cents: number, locale: Locale): string {
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency: "EUR",
    maximumFractionDigits: cents % 100 === 0 ? 0 : 2,
  }).format(cents / 100);
}
