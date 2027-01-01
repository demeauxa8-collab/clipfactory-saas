// Building blocks of the inner marketing pages (how it works, who it is for,
// compare, pricing, FAQ, about), in the colours, the face and the corners of the app.

import Image from "next/image";
import Link from "next/link";
import type { Route } from "next";
import type { ReactNode } from "react";

import { FaqJsonLd } from "@/components/marketing/json-ld";
import { fill } from "@/content";
import { getLandingJson, getPages, PAGES_UPDATED, START_URL, type DatedPage, type PagesCopy, type SiteLocale } from "@/content/pages";
import { PLANS } from "@/content/plans";
import { longDate } from "@/lib/long-date";
import { SITE } from "@/lib/site";

import { Screen } from "./article-page";
import { ClipFrames } from "./clip-frames";
import { Inline } from "./inline";
import { MessageSheet } from "./message-sheet";
import counts from "./pricing-counts.module.css";
import { PricingPlans } from "./pricing-plans";
import plans from "./pricing-plans.module.css";
import kit from "./page-kit.module.css";
import { SitePage } from "./site-chrome";
import { StartField } from "./start-field";

/* ───────── Shared pieces ───────── */

/** Prices, limits and comparisons age: the page says when they were last read over. */
function Updated({ page, locale }: { page: DatedPage; locale: SiteLocale }) {
  return (
    <p className={kit.updated}>
      {getPages(locale).updated} <time dateTime={PAGES_UPDATED[page]}>{longDate(PAGES_UPDATED[page], locale)}</time>
    </p>
  );
}

function PageHero({ page, locale, titleA, titleB, lead }: { page: DatedPage; locale: SiteLocale; titleA: string; titleB: string; lead?: string }) {
  return (
    <header className={kit.hero}>
      <h1 className={kit.h1}>
        <span className={kit.mask}>
          <span>{titleA}</span>
        </span>
        <span className={kit.mask}>
          <span>{titleB}</span>
        </span>
      </h1>
      {lead ? <p className={kit.lead}>{lead}</p> : null}
      <Updated page={page} locale={locale} />
    </header>
  );
}

function SectionHead({ titleA, titleB, id }: { titleA: string; titleB?: string; id?: string }) {
  return (
    <div className={kit.sectionHead}>
      <h2 className={kit.h2} id={id}>
        {titleA}
        {titleB ? (
          <>
            <br />
            {titleB}
          </>
        ) : null}
      </h2>
    </div>
  );
}

function Photo({
  src,
  alt,
  position,
  ratio,
  priority,
  sizes,
}: {
  src: string;
  alt: string;
  position: string;
  ratio: "wide" | "tall";
  priority?: boolean;
  sizes: string;
}) {
  return (
    <div className={`${kit.photo} ${ratio === "wide" ? kit.photoWide : kit.photoTall}`}>
      <Image src={src} alt={alt} fill priority={priority} sizes={sizes} style={{ objectFit: "cover", objectPosition: position }} />
    </div>
  );
}

function RuledList({ items, locale }: { items: { title: string; body: string }[]; locale: SiteLocale }) {
  return (
    <ul className={kit.ruled}>
      {items.map((item) => (
        <li key={item.title}>
          <h3 className={kit.h3}>{item.title}</h3>
          <p className={kit.body}>
            <Inline text={item.body} locale={locale} />
          </p>
        </li>
      ))}
    </ul>
  );
}

/** The field where a video is pasted, right after the answer: these pages do without the closing one. */
function StartHere({ copy, locale }: { copy: { startA: string; startB: string }; locale: SiteLocale }) {
  return (
    <section className={kit.start}>
      <p>
        <span>{copy.startA}</span> <span>{copy.startB}</span>
      </p>
      <StartField locale={locale} />
    </section>
  );
}

/* ───────── How it works ───────── */

export function HowPage({ locale }: { locale: SiteLocale }) {
  const { how } = getPages(locale);
  return (
    <SitePage locale={locale} routeKey="how">
      <PageHero page="how" locale={locale} titleA={how.titleA} titleB={how.titleB} lead={how.lead} />
      <div className={kit.bleed}>
        <Photo
          src="/media/podcast/source-16x9.jpg"
          alt={how.photoAlt}
          position="50% 45%"
          ratio="wide"
          priority
          sizes="(min-width: 1400px) 1360px, 100vw"
        />
      </div>

      <section className={kit.section}>
        <Chapters items={how.chapters} numbered />
      </section>

      <section className={kit.section}>
        <div className={kit.fact}>
          <p>
            <strong>{how.fact.value}</strong> <span>{how.fact.label}</span>
          </p>
          <div className={kit.factFrames}>
            <ClipFrames lit={PLANS.starter.clips} columns={PLANS.starter.clips} />
          </div>
        </div>
      </section>

      <section className={kit.section}>
        <SectionHead titleA={how.limitsTitleA} titleB={how.limitsTitleB} />
        <RuledList items={how.limits} locale={locale} />
      </section>
    </SitePage>
  );
}

