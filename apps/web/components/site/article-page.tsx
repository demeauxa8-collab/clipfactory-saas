// Guides and search pages: a promise, something to try, then the text. The title is
// on the left, the lead on the right, the demo under them; the text is set for
// reading, sources in the margin.

import { Check, X } from "lucide-react";
import type { Route } from "next";
import Image, { getImageProps } from "next/image";
import Link from "next/link";
import type { CSSProperties, ReactNode } from "react";

import { BreadcrumbJsonLd } from "@/components/marketing/json-ld";
import type { ArticleBlock, ArticleCopy, ArticleLabels, DemoCopy, Scene, Shot, Source } from "@/content/article";
import { readingMinutes } from "@/content/articles";
import { euros } from "@/content/fill";
import type { SiteLocale } from "@/content/pages";
import { PLANS } from "@/content/plans";
import { KEPT } from "@/lib/crop";
import { clock, lengthOf, unitsOf } from "@/lib/cut";
import { longDate, longDates } from "@/lib/long-date";
import { articleData } from "@/lib/structured-data";

import s from "./article-page.module.css";
import { CompareGrid } from "./compare-grid";
import { Demo } from "./demos";
import { Inline } from "./doc-kit";
import { MessageSheet } from "./message-sheet";
import { ReadingIndex } from "./reading-index";
import { SitePage } from "./site-chrome";
import { StartField } from "./start-field";

/* ── Blocks ── */

function Sources({ items, labels, locale }: { items: Source[]; labels: ArticleLabels; locale: SiteLocale }) {
  const read = [...new Set(items.flatMap((item) => item.read ?? []))];
  return (
    <p className={s.source}>
      <span>{items.length > 1 ? labels.source.many : labels.source.one}</span>
      {items.map((item) => (
        <a key={item.href} href={item.href} target="_blank" rel="noopener noreferrer">
          {item.label}
        </a>
      ))}
      {read.length ? (
        <small>
          {read.length > 1 ? labels.read.days : items.length > 1 ? labels.read.many : labels.read.one} {longDates(read, locale)}
        </small>
      ) : null}
    </p>
  );
}

/** ~~cut words~~ inside an example sentence. */
function Take({ text }: { text: string }) {
  return text.split("~~").map((part, i) => (i % 2 ? <del key={i}>{part}</del> : <span key={i}>{part}</span>));
}

/** The page's own cuts, one under the other on the same scale of seconds. */
function Cuts({ demo, strong, rows }: { demo: DemoCopy | undefined; strong: number; rows: { preset: string; text: string }[] }) {
  if (demo?.kind !== "cut") throw new Error("These strips are drawn from the page's cut demo");
  const units = unitsOf(demo.turns);
  const cuts = rows.map((row) => {
    const preset = demo.presets.find((item) => item.id === row.preset);
    if (!preset) throw new Error(`No preset ${row.preset}`);
    return { ...row, ...preset };
  });
  const scale = Math.max(...cuts.map((cut) => lengthOf(units, cut)));
  return (
    <ul className={s.cuts}>
      {cuts.map((cut) => {
        const from = units[cut.start]!.from;
        return (
          <li key={cut.id}>
            <p>
              <strong>{cut.label}</strong> <span>{lengthOf(units, cut)} s</span>
            </p>
            <div className={s.strip} aria-hidden="true">
              {units.slice(cut.start, cut.end + 1).map((unit) => (
                <i
                  key={unit.index}
                  data-strong={unit.index === strong || undefined}
                  style={{ left: `${((unit.from - from) / scale) * 100}%`, width: `${((unit.to - unit.from) / scale) * 100}%` }}
                >
                  {unit.index === strong ? <b>{clock(unit.from - from)}</b> : null}
                </i>
              ))}
            </div>
            <p>{cut.text}</p>
          </li>
        );
      })}
    </ul>
  );
}

const PHOTO = "/media/podcast/stage-wide.jpg";
const PHOTOS = { stage: PHOTO, studio: "/media/podcast/source-16x9.jpg" };

/** The vertical frame centred on `at`, and everything it leaves out, dimmed. */
function Kept({ at }: { at: number }) {
  const [from, to] = [at - KEPT * 50, at + KEPT * 50];
  return (
    <>
      <span className={s.lost} style={{ maskImage: `linear-gradient(90deg, #000 ${from}%, #0000 ${from}% ${to}%, #000 ${to}%)` }} />
      <span className={s.kept} style={{ left: `${from}%`, width: `${KEPT * 100}%` }} />
    </>
  );
}

