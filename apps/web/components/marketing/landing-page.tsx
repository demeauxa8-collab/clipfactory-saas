import type { Metadata } from "next";

import { WORKSPACE_FONT } from "@/app/app/fonts/workspace";
import {
  FaqJsonLd,
  OrganizationJsonLd,
  SoftwareApplicationJsonLd,
  WebSiteJsonLd,
} from "@/components/marketing/json-ld";
import { AppleEditAxis } from "@/components/prototypes/redesign/apple-edit-axis";
import { getLanding, type Locale } from "@/content";
import { SITE } from "@/lib/site";

// The marketing home exists once per language: "/" (French, master) and "/en".
const LOCALE_PATH: Record<Locale, string> = { fr: "/", en: "/en" };
const OG_LOCALE: Record<Locale, string> = { fr: "fr_FR", en: "en_US" };

export function landingMetadata(locale: Locale): Metadata {
  const copy = getLanding(locale);
  const path = LOCALE_PATH[locale];
  return {
    title: { absolute: copy.meta.title },
    description: copy.meta.description,
    alternates: {
      canonical: path,
      languages: {
        fr: LOCALE_PATH.fr,
        en: LOCALE_PATH.en,
        "x-default": LOCALE_PATH.fr,
      },
    },
    openGraph: {
      title: copy.meta.title,
      description: copy.meta.description,
      url: path === "/" ? SITE.url : `${SITE.url}${path}`,
      siteName: SITE.name,
      locale: OG_LOCALE[locale],
      type: "website",
      // A page-level openGraph replaces the layout's, so the shared card
      // image is restated here (app/opengraph-image only reaches "/").
      images: [
        { url: "/opengraph-image", width: 1200, height: 630, alt: SITE.name },
      ],
    },
  };
}

export function LandingPage({ locale }: { locale: Locale }) {
  const copy = getLanding(locale);
  return (
    <>
      <style>{WORKSPACE_FONT}</style>
      <OrganizationJsonLd />
      <WebSiteJsonLd />
      <SoftwareApplicationJsonLd description={copy.meta.description} />
      <FaqJsonLd items={copy.faq.items} />
      <AppleEditAxis locale={locale} />
    </>
  );
}
