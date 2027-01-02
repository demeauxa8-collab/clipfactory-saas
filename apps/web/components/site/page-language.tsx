"use client";

import { useEffect } from "react";

import type { SiteLocale } from "@/content/pages";

/**
 * The language of a page, said to the document and by its first link, the one a keyboard or a screen reader meets before
 * everything else. The document takes its own from the address; the app and a missing page take theirs from the visitor.
 */
export function PageLanguage({ locale }: { locale: SiteLocale }) {
  useEffect(() => {
    document.documentElement.lang = locale;
    return () => {
      document.documentElement.lang = "fr";
    };
  }, [locale]);
  return (
    <a className="cf-skip-link" href="#main-content">
      {locale === "en" ? "Skip to the main content" : "Aller au contenu principal"}
    </a>
  );
}
