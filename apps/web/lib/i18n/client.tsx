"use client";

import * as React from "react";
import { DEFAULT_LOCALE, type Locale } from "./config";
import { messages } from "./messages";
import { createTranslator, type Translator } from "./translate";

const LocaleContext = React.createContext<Locale>(DEFAULT_LOCALE);

/** Set once by the app layout, from the same resolution as server components. */
export function I18nProvider({
  locale,
  children,
}: {
  locale: Locale;
  children: React.ReactNode;
}) {
  return <LocaleContext.Provider value={locale}>{children}</LocaleContext.Provider>;
}

export function useI18n(): { locale: Locale; t: Translator } {
  const locale = React.useContext(LocaleContext);
  const t = React.useMemo(() => createTranslator(locale, messages[locale]), [locale]);
  return { locale, t };
}
