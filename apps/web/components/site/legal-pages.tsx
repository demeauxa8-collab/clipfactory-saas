// The four legal texts, once per language. The text lives in content/legal.*.json;
// the seller's identity lives in lib/legal-identity.ts.

import type { Metadata } from "next";

import { LEGAL, type LegalKey } from "@/content/doc";
import { SITE_ROUTES, type SiteLocale } from "@/content/pages";

import { DocPage } from "./doc-kit";
import { siteMetadata } from "./site-chrome";

export function legalMetadata(locale: SiteLocale, key: LegalKey): Metadata {
  return siteMetadata(locale, key, LEGAL[locale][key].meta);
}

export function LegalPage({ locale, docKey }: { locale: SiteLocale; docKey: LegalKey }) {
  const copy = LEGAL[locale][docKey];
  return (
    <DocPage
      locale={locale}
      copy={copy}
      routeKey={docKey}
      breadcrumbs={[
        { name: "ClipFactory", href: SITE_ROUTES.home[locale] },
        { name: copy.meta.title, href: SITE_ROUTES[docKey][locale] },
      ]}
    />
  );
}
