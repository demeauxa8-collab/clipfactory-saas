// The list of guides. One full-width row each, with a still of what the reader will
// move once inside: the words of a cut, the scale of a campaign, the frame on a
// picture, the line of a brief. Same drawing everywhere: ink is kept, grey is cut.

import Image from "next/image";
import type { CSSProperties, ReactNode } from "react";

import { BreadcrumbJsonLd } from "@/components/marketing/json-ld";
import type { BriefDemoCopy, CampaignDemoCopy, CropDemoCopy, CutDemoCopy, DemoCopy, GuideCopy, GuidesIndexCopy, OfferDemoCopy, QuoteDemoCopy } from "@/content/article";
import type { SiteLocale } from "@/content/pages";
import { paidFrom, paidUntil, viewsToPlace } from "@/lib/campaign";
import { KEPT } from "@/lib/crop";
import { unitsOf } from "@/lib/cut";
import { convert, monthOf } from "@/lib/quote";

import { GuideRows, type NextRead } from "./article-page";
import page from "./article-page.module.css";
import s from "./guides-index.module.css";
import { SitePage } from "./site-chrome";

/** The best cut of the page, with the sentences left out around it. */
function Words({ demo }: { demo: CutDemoCopy }) {
  const cut = demo.presets.at(-1)!;
  const units = unitsOf(demo.turns).slice(Math.max(0, cut.start - 2));
  return (
    <p className={s.words}>
      {units.map((unit) => (
        <span key={unit.index} data-lit={(unit.index >= cut.start && unit.index <= cut.end) || undefined}>
          {unit.text}{" "}
        </span>
      ))}
    </p>
  );
}

function Pay({ demo, locale }: { demo: CampaignDemoCopy; locale: SiteLocale }) {
  const terms = demo.presets[0]!;
  const views = (count: number) => new Intl.NumberFormat(locale === "fr" ? "fr-FR" : "en-US").format(count);
  const [from, until] = [paidFrom(terms), paidUntil(terms)];
  return (
    <div className={s.pay} style={{ "--from": viewsToPlace(from), "--until": viewsToPlace(until) } as CSSProperties}>
      <span className={s.scale}>
        <i />
      </span>
      <p>
        <strong>{views(from)}</strong> {demo.from}
      </p>
      <p>
        <strong>{views(until)}</strong> {demo.until}
      </p>
    </div>
  );
}

function Frame({ demo }: { demo: CropDemoCopy }) {
  const at = demo.presets[1]?.at ?? 0.5;
  return (
    <div className={s.frame} style={{ "--left": `${(at - KEPT / 2) * 100}%`, "--kept": `${KEPT * 100}%` } as CSSProperties}>
      <Image src="/media/podcast/stage-wide.jpg" alt="" fill sizes="(min-width: 980px) 560px, 100vw" />
    </div>
  );
}

function Line({ demo }: { demo: BriefDemoCopy }) {
  const decides = demo.takes[0]!.line;
  const at = demo.lines.findIndex((line) => line.id === decides);
  return (
    <dl className={s.brief}>
      {demo.lines.slice(Math.max(0, at - 1), at + 2).map((line) => (
        <div key={line.id} data-lit={line.id === decides || undefined}>
          <dt>{line.label}</dt>
          <dd>{line.text}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The month the page opens on: everybody on one scale. */
function Prices({ demo: { sellers, ours, clips, currency, rates } }: { demo: QuoteDemoCopy }) {
  const months = sellers.map(({ name, lists }) => ({ name, total: monthOf(lists, clips.value, currency, rates).upto }));
  const most = Math.max(...months.map(({ total }) => total));
  return (
    <div className={s.prices}>
      {[...months, { name: ours.name, total: convert(Number(ours.amount), "EUR", currency, rates) }].map(({ name, total }) => (
        <div key={name} data-lit={name === ours.name || undefined}>
          <span>{name}</span>
          <i style={{ width: `${(total / most) * 100}%` }} />
        </div>
      ))}
    </div>
  );
}

/** The first message, with what the reader sets in ink. */
function Message({ demo }: { demo: OfferDemoCopy }) {
  const said: Record<string, string> = { ...demo.presets[0]!.words, price: `${demo.price.value}\u00a0€` };
  return (
    <p className={s.message}>
      {demo.message.join(" ").split(/\{(\w+)\}/).map((part, i) => (
        <span key={i} data-lit={i % 2 === 1 || undefined}>
          {i % 2 ? said[part] : part}
        </span>
      ))}
    </p>
  );
}

function Still({ demo, locale }: { demo: DemoCopy; locale: SiteLocale }): ReactNode {
  switch (demo.kind) {
    case "cut":
      return <Words demo={demo} />;
    case "campaign":
      return <Pay demo={demo} locale={locale} />;
    case "crop":
      return <Frame demo={demo} />;
    case "brief":
      return <Line demo={demo} />;
    case "quote":
      return <Prices demo={demo} />;
    case "offer":
      return <Message demo={demo} />;
    default:
      return null;
  }
}

export function GuidesIndex({
  locale,
  copy,
  guides,
  rows,
  switchHref,
  crumbs,
}: {
  locale: SiteLocale;
  copy: GuidesIndexCopy;
  guides: GuideCopy[];
  /** The same guides, as links. */
  rows: NextRead[];
  switchHref: string;
  crumbs: { name: string; href: string }[];
}) {
  return (
    <SitePage locale={locale} switchHref={switchHref}>
      <BreadcrumbJsonLd items={crumbs} />
      <header className={page.hero}>
        <h1 className={page.title}>
          <span>{copy.titleA}</span>
          {copy.titleB ? <span> {copy.titleB}</span> : null}
        </h1>
        <div className={page.intro}>
          <p className={page.lead}>{copy.lead}</p>
        </div>
      </header>
      <div className={s.list}>
        <GuideRows items={rows}>
          {(i) => {
            const { demo } = guides[i]!;
            return demo ? (
              <div className={s.still} aria-hidden="true">
                <Still demo={demo} locale={locale} />
              </div>
            ) : null;
          }}
        </GuideRows>
      </div>
    </SitePage>
  );
}