/* ───────── Who it is for ───────── */

const AUDIENCE_PHOTOS = [
  { src: "/media/podcast/studio-host.jpg", position: "34% 30%" },
  { src: "/media/podcast/stage-close.jpg", position: "24% 42%" },
  { src: "/media/podcast/studio-wide.jpg", position: "92% 45%" },
];

export function WhoPage({ locale }: { locale: SiteLocale }) {
  const { who } = getPages(locale);
  const { hero } = getLandingJson(locale);
  return (
    <SitePage locale={locale} routeKey="who">
      <PageHero page="who" locale={locale} titleA={who.titleA} titleB={who.titleB} lead={who.lead} />
      {who.audiences.map((audience, index) => (
        <section key={audience.id} id={audience.id} className={`${kit.section} ${kit.split}`} data-flip={index % 2 ? "" : undefined}>
          <div>
            <h2 className={kit.h2}>{audience.name}</h2>
            <p className={kit.claim}>
              <span>{audience.titleA}</span> <span>{audience.titleB}</span>
            </p>
            <p className={kit.bodyLarge}>{audience.body}</p>
            <ul className={kit.points}>
              {audience.points.map((point) => (
                <li key={point}>{point}</li>
              ))}
            </ul>
            <p className={kit.aside}>
              <Inline text={audience.limit} locale={locale} />
            </p>
            <p className={kit.note}>
              <Inline text={audience.read} locale={locale} />
            </p>
          </div>
          <Photo
            src={AUDIENCE_PHOTOS[index % AUDIENCE_PHOTOS.length].src}
            alt={hero.sourceAlt}
            position={AUDIENCE_PHOTOS[index % AUDIENCE_PHOTOS.length].position}
            ratio="tall"
            sizes="(min-width: 980px) 520px, 100vw"
          />
        </section>
      ))}
    </SitePage>
  );
}

/* ───────── One page for an agency, one for a clipper ───────── */

function Chapters({ items, numbered, as: Title = "h2" }: { items: PagesCopy["agencies"]["chapters"]; numbered?: boolean; as?: "h2" | "h3" }) {
  return (
    <ol className={`${kit.chapters} ${numbered ? kit.steps : ""}`}>
      {items.map((chapter) => (
        <li key={chapter.title} className={kit.chapter}>
          <Title className={kit.chapterTitle}>{chapter.title}</Title>
          <div>
            <p className={kit.bodyLarge}>{chapter.body}</p>
            <ul className={kit.points}>
              {chapter.points.map((point) => (
                <li key={point}>{point}</li>
              ))}
            </ul>
          </div>
        </li>
      ))}
    </ol>
  );
}

/** What it costs, drawn in clips, and the one thing to do about it. */
function Cost({ copy, href, children }: { copy: { value: string; label: string; action: string }; href: string; children: ReactNode }) {
  const look = `${plans.cta} ${plans.ctaOutline} ${kit.factAction}`;
  return (
    <section className={kit.section}>
      <div className={`${kit.fact} ${kit.cost}`}>
        <div>
          <p>
            <strong>{copy.value}</strong> <span>{copy.label}</span>
          </p>
          {href.startsWith("/") ? (
            <Link className={look} href={href as Route}>
              {copy.action}
            </Link>
          ) : (
            <a className={look} href={href}>
              {copy.action}
            </a>
          )}
        </div>
        <div className={kit.factFrames}>{children}</div>
      </div>
    </section>
  );
}

