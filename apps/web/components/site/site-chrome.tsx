// Header, closing block and footer shared by every marketing page other than
// the home. They reuse the home's own CSS modules so the floating header pill,
// the light closing block and the footer are the same objects everywhere.

import { ArrowUpRight, Clock3 } from "lucide-react";
import type { Metadata, Route } from "next";
import Link from "next/link";

import { MobileMenu } from "@/components/marketing/mobile-menu";
import hero from "@/components/prototypes/redesign/apple-edit-axis.module.css";
import story from "@/components/prototypes/redesign/edit-axis-story.module.css";
import {
  getLandingJson,
  getPages,
  LOGIN_URL,
  otherSiteLocale,
  PRIVACY_URL,
  SITE_ROUTES,
  siteAlternates,
  START_URL,
  TERMS_URL,
  type SiteLocale,
  type SiteRouteKey,
} from "@/content/pages";
import { SITE } from "@/lib/site";

import kit from "./page-kit.module.css";

const href = (path: string) => path as Route;

export function siteMetadata(
  locale: SiteLocale,
  key: SiteRouteKey,
  meta: { title: string; description: string },
): Metadata {
  const alternates = siteAlternates(key, locale);
  return {
    title: meta.title,
    description: meta.description,
    alternates,
    openGraph: {
      type: "website",
      siteName: SITE.name,
      locale: locale === "fr" ? "fr_FR" : "en_US",
      url: alternates.canonical,
      title: `${meta.title} · ${SITE.name}`,
      description: meta.description,
    },
  };
}

function BrandMark() {
  return (
    <span className={hero.brandMark} aria-hidden="true">
      <span />
      <span />
      <span />
    </span>
  );
}

function SiteHeader({ locale, routeKey }: { locale: SiteLocale; routeKey: SiteRouteKey }) {
  const landing = getLandingJson(locale);
  const pages = getPages(locale);
  const other = otherSiteLocale(locale);
  const main: { key: SiteRouteKey; label: string }[] = [
    { key: "how", label: pages.nav.how },
    { key: "who", label: pages.nav.who },
    { key: "pricing", label: pages.nav.pricing },
  ];
  const more: { key: SiteRouteKey; label: string }[] = [
    { key: "compare", label: pages.nav.compare },
    { key: "faq", label: pages.nav.faq },
    { key: "about", label: pages.nav.about },
  ];
  return (
    <div className={kit.top}>
      <header className={hero.header}>
        <Link className={hero.brand} href={href(SITE_ROUTES.home[locale])} aria-label={landing.nav.home}>
          <BrandMark /> <span>{SITE.name}</span>
        </Link>
        <nav className={hero.primaryNav} aria-label={landing.nav.aria}>
          {main.map((item) => (
            <Link
              key={item.key}
              href={href(SITE_ROUTES[item.key][locale])}
              aria-current={item.key === routeKey ? "page" : undefined}
            >
              {item.label}
            </Link>
          ))}
        </nav>
        <div className={hero.headerActions}>
          <Link
            className={`${hero.signIn} ${kit.locale}`}
            href={href(SITE_ROUTES[routeKey][other])}
            hrefLang={other}
            lang={other}
            aria-label={landing.nav.switchLabel}
          >
            {landing.nav.switchCode}
          </Link>
          <Link className={`${hero.signIn} ${kit.desktopOnly}`} href={href(LOGIN_URL)}>
            {landing.nav.signIn}
          </Link>
          <Link className={`${hero.navCta} ${kit.cta}`} href={href(START_URL)}>
            {landing.nav.start} <ArrowUpRight aria-hidden="true" />
          </Link>
          <MobileMenu
            links={[...main, ...more].map((item) => ({ href: SITE_ROUTES[item.key][locale], label: item.label }))}
            homeHref={SITE_ROUTES.home[locale]}
            languageLink={{ href: SITE_ROUTES[routeKey][other], label: landing.nav.switchLabel, lang: other }}
            labels={{
              open: landing.nav.menuOpen,
              close: landing.nav.menuClose,
              note: landing.nav.menuNote,
              aria: landing.nav.menuAria,
              how: pages.nav.how,
              campaigns: pages.nav.who,
              pricing: pages.nav.pricing,
              signIn: landing.nav.signIn,
              start: landing.nav.start,
            }}
          />
        </div>
      </header>
    </div>
  );
}

function SiteClosing({ locale }: { locale: SiteLocale }) {
  const { closing } = getLandingJson(locale);
  return (
    <section className={story.closingSection} aria-labelledby="closing-title">
      <div className={story.closingTexture} aria-hidden="true" />
      <div className={story.closingCopy}>
        <span>{closing.eyebrow}</span>
        <h2 id="closing-title">{closing.title}</h2>
      </div>
      <div className={story.closingAction}>
        <p>
          <strong>{closing.price}</strong>
          <span>{closing.perMonth}</span>
        </p>
        <Link href={href(START_URL)}>
          {closing.cta} <ArrowUpRight />
        </Link>
        <small>{closing.note}</small>
      </div>
    </section>
  );
}

function SiteFooter({ locale }: { locale: SiteLocale }) {
  const landing = getLandingJson(locale);
  const pages = getPages(locale);
  const link = (key: SiteRouteKey, label: string) => (
    <Link key={key} href={href(SITE_ROUTES[key][locale])}>
      {label}
    </Link>
  );
  return (
    <footer className={story.footer} aria-label={landing.footer.aria}>
      <Link href={href(SITE_ROUTES.home[locale])} aria-label={landing.nav.home}>
        <span className={story.wordmark}>
          <span className={story.wordmarkIcon} aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
          {SITE.name}
        </span>
      </Link>
      <div className={story.footerNav}>
        <div>
          <span>{landing.footer.product}</span>
          {link("how", pages.nav.how)}
          {link("who", pages.nav.who)}
          {link("pricing", pages.nav.pricing)}
          {link("compare", pages.nav.compare)}
        </div>
        <div>
          <span>{landing.footer.support}</span>
          {link("faq", pages.nav.faq)}
          {link("about", pages.nav.about)}
          <Link href={href(LOGIN_URL)}>{landing.nav.signIn}</Link>
          <a href={`mailto:${SITE.contactEmail}`}>{landing.footer.contact}</a>
        </div>
        <div>
          <span>{landing.footer.legal}</span>
          <Link href={href(TERMS_URL)}>{landing.footer.terms}</Link>
          <Link href={href(PRIVACY_URL)}>{landing.footer.privacy}</Link>
        </div>
      </div>
      <div className={story.footerNote}>
        <Clock3 />
        <span>{landing.footer.tagline}</span>
        <small>
          © {new Date().getFullYear()} {SITE.name}
        </small>
        <small>{landing.footer.photos}</small>
      </div>
    </footer>
  );
}

/** Frame of an inner marketing page: header pill, content, closing block, footer. */
export function SitePage({
  locale,
  routeKey,
  children,
}: {
  locale: SiteLocale;
  routeKey: SiteRouteKey;
  children: React.ReactNode;
}) {
  return (
    <div className={`${hero.page} ${kit.page}`} lang={locale}>
      <SiteHeader locale={locale} routeKey={routeKey} />
      <div className={story.rest}>
        <main id="main-content">{children}</main>
        <SiteClosing locale={locale} />
        <SiteFooter locale={locale} />
      </div>
    </div>
  );
}
