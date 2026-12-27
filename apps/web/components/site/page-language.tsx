"use client";

import { useEffect } from "react";

import type { SiteLocale } from "@/content/pages";

/** The document takes its language from the address. The app and a missing page take theirs from the visitor, and say it here. */
export function PageLanguage({ locale }: { locale: SiteLocale }) {
  useEffect(() => {
    document.documentElement.lang = locale;
    return () => {
      document.documentElement.lang = "fr";
    };
  }, [locale]);
  return null;
}
