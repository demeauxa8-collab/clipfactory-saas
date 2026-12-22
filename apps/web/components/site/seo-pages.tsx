// Search landing pages: two French articles (/clipping-ia, /clipping-tools)
// and the English guides (/guides). They are not translations of each other,
// so they declare a canonical URL but no hreflang pair.
//
// One page per search intent, no overlap:
//  - /clipping-ia      "outil de clipping IA" — what it is, for whom, what it costs
//  - /clipping-tools   "outils de clipping" — how to compare tools, with a method
//  - /guides           English: how-to guides (source to shorts, podcasts, briefs)

import type { Route } from "next";
import Link from "next/link";

import { FaqJsonLd } from "@/components/marketing/json-ld";
import { GUIDES, SEO_FR, type DocBlock, type DocPageCopy, type SeoKey } from "@/content/doc";
import { SEO_ROUTES, START_URL, type SiteLocale } from "@/content/pages";
import { SITE } from "@/lib/site";

import { DocPage, docStyles } from "./doc-kit";
import { pageMetadata } from "./site-chrome";

const SEO_PATH: Record<SeoKey, string> = {
  clippingIa: SEO_ROUTES.clippingIa,
  clippingTools: SEO_ROUTES.clippingTools,
};

const plain = (text: string) =>
  text
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1");

/** Question / answer pairs: an h3 block followed by a paragraph. */
function faqItems(copy: DocPageCopy): { q: string; a: string }[] {
  const items: { q: string; a: string }[] = [];
  for (const section of copy.sections) {
    section.blocks.forEach((block: DocBlock, i: number) => {
      const next = section.blocks[i + 1];
      if (typeof block === "object" && "h3" in block && block.h3.trim().endsWith("?") && typeof next === "string") {
        items.push({ q: block.h3, a: plain(next) });
      }
    });
  }
  return items;
}

export function seoMetadata(key: SeoKey) {
  return pageMetadata("fr", SEO_PATH[key], SEO_FR[key].meta, { article: true });
}

export function SeoArticlePage({ docKey }: { docKey: SeoKey }) {
  const copy = SEO_FR[docKey];
  const path = SEO_PATH[docKey];
  const faq = faqItems(copy);
  return (
    <DocPage
      locale="fr"
      copy={copy}
      switchHref={SEO_ROUTES.guides}
      breadcrumbs={[
        { name: "ClipFactory", href: "/" },
        { name: copy.eyebrow, href: path },
      ]}
      jsonLd={{
        "@context": "https://schema.org",
        "@type": "Article",
        headline: copy.meta.title,
        description: copy.meta.description,
        mainEntityOfPage: `${SITE.url}${path}`,
        inLanguage: "fr",
        datePublished: "2026-12-21",
        dateModified: copy.updatedIso,
        author: { "@type": "Organization", name: SITE.name, url: `${SITE.url}/a-propos` },
        publisher: { "@type": "Organization", name: SITE.name, url: SITE.url },
      }}
      after={
        <>
          {faq.length ? <FaqJsonLd items={faq} /> : null}
          <div className={docStyles.actions}>
            <Link href={START_URL as Route}>Créer mon premier clip</Link>
            <Link href={"/tarifs" as Route}>Voir les tarifs</Link>
            <Link href={(docKey === "clippingIa" ? SEO_ROUTES.clippingTools : SEO_ROUTES.clippingIa) as Route}>
              {docKey === "clippingIa" ? "Comparer les outils de clipping" : "Découvrir l’outil de clipping IA"}
            </Link>
            <Link href={SEO_ROUTES.guides as Route} hrefLang="en" lang="en">
              Clipping guides (English)
            </Link>
          </div>
        </>
      }
    />
  );
}

/* ───────── Guides (English) ───────── */

export const guidesIndexMetadata = () =>
  pageMetadata("en", SEO_ROUTES.guides, GUIDES.index.meta);

export function guideSlugs() {
  return GUIDES.guides.map((guide) => guide.slug);
}

export function guideMetadata(slug: string) {
  const guide = GUIDES.guides.find((item) => item.slug === slug);
  if (!guide) return {};
  return pageMetadata("en", `${SEO_ROUTES.guides}/${slug}`, guide.meta, { article: true });
}

export function GuidesIndexPage() {
  const { index, guides } = GUIDES;
  return (
    <DocPage
      locale="en"
      copy={{
        meta: index.meta,
        eyebrow: index.eyebrow,
        titleA: index.titleA,
        titleB: index.titleB,
        lead: index.lead,
        updated: "",
        updatedIso: "2026-12-21",
        tocLabel: "Guides",
        sections: [],
      }}
      switchHref={SEO_ROUTES.clippingIa}
      breadcrumbs={[
        { name: "ClipFactory", href: "/en" },
        { name: "Guides", href: SEO_ROUTES.guides },
      ]}
      after={
        <>
          <ul className={docStyles.cards}>
            {guides.map((guide, i) => (
              <li key={guide.slug} className={docStyles.card}>
                <Link href={`${SEO_ROUTES.guides}/${guide.slug}` as Route}>
                  <span className={docStyles.cardLabel}>
                    {String(i + 1).padStart(2, "0")} / {guide.category}
                  </span>
                  <h2 className={docStyles.cardTitle}>{guide.meta.title}</h2>
                  <p className={docStyles.cardText}>{guide.summary}</p>
                </Link>
              </li>
            ))}
          </ul>
          <div className={docStyles.actions}>
            <Link href={SEO_ROUTES.clippingTools as Route} hrefLang="fr" lang="fr">
              {index.toolsCta}
            </Link>
            <Link href={SEO_ROUTES.clippingIa as Route} hrefLang="fr" lang="fr">
              {index.frenchCta}
            </Link>
            <Link href={"/en/pricing" as Route}>Pricing</Link>
          </div>
        </>
      }
    />
  );
}

export function GuidePage({ slug }: { slug: string }) {
  const guide = GUIDES.guides.find((item) => item.slug === slug);
  if (!guide) return null;
  const path = `${SEO_ROUTES.guides}/${slug}`;
  return (
    <DocPage
      locale="en"
      copy={guide}
      switchHref={SEO_ROUTES.clippingIa}
      crumbs={
        <>
          <Link href={SEO_ROUTES.guides as Route}>Guides</Link>
          <span aria-hidden="true"> / </span>
          {guide.category}
        </>
      }
      breadcrumbs={[
        { name: "ClipFactory", href: "/en" },
        { name: "Guides", href: SEO_ROUTES.guides },
        { name: guide.meta.title, href: path },
      ]}
      jsonLd={{
        "@context": "https://schema.org",
        "@type": "Article",
        headline: guide.meta.title,
        description: guide.meta.description,
        mainEntityOfPage: `${SITE.url}${path}`,
        inLanguage: "en",
        datePublished: "2026-09-06",
        dateModified: guide.updatedIso,
        author: { "@type": "Organization", name: SITE.name, url: `${SITE.url}/en/about` },
        publisher: { "@type": "Organization", name: SITE.name, url: SITE.url },
      }}
    />
  );
}
