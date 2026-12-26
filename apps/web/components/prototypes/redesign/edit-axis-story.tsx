"use client";

import {
  AlertCircle,
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronDown,
  CirclePlay,
  Clock3,
  FileText,
  Link2,
  LoaderCircle,
} from "lucide-react";
import {
  AnimatePresence,
  motion,
  useMotionValueEvent,
  useReducedMotion,
  useScroll,
  useTransform,
} from "motion/react";
import Image, { getImageProps } from "next/image";
import Link from "next/link";
import type { Route } from "next";
import * as React from "react";

import styles from "./edit-axis-story.module.css";
import { DeliverableBento } from "@/components/site/deliverable-bento";
import { PricingPlans } from "@/components/site/pricing-plans";
import { LIVE } from "@/content/launch";
import { getPages, GUIDES_ROUTE, LEGAL_ROUTE_KEYS, SEO_ROUTES, SITE_ROUTES, type SiteLocale } from "@/content/pages";
import { SITE } from "@/lib/site";
import { useLandingCopy } from "./landing-copy";

export type EditAxisMoment = {
  id: string;
  label: string;
  atSeconds: number;
  frame: string;
  quote: string;
  reason: string;
};

type ProductState = "analyzing" | "ready" | "empty" | "error";

// Text for campaigns, workflow steps and FAQ lives in
// content/landing.{fr,en}.json (`campaign.items`, `workflow.steps`,
// `faq.items`), in the same order as these entries.
const CAMPAIGNS = [
  { id: "launch", momentIndex: 1 },
  { id: "founder", momentIndex: 0 },
  { id: "authority", momentIndex: 2 },
] as const;

const WORKFLOW = [
  { id: "brief" },
  { id: "map" },
  { id: "anchor" },
  { id: "render" },
] as const;

