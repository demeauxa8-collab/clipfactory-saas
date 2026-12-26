"use client";

// "What you get" section. Layout and mechanics adapted from Originkit's
// "Studio Bento" section: an asymmetric bento (one tall card each side, two
// stacked in the middle), cards that rise in with a stagger, and a run of
// checks that pass one after the other. The original's WebGL objects, wallet
// demo, custom fonts and looping wheel are dropped: every card here shows
// something the product really delivers, and each animation plays once.

import { motion, MotionConfig, useInView, useReducedMotion } from "motion/react";
import Image from "next/image";
import * as React from "react";

import story from "@/components/prototypes/redesign/edit-axis-story.module.css";
import type landing from "@/content/landing.fr.json";
import type { SiteLocale } from "@/content/pages";

import s from "./deliverable-bento.module.css";

type DeliverableCopy = (typeof landing)["deliverable"];
type Text = { tag: string; title: string; body: string };
type Cards = [
  Text & { meta: string },
  Text & { sample: string[]; looks: { id: string; name: string }[]; looksAlt: string },
  Text & { checks: string[]; result: string },
  Text & VersionsCopy,
];
type VersionsCopy = {
  choose: string;
  versions: { picture: string; text: string; alt: string; order: number[] }[];
  kept: string;
  keep: string;
  order: string;
  moments: string[];
  note: string;
};

const RISE = {
  hide: { opacity: 0, y: 22 },
  show: { opacity: 1, y: 0 },
};
const SETTLE = { type: "spring", bounce: 0, duration: 0.42 } as const;

/** Pictures made by the product's own renderer, from an invented story (see public/media/looks/CREDITS-guides.md). */
const picture = (locale: SiteLocale, name: string) => `/media/looks/${locale}/${name}.webp`;

/** Plays a short finite sequence (0 → count) once the element scrolls into view. */
function useSequence(count: number, stepMs: number, enabled: boolean) {
  const ref = React.useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "0px 0px -18% 0px" });
  // Always 0 on the first pass: the server cannot know that motion is reduced, and a
  // different first picture makes React throw the whole page away and draw it again.
  const [step, setStep] = React.useState(0);
  React.useEffect(() => {
    if (!enabled) {
      setStep(count);
      return;
    }
    if (!inView || step >= count) return;
    const id = window.setTimeout(() => setStep((value) => value + 1), stepMs);
    return () => window.clearTimeout(id);
  }, [count, enabled, inView, step, stepMs]);
  return { ref, step };
}

/** The two versions of one clip: the kept one is lit, and its moments slide into their order. */
function TwoVersions({ copy, locale }: { copy: VersionsCopy; locale: SiteLocale }) {
  const [kept, setKept] = React.useState(0);
  const choice = copy.versions.length > 1;
  return (
    <div className={s.versions}>
      <div className={s.pair} role="group" aria-label={copy.choose}>
        {copy.versions.map((version, index) => {
          const clip = (
            <>
              <span className={s.thumb}>
                <Image src={picture(locale, version.picture)} alt={version.alt} fill sizes="(min-width: 980px) 160px, 44vw" className={s.cover} />
              </span>
              <span className={s.versionText}>{version.text}</span>
            </>
          );
          return choice ? (
            <button key={version.text} type="button" className={s.version} aria-pressed={kept === index} onClick={() => setKept(index)}>
              {clip}
              <span className={s.versionState}>
                {kept === index ? <Tick /> : null}
                {kept === index ? copy.kept : copy.keep}
              </span>
            </button>
          ) : (
            <div key={version.text} className={s.only}>
              {clip}
            </div>
          );
        })}
      </div>
      <p className={s.orderLabel}>{copy.order}</p>
      <ol className={s.order}>
        {copy.versions[kept].order.map((moment) => (
          <motion.li key={moment} layout="position" transition={SETTLE}>
            {copy.moments[moment]}
          </motion.li>
        ))}
      </ol>
      {choice ? <p className={s.note}>{copy.note}</p> : null}
    </div>
  );
}

function Tick() {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true">
      <path d="M3.5 8.4l2.9 2.9 6-6.3" />
    </svg>
  );
}

