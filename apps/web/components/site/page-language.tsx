"use client";

import { useEffect } from "react";

import type { SiteLocale } from "@/content/pages";

/** The root layout is shared and says French. An English page says so on the document, for screen readers. */
export function PageLanguage({ locale }: { locale: SiteLocale }) {
  useEffect(() => {
    document.documentElement.lang = locale;
    return () => {
      document.documentElement.lang = "fr";
    };
  }, [locale]);
  return null;
}
