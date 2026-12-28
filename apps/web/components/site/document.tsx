"use client";

import { usePathname } from "next/navigation";

import { localeOfPage } from "@/lib/i18n/config";

/**
 * <html>, in the language of the page it holds. A client component because it alone knows the address while the pages
 * are written at build time: headers() in the root layout would make every one of them dynamic.
 */
export function Document({ children }: { children: React.ReactNode }) {
  // The app follows its visitor, whatever the address: PageLanguage corrects it there.
  const locale = localeOfPage(usePathname()) ?? "fr";
  return (
    // Browser auto-translation rewrites text nodes behind React, which then
    // crashes on the next update ("Application error: a client-side exception").
    // A missing page is written once for every address: its language may differ from the one asked.
    <html lang={locale} translate="no" suppressHydrationWarning>
      {children}
    </html>
  );
}
