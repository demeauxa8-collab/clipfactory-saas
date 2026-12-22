import { cookies, headers } from "next/headers";
import { LOCALE_COOKIE, resolveLocale, type Locale } from "./config";
import { messages } from "./messages";
import { createTranslator, type Translator } from "./translate";

/** Locale and translator for a server component of the app. */
export async function getI18n(): Promise<{ locale: Locale; t: Translator }> {
  const [cookieStore, headerList] = await Promise.all([cookies(), headers()]);
  const locale = resolveLocale({
    cookie: cookieStore.get(LOCALE_COOKIE)?.value,
    acceptLanguage: headerList.get("accept-language"),
  });
  return { locale, t: createTranslator(locale, messages[locale]) };
}
