// Long-form page: a title, a table of contents and sections. Used by the legal texts.

import type { Route } from "next";
import Link from "next/link";
import { Fragment, type ReactNode } from "react";

import { BreadcrumbJsonLd } from "@/components/marketing/json-ld";
import type { DocBlock, DocPageCopy } from "@/content/doc";
import { frenchSpaces } from "@/content/fill";
import type { SiteLocale, SiteRouteKey } from "@/content/pages";
import { identityValue, isIdentityKey } from "@/lib/legal-identity";

import styles from "./doc-kit.module.css";
import kit from "./page-kit.module.css";
import { SitePage } from "./site-chrome";

/* ───────── Inline text: **bold**, [label](href), {{identityField}} ───────── */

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
        ) : href.startsWith("/") ? (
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

/* ───────── Blocks ───────── */

function Block({ block, locale }: { block: DocBlock; locale: SiteLocale }) {
  if (typeof block === "string") {
    return (
      <p className={styles.p}>
        <Inline text={block} locale={locale} />
      </p>
    );
  }
  if ("h3" in block) {
    return <h3 className={styles.h3}>{block.h3}</h3>;
  }
  if ("ul" in block) {
    return (
      <ul className={styles.list}>
        {block.ul.map((item) => (
          <li key={item}>
            <Inline text={item} locale={locale} />
          </li>
        ))}
      </ul>
    );
  }
  if ("ol" in block) {
    return (
      <ol className={`${styles.list} ${styles.steps}`}>
        {block.ol.map((item) => (
          <li key={item}>
            <Inline text={item} locale={locale} />
          </li>
        ))}
      </ol>
    );
  }
  if ("kv" in block) {
    return (
      <dl className={styles.facts}>
        {block.kv.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>
              <Inline text={value} locale={locale} />
            </dd>
          </div>
        ))}
      </dl>
    );
  }
  if ("note" in block) {
    return (
      <p className={styles.note}>
        <Inline text={block.note} locale={locale} />
      </p>
    );
  }
  const { head, rows } = block.table;
  return (
    <div className={`${kit.tableWrap} ${styles.tableBlock}`}>
      <table className={kit.table}>
        <thead>
          <tr>
            {head.map((cell, i) => (
              <th key={cell || i} scope="col">
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row[0]}>
              <th scope="row">
                <Inline text={row[0]} locale={locale} />
              </th>
              {row.slice(1).map((cell, i) => (
                <td key={`${row[0]}-${i}`} data-label={head[i + 1]}>
                  <Inline text={cell} locale={locale} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ───────── Page ───────── */

type DocPageProps = {
  locale: SiteLocale;
  copy: DocPageCopy;
  /** Marketing page this one is the twin of (language switch, active nav). */
  routeKey?: SiteRouteKey;
  /** Where the language switch goes when there is no exact twin page. */
  switchHref?: string;
  breadcrumbs?: { name: string; href: string }[];
  /** Extra JSON-LD, rendered as-is. */
  jsonLd?: object;
  /** Content under the sections (calls to action, related links). */
  after?: ReactNode;
  /** A line above the title (breadcrumb text). */
  crumbs?: ReactNode;
};

export function DocPage({
  locale,
  copy,
  routeKey,
  switchHref,
  breadcrumbs,
  jsonLd,
  after,
  crumbs,
}: DocPageProps) {
  return (
    <SitePage locale={locale} routeKey={routeKey} switchHref={switchHref}>
      {breadcrumbs ? <BreadcrumbJsonLd items={breadcrumbs} /> : null}
      {jsonLd ? (
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd).replace(/</g, "\\u003c") }}
        />
      ) : null}
      <header className={styles.hero}>
        {crumbs ? <p className={styles.crumbs}>{crumbs}</p> : null}
        <h1 className={styles.title}>
          {copy.titleA}
          {copy.titleB ? (
            <>
              <br />
              {copy.titleB}
            </>
          ) : null}
        </h1>
        {copy.lead ? <p className={kit.lead}>{copy.lead}</p> : null}
        {copy.updated ? (
          <p className={styles.updated}>
            <time dateTime={copy.updatedIso}>{copy.updated}</time>
          </p>
        ) : null}
      </header>
      {copy.sections.length === 0 ? (
        <div className={`${styles.layout} ${styles.single}`}>
          <div className={styles.body}>{after}</div>
        </div>
      ) : (
      <div className={styles.layout}>
        <nav className={styles.toc} aria-label={copy.tocLabel}>
          <p>{copy.tocLabel}</p>
          <ol>
            {copy.sections.map((section) => (
              <li key={section.id}>
                <a href={`#${section.id}`}>{section.title}</a>
              </li>
            ))}
          </ol>
        </nav>
        <article className={styles.body}>
          {copy.sections.map((section) => (
            <section key={section.id} id={section.id} className={styles.section}>
              <h2 className={styles.h2}>{section.title}</h2>
              {section.blocks.map((block, i) => (
                <Block key={i} block={block} locale={locale} />
              ))}
            </section>
          ))}
          {after}
        </article>
      </div>
      )}
    </SitePage>
  );
}