export function AgenciesPage({ locale }: { locale: SiteLocale }) {
  const { agencies } = getPages(locale);
  const { pricing } = getLandingJson(locale);
  return (
    <SitePage locale={locale} routeKey="agencies">
      <PageHero page="agencies" locale={locale} titleA={agencies.titleA} titleB={agencies.titleB} lead={agencies.lead} />
      <div className={kit.bleed}>
        <Photo
          src="/media/podcast/stage-wide.jpg"
          alt={agencies.photoAlt}
          position="50% 62%"
          ratio="wide"
          priority
          sizes="(min-width: 1400px) 1360px, 100vw"
        />
      </div>

      {agencies.win ? (
        <section className={kit.section} aria-labelledby="win-title">
          <SectionHead titleA={agencies.win.titleA} titleB={agencies.win.titleB} id="win-title" />
          <div className={kit.showcase}>
            <Screen {...agencies.win.screen} sizes="(min-width: 1400px) 1360px, 92vw" />
          </div>
          <Chapters items={agencies.win.steps} numbered as="h3" />
        </section>
      ) : null}

      <section className={kit.section} aria-labelledby="brief-title">
        <SectionHead titleA={agencies.briefTitleA} titleB={agencies.briefTitleB} id="brief-title" />
        <MessageSheet copy={agencies.brief} />
        <p className={kit.note}>
          <Inline text={agencies.briefNote} locale={locale} />
        </p>
      </section>

      <section className={kit.section}>
        <Chapters items={agencies.chapters} />
      </section>

      <Cost copy={agencies.fact} href={`mailto:${SITE.contactEmail}?subject=${encodeURIComponent(pricing.agencySubject)}`}>
        <ClipFrames lit={0} total={PLANS.starter.clips} columns={PLANS.starter.clips} open />
      </Cost>

      <section className={kit.section}>
        <SectionHead titleA={agencies.limitsTitleA} titleB={agencies.limitsTitleB} />
        <RuledList items={agencies.limits} locale={locale} />
      </section>
    </SitePage>
  );
}

export function ClippersPage({ locale }: { locale: SiteLocale }) {
  const { clippers } = getPages(locale);
  return (
    <SitePage locale={locale} routeKey="clippers">
      <PageHero page="clippers" locale={locale} titleA={clippers.titleA} titleB={clippers.titleB} lead={clippers.lead} />
      <div className={kit.bleed}>
        <Screen {...clippers.screen} sizes="(min-width: 1400px) 1360px, 92vw" />
      </div>

      <section className={kit.section}>
        <Chapters items={clippers.chapters} numbered />
      </section>

      <Cost copy={clippers.fact} href={clippers.fact.href}>
        <ClipFrames lit={1} total={PLANS.starter.clips} columns={PLANS.starter.clips} />
      </Cost>

      <section className={kit.section}>
        <SectionHead titleA={clippers.limitsTitleA} titleB={clippers.limitsTitleB} />
        <RuledList items={clippers.limits} locale={locale} />
      </section>
    </SitePage>
  );
}

/* ───────── Compare ───────── */

