// Building blocks of the inner marketing pages (how it works, who it is for,
// compare, pricing, FAQ, about). Type scale, rules and surfaces follow the
// home page's story module so the whole site reads as one object.

import Image from "next/image";
import type { Route } from "next";

import { FaqJsonLd } from "@/components/marketing/json-ld";
import { fill } from "@/content";
import { getLandingJson, getPages, START_URL, type PagesCopy, type SiteLocale } from "@/content/pages";
import { PLANS } from "@/content/plans";
import { SITE } from "@/lib/site";

import { ClipFrames } from "./clip-frames";
import { Inline } from "./doc-kit";
import counts from "./pricing-counts.module.css";
import { PricingPlans } from "./pricing-plans";
import kit from "./page-kit.module.css";
import { SitePage } from "./site-chrome";

/* ───────── Shared pieces ───────── */

function PageHero({
  eyebrow,
  titleA,
  titleB,
  lead,
}: {
  eyebrow: string;
  titleA: string;
  titleB: string;
  lead?: string;
}) {
  return (
    <header className={kit.hero}>
      <p className={kit.eyebrow}>{eyebrow}</p>
      <h1 className={kit.h1}>
        <span className={kit.mask}>
          <span>{titleA}</span>
        </span>
        <span className={kit.mask}>
          <span>{titleB}</span>
        </span>
      </h1>
      {lead ? <p className={kit.lead}>{lead}</p> : null}
    </header>
  );
}

function SectionHead({
  eyebrow,
  titleA,
  titleB,
  id,
}: {
  eyebrow?: string;
  titleA: string;
  titleB?: string;
  id?: string;
}) {
  return (
    <div className={kit.sectionHead}>
      {eyebrow ? <p className={kit.eyebrow}>{eyebrow}</p> : null}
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

/* ───────── How it works ───────── */

export function HowPage({ locale }: { locale: SiteLocale }) {
  const { how } = getPages(locale);
  return (
    <SitePage locale={locale} routeKey="how">
      <PageHero eyebrow={how.eyebrow} titleA={how.titleA} titleB={how.titleB} lead={how.lead} />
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
        <ol className={kit.chapters}>
          {how.chapters.map((chapter, index) => (
            <li key={chapter.title} className={kit.chapter}>
              <p className={kit.chapterIndex}>
                <span>{String(index + 1).padStart(2, "0")}</span>
                {chapter.kicker}
              </p>
              <h2 className={kit.chapterTitle}>{chapter.title}</h2>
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
      </section>

      <section className={`${kit.section} ${kit.factBand}`}>
        <p className={kit.factValue}>{how.fact.value}</p>
        <p className={kit.factLabel}>{how.fact.label}</p>
      </section>

      <section className={kit.section}>
        <SectionHead eyebrow={how.limitsEyebrow} titleA={how.limitsTitleA} titleB={how.limitsTitleB} />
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
      <PageHero eyebrow={who.eyebrow} titleA={who.titleA} titleB={who.titleB} lead={who.lead} />
      {who.audiences.map((audience, index) => (
        <section key={audience.id} id={audience.id} className={`${kit.section} ${kit.split}`} data-flip={index % 2 ? "" : undefined}>
          <div>
            <p className={kit.eyebrow}>{audience.name}</p>
            <h2 className={kit.h2}>
              {audience.titleA}
              <br />
              {audience.titleB}
            </h2>
            <p className={kit.bodyLarge}>{audience.body}</p>
            <ul className={kit.points}>
              {audience.points.map((point) => (
                <li key={point}>{point}</li>
              ))}
            </ul>
            <p className={kit.aside}>{audience.limit}</p>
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

/* ───────── Compare ───────── */

export function ComparePage({ locale }: { locale: SiteLocale }) {
  const { compare } = getPages(locale);
  return (
    <SitePage locale={locale} routeKey="compare">
      <PageHero eyebrow={compare.eyebrow} titleA={compare.titleA} titleB={compare.titleB} lead={compare.lead} />
      <section className={`${kit.section} ${kit.twoLists}`}>
        <div>
          <p className={`${kit.eyebrow} ${kit.eyebrowYes}`}>{compare.pickEyebrow}</p>
          <RuledList items={compare.pick} locale={locale} />
        </div>
        <div>
          <p className={kit.eyebrow}>{compare.skipEyebrow}</p>
          <RuledList items={compare.skip} locale={locale} />
        </div>
      </section>

      <section className={kit.section}>
        <SectionHead eyebrow={compare.tableEyebrow} titleA={compare.tableTitle} />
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
    <SitePage locale={locale} routeKey="pricing">
      <PricingPlans
        copy={pricing}
        startHref={START_URL as Route}
        trialEnabled={SITE.trialEnabled}
        notIncluded={pricing.notIncluded}
        contactEmail={SITE.contactEmail}
        headingLevel="h1"
      />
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
      <PageHero eyebrow={faqPage.eyebrow} titleA={faqPage.titleA} titleB={faqPage.titleB} />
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
      <PageHero eyebrow={about.eyebrow} titleA={about.titleA} titleB={about.titleB} lead={about.lead} />
      <section className={kit.section}>
        <ol className={kit.chapters}>
          {about.principles.map((principle, index) => (
            <li key={principle.title} className={kit.chapter}>
              <p className={kit.chapterIndex}>
                <span>{String(index + 1).padStart(2, "0")}</span>
              </p>
              <h2 className={kit.chapterTitle}>{principle.title}</h2>
              <div>
                <p className={kit.bodyLarge}>{principle.body}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>
      <section className={kit.section}>
        <SectionHead eyebrow={about.statusEyebrow} titleA={about.statusTitle} />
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
