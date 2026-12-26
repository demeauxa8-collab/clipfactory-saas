"use client";

// Pricing plans. Mechanics adapted from Originkit's "Nightreel Pricing" section
// (plan cards with an annotation, a struck "not included" row and a meter that
// fills on screen). The neon glow, pixel fields, custom fonts and the yearly
// toggle of the original are dropped: ClipFactory has no yearly billing, and
// this page follows the project's own light "paper" section and SF type. The
// meter is one frame per clip, drawn from content/plans.ts.

import { motion, useReducedMotion } from "motion/react";
import Link from "next/link";
import type { Route } from "next";
import { useState } from "react";

import story from "@/components/prototypes/redesign/edit-axis-story.module.css";
import type landing from "@/content/landing.fr.json";
import { PLANS } from "@/content/plans";

import { ClipFrames } from "./clip-frames";
import s from "./pricing-plans.module.css";

type PricingCopy = (typeof landing)["pricing"];
type Plan = PricingCopy["plans"][number];

/** A row of frames is a month of Starter; every card shows as many frames as the largest plan has clips. */
const FRAMES = { columns: PLANS.starter.clips, total: PLANS.pro.clips };
const CLIPS: Record<string, number> = { trial: PLANS.trial.clips, starter: PLANS.starter.clips, pro: PLANS.pro.clips };

function Mark({ included }: { included: boolean }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className={s.mark}>
      {included ? <path d="M3.5 8.5l3 3 6-7" /> : <path d="M5 5l6 6M11 5l-6 6" />}
    </svg>
  );
}

function PlanCard({
  plan,
  index,
  notIncluded,
  startHref,
  contactHref,
  animate,
}: {
  plan: Plan;
  index: number;
  notIncluded: string;
  startHref: Route;
  contactHref: string;
  animate: boolean;
}) {
  const [seen, setSeen] = useState(!animate);
  const featured = plan.id === "starter";
  const closed = plan.id === "pro" && !PLANS.pro.open;
  const custom = plan.id === "agency";
  // Numbered from its place on screen, so the row always starts at 01.
  const code = `${String(index + 1).padStart(2, "0")} / ${plan.name.toUpperCase()}`;
  return (
    <motion.article
      id={`${plan.id}-plan`}
      className={`${s.card} ${featured ? s.featured : ""}`}
      initial={animate ? { opacity: 0, y: 20 } : false}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "0px 0px -12% 0px" }}
      transition={{ type: "spring", bounce: 0, duration: 0.7, delay: index * 0.08 }}
    >
      <p className={s.code}>{code}</p>
      <header className={s.top}>
        <div className={s.names}>
          <h3 className={s.name}>{plan.name}</h3>
          {plan.badge && !custom ? <span className={s.badge}>{plan.badge}</span> : null}
        </div>
        <p className={`${s.price} ${custom ? s.priceText : ""}`}>
          {plan.price}
          {plan.period ? <small>{plan.period}</small> : null}
        </p>
        <p className={s.summary}>{plan.summary}</p>
        {closed ? (
          <span className={`${s.cta} ${s.ctaClosed}`}>{plan.cta}</span>
        ) : custom ? (
          <a href={contactHref} className={`${s.cta} ${s.ctaOutline}`}>
            {plan.cta}
            <span aria-hidden="true">→</span>
          </a>
        ) : (
          <Link href={startHref} className={`${s.cta} ${featured ? s.ctaPrimary : s.ctaOutline}`}>
            {plan.cta}
            <span aria-hidden="true">→</span>
          </Link>
        )}
      </header>

      <ul className={s.list}>
        {plan.features.map((feature) => (
          <li key={feature}>
            <Mark included />
            {feature}
          </li>
        ))}
        {plan.missing.map((feature) => (
          <li key={feature} className={s.missing}>
            <Mark included={false} />
            <span>{feature}</span>
            <span className={s.srOnly}> ({notIncluded})</span>
          </li>
        ))}
      </ul>

      <motion.div
        className={s.meter}
        data-waiting={seen ? undefined : ""}
        onViewportEnter={() => setSeen(true)}
        viewport={{ once: true, amount: 0.6 }}
      >
        <p className={s.meterRow}>
          <span>{plan.meterLabel}</span>
          <b>{plan.meter}</b>
        </p>
        <ClipFrames lit={CLIPS[plan.id] ?? 0} {...FRAMES} open={custom} />
      </motion.div>
    </motion.article>
  );
}

export function PricingPlans({
  copy,
  startHref,
  trialEnabled,
  notIncluded,
  contactEmail,
  headingLevel = "h2",
}: {
  copy: PricingCopy;
  startHref: Route;
  trialEnabled: boolean;
  notIncluded: string;
  /** Address the agency plan writes to. */
  contactEmail: string;
  headingLevel?: "h1" | "h2";
}) {
  const reduceMotion = useReducedMotion();
  const Heading = headingLevel;
  // The free trial only appears once the product really grants it.
  const plans = copy.plans.filter((plan) => trialEnabled || plan.id !== "trial");
  const contactHref = `mailto:${contactEmail}?subject=${encodeURIComponent(copy.agencySubject)}`;
  return (
    <section id="pricing" className={`${story.pricingSection} ${s.section}`} aria-labelledby="pricing-title">
      <div className={story.pricingIntro}>
        <div>
          <p>{copy.eyebrow}</p>
          <Heading id="pricing-title" className={s.heading}>
            {copy.titleA}
            <br />
            {copy.titleB}
          </Heading>
        </div>
        <div>
          <p>{copy.body}</p>
        </div>
      </div>

      <div className={s.cards} data-count={plans.length}>
        {plans.map((plan, index) => (
          <PlanCard
            key={plan.id}
            plan={plan}
            index={index}
            notIncluded={notIncluded}
            startHref={startHref}
            contactHref={contactHref}
            animate={!reduceMotion}
          />
        ))}
      </div>
      <p className={s.rule}>{copy.rule}</p>
    </section>
  );
}