export function ComparePage({ locale }: { locale: SiteLocale }) {
  const { compare } = getPages(locale);
  return (
    <SitePage locale={locale} routeKey="compare" closing={false}>
      <PageHero page="compare" locale={locale} titleA={compare.titleA} titleB={compare.titleB} lead={compare.lead} />
      <section className={`${kit.section} ${kit.twoLists}`}>
        <div>
          <h2 className={kit.h2Small}>{compare.pickEyebrow}</h2>
          <RuledList items={compare.pick} locale={locale} />
        </div>
        <div>
          <h2 className={kit.h2Small}>{compare.skipEyebrow}</h2>
          <RuledList items={compare.skip} locale={locale} />
        </div>
      </section>
      <StartHere copy={compare} locale={locale} />

      <section className={kit.section}>
        <SectionHead titleA={compare.tableTitle} />
        <div className={kit.tableWrap}>
          <table className={kit.table}>
            <thead>
              <tr>
                <th scope="col">
                  <span className={kit.srOnly}>{compare.tableEyebrow}</span>
                </th>
                <th scope="col">{compare.cols[1]}</th>
                <th scope="col">{compare.cols[2]}</th>
              </tr>
            </thead>
            <tbody>
              {compare.rows.map((row) => (
                <tr key={row.label}>
                  <th scope="row">{row.label}</th>
                  <td data-label={compare.cols[1]}>{row.other}</td>
                  <td data-label={compare.cols[2]}>{row.us}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className={kit.note}>
          <Inline text={compare.note} locale={locale} />
        </p>
      </section>
    </SitePage>
  );
}

/* ───────── Pricing ───────── */

type PricingPageCopy = PagesCopy["pricingPage"];

/** What uses up a clip and what does not: one line each, the answer at the end of the line. */
function Counts({ copy }: { copy: PricingPageCopy }) {
  return (
    <table className={counts.table}>
      <thead>
        <tr>
          <th scope="col">{copy.countsCols[0]}</th>
          <th scope="col">{copy.countsCols[1]}</th>
        </tr>
      </thead>
      <tbody>
        {copy.counts.map((row) => (
          <tr key={row.case}>
            <th scope="row">
              {row.case}
              <span>{row.why}</span>
            </th>
            <td>
              <span className={counts.count} data-counted={row.clips > 0 ? "" : undefined}>
                <ClipFrames lit={row.clips} total={1} columns={1} />
                {row.clips} {row.clips > 0 ? copy.countsUnit.one : copy.countsUnit.none}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Three invented months, drawn at one scale: a frame is a clip in every row. */
function Months({ copy, locale }: { copy: PricingPageCopy; locale: SiteLocale }) {
  return (
    <ul className={counts.months}>
      {copy.months.map((month) => {
        const plan = PLANS[month.plan as "starter" | "pro"];
        const rows = plan.clips / month.groups;
        return (
          <li key={month.who}>
            <div>
              <h3 className={kit.h3}>{month.who}</h3>
              <p className={kit.body}>
                <Inline text={month.body} locale={locale} />
              </p>
            </div>
            <div className={counts.month}>
              <div className={counts.groups}>
                {Array.from({ length: month.groups }, (_, index) => (
                  <span key={index} className={counts.group}>
                    <ClipFrames lit={rows} columns={Math.min(rows, month.columns)} />
                    <span>
                      {month.group} {index + 1}
                    </span>
                  </span>
                ))}
              </div>
              <p className={counts.plan}>
                {fill(copy.monthsPlan, { plan: plan.name, clips: plan.clips })}
                {plan.open ? null : <span> ({copy.monthsClosed})</span>}
              </p>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export function PricingPage({ locale }: { locale: SiteLocale }) {
  const { pricingPage } = getPages(locale);
  const { pricing } = getLandingJson(locale);
  return (
    <SitePage locale={locale} routeKey="pricing" closing={false}>
      <PricingPlans
        copy={pricing}
        startHref={START_URL as Route}
        trialEnabled={SITE.trialEnabled}
        notIncluded={pricing.notIncluded}
        contactEmail={SITE.contactEmail}
        headingLevel="h1"
      />
      <StartHere copy={pricingPage} locale={locale} />
      <section className={`${kit.section} ${counts.split}`} id="counts" aria-labelledby="counts-title">
        <SectionHead titleA={pricingPage.countsTitleA} titleB={pricingPage.countsTitleB} id="counts-title" />
        <Counts copy={pricingPage} />
      </section>
      <section className={kit.section} aria-labelledby="months-title">
        <SectionHead titleA={pricingPage.monthsTitleA} titleB={pricingPage.monthsTitleB} id="months-title" />
        <Months copy={pricingPage} locale={locale} />
        <p className={kit.note}>{pricingPage.monthsNote}</p>
      </section>
      <section className={kit.section} aria-labelledby="rules-title">
        <h2 id="rules-title" className={kit.h2Small}>
          {pricingPage.rulesTitle}
        </h2>
        <RuledList items={pricingPage.rules} locale={locale} />
        <Updated page="pricing" locale={locale} />
      </section>
    </SitePage>
  );
}

/* ───────── FAQ ───────── */

export function FaqPage({ locale }: { locale: SiteLocale }) {
  const { faqPage } = getPages(locale);
  const all = faqPage.groups.flatMap((group) => group.items);
  return (
    <SitePage locale={locale} routeKey="faq">
      <FaqJsonLd items={all.map(({ q, a }) => ({ q, a }))} />
      <PageHero page="faq" locale={locale} titleA={faqPage.titleA} titleB={faqPage.titleB} />
      <section className={`${kit.section} ${kit.faq}`}>
        {faqPage.groups.map((group) => (
          <div key={group.title} className={kit.faqGroup}>
            <h2 className={kit.faqGroupTitle}>{group.title}</h2>
            <div>
              {group.items.map((item) => (
                <details key={item.id} id={item.id} className={kit.faqItem}>
                  <summary>{item.q}</summary>
                  <p>
                    <Inline text={item.a} locale={locale} />
                  </p>
                </details>
              ))}
            </div>
          </div>
        ))}
      </section>
    </SitePage>
  );
}

/* ───────── About ───────── */

export function AboutPage({ locale }: { locale: SiteLocale }) {
  const { about } = getPages(locale);
  return (
    <SitePage locale={locale} routeKey="about">
      <PageHero page="about" locale={locale} titleA={about.titleA} titleB={about.titleB} lead={about.lead} />
      <section className={kit.section}>
        <ol className={kit.chapters}>
          {about.principles.map((principle) => (
            <li key={principle.title} className={kit.chapter}>
              <h2 className={kit.chapterTitle}>{principle.title}</h2>
              <p className={kit.bodyLarge}>{principle.body}</p>
            </li>
          ))}
        </ol>
      </section>
      <section className={kit.section}>
        <SectionHead titleA={about.statusTitle} />
        <dl className={kit.kv}>
          {about.status.map((row) => (
            <div key={row.label}>
              <dt>{row.label}</dt>
              <dd>{row.value}</dd>
            </div>
          ))}
        </dl>
      </section>
    </SitePage>
  );
}
