// Title, description, canonical, language links and share card of a public page.

import type { Metadata } from "next";

import { siteAlternates, type SiteLocale, type SiteRouteKey } from "@/content/pages";
import { SITE } from "@/lib/site";

type Meta = { title: string; description: string };

type Picture = { url: string; width: number; height: number; alt: string };

/** The site's own picture, one per language. Every picture of a page comes from scripts/share-images.mjs. */
export const SITE_IMAGE: Record<SiteLocale, Picture> = {
  fr: {
    url: "/media/share/clipfactory.jpg",
    width: 1200,
    height: 630,
    alt: "« Des clips faits pour percer. Zéro montage. » À côté, un clip vertical avec ses sous-titres.",
  },
  en: {
    url: "/media/share/clipfactory-en.jpg",
    width: 1200,
    height: 630,
    alt: "“Clips built to blow up. Zero editing.” Next to it, a vertical clip with its captions.",
  },
};

/** The pages whose idea is drawn. The others are shared with the site's picture. */
const DRAWN = [
  "/clipping-ia",
  "/clipping-tools",
  "/guides/clipper-un-podcast",
  "/guides/transformer-une-video-youtube-en-shorts",
  "/guides/brief-campagne-de-clipping",
  "/guides/gagner-de-l-argent-avec-le-clipping",
  "/guides/podcast-clipping-agency",
  "/guides/trouver-un-clippeur",
  "/guides/pourquoi-mon-clip-ne-perce-pas",
  "/guides/comment-faire-du-clipping",
  "/guides/creer-une-agence-de-clipping",
  "/guides/clipper-un-live-twitch",
  "/guides/percer-sur-twitch",
  "/guides/trouver-des-clients-agence-clipping",
  "/guides/clip-live-youtube",
  "/guides/agence-de-clipping",
  "/guides/devenir-clippeur",
  "/guides/duree-d-un-short-youtube",
  "/guides/clip-refuse-campagne-clipping",
  "/guides/video-clipping-campaign-brief",
  "/guides/how-clipping-campaigns-work",
  "/guides/find-twitch-vod-highlights",
  "/guides/twitch-clips-to-tiktok",
  "/guides/how-many-shorts-per-day",
  "/guides/how-to-become-a-clipper",
];
export const shareImage = (path: string) =>
  DRAWN.includes(path) ? `/media/share/${path.split("/").at(-1)}.jpg` : undefined;

function metadata(
  locale: SiteLocale,
  url: string,
  meta: Meta,
  type: "website" | "article",
  alternates: Metadata["alternates"],
  picture?: string,
): Metadata {
  const title = `${meta.title} · ${SITE.name}`;
  // Page-level openGraph and twitter replace the layout's: the image is restated.
  const image = picture ? { url: picture, width: 1200, height: 630, alt: meta.title } : SITE_IMAGE[locale];
  return {
    title: meta.title,
    description: meta.description,
    alternates,
    openGraph: {
      type,
      siteName: SITE.name,
      locale: locale === "fr" ? "fr_FR" : "en_US",
      url,
      title,
      description: meta.description,
      images: [image],
    },
    twitter: { card: "summary_large_image", title, description: meta.description, images: [image] },
  };
}

/** A page that exists in both languages (SITE_ROUTES). */
export function siteMetadata(locale: SiteLocale, key: SiteRouteKey, meta: Meta): Metadata {
  const alternates = siteAlternates(key, locale);
  return metadata(locale, alternates.canonical, meta, "website", alternates);
}

/** Any other public page: guides, search pages. */
export function pageMetadata(
  locale: SiteLocale,
  path: string,
  meta: Meta,
  options: { article?: boolean; languages?: Record<string, string> } = {},
): Metadata {
  const alternates = { canonical: path, ...(options.languages ? { languages: options.languages } : {}) };
  return metadata(locale, path, meta, options.article ? "article" : "website", alternates, shareImage(path));
}
