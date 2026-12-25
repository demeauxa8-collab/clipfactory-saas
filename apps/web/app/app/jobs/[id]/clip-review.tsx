"use client";

import { Film, Quote } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useI18n } from "@/lib/i18n/client";
import type { Locale } from "@/lib/i18n/config";
import { formatSeconds } from "@/lib/i18n/format";
import type { MessageKey, Translator } from "@/lib/i18n/translate";
import { ClipActions, type ClipFeedback } from "./clip-actions";
import { RenderedClipPlayer } from "./rendered-clip-player";
import styles from "./clip-review.module.css";

export type ClipSegment = {
  role: "setup" | "transition" | "payoff" | "single";
  start: number;
  end: number;
  transcript_excerpt?: string;
};

export type ClipReviewData = {
  id: string;
  idx: number;
  title: string | null;
  hook_text: string | null;
  rationale: string | null;
  visual_summary: string | null;
  transcript_excerpt: string | null;
  start_seconds: number;
  end_seconds: number;
  duration_seconds: number;
  rendered_duration_seconds: number | null;
  segments: ClipSegment[] | null;
  score_total: number | null;
  score_breakdown: Record<string, number> | null;
};

export function ClipReview({
  clips,
  downloadsLocked = false,
  feedbackByClip = {},
  paywallPlan = null,
}: {
  clips: ClipReviewData[];
  downloadsLocked?: boolean;
  feedbackByClip?: Record<string, ClipFeedback>;
  paywallPlan?: PaywallPlan | null;
}) {
  const { locale, t } = useI18n();
  return (
    <Tabs defaultValue={clips[0]?.id} className={styles.review}>
      <TabsList className={styles.browser} aria-label={t("clip.listLabel")}>
        {clips.map((clip) => (
          <TabsTrigger key={clip.id} value={clip.id} className={styles.clipTab}>
            <span className={styles.tabIndex}>
              {String(clip.idx + 1).padStart(2, "0")}
            </span>
            <span className={styles.tabCopy}>
              <strong>{clipTitle(clip, t)}</strong>
              <small>
                {formatSeconds(
                  clip.rendered_duration_seconds ?? clip.duration_seconds,
                  locale,
                )}
              </small>
            </span>
            <span className={styles.tabScore}>{clip.score_total ?? "—"}</span>
          </TabsTrigger>
        ))}
      </TabsList>

      <div className={styles.stage}>
        {clips.map((clip) => (
          <TabsContent key={clip.id} value={clip.id} className={styles.content}>
            <ClipStage
              clip={clip}
              t={t}
              locale={locale}
              downloadsLocked={downloadsLocked}
              feedback={feedbackByClip[clip.id] ?? null}
              paywallPlan={paywallPlan}
            />
          </TabsContent>
        ))}
      </div>
    </Tabs>
  );
}

function clipTitle(clip: ClipReviewData, t: Translator) {
  return clip.title || t("clip.fallbackTitle", { index: clip.idx + 1 });
}

