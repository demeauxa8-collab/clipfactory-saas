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

import s from "./deliverable-bento.module.css";

type DeliverableCopy = (typeof landing)["deliverable"];
type Card = {
  tag: string;
  title: string;
  body: string;
  meta?: string;
  sample?: string[];
  checks?: string[];
  result?: string;
  criteria?: { name: string; weight: number }[];
  reasonLabel?: string;
  reason?: string;
  note?: string;
};

const RISE = {
  hide: { opacity: 0, y: 22 },
  show: { opacity: 1, y: 0 },
};
const EASE = [0.22, 1, 0.36, 1] as const;

/** Plays a short finite sequence (0 → count) once the element scrolls into view. */
function useSequence(count: number, stepMs: number, enabled: boolean) {
  const ref = React.useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "0px 0px -18% 0px" });
  const [step, setStep] = React.useState(enabled ? 0 : count);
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

function CaptionLines({ lines, active }: { lines: string[]; active: number }) {
  return (
    <p className={s.caption} aria-hidden="true">
      {lines.map((line, index) => (
        <span key={line} data-on={index === active ? "" : undefined}>
          {line}
        </span>
      ))}
    </p>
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
  frameAlt,
  locale,
}: {
  copy: DeliverableCopy;
  /** Alt text of the photo used in the render preview card. */
  frameAlt: string;
  /** Used to write percentages the way each language does ("26 %" / "26%"). */
  locale: "fr" | "en";
}) {
  const percent = React.useMemo(() => new Intl.NumberFormat(locale, { style: "percent" }), [locale]);
  const reduceMotion = useReducedMotion();
  const animate = !reduceMotion;
  const [frame, captions, checks, score] = copy.cards as unknown as Card[];
  const sample = captions.sample ?? [];
  const checkList = checks.checks ?? [];
  const criteria = score.criteria ?? [];
  const topWeight = Math.max(...criteria.map((criterion) => criterion.weight), 1);

  const captionRun = useSequence(sample.length - 1, 620, animate);
  const checkRun = useSequence(checkList.length, 420, animate);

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
              <CaptionLines lines={sample} active={sample.length - 1} />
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

          {/* B · captions, word-synced */}
          <motion.article className={`${s.card} ${s.b}`} variants={RISE}>
            <div className={s.bText}>
              <span className={s.tag}>{captions.tag}</span>
              <h3 className={s.title}>{captions.title}</h3>
              <p className={s.body}>{captions.body}</p>
            </div>
            <div className={s.bStage} ref={captionRun.ref}>
              <CaptionLines lines={sample} active={captionRun.step} />
            </div>
          </motion.article>

          {/* C · checks that pass before delivery */}
          <motion.article className={`${s.card} ${s.c}`} variants={RISE}>
            <span className={s.tag}>{checks.tag}</span>
            <h3 className={s.title}>{checks.title}</h3>
            <p className={s.body}>{checks.body}</p>
            <div ref={checkRun.ref}>
              <ul className={s.checks}>
                {checkList.map((label, index) => {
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
              <p className={s.result} data-done={checkRun.step >= checkList.length ? "" : undefined}>
                {checks.result}
              </p>
            </div>
          </motion.article>

          {/* D · the score and its six criteria */}
          <motion.article className={`${s.card} ${s.d}`} variants={RISE}>
            <span className={s.tag}>{score.tag}</span>
            <p className={s.scoreValue} aria-hidden="true">
              92<small>/100</small>
            </p>
            <h3 className={s.title}>{score.title}</h3>
            <p className={s.body}>{score.body}</p>
            {score.reason ? (
              <figure className={s.reason}>
                <figcaption>{score.reasonLabel}</figcaption>
                <blockquote>{score.reason}</blockquote>
              </figure>
            ) : null}
            <ul className={s.criteria}>
              {criteria.map((criterion, index) => (
                <li key={criterion.name}>
                  <span className={s.criterionRow}>
                    <span>{criterion.name}</span>
                    <b>{percent.format(criterion.weight / 100)}</b>
                  </span>
                  <span className={s.bar} aria-hidden="true">
                    <motion.i
                      initial={animate ? { scaleX: 0 } : false}
                      whileInView={{ scaleX: criterion.weight / topWeight }}
                      viewport={{ once: true, margin: "0px 0px -14% 0px" }}
                      transition={{ duration: 0.9, ease: EASE, delay: 0.25 + index * 0.06 }}
                      style={animate ? undefined : { transform: `scaleX(${criterion.weight / topWeight})` }}
                    />
                  </span>
                </li>
              ))}
            </ul>
            <p className={s.note}>{score.note}</p>
          </motion.article>
        </motion.div>
      </section>
    </MotionConfig>
  );
}