/** The photograph, dimmed except where the vertical frame falls. */
function Framed({ at, alt, caption }: { at: number; alt: string; caption: string }) {
  return (
    <figure className={s.photo}>
      <div>
        <Image src={PHOTO} alt={alt} fill sizes="(min-width: 1100px) 1040px, 100vw" />
        <Kept at={at} />
      </div>
      <figcaption>{caption}</figcaption>
    </figure>
  );
}

/** The app itself, at the size of the reader's own screen. */
export function Screen({
  name,
  alt,
  caption,
  sizes = "(min-width: 1100px) 1040px, 92vw",
}: {
  name: string;
  alt: string;
  caption: string;
  sizes?: string;
}) {
  const picture = (size: "wide" | "phone", width: number, height: number, sizes: string) =>
    getImageProps({ src: `/media/app/${name}-${size}.webp`, alt, width, height, sizes }).props;
  const wide = picture("wide", 2080, 1592, sizes);
  return (
    <figure className={s.screen}>
      <picture>
        <source media="(min-width: 700px)" srcSet={wide.srcSet} sizes={wide.sizes} width={2080} height={1592} />
        <img {...picture("phone", 780, 1616, "92vw")} alt={alt} width={780} height={1616} />
      </picture>
      <figcaption>{caption}</figcaption>
    </figure>
  );
}

function Misspelt({ text, word }: { text: string; word: string }) {
  const [before, after] = text.split(word);
  return (
    <>
      {before}
      <u>{word}</u>
      {after}
    </>
  );
}

/** What a phone shows, four times over: the mistakes a caption can only describe. */
function Shots({ items }: { items: Shot[] }) {
  return (
    <ul className={s.shots}>
      {items.map((shot) => (
        <li key={shot.title}>
          <div className={s.shot} aria-hidden="true">
            {shot.caption ? (
              <>
                <Image src="/media/podcast/mic-host.jpg" alt="" fill sizes="260px" />
                <p>{shot.caption}</p>
                <span className={s.app}>
                  <i />
                  <i />
                  <i />
                  <b />
                  <b />
                </span>
              </>
            ) : (
              <span className={s.cropped} style={shot.at === undefined ? undefined : ({ "--at": shot.at / 100, "--kept": KEPT } as CSSProperties)}>
                <Image src={PHOTO} alt="" fill sizes="(min-width: 1100px) 780px, 560px" />
              </span>
            )}
            {shot.outside ? <em>{shot.outside}</em> : null}
          </div>
          <strong>{shot.title}</strong>
          <span>{shot.note}</span>
        </li>
      ))}
    </ul>
  );
}

/** The lengths of the sentences in a video where nothing is kept. */
const SENTENCES = [5, 3, 7, 4, 6, 3, 5, 8, 4, 3, 6, 5, 4, 7, 3, 5];

/** The source itself: ink is kept, grey is lost. */
function Scenes({ items }: { items: Scene[] }) {
  return (
    <ul className={`${s.wide} ${s.scenes}`}>
      {items.map((item) => (
        <li key={item.title}>
          <div className={s.scene} aria-hidden="true">
            {"photo" in item ? (
              <>
                <Image src={PHOTOS[item.photo]} alt="" fill sizes="(min-width: 1100px) 510px, 100vw" />
                <Kept at={item.at} />
                {item.outside ? <em style={{ left: `${item.outside.at}%` }}>{item.outside.text}</em> : null}
              </>
            ) : "said" in item ? (
              <p>
                <Misspelt text={item.said} word={item.wrong} />
              </p>
            ) : (
              <>
                <span className={s.off}>
                  {SENTENCES.map((length, i) => (
                    <i key={i} style={{ flexGrow: length }} />
                  ))}
                </span>
                <strong>{item.empty}</strong>
              </>
            )}
          </div>
          <h3>{item.title}</h3>
          <p>{item.note}</p>
        </li>
      ))}
    </ul>
  );
}

type Delay = { label: string; days: number; wait?: number; text: string };