function ClipStage({
  clip,
  t,
  locale,
  downloadsLocked,
  feedback,
  paywallPlan,
}: {
  clip: ClipReviewData;
  t: Translator;
  locale: Locale;
  downloadsLocked: boolean;
  feedback: ClipFeedback | null;
  paywallPlan: PaywallPlan | null;
}) {
  const segments = clip.segments?.length
    ? clip.segments
    : [
        {
          role: "single" as const,
          start: clip.start_seconds,
          end: clip.end_seconds,
          transcript_excerpt: clip.transcript_excerpt ?? undefined,
        },
      ];
  const breakdown = Object.entries(clip.score_breakdown ?? {});
  const duration = clip.rendered_duration_seconds ?? clip.duration_seconds;

  return (
    <div className={styles.stageGrid}>
      <section
        className={styles.viewerColumn}
        aria-label={t("clip.viewerLabel", { title: clipTitle(clip, t) })}
      >
        <div className={styles.viewerShell}>
          <RenderedClipPlayer
            // A payment changes the file behind the preview: load the clean one.
            key={downloadsLocked ? "marked" : "clean"}
            clipId={clip.id}
            title={clipTitle(clip, t)}
            watchOnly={downloadsLocked}
          />
        </div>
      </section>

      <aside className={styles.inspector}>
        <div className={styles.inspectorHead}>
          <div>
            <p>{t("clip.why")}</p>
            <h3>{clipTitle(clip, t)}</h3>
          </div>
          <div className={styles.totalScore}>
            <span>{t("clip.score")}</span>
            <strong>{clip.score_total ?? "—"}</strong>
          </div>
        </div>

        <p className={styles.rationale}>
          {clip.rationale || t("clip.rationaleFallback")}
        </p>
        {clip.hook_text ? (
          <div className={styles.visualProof}>
            <Quote aria-hidden="true" />
            <div>
              <span>{t("clip.hook")}</span>
              <p>{clip.hook_text}</p>
            </div>
          </div>
        ) : null}
        {clip.visual_summary ? (
          <div className={styles.visualProof}>
            <Film aria-hidden="true" />
            <div>
              <span>{t("clip.visual")}</span>
              <p>{clip.visual_summary}</p>
            </div>
          </div>
        ) : null}

        {breakdown.length ? (
          <dl className={styles.scores}>
            {breakdown.map(([key, value]) => {
              const normalized = Math.max(0, Math.min(1, Number(value) / 100));
              return (
                <div key={key}>
                  <div>
                    <dt>{scoreLabel(key, t)}</dt>
                    <dd>{value}</dd>
                  </div>
                  <span aria-hidden="true">
                    <i style={{ transform: `scaleX(${normalized})` }} />
                  </span>
                </div>
              );
            })}
          </dl>
        ) : null}

        <ClipActions
          clipId={clip.id}
          locked={downloadsLocked}
          initialFeedback={feedback}
          paywallPlan={paywallPlan}
        />
      </aside>

      <section
        className={styles.timeline}
        aria-label={t("clip.timelineLabel")}
      >
        <div className={styles.timelineHead}>
          <span>{t("clip.timelineTitle")}</span>
          <strong>{t("clip.delivered", { duration: formatSeconds(duration, locale) })}</strong>
        </div>
        <ol className={styles.timelineTrack}>
          {segments.map((segment, index) => (
            <li
              key={`${segment.start}-${segment.end}-${index}`}
              style={{ flexGrow: Math.max(1, segment.end - segment.start) }}
              data-role={segment.role}
            >
              <span>{t(ROLE_KEYS[segment.role] ?? "clip.roles.single")}</span>
              <strong>
                {formatTimestamp(segment.start)}–{formatTimestamp(segment.end)}
              </strong>
            </li>
          ))}
        </ol>
        <div className={styles.transcriptLine}>
          <span aria-hidden="true" />
          <p>
            {clip.transcript_excerpt ||
              segments
                .map((segment) => segment.transcript_excerpt)
                .filter(Boolean)
                .join(" ") ||
              t("clip.transcriptFallback")}
          </p>
        </div>
      </section>
    </div>
  );
}

function formatTimestamp(seconds: number) {
  const minutes = Math.floor(seconds / 60);
  const remainder = Math.floor(seconds % 60);
  return `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}

const ROLE_KEYS: Record<string, MessageKey> = {
  setup: "clip.roles.setup",
  transition: "clip.roles.transition",
  payoff: "clip.roles.payoff",
  single: "clip.roles.single",
};

const SCORE_KEYS: Record<string, MessageKey> = {
  hook: "clip.scores.hook",
  emotion: "clip.scores.emotion",
  visual: "clip.scores.visual",
  campaign_fit: "clip.scores.campaign_fit",
  editing_difficulty: "clip.scores.editing_difficulty",
  editing_continuity: "clip.scores.editing_continuity",
  payoff_strength: "clip.scores.payoff_strength",
  setup_clarity: "clip.scores.setup_clarity",
  visual_proof: "clip.scores.visual_proof",
  retention: "clip.scores.retention",
};

function scoreLabel(key: string, t: Translator) {
  const known = SCORE_KEYS[key];
  return known ? t(known) : key.replaceAll("_", " ");
}