export function DeliverableBento({
  copy,
  locale,
  frameAlt,
}: {
  copy: DeliverableCopy;
  locale: SiteLocale;
  /** Alt text of the photo used in the render preview card. */
  frameAlt: string;
}) {
  const reduceMotion = useReducedMotion();
  const animate = !reduceMotion;
  const [frame, captions, checks, versions] = copy.cards as unknown as Cards;
  const checkRun = useSequence(checks.checks.length, 420, animate);

  return (
    <MotionConfig reducedMotion="user" transition={{ type: "spring", bounce: 0, duration: 0.7 }}>
      <section id="deliverable" className={s.section} aria-labelledby="deliverable-title">
        <div className={story.sectionIntro}>
          <div className={story.sectionTitle}>
            <p>{copy.eyebrow}</p>
            <h2 id="deliverable-title">
              {copy.titleA}
              <br />
              {copy.titleB}
            </h2>
          </div>
          <div className={story.sectionLead}>
            <p>{copy.body}</p>
          </div>
        </div>

        <motion.div
          className={s.grid}
          initial={animate ? "hide" : false}
          whileInView="show"
          viewport={{ once: true, margin: "0px 0px -14% 0px" }}
          variants={{ show: { transition: { staggerChildren: 0.08 } } }}
        >
          {/* A · the finished vertical clip */}
          <motion.article className={`${s.card} ${s.a}`} variants={RISE}>
            <div className={s.clip}>
              <Image
                src="/media/podcast/studio-host.jpg"
                alt={frameAlt}
                fill
                sizes="(min-width: 980px) 380px, 100vw"
                className={s.cover}
                style={{ objectPosition: "33% 30%" }}
              />
              <span className={s.clipShade} aria-hidden="true" />
              <span className={s.chip}>9:16</span>
              <p className={s.caption} aria-hidden="true">
                {captions.sample.map((line) => (
                  <span key={line}>{line}</span>
                ))}
              </p>
            </div>
            <div className={s.sheet}>
              <p className={s.tagRow}>
                <span className={s.tag}>{frame.tag}</span>
                <span className={s.meta}>{frame.meta}</span>
              </p>
              <h3 className={s.title}>{frame.title}</h3>
              <p className={s.body}>{frame.body}</p>
            </div>
          </motion.article>

          {/* B · the captions, as the renderer draws them */}
          <motion.article className={`${s.card} ${s.b}`} variants={RISE}>
            <div className={s.bText}>
              <span className={s.tag}>{captions.tag}</span>
              <h3 className={s.title}>{captions.title}</h3>
              <p className={s.body}>{captions.body}</p>
            </div>
            <ul className={s.looks} aria-label={captions.looksAlt}>
              {captions.looks.map(({ id, name }) => (
                <li key={id}>
                  <span>{name}</span>
                  <span className={s.look}>
                    <Image src={picture(locale, `words-${id}`)} alt="" fill sizes="(min-width: 980px) 280px, 70vw" className={s.cover} />
                  </span>
                </li>
              ))}
            </ul>
          </motion.article>

          {/* C · checks that pass before delivery */}
          <motion.article className={`${s.card} ${s.c}`} variants={RISE}>
            <span className={s.tag}>{checks.tag}</span>
            <h3 className={s.title}>{checks.title}</h3>
            <p className={s.body}>{checks.body}</p>
            <div ref={checkRun.ref}>
              <ul className={s.checks}>
                {checks.checks.map((label, index) => {
                  const passed = index < checkRun.step;
                  return (
                    <li key={label} data-passed={passed ? "" : undefined}>
                      <span className={s.checkIcon} aria-hidden="true">
                        {passed ? (
                          <motion.span
                            initial={animate ? { scale: 0.4, opacity: 0 } : false}
                            animate={{ scale: 1, opacity: 1 }}
                            transition={{ type: "spring", bounce: 0.3, duration: 0.45 }}
                          >
                            <Tick />
                          </motion.span>
                        ) : null}
                      </span>
                      {label}
                    </li>
                  );
                })}
              </ul>
              <p className={s.result} data-done={checkRun.step >= checks.checks.length ? "" : undefined}>
                {checks.result}
              </p>
            </div>
          </motion.article>

          {/* D · the two versions of one clip */}
          <motion.article className={`${s.card} ${s.d}`} variants={RISE}>
            <span className={s.tag}>{versions.tag}</span>
            <h3 className={s.title}>{versions.title}</h3>
            <p className={s.body}>{versions.body}</p>
            <TwoVersions copy={versions} locale={locale} />
          </motion.article>
        </motion.div>
      </section>
    </MotionConfig>
  );
}
