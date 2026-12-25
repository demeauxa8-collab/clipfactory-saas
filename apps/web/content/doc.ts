// Legal pages. They are written as JSON (one file per language) and rendered by
// components/site/doc-kit.tsx. Guides and search pages: content/article.ts.
//
// Inline syntax inside any string:
//   **bold**   [label](/internal-path)   [label](https://external)
//   {{publisherName}}  → a field of lib/legal-identity.ts (marker if still empty)

import legalEn from "./legal.en.json";
import legalFr from "./legal.fr.json";

export type DocBlock =
  | string
  | { h3: string }
  | { ul: string[] }
  | { ol: string[] }
  | { kv: [string, string][] }
  | { note: string }
  | { table: { head: string[]; rows: string[][] } };

export type DocSection = { id: string; title: string; blocks: DocBlock[] };

export type DocPageCopy = {
  meta: { title: string; description: string };
  eyebrow: string;
  titleA: string;
  titleB: string;
  lead?: string;
  /** « Dernière mise à jour : … » */
  updated: string;
  updatedIso: string;
  tocLabel: string;
  sections: DocSection[];
};

export type LegalKey = "notice" | "terms" | "sales" | "privacy";
export type LegalCopy = Record<LegalKey, DocPageCopy>;

export const LEGAL: Record<"fr" | "en", LegalCopy> = {
  fr: legalFr as LegalCopy,
  en: legalEn as LegalCopy,
};
