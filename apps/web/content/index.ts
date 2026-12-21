import en from "./landing.en.json";
import fr from "./landing.fr.json";

export type Locale = "fr" | "en";

export const LOCALES: readonly Locale[] = ["fr", "en"];

/** The French file is the master: every locale must match its shape. */
export type LandingCopy = typeof fr;

// Typed assignment: tsc fails here if the English file drifts from the
// French shape (missing key, wrong type).
const english: LandingCopy = en;

const LANDING: Record<Locale, LandingCopy> = { fr, en: english };

export function getLanding(locale: Locale): LandingCopy {
  return LANDING[locale];
}

/** Replaces `{name}` placeholders. Unknown placeholders are left as written. */
export function fill(
  template: string,
  vars: Record<string, string | number>,
): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) =>
    Object.prototype.hasOwnProperty.call(vars, key) ? String(vars[key]) : match,
  );
}