function formatTime(seconds: number) {
  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;
  return `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}

function Wordmark() {
  return (
    <span className={styles.wordmark}>
      <span className={styles.wordmarkIcon} aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      ClipFactory
    </span>
  );
}

function Reveal({
  children,
  className,
  delay = 0,
}: {
  children: React.ReactNode;
  className?: string;
  delay?: number;
}) {
  const reduceMotion = useReducedMotion();

  return (
    <motion.div
      className={className}
      initial={
        reduceMotion
          ? false
          : { opacity: 0, transform: "translate3d(0,30px,0)" }
      }
      whileInView={{ opacity: 1, transform: "translate3d(0,0,0)" }}
      viewport={{ once: true, amount: 0.25 }}
      transition={{
        duration: reduceMotion ? 0 : 0.7,
        delay: reduceMotion ? 0 : delay,
        ease: [0.23, 1, 0.32, 1],
      }}
    >
      {children}
    </motion.div>
  );
}

/** The picture at the size of a track segment, on a sharp screen: the whole photograph weighs five times as much. */
const small = (src: string) => getImageProps({ src, alt: "", width: 320, height: 270 }).props.src;

function StoryAssembly({ moments }: { moments: readonly EditAxisMoment[] }) {
  const copy = useLandingCopy();
  const reduceMotion = useReducedMotion();
  const [activeIndex, setActiveIndex] = React.useState(1);
  const active = moments[activeIndex];

  return (
    <section
      id="story"
      className={styles.storySection}
      aria-labelledby="story-title"
    >
      <div className={styles.sectionIntro}>
        <Reveal className={styles.sectionTitle}>
          <p>{copy.story.eyebrow}</p>
          <h2 id="story-title">
            {copy.story.titleA}
            <br />
            {copy.story.titleB}
          </h2>
        </Reveal>
        <Reveal className={styles.sectionLead} delay={0.08}>
          <p>{copy.story.body}</p>
          <span>{copy.story.note}</span>
        </Reveal>
      </div>

      <Reveal className={styles.assemblyShell} delay={0.04}>
        <div className={styles.assemblyToolbar}>
          <div>
            <span className={styles.statusDot} />
            {copy.story.campaign}
          </div>
          <div className={styles.assemblyMeta}>
            <span>{copy.story.sourceMeta}</span>
            <span>{copy.story.locks}</span>
            <span>{copy.story.example}</span>
          </div>
        </div>

        <div className={styles.assemblyCanvas}>
          <div className={styles.sourceColumn}>
            <div className={styles.columnLabel}>
              <span>{copy.story.colSource}</span>
              <span>{copy.story.colRanked}</span>
            </div>
            <div className={styles.sourceStack}>
              {moments.map((moment, index) => (
                <motion.button
                  key={moment.id}
                  type="button"
                  className={styles.sourceMoment}
                  data-active={activeIndex === index ? "" : undefined}
                  aria-pressed={activeIndex === index}
                  initial={
                    reduceMotion
                      ? false
                      : { opacity: 0, transform: "translateY(18px)" }
                  }
                  whileInView={{ opacity: 1, transform: "translateY(0)" }}
                  viewport={{ once: true, amount: 0.45 }}
                  transition={{
                    duration: reduceMotion ? 0 : 0.55,
                    delay: reduceMotion ? 0 : 0.08 + index * 0.07,
                    ease: [0.23, 1, 0.32, 1],
                  }}
                  onClick={() => setActiveIndex(index)}
                >
                  {activeIndex === index ? (
                    <motion.span
                      className={styles.sourceActive}
                      layoutId="v6-source-active"
                      transition={{
                        type: "spring",
                        stiffness: 430,
                        damping: 38,
                        mass: 0.72,
                      }}
                    />
                  ) : null}
                  <span className={styles.sourceThumb}>
                    <Image src={moment.frame} alt="" fill sizes="96px" />
                  </span>
                  <span className={styles.sourceCopy}>
                    <small>{formatTime(moment.atSeconds)}</small>
                    <strong>{moment.label}</strong>
                    <span>{moment.quote}</span>
                  </span>
                  <span className={styles.sourcePlace}>{index + 1}</span>
                </motion.button>
              ))}
            </div>
          </div>

          <div className={styles.assemblyBridge} aria-hidden="true">
            <svg viewBox="0 0 210 420" preserveAspectRatio="none">
              <path d="M0 74 C84 74 78 210 210 210" />
              <path d="M0 210 C84 210 92 210 210 210" />
              <path d="M0 346 C84 346 78 210 210 210" />
            </svg>
            <motion.span
              key={active.id}
              initial={
                reduceMotion ? false : { opacity: 0, transform: "scale(0.92)" }
              }
              animate={{ opacity: 1, transform: "scale(1)" }}
              transition={{
                type: "spring",
                stiffness: 430,
                damping: 34,
              }}
            >
              <Check />
            </motion.span>
          </div>

          <div className={styles.outputColumn}>
            <div className={styles.columnLabel}>
              <span>{copy.story.colEdit}</span>
              <span>00:42</span>
            </div>
            <div className={styles.outputComposition}>
              <div className={styles.outputPhone}>
                <AnimatePresence initial={false} mode="popLayout">
                  <motion.div
                    key={active.id}
                    className={styles.outputImage}
                    initial={
                      reduceMotion
                        ? { opacity: 0 }
                        : {
                            opacity: 0,
                            transform: "scale(1.025) translate3d(0,8px,0)",
                          }
                    }
                    animate={{
                      opacity: 1,
                      transform: "scale(1) translate3d(0,0,0)",
                    }}
                    exit={{ opacity: 0 }}
                    transition={{
                      duration: reduceMotion ? 0.12 : 0.34,
                      ease: [0.23, 1, 0.32, 1],
                    }}
                  >
                    <Image
                      src={active.frame}
                      alt={copy.story.cropAlt}
                      fill
                      sizes="(max-width: 720px) 62vw, 290px"
                    />
                  </motion.div>
                </AnimatePresence>
                <div className={styles.outputShade} />
                <div className={styles.outputTopline}>
                  <span>9:16</span>
                  <span>{formatTime(active.atSeconds)}</span>
                </div>
                <AnimatePresence initial={false} mode="wait">
                  <motion.div
                    key={`${active.id}-caption`}
                    className={styles.outputCaption}
                    initial={{
                      opacity: 0,
                      transform: `translateY(${reduceMotion ? 0 : 8}px)`,
                    }}
                    animate={{ opacity: 1, transform: "translateY(0)" }}
                    exit={{
                      opacity: 0,
                      transform: `translateY(${reduceMotion ? 0 : -5}px)`,
                    }}
                    transition={{ duration: reduceMotion ? 0.1 : 0.2 }}
                  >
                    <strong>{active.quote}</strong>
                    <span>
                      <Check /> {copy.story.located}
                    </span>
                  </motion.div>
                </AnimatePresence>
              </div>

              <AnimatePresence initial={false} mode="wait">
                <motion.div
                  key={`${active.id}-reason`}
                  className={styles.decisionNote}
                  initial={
                    reduceMotion
                      ? { opacity: 0, transform: "translateX(0)" }
                      : {
                          opacity: 0,
                          transform: "translateX(10px)",
                          filter: "blur(3px)",
                        }
                  }
                  animate={{
                    opacity: 1,
                    transform: "translateX(0)",
                    filter: "blur(0px)",
                  }}
                  exit={{
                    opacity: 0,
                    transform: `translateX(${reduceMotion ? 0 : -6}px)`,
                    filter: "blur(3px)",
                  }}
                  transition={{ duration: reduceMotion ? 0.1 : 0.24 }}
                >
                  <span>{String(activeIndex + 1).padStart(2, "0")} / 03</span>
                  <small>{copy.story.why}</small>
                  <strong>{active.label}</strong>
                  <p>{active.reason}</p>
                </motion.div>
              </AnimatePresence>
            </div>
          </div>
        </div>

        <div id="assembly-track" className={styles.assemblyTrack}>
          <div className={styles.trackLabel}>
            <span>{copy.story.assembly}</span>
            <span>{copy.story.assemblyNote}</span>
          </div>
          <div className={styles.trackSegments}>
            {moments.map((moment, index) => (
              <button
                key={moment.id}
                type="button"
                data-active={activeIndex === index ? "" : undefined}
                onClick={() => setActiveIndex(index)}
              >
                <span
                  style={{
                    backgroundImage: `url("${small(moment.frame)}")`,
                  }}
                />
                <small>{moment.label}</small>
              </button>
            ))}
            <div
              className={styles.trackPlayhead}
              aria-hidden="true"
              style={{
                transform: `translate3d(${16 + activeIndex * 34}%, 0, 0)`,
              }}
            >
              <span />
            </div>
          </div>
        </div>
      </Reveal>
    </section>
  );
}

function CampaignSection({ moments }: { moments: readonly EditAxisMoment[] }) {
  const copy = useLandingCopy();
  const reduceMotion = useReducedMotion();
  const [campaignIndex, setCampaignIndex] = React.useState(0);
  const campaign = CAMPAIGNS[campaignIndex];
  const campaignText = copy.campaign.items[campaignIndex];
  const moment = moments[campaign.momentIndex];

  return (
    <section
      id="campaign-v6"
      className={styles.campaignSection}
      aria-labelledby="campaign-title"
    >
      <div className={styles.campaignHeading}>
        <Reveal>
          <p>{copy.campaign.eyebrow}</p>
          <h2 id="campaign-title">
            {copy.campaign.titleA}
            <br />
            {copy.campaign.titleB}
          </h2>
        </Reveal>
        <Reveal delay={0.07}>
          <p>{copy.campaign.body}</p>
        </Reveal>
      </div>

      <Reveal className={styles.campaignInstrument}>
        <div className={styles.campaignRail}>
          <span>{copy.campaign.choose}</span>
          {CAMPAIGNS.map((item, index) => (
            <button
              key={item.id}
              type="button"
              aria-pressed={campaignIndex === index}
              data-active={campaignIndex === index ? "" : undefined}
              onClick={() => setCampaignIndex(index)}
            >
              {campaignIndex === index ? (
                <motion.i
                  layoutId="v6-campaign-active"
                  transition={{
                    type: "spring",
                    stiffness: 420,
                    damping: 38,
                  }}
                />
              ) : null}
              <span>{String(index + 1).padStart(2, "0")}</span>
              <strong>{copy.campaign.items[index].name}</strong>
              <small>{copy.campaign.items[index].role}</small>
              <ArrowRight />
            </button>
          ))}
        </div>

        <div className={styles.briefSheet}>
          <div className={styles.briefHeader}>
            <span>{copy.campaign.briefTitle}</span>
            <span>{copy.campaign.live}</span>
          </div>
          <AnimatePresence initial={false} mode="wait">
            <motion.div
              key={campaign.id}
              className={styles.briefFields}
              initial={{
                opacity: 0,
                transform: `translateY(${reduceMotion ? 0 : 9}px)`,
              }}
              animate={{ opacity: 1, transform: "translateY(0)" }}
              exit={{
                opacity: 0,
                transform: `translateY(${reduceMotion ? 0 : -6}px)`,
              }}
              transition={{ duration: reduceMotion ? 0.1 : 0.22 }}
            >
              {[
                [copy.campaign.fields.audience, campaignText.audience],
                [copy.campaign.fields.goal, campaignText.goal],
                [copy.campaign.fields.tone, campaignText.tone],
                [copy.campaign.fields.avoid, campaignText.avoid],
                [copy.campaign.fields.hook, campaignText.hook],
              ].map(([label, value]) => (
                <div key={label}>
                  <span>{label}</span>
                  <strong>{value}</strong>
                </div>
              ))}
            </motion.div>
          </AnimatePresence>
          <div className={styles.briefFooter}>
            <Check /> {copy.campaign.ranking}
          </div>
        </div>

        <div className={styles.rankedOutput}>
          <div className={styles.rankedHeader}>
            <span>{copy.campaign.topRole}</span>
            <span>{copy.campaign.example}</span>
          </div>
          <div className={styles.rankedMedia}>
            <AnimatePresence initial={false} mode="popLayout">
              <motion.div
                key={campaign.id}
                initial={{
                  opacity: 0,
                  transform: `scale(${reduceMotion ? 1 : 1.035})`,
                }}
                animate={{ opacity: 1, transform: "scale(1)" }}
                exit={{ opacity: 0 }}
                transition={{ duration: reduceMotion ? 0.1 : 0.3 }}
              >
                <Image
                  src={moment.frame}
                  alt={copy.campaign.frameAlt}
                  fill
                  sizes="(max-width: 900px) 80vw, 320px"
                />
              </motion.div>
            </AnimatePresence>
            <div className={styles.rankedShade} />
            <AnimatePresence initial={false} mode="wait">
              <motion.div
                key={`${campaign.id}-copy`}
                className={styles.rankedCopy}
                initial={{
                  opacity: 0,
                  transform: `translateY(${reduceMotion ? 0 : 10}px)`,
                }}
                animate={{ opacity: 1, transform: "translateY(0)" }}
                exit={{
                  opacity: 0,
                  transform: `translateY(${reduceMotion ? 0 : -5}px)`,
                }}
                transition={{ duration: reduceMotion ? 0.1 : 0.22 }}
              >
                <small>{formatTime(moment.atSeconds)}</small>
                <strong>{moment.label}</strong>
                <p>{moment.quote}</p>
              </motion.div>
            </AnimatePresence>
          </div>
          <div className={styles.rankedReason}>
            <span>{copy.campaign.fit}</span>
            <p>
              {campaignText.role}. {copy.campaign.fitNote}
            </p>
          </div>
        </div>
      </Reveal>
    </section>
  );
}

function WorkflowVisual({
  index,
  moments,
}: {
  index: number;
  moments: readonly EditAxisMoment[];
}) {
  const copy = useLandingCopy();
  const visual = copy.workflow.visual;
  const activeMoment = moments[Math.min(index, moments.length - 1)];

  if (index === 0) {
    return (
      <div className={styles.visualBrief}>
        <div>
          <span>{visual.audience}</span>
          <strong>{visual.audienceValue}</strong>
        </div>
        <div>
          <span>{visual.goal}</span>
          <strong>{visual.goalValue}</strong>
        </div>
        <div>
          <span>{visual.tone}</span>
          <strong>{visual.toneValue}</strong>
        </div>
        <div className={styles.visualPrompt}>
          {visual.instruction}
          <span>{visual.briefReady}</span>
        </div>
      </div>
    );
  }

  if (index === 1) {
    return (
      <div className={styles.visualMap}>
        <div className={styles.mapFilmstrip}>
          {moments.map((moment, momentIndex) => (
            <span key={moment.id}>
              <Image src={moment.frame} alt="" fill sizes="150px" />
              <i>{String(momentIndex + 1).padStart(2, "0")}</i>
            </span>
          ))}
        </div>
        <div className={styles.mapTimeline}>
          <span />
          {moments.map((moment) => (
            <i
              key={moment.id}
              style={{ left: `${(moment.atSeconds / (18 * 60 + 42)) * 100}%` }}
            />
          ))}
        </div>
        <div className={styles.mapLegend}>
          <span>00:00</span>
          <strong>{visual.roles}</strong>
          <span>18:42</span>
        </div>
      </div>
    );
  }

  if (index === 2) {
    return (
      <div className={styles.visualTranscript}>
        <div className={styles.transcriptHeader}>
          <FileText />
          <span>{visual.transcript}</span>
          <small>09:31.840</small>
        </div>
        <p>
          {visual.sentenceBefore} <mark>{visual.sentenceMarkA}</mark>
          <mark> {visual.sentenceMarkB}</mark> {visual.sentenceAfter}
        </p>
        <div className={styles.wordTimes}>
          {visual.words.map((word) => (
            <span key={word}>{word}</span>
          ))}
        </div>
        <div className={styles.anchorResult}>
          <Check /> {visual.located}
        </div>
      </div>
    );
  }

  return (
    <div className={styles.visualRender}>
      <div className={styles.renderPhone}>
        <Image
          src={activeMoment.frame}
          alt={visual.renderAlt}
          fill
          sizes="230px"
        />
        <div className={styles.renderShade} />
        <strong>{activeMoment.quote}</strong>
      </div>
      <div className={styles.renderDetails}>
        <span>{visual.ready}</span>
        <strong>{visual.filename}</strong>
        <div>
          <span>1080 × 1920</span>
          <span>{visual.captions}</span>
          <span>{visual.noWatermark}</span>
        </div>
        <button type="button">
          {visual.download} <ArrowUpRight />
        </button>
      </div>
    </div>
  );
}

function WorkflowItem({
  index,
  setActiveIndex,
}: {
  index: number;
  setActiveIndex: React.Dispatch<React.SetStateAction<number>>;
}) {
  const step = useLandingCopy().workflow.steps[index];
  const ref = React.useRef<HTMLElement>(null);
  const reduceMotion = useReducedMotion();
  const { scrollYProgress } = useScroll({
    target: ref,
    offset: ["start 78%", "end 30%"],
  });
  const y = useTransform(scrollYProgress, [0, 1], [24, -18]);

  useMotionValueEvent(scrollYProgress, "change", (progress) => {
    if (progress > 0.28 && progress < 0.82) {
      setActiveIndex((current) => (current === index ? current : index));
    }
  });

  return (
    <motion.article
      ref={ref}
      className={styles.workflowItem}
      style={
        reduceMotion
          ? undefined
          : {
              y,
            }
      }
      data-workflow-index={index}
    >
      <span>{String(index + 1).padStart(2, "0")}</span>
      <div>
        <small>{step.eyebrow}</small>
        <h3>{step.title}</h3>
        <p>{step.body}</p>
      </div>
    </motion.article>
  );
}

function WorkflowSection({ moments }: { moments: readonly EditAxisMoment[] }) {
  const copy = useLandingCopy();
  const reduceMotion = useReducedMotion();
  const [activeIndex, setActiveIndex] = React.useState(0);

  return (
    <section
      id="workflow"
      className={styles.workflowSection}
      aria-labelledby="workflow-title"
    >
      <div className={styles.workflowHeading}>
        <p>{copy.workflow.eyebrow}</p>
        <h2 id="workflow-title">{copy.workflow.title}</h2>
        <p>{copy.workflow.body}</p>
      </div>

      <div className={styles.workflowDesktop}>
        <div className={styles.workflowSticky}>
          <div className={styles.workflowChrome}>
            <div>
              <span className={styles.statusDot} />
              {copy.workflow.file}
            </div>
            <span>{copy.workflow.steps[activeIndex].eyebrow}</span>
          </div>
          <AnimatePresence initial={false} mode="wait">
            <motion.div
              key={WORKFLOW[activeIndex].id}
              className={styles.workflowViewport}
              initial={
                reduceMotion
                  ? { opacity: 0, transform: "translateY(0)" }
                  : {
                      opacity: 0,
                      transform: "translateY(16px)",
                      filter: "blur(4px)",
                    }
              }
              animate={{
                opacity: 1,
                transform: "translateY(0)",
                filter: "blur(0px)",
              }}
              exit={
                reduceMotion
                  ? { opacity: 0, transform: "translateY(0)" }
                  : {
                      opacity: 0,
                      transform: "translateY(-10px)",
                      filter: "blur(4px)",
                    }
              }
              transition={{
                duration: reduceMotion ? 0.1 : 0.34,
                ease: [0.23, 1, 0.32, 1],
              }}
            >
              <WorkflowVisual index={activeIndex} moments={moments} />
            </motion.div>
          </AnimatePresence>
          <div className={styles.workflowProgress}>
            {WORKFLOW.map((item, index) => (
              <span
                key={item.id}
                aria-hidden="true"
                data-active={activeIndex === index ? "" : undefined}
              />
            ))}
          </div>
        </div>

        <div className={styles.workflowCopy}>
          {WORKFLOW.map((item, index) => (
            <WorkflowItem
              key={item.id}
              index={index}
              setActiveIndex={setActiveIndex}
            />
          ))}
        </div>
      </div>

      <div className={styles.workflowMobile}>
        {WORKFLOW.map((item, index) => (
          <article key={item.id}>
            <span>{String(index + 1).padStart(2, "0")}</span>
            <small>{copy.workflow.steps[index].eyebrow}</small>
            <h3>{copy.workflow.steps[index].title}</h3>
            <p>{copy.workflow.steps[index].body}</p>
            <div className={styles.mobileWorkflowVisual}>
              <WorkflowVisual index={index} moments={moments} />
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

function StateContent({
  state,
  resultHref,
  briefHref,
  sourceHref,
}: {
  state: ProductState;
  resultHref: Route;
  briefHref: Route;
  sourceHref: Route;
}) {
  const copy = useLandingCopy().states;

  if (state === "analyzing") {
    return (
      <div className={styles.stateContent} data-state="analyzing">
        <LoaderCircle />
        <div>
          <small>{copy.analyzing.eyebrow}</small>
          <strong>{copy.analyzing.title}</strong>
          <p>{copy.analyzing.body}</p>
        </div>
        <div
          className={styles.stateProgress}
          aria-label={copy.analyzing.progress}
        >
          <motion.span
            initial={{ scaleX: 0 }}
            animate={{ scaleX: 0.62 }}
            transition={{ duration: 0.5, ease: [0.23, 1, 0.32, 1] }}
          />
        </div>
      </div>
    );
  }

  if (state === "empty") {
    return (
      <div className={styles.stateContent} data-state="empty">
        <CirclePlay />
        <div>
          <small>{copy.empty.eyebrow}</small>
          <strong>{copy.empty.title}</strong>
          <p>{copy.empty.body}</p>
        </div>
        <Link href={briefHref}>{copy.empty.action}</Link>
      </div>
    );
  }

  if (state === "error") {
    return (
      <div className={styles.stateContent} data-state="error">
        <AlertCircle />
        <div>
          <small>{copy.error.eyebrow}</small>
          <strong>{copy.error.title}</strong>
          <p>{copy.error.body}</p>
        </div>
        <div className={styles.stateButtons}>
          <Link href={sourceHref}>
            <Link2 /> {copy.error.action}
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className={styles.stateContent} data-state="ready">
      <Check />
      <div>
        <small>{copy.ready.eyebrow}</small>
        <strong>{copy.ready.title}</strong>
        <p>{copy.ready.body}</p>
      </div>
      <Link href={resultHref}>
        {copy.ready.action} <ArrowUpRight />
      </Link>
    </div>
  );
}

function ReliabilitySection({
  resultHref,
  briefHref,
  sourceHref,
}: {
  resultHref: Route;
  briefHref: Route;
  sourceHref: Route;
}) {
  const copy = useLandingCopy().states;
  const reduceMotion = useReducedMotion();
  const [state, setState] = React.useState<ProductState>("ready");

  return (
    <section
      id="reliability"
      className={styles.reliabilitySection}
      aria-labelledby="strict-title"
    >
      <div className={styles.strictStatement}>
        <Reveal>
          <p>{copy.eyebrow}</p>
          <h2 id="strict-title">{copy.title}</h2>
        </Reveal>
        <Reveal delay={0.08}>
          <p>{copy.body}</p>
        </Reveal>
      </div>

      <Reveal className={styles.stateConsole}>
        <div
          className={styles.stateRail}
          role="group"
          aria-label={copy.tabsAria}
        >
          {(
            [
              ["analyzing", copy.tabs.analyzing],
              ["ready", copy.tabs.ready],
              ["empty", copy.tabs.empty],
              ["error", copy.tabs.error],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              aria-pressed={state === value}
              data-active={state === value ? "" : undefined}
              onClick={() => setState(value)}
            >
              {state === value ? (
                <motion.i
                  layoutId="v6-state-active"
                  transition={{
                    type: "spring",
                    stiffness: 430,
                    damping: 40,
                  }}
                />
              ) : null}
              <span />
              {label}
            </button>
          ))}
        </div>
        <div className={styles.stateViewport} aria-live="polite">
          <AnimatePresence initial={false} mode="wait">
            <motion.div
              key={state}
              initial={{
                opacity: 0,
                transform: `translateY(${reduceMotion ? 0 : 8}px)`,
              }}
              animate={{ opacity: 1, transform: "translateY(0)" }}
              exit={{
                opacity: 0,
                transform: `translateY(${reduceMotion ? 0 : -6}px)`,
              }}
              transition={{ duration: reduceMotion ? 0.1 : 0.2 }}
            >
              <StateContent
                state={state}
                resultHref={resultHref}
                briefHref={briefHref}
                sourceHref={sourceHref}
              />
            </motion.div>
          </AnimatePresence>
        </div>
        <div className={styles.consoleFooter}>
          <span>{copy.footLabel}</span>
          <span>{copy.footNote}</span>
        </div>
      </Reveal>
    </section>
  );
}


function FaqSection() {
  const copy = useLandingCopy().faq;
  const [openIndex, setOpenIndex] = React.useState<number | null>(0);

  return (
    <section
      id="faq-v6"
      className={styles.faqSection}
      aria-labelledby="faq-title-v6"
    >
      <div className={styles.faqHeading}>
        <p>{copy.eyebrow}</p>
        <h2 id="faq-title-v6">{copy.title}</h2>
      </div>
      <div className={styles.faqList}>
        {copy.items.map((item, index) => (
          <details
            key={item.q}
            name="clipfactory-faq"
            open={openIndex === index}
            onToggle={(event) => {
              const isOpen = event.currentTarget.open;
              setOpenIndex((current) =>
                isOpen ? index : current === index ? null : current,
              );
            }}
          >
            <summary>
              <span>{String(index + 1).padStart(2, "0")}</span>
              <strong>{item.q}</strong>
              <ChevronDown />
            </summary>
            <p>{item.a}</p>
          </details>
        ))}
      </div>
    </section>
  );
}

function ClosingSection({
  startHref,
  signInHref,
  homeHref,
}: {
  startHref: Route;
  signInHref: Route;
  homeHref: Route;
}) {
  const copy = useLandingCopy();
  const locale = copy.locale as SiteLocale;
  const pages = getPages(locale);

  return (
    <>
      <section
        id="closing-v6"
        className={styles.closingSection}
        aria-labelledby="closing-title-v6"
      >
        <div className={styles.closingTexture} aria-hidden="true" />
        <div className={styles.closingCopy}>
          <span>{copy.closing.eyebrow}</span>
          <h2 id="closing-title-v6">{copy.closing.title}</h2>
        </div>
        <div className={styles.closingAction}>
          <p>
            <strong>{copy.closing.price}</strong>
            <span>{copy.closing.perMonth}</span>
          </p>
          <Link href={startHref}>
            {copy.closing.cta} <ArrowUpRight />
          </Link>
          <small>{copy.closing.note}</small>
        </div>
      </section>

      <footer className={styles.footer} aria-label={copy.footer.aria}>
        <Link href={homeHref} aria-label={copy.nav.home}>
          <Wordmark />
        </Link>
        <div className={styles.footerNav}>
          <div>
            <span>{copy.footer.product}</span>
            <Link href={SITE_ROUTES.how[locale] as Route}>{pages.nav.how}</Link>
            <Link href={SITE_ROUTES.who[locale] as Route}>{pages.nav.who}</Link>
            <Link href={SITE_ROUTES.pricing[locale] as Route}>{pages.nav.pricing}</Link>
            <Link href={SITE_ROUTES.compare[locale] as Route}>{pages.nav.compare}</Link>
          </div>
          <div>
            <span>{copy.footer.support}</span>
            <Link href={SITE_ROUTES.faq[locale] as Route}>{pages.nav.faq}</Link>
            <Link href={SITE_ROUTES.about[locale] as Route}>{pages.nav.about}</Link>
            <Link href={GUIDES_ROUTE[locale] as Route}>{copy.footer.guides}</Link>
            {locale === "fr" ? (
              <>
                <Link href={SEO_ROUTES.clippingIa as Route}>{copy.footer.clippingIa}</Link>
                <Link href={SEO_ROUTES.clippingTools as Route}>{copy.footer.clippingTools}</Link>
                {LIVE.opusclipPage ? <Link href={SEO_ROUTES.opusclip as Route}>{copy.footer.opusclip}</Link> : null}
              </>
            ) : null}
            <Link href={signInHref}>{copy.nav.signIn}</Link>
            <a href={`mailto:${SITE.contactEmail}`}>{copy.footer.contact}</a>
          </div>
          <div>
            <span>{copy.footer.legal}</span>
            {LEGAL_ROUTE_KEYS.map((key) => (
              <Link key={key} href={SITE_ROUTES[key][locale] as Route}>
                {copy.footer[key]}
              </Link>
            ))}
          </div>
        </div>
        <div className={styles.footerNote}>
          <Clock3 />
          <span>{copy.footer.tagline}</span>
          <small>© {new Date().getFullYear()} ClipFactory</small>
          <small>{copy.footer.photos}</small>
        </div>
      </footer>
    </>
  );
}

export function EditAxisStory({
  moments,
  startHref,
  signInHref,
  homeHref = "/" as Route,
}: {
  moments: readonly EditAxisMoment[];
  startHref: Route;
  signInHref: Route;
  homeHref?: Route;
}) {
  const briefHref = (
    startHref.toString().startsWith("/preview/")
      ? "/preview/journey?screen=brief"
      : startHref
  ) as Route;
  const sourceHref = (
    startHref.toString().startsWith("/preview/")
      ? "/preview/journey?screen=source"
      : "/login?next=/app"
  ) as Route;
  const resultHref = (
    startHref.toString().startsWith("/preview/")
      ? "/preview/journey?screen=result"
      : "/login?next=/app"
  ) as Route;

  const copy = useLandingCopy();

  return (
    <div className={styles.rest}>
      <StoryAssembly moments={moments} />
      <DeliverableBento
        copy={copy.deliverable}
        locale={copy.locale as SiteLocale}
        frameAlt={copy.hero.sourceAlt}
      />
      <CampaignSection moments={moments} />
      <WorkflowSection moments={moments} />
      <ReliabilitySection
        resultHref={resultHref}
        briefHref={briefHref}
        sourceHref={sourceHref}
      />
      <PricingPlans
        copy={copy.pricing}
        startHref={startHref}
        trialEnabled={SITE.trialEnabled}
        notIncluded={copy.pricing.notIncluded}
        contactEmail={SITE.contactEmail}
      />
      <FaqSection />
      <ClosingSection
        startHref={startHref}
        signInHref={signInHref}
        homeHref={homeHref}
      />
    </div>
  );
}
