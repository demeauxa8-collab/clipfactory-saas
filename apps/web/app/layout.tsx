import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import { SITE } from "@/lib/site";
import { getLanding } from "@/content";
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

// What a page without its own texts says: the home's, in French, the master language.
const home = getLanding("fr").meta;
const shareImage = { url: "/opengraph-image", width: 1200, height: 630, alt: SITE.name };

export const metadata: Metadata = {
  other: { google: "notranslate" },
  metadataBase: new URL(SITE.url),
  title: { default: home.title, template: `%s · ${SITE.name}` },
  description: home.description,
  applicationName: SITE.name,
  authors: [{ name: SITE.founder }],
  creator: SITE.founder,
  publisher: SITE.name,
  category: "Software",
  openGraph: {
    type: "website",
    locale: "fr_FR",
    url: SITE.url,
    siteName: SITE.name,
    title: home.title,
    description: home.description,
    images: [shareImage],
  },
  twitter: { card: "summary_large_image", title: home.title, description: home.description, images: [shareImage] },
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

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  // French is the master language. Reading the URL here (headers()) would make
  // every marketing page dynamic, so English pages declare lang="en" on their
  // own outermost element (SitePage, AppleEditAxis) and PageLanguage repeats it
  // on <html>. A per-language root layout (route groups) can replace this once
  // app/app is not in flux.
  return (
    // Browser auto-translation rewrites text nodes behind React, which then
    // crashes on the next update ("Application error: a client-side exception").
    <html lang="fr" translate="no">
      <body className={`${inter.variable} min-h-dvh flex flex-col`}>
        <a className="cf-skip-link" href="#main-content">
          Aller au contenu principal
        </a>
        <Analytics />
        {children}
      </body>
    </html>
  );
}
