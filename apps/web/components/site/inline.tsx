// Inline text: **bold**, [label](href), {{identityField}}.

import type { Route } from "next";
import Link from "next/link";
import { Fragment, type ReactNode } from "react";

import { frenchSpaces } from "@/content/fill";
import type { SiteLocale } from "@/content/pages";
import { identityValue, isIdentityKey } from "@/lib/legal-identity";

import styles from "./inline.module.css";

const INLINE = /\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)\s]+)\)|\{\{(\w+)\}\}/g;

export function Inline({ text: written, locale }: { text: string; locale: SiteLocale }): ReactNode {
  // The legal texts come as they were written: a line would start with « : » without this.
  const text = locale === "fr" ? frenchSpaces(written) : written;
  const out: ReactNode[] = [];
  let last = 0;
  let index = 0;
  for (const match of text.matchAll(INLINE)) {
    const at = match.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    const [, bold, label, href, field] = match;
    const key = `i${index++}`;
    if (bold) {
      out.push(<strong key={key}>{bold}</strong>);
    } else if (label && href) {
      out.push(
        /\.(csv|pdf)$/.test(href) ? (
          <a key={key} href={href} download>
            {label}
          </a>
        ) : /^[/#]/.test(href) ? (
          <Link key={key} href={href as Route}>
            {label}
          </Link>
        ) : (
          <a key={key} href={href} target="_blank" rel="noopener noreferrer">
            {label}
          </a>
        ),
      );
    } else if (field) {
      if (!isIdentityKey(field)) throw new Error(`Unknown identity field: ${field}`);
      const value = identityValue(field, locale);
      out.push(
        value.filled ? (
          field === "email" ? (
            <a key={key} href={`mailto:${value.value}`}>
              {value.value}
            </a>
          ) : (
            <Fragment key={key}>{value.value}</Fragment>
          )
        ) : (
          <mark key={key} className={styles.todo} data-todo={field}>
            {value.marker}
          </mark>
        ),
      );
    }
    last = at + match[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
