import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import { headers } from "next/headers";
import { LANG_HEADER, parseLocale } from "@/lib/locale";
import { SITE } from "@/lib/site";
import { Analytics } from "@/components/analytics";
import "./globals.css";
import "./product.css";

// Inter is the cross-platform fallback behind San Francisco (set in globals.css).
// The former Fraunces serif display is dropped — clean SF sans only, Apple-style.
const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  weight: ["400", "500", "600", "700"],
});

export const metadata: Metadata = {
  other: { google: "notranslate" },
  metadataBase: new URL(SITE.url),
  title: {
    default: `${SITE.name} — AI clip maker for Shorts, Reels and TikToks`,
    template: `%s · ${SITE.name}`,
  },
  description: SITE.shortDescription,
  applicationName: SITE.name,
  authors: [{ name: SITE.founder }],
  creator: SITE.founder,
  publisher: SITE.name,
  keywords: [...SITE.keywords],
  category: "Software",
  openGraph: {
    type: "website",
    locale: "en_US",
    url: SITE.url,
    siteName: SITE.name,
    title: `${SITE.name} — AI clip maker for Shorts, Reels and TikToks`,
    description: SITE.longDescription,
    images: [
      { url: "/opengraph-image", width: 1200, height: 630, alt: SITE.name },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: SITE.name,
    description: SITE.shortDescription,
    creator: SITE.twitter,
    images: ["/opengraph-image"],
  },
  robots: {
    index: true,
    follow: true,
    googleBot: { index: true, follow: true, "max-image-preview": "large" },
  },
  icons: {
    icon: "/icon.svg",
  },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#0a0a0a" },
  ],
  width: "device-width",
  initialScale: 1,
};

export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  // middleware.ts derives the page language from the URL (/en and /guides are
  // English, everything else — including /app — is French).
  const lang = parseLocale((await headers()).get(LANG_HEADER));
  return (
    // Browser auto-translation rewrites text nodes behind React, which then
    // crashes on the next update ("Application error: a client-side exception").
    <html lang={lang} translate="no">
      <body className={`${inter.variable} min-h-dvh flex flex-col`}>
        <a className="cf-skip-link" href="#main-content">
          {lang === "en" ? "Skip to main content" : "Aller au contenu principal"}
        </a>
        <Analytics />
        {children}
      </body>
    </html>
  );
}
