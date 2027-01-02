import Image, { type StaticImageData } from "next/image";
import Link from "next/link";
import type { Metadata, Viewport } from "next";
import { cookies, headers } from "next/headers";
import { WORKSPACE_FONT } from "@/app/app/fonts/workspace";
import { ProductMark } from "@/components/product/product-primitives";
import { PageLanguage } from "@/components/site/page-language";
import { LIVE } from "@/content/launch";
import { SITE_ROUTES } from "@/content/pages";
import { pageAfterSignIn, videoWaiting } from "@/lib/auth/redirect";
import { I18nProvider } from "@/lib/i18n/client";
import { Rich } from "@/lib/i18n/rich";
import { getI18n } from "@/lib/i18n/server";
import { insideApp } from "@/lib/inside-app";
import { cn } from "@/lib/utils";
import { BROWSER_BAR, DEFAULT_THEME } from "@/lib/workspace/theme";
import enFirst from "@/public/media/looks/en/open-1-large.webp";
import enSecond from "@/public/media/looks/en/open-2-large.webp";
import frFirst from "@/public/media/looks/fr/open-1-large.webp";
import frSecond from "@/public/media/looks/fr/open-2-large.webp";
import { LAST_METHOD_COOKIE, readLastMethod } from "./last-method";
import { LinkOpened } from "./link-opened";
import { LoginForm } from "./login-form";

/** One story, two openings, made by our own renderer (public/media/looks/CREDITS-guides.md). */
const VERSIONS = { fr: [frFirst, frSecond], en: [enFirst, enSecond] };

// Nobody is known yet, so neither is their theme: the door has the app's default colours.
export const viewport: Viewport = {
  themeColor: BROWSER_BAR[DEFAULT_THEME],
  width: "device-width",
  initialScale: 1,
};

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getI18n();
  return {
    title: t("login.metaTitle"),
    description: t("login.metaDescription"),
    robots: { index: false, follow: false },
  };
}

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string; video?: string; error?: string; auth?: string; link?: string }>;
}) {
  const [query, { locale, t }, store, asked] = await Promise.all([searchParams, getI18n(), cookies(), headers()]);
  const next = pageAfterSignIn({ ...query, from: asked.get("referer") });
  const legalPage = (page: "terms" | "sales" | "privacy") => (
    <Link
      href={SITE_ROUTES[page][locale]}
      className="rounded-sm underline underline-offset-2 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
    >
      {t(`login.${page}`)}
    </Link>
  );

  return (
    <div
      data-app="workspace"
      lang={locale}
      className={cn(
        "flex min-h-dvh w-full flex-col",
        LIVE.twoVersions && "lg:grid lg:grid-cols-[minmax(400px,32%)_minmax(0,1fr)]",
      )}
    >
      <PageLanguage locale={locale} />
      <style>{WORKSPACE_FONT}</style>
      <main id="main-content" className="flex flex-col lg:min-h-dvh">
        {/* Where the app keeps it: signing in changes the page, not the name on it. */}
        <div className="flex h-12 shrink-0 items-center px-3 max-md:h-14">
          <Link
            href={SITE_ROUTES.home[locale]}
            aria-label={t("chrome.homeLabel")}
            className="flex h-8 items-center gap-2 rounded-md px-2 text-[15px] font-semibold tracking-[-0.01em] outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11"
          >
            <ProductMark />
            ClipFactory
          </Link>
        </div>
        <div className="mx-auto flex w-full max-w-[424px] flex-1 flex-col justify-center px-5 pt-6 pb-10 lg:max-w-[392px] lg:pb-20">
          {query.link === "opened" ? (
            <LinkOpened next={next} />
          ) : (
            <I18nProvider locale={locale}>
              <LoginForm
                searchParams={{ ...query, next }}
                video={videoWaiting(next)}
                lastMethod={readLastMethod(store.get(LAST_METHOD_COOKIE)?.value)}
                insideApp={insideApp(asked.get("user-agent"))}
                legal={
                  <Rich
                    text={t("login.legal")}
                    parts={{ terms: legalPage("terms"), sales: legalPage("sales"), privacy: legalPage("privacy") }}
                  />
                }
              />
            </I18nProvider>
          )}
        </div>
      </main>
      {LIVE.twoVersions ? (
        <TwoVersions
          title={t("login.clips.title")}
          clips={[
            { picture: VERSIONS[locale][0], alt: t("login.clips.first") },
            { picture: VERSIONS[locale][1], alt: t("login.clips.second") },
          ]}
        />
      ) : null}
    </div>
  );
}

/** What waits behind the door, as large as the window allows and never cropped: the words are in the picture. */
function TwoVersions({ title, clips }: { title: string; clips: { picture: StaticImageData; alt: string }[] }) {
  return (
    <aside className="grow bg-rail px-5 py-8 lg:sticky lg:top-0 lg:h-dvh lg:border-l lg:border-border lg:p-10 lg:[container-type:size]">
      <figure className="mx-auto max-w-[384px] lg:flex lg:h-full lg:w-fit lg:max-w-none lg:flex-col lg:justify-center">
        <figcaption className="mb-5 text-[17px] leading-snug font-semibold tracking-[-0.01em] text-balance lg:w-0 lg:min-w-full lg:text-[20px]">
          {title}
        </figcaption>
        <div className="flex gap-3 lg:gap-4">
          {clips.map(({ picture, alt }) => (
            <Image
              key={picture.src}
              src={picture}
              alt={alt}
              priority
              placeholder="blur"
              sizes="(min-width: 1024px) 34vw, 45vw"
              className="aspect-[9/16] w-full min-w-0 flex-1 rounded-(--radius-clip) object-cover lg:w-[min(50cqw-8px,(100cqh-76px)*0.5625)] lg:flex-none"
            />
          ))}
        </div>
      </figure>
    </aside>
  );
}
