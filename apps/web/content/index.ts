import { getLandingJson, type LandingJson, type SiteLocale } from "./pages";

export type Locale = SiteLocale;

export const LOCALES: readonly Locale[] = ["fr", "en"];

/** The French file is the master: every locale must match its shape. */
export type LandingCopy = LandingJson;

export const getLanding: (locale: Locale) => LandingCopy = getLandingJson;

/** Replaces `{name}` placeholders. Unknown placeholders are left as written. */
export function fill(
  template: string,
  vars: Record<string, string | number>,
): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) =>
    Object.prototype.hasOwnProperty.call(vars, key) ? String(vars[key]) : match,
  );
}
