import type { Locale } from "./config";
import type { fr } from "./messages/fr";

export type Messages = typeof fr;

/** A message that depends on a count: Intl.PluralRules picks the form. */
export type PluralForms = { one: string; other: string };

type Leaf = string | PluralForms;

type DotPaths<T> = {
  [K in keyof T & string]: T[K] extends Leaf ? K : `${K}.${DotPaths<T[K]>}`;
}[keyof T & string];

export type MessageKey = DotPaths<Messages>;
export type MessageValues = Record<string, string | number>;
export type Translator = (key: MessageKey, values?: MessageValues) => string;

function isPlural(entry: unknown): entry is PluralForms {
  return (
    typeof entry === "object" &&
    entry !== null &&
    typeof (entry as PluralForms).one === "string" &&
    typeof (entry as PluralForms).other === "string"
  );
}

/**
 * t("billing.title") or t("common.credits", { count: 3 }).
 * "{name}" placeholders are replaced; numbers are formatted for the locale.
 */
export function createTranslator(locale: Locale, messages: Messages): Translator {
  const plurals = new Intl.PluralRules(locale);
  const numbers = new Intl.NumberFormat(locale);

  return (key, values) => {
    const entry = key
      .split(".")
      .reduce<unknown>(
        (node, part) => (node as Record<string, unknown> | undefined)?.[part],
        messages,
      );
    let template: string;
    if (typeof entry === "string") {
      template = entry;
    } else if (isPlural(entry)) {
      template =
        plurals.select(Number(values?.count ?? 0)) === "one" ? entry.one : entry.other;
    } else {
      return key;
    }
    if (!values) return template;
    return template.replace(/\{(\w+)\}/g, (match, name: string) => {
      const value = values[name];
      if (value === undefined) return match;
      return typeof value === "number" ? numbers.format(value) : value;
    });
  };
}
