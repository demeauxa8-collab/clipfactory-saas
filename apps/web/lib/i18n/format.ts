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

/** Details one after the other. The dot stays with what comes before it: no line starts with one. */
export const inOneLine = (details: (string | null | undefined | false)[]): string =>
  details.filter(Boolean).join("\u00a0· ");

/** "il y a 5 min" / "5 min. ago", never cut at the end of a line. */
export function formatRelative(value: string | number | Date, locale: Locale): string {
  const elapsedMinutes = Math.max(
    1,
    Math.round((Date.now() - new Date(value).getTime()) / 60_000),
  );
  const relative = new Intl.RelativeTimeFormat(locale, { numeric: "always", style: "short" });
  const ago = (count: number, unit: "minute" | "hour" | "day") => relative.format(-count, unit).replaceAll(" ", "\u00a0");
  if (elapsedMinutes < 60) return ago(elapsedMinutes, "minute");
  const hours = Math.round(elapsedMinutes / 60);
  if (hours < 24) return ago(hours, "hour");
  return ago(Math.round(hours / 24), "day");
}

export function formatEuros(cents: number, locale: Locale): string {
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency: "EUR",
    maximumFractionDigits: cents % 100 === 0 ? 0 : 2,
  }).format(cents / 100);
}

/** Position in a video: 14:22, 1:02:03. */
export function formatClock(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

/** Length of a short passage, where a tenth matters: 0,8 s, 3,4 s, 12 s. */
export function formatPassage(seconds: number, locale: Locale): string {
  if (seconds >= 9.95) return formatLength(seconds);
  const value = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(seconds);
  return `${value}\u00a0s`;
}

/** Length of something watched: 47 s, 29 min, 3 h 12. Whole seconds, like the player beside it. */
export function formatLength(seconds: number): string {
  const total = Math.floor(seconds);
  if (total < 90) return `${total}\u00a0s`;
  const minutes = Math.round(total / 60);
  if (minutes < 60) return `${minutes}\u00a0min`;
  const rest = minutes % 60;
  return `${Math.floor(minutes / 60)}\u00a0h${rest ? `\u00a0${String(rest).padStart(2, "0")}` : ""}`;
}