/** How long each step lasts, on one scale: ink while it runs, grey while the money waits. */
function Delays({ rows }: { rows: Delay[] }) {
  const scale = Math.max(...rows.map((row) => row.days + (row.wait ?? 0)));
  const share = (days: number) => `${(days / scale) * 100}%`;
  return (
    <ul className={`${s.cuts} ${s.delays}`}>
      {rows.map((row) => (
        <li key={row.label}>
          <p>
            <strong>{row.label}</strong>
          </p>
          <div className={s.delay} aria-hidden="true">
            <i style={{ width: share(row.days) }} />
            {row.wait ? <i data-wait style={{ width: share(row.wait) }} /> : null}
          </div>
          <p>{row.text}</p>
        </li>
      ))}
    </ul>
  );
}

function Block({
  block,
  labels,
  locale,
  demo,
}: {
  block: ArticleBlock;
  labels: ArticleLabels;
  locale: SiteLocale;
  demo: DemoCopy | undefined;
}) {
  const say = (text: string) => <Inline text={text} locale={locale} />;
  if (typeof block === "string") return <p>{say(block)}</p>;
  if ("p" in block) {
    return (
      <>
        <p>{say(block.p)}</p>
        <Sources items={block.src} labels={labels} locale={locale} />
      </>
    );
  }
  if ("h3" in block) return <h3>{block.h3}</h3>;
  if ("ul" in block) {
    return (
      <ul>
        {block.ul.map((item) => (
          <li key={item}>{say(item)}</li>
        ))}
      </ul>
    );
  }
  if ("ol" in block) {
    return (
      <ol>
        {block.ol.map((item) => (
          <li key={item}>{say(item)}</li>
        ))}
      </ol>
    );
  }
  if ("lines" in block) {
    return (
      <ul className={s.lines}>
        {block.lines.map(([line, why]) => (
          <li key={line}>
            <q>{line}</q>
            <span>{why}</span>
          </li>
        ))}
      </ul>
    );
  }
  if ("take" in block) {
    return (
      <figure className={s.take}>
        <blockquote>
          <Take text={block.take} />
        </blockquote>
        <figcaption data-ok={block.ok}>
          {block.ok ? <Check aria-hidden="true" /> : <X aria-hidden="true" />}
          {block.verdict}
        </figcaption>
      </figure>
    );
  }
  if ("answers" in block) {
    const { head, rows } = block.answers;
    return (
      <table className={s.answers}>
        <thead>
          <tr>
            {head.map((cell) => (
              <th key={cell} scope="col">
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.said}>
              <td data-label={head[0]}>{row.said}</td>
              <td data-label={head[1]}>{row.reply}</td>
              <td data-label={head[2]} data-ok={row.ok}>
                {row.ok ? <Check aria-hidden="true" /> : <X aria-hidden="true" />}
                {row.todo}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  if ("cuts" in block) return <Cuts demo={demo} {...block.cuts} />;
  if ("delays" in block) return <Delays rows={block.delays} />;
  if ("grid" in block) {
    return (
      <div className={s.wide}>
        <CompareGrid copy={block.grid} locale={locale} />
      </div>
    );
  }
  if ("frame" in block) return <Framed {...block.frame} />;
  if ("screen" in block) return <Screen {...block.screen} />;
  if ("shots" in block) return <Shots items={block.shots} />;
  if ("scenes" in block) return <Scenes items={block.scenes} />;
  if ("cta" in block) {
    return (
      <Link className={s.cta} href={block.cta.href as Route} data-start="">
        {block.cta.label}
      </Link>
    );
  }
  if ("start" in block) {
    return (
      <div className={s.paste}>
        <p>{block.start}</p>
        <StartField locale={locale} />
      </div>
    );
  }
  if ("message" in block) {
    return (
      <div className={s.wide}>
        <MessageSheet copy={block.message} />
      </div>
    );
  }
  if ("checks" in block) {
    const { checks, score } = block;
    // One column per clip, added up by the style sheet: nothing to load.
    return score ? (
      <table className={`${s.checks} ${s.score}`}>
        <thead>
          <tr>
            <td />
            {score.of.map((name) => (
              <th key={name} scope="col">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {checks.map((item) => (
            <tr key={item}>
              <th scope="row">{say(item)}</th>
              {score.of.map((name) => (
                <td key={name}>
                  <label>
                    <input type="checkbox" aria-label={`${name}. ${item}`} />
                  </label>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">{score.total}</th>
            {score.of.map((name) => (
              <td key={name} />
            ))}
          </tr>
        </tfoot>
      </table>
    ) : (
      <ul className={s.checks}>
        {checks.map((item) => (
          <li key={item}>
            <label>
              <input type="checkbox" />
              <span>{say(item)}</span>
            </label>
          </li>
        ))}
      </ul>
    );
  }
  if ("offers" in block) {
    return (
      <ul className={`${s.wide} ${s.offers}`}>
        {block.offers.map((offer) => {
          const plan = PLANS[offer.plan];
          return (
            <li key={offer.plan} data-closed={!plan.open || undefined}>
              <h3>{plan.name}</h3>
              <p className={s.price}>
                {euros(plan.price, locale)} <span>{offer.per}</span>
              </p>
              <p className={s.gives}>{offer.gives}</p>
              <p>{offer.note}</p>
            </li>
          );
        })}
      </ul>
    );
  }
  if ("kv" in block) {
    return (
      <dl className={s.facts}>
        {block.kv.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{say(value)}</dd>
          </div>
        ))}
      </dl>
    );
  }
  if ("note" in block) return <p className={s.note}>{say(block.note)}</p>;
  throw new Error(`No drawing for this block: ${Object.keys(block).join(", ")}`);
}

/* ── Page ── */

export type NextRead = { href: string; title: string; text: string };

export function ArticlePage({
  locale,
  path,
  copy,
  labels,
  switchHref,
  crumbs,
  next,
}: {
  locale: SiteLocale;
  path: string;
  copy: ArticleCopy;
  labels: ArticleLabels;
  switchHref: string;
  /** From the home page to this one; the last entry is the page itself. */
  crumbs: { name: string; href: string }[];
  next: NextRead[];
}) {
  const parents = crumbs.slice(1, -1);
  const started = copy.start || copy.sections.some(({ blocks }) => blocks.some((block) => typeof block === "object" && "start" in block));
  return (
    <SitePage locale={locale} switchHref={switchHref} closing={!started}>
      <BreadcrumbJsonLd items={crumbs} />
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(articleData(locale, path, copy)).replace(/</g, "\\u003c") }}
      />
      <header className={s.hero}>
        {parents.length ? (
          <p className={s.crumbs}>
            {parents.map((crumb) => (
              <Link key={crumb.href} href={crumb.href as Route}>
                {crumb.name}
              </Link>
            ))}
          </p>
        ) : null}
        <h1 className={s.title}>
          <span>{copy.titleA}</span>
          {copy.titleB ? <span> {copy.titleB}</span> : null}
        </h1>
        <div className={s.intro}>
          <p className={s.lead}>{copy.lead}</p>
          <p className={s.byline}>
            <span>
              {labels.updated} <time dateTime={copy.updatedIso}>{longDate(copy.updatedIso, locale)}</time>
            </span>
            <span>
              {readingMinutes(copy)} min {labels.reading}
            </span>
          </p>
        </div>
        {copy.start ? (
          <div className={s.start}>
            <StartField locale={locale} />
          </div>
        ) : null}
      </header>

      {copy.demo ? (
        <div className={s.demo}>
          <Demo copy={copy.demo} locale={locale} />
        </div>
      ) : null}

      <div className={s.layout}>
        <ReadingIndex label={labels.toc} sections={copy.sections.map(({ id, title }) => ({ id, title }))} />
        <article className={s.body}>
          {copy.sections.map((section) => (
            <section key={section.id} id={section.id} className={s.section}>
              <h2>{section.title}</h2>
              {section.blocks.map((block, i) => (
                <Block key={i} block={block} labels={labels} locale={locale} demo={copy.demo} />
              ))}
            </section>
          ))}
        </article>
      </div>

      {next.length ? (
        <aside className={s.next} aria-labelledby="next-title">
          <h2 id="next-title">{labels.next}</h2>
          <GuideRows items={next} />
        </aside>
      ) : null}
    </SitePage>
  );
}

/** One full-width row per guide. */
export function GuideRows({ items, children }: { items: NextRead[]; children?: (index: number) => ReactNode }) {
  return (
    <ul className={s.rows}>
      {items.map((item, i) => (
        <li key={item.href}>
          <Link href={item.href as Route}>
            <h3>{item.title}</h3>
            <p>{item.text}</p>
            {children?.(i)}
          </Link>
        </li>
      ))}
    </ul>
  );
}
