"use client";

import * as React from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useRouter } from "next/navigation";
import useSWR from "swr";
import { Check, CircleAlert, Radio } from "lucide-react";

import {
  ProductPanel,
  ProductStatus,
} from "@/components/product/product-primitives";
import { Button } from "@/components/ui/button";
import { ApiError, apiFetch } from "@/lib/api";
import { describeApiError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import type { MessageKey, Translator } from "@/lib/i18n/translate";
import { describeWait, type JobWaiting } from "@/lib/job-wait";

import styles from "./job-monitor.module.css";

const PHASES = [
  "queued",
  "downloading",
  "transcribing",
  "analyzing",
  "rendering",
  "completed",
] as const;

const PHASE_POSITIONS = [3, 22, 42, 62, 82, 97] as const;
const WAVEFORM = Array.from({ length: 84 }, (_, index) => {
  const voice = Math.abs(Math.sin(index * 0.71)) * 32;
  const cadence = Math.abs(Math.sin(index * 0.17 + 1.2)) * 26;
  const emphasis = index > 36 && index < 60 ? 16 : 0;
  return Math.round(12 + voice + cadence + emphasis);
});

type JobView = {
  job: {
    id: string;
    status: string;
    current_step: string | null;
    error_code: string | null;
    error_message: string | null;
  };
  clips: unknown[];
  waiting: JobWaiting | null;
};

const POLL_INTERVAL_MS = 5000;
// SWR's own retries back off to twenty minutes: long after we are back, the page would not know.
const RETRY_INTERVAL_MS = 10000;
const TIMELINE_TRANSITION = {
  type: "spring" as const,
  stiffness: 250,
  damping: 34,
  mass: 0.82,
};

export function JobMonitor({
  jobId,
  initialStatus,
  initialStep,
  initialReady,
  clipCount,
}: {
  jobId: string;
  initialStatus: string;
  initialStep: string | null;
  /** Clips the page already shows. */
  initialReady: number;
  clipCount: number;
}) {
  const router = useRouter();
  const { t } = useI18n();
  const reduceMotion = Boolean(useReducedMotion());
  const isTerminal = (status: string) =>
    ["completed", "failed", "canceled"].includes(status);
  const { data, error, isLoading, mutate } = useSWR<JobView>(
    isTerminal(initialStatus) ? null : `/jobs/${jobId}`,
    (path: string) => apiFetch<JobView>(path),
    {
      refreshInterval: (latest) =>
        isTerminal(latest?.job.status ?? initialStatus) ? 0 : POLL_INTERVAL_MS,
      revalidateOnFocus: false,
      onErrorRetry: (_error, _key, _config, revalidate, { retryCount }) => {
        window.setTimeout(() => void revalidate({ retryCount }), RETRY_INTERVAL_MS);
      },
    },
  );

  const status = data?.job.status ?? initialStatus;
  const step = data?.job.current_step ?? initialStep;
  const canceled = status === "canceled";
  const failed = status === "failed" || canceled;
  const queued = status === "queued";
  const ready = data?.clips.length ?? initialReady;
  const serverDown = error instanceof ApiError && error.status >= 500;
  const activeKey = failed ? phaseForStep(step) : status;
  const activeIndex = Math.max(
    0,
    PHASES.findIndex((phase) => phase === activeKey),
  );
  const activePhase = PHASES[activeIndex] ?? PHASES[0];
  const progress = status === "completed" ? 100 : PHASE_POSITIONS[activeIndex];
  const wasTerminal = React.useRef(isTerminal(initialStatus));

  React.useEffect(() => {
    if (!wasTerminal.current && isTerminal(status)) {
      wasTerminal.current = true;
      router.refresh();
    }
  }, [status, router]);

  // A clip can be watched while the others are being made.
  const shownReady = React.useRef(initialReady);
  React.useEffect(() => {
    if (ready > shownReady.current) {
      shownReady.current = ready;
      router.refresh();
    }
  }, [ready, router]);

  const [canceling, setCanceling] = React.useState(false);
  const [cancelError, setCancelError] = React.useState<string | null>(null);
  async function cancel() {
    setCanceling(true);
    setCancelError(null);
    try {
      await apiFetch(`/jobs/${jobId}/cancel`, { method: "POST" });
    } catch (caught) {
      setCancelError(describeApiError(caught, t).message);
    }
    await mutate();
    setCanceling(false);
  }

  const detail = queued
    ? describeWait({ step, waiting: data?.waiting, unreachable: serverDown }, t)
    : {
        title: failed
          ? t("monitor.stopped")
          : t(`monitor.phases.${activePhase}.description`),
        detail: canceled
          ? t("job.canceled.body")
          : status === "rendering" && ready > 0
            ? t("monitor.readyClips", { count: ready, total: clipCount })
            : step
              ? humanizeStep(step, t)
              : t("monitor.waitingStep"),
      };

  const transition = reduceMotion ? { duration: 0 } : TIMELINE_TRANSITION;

  return (
    <ProductPanel className={styles.monitor}>
      <div className={styles.header}>
        <div>
          <p>{t("monitor.kicker")}</p>
          <h2>
            {canceled
              ? t("job.canceled.title")
              : failed
                ? t("monitor.titleFailed")
                : status === "completed"
                  ? t("monitor.titleDone")
                  : t(queued ? "monitor.titleQueued" : "monitor.titleRunning")}
          </h2>
        </div>
        <ProductStatus
          tone={
            failed ? "danger" : status === "completed" ? "success" : "action"
          }
          pulse={!failed && status !== "completed"}
        >
          {failed
            ? t("monitor.pillStopped")
            : status === "completed"
              ? t("monitor.pillReady")
              : t("monitor.pillLive")}
        </ProductStatus>
      </div>

      <section className={styles.stage} aria-label={t("monitor.stagesLabel")}>
        <div className={styles.ambient} aria-hidden="true" />
        <div className={styles.waveform} aria-hidden="true">
          {WAVEFORM.map((height, index) => (
            <i
              key={index}
              data-processed={
                (index / (WAVEFORM.length - 1)) * 100 <= progress || undefined
              }
              style={{ "--wave-height": `${height}%` } as React.CSSProperties}
            />
          ))}
        </div>
        <span className={styles.axis} aria-hidden="true" />
        <motion.span
          className={styles.processedLine}
          initial={false}
          animate={{ transform: `scaleX(${progress / 100})` }}
          transition={transition}
          aria-hidden="true"
        />
        <motion.span
          className={styles.playhead}
          initial={false}
          animate={{ transform: `translate3d(${progress}%, 0, 0)` }}
          transition={transition}
          aria-hidden="true"
        >
          <i />
        </motion.span>

        <ol className={styles.phases} aria-live="polite">
          {PHASES.map((phase, index) => {
            const done = status === "completed" || index < activeIndex;
            const active = !done && index === activeIndex;
            const stopped = failed && active;
            const state = done
              ? "done"
              : stopped
                ? "failed"
                : active
                  ? "active"
                  : "pending";

            return (
              <li
                key={phase}
                data-state={state}
                style={
                  {
                    "--phase-position": `${PHASE_POSITIONS[index]}%`,
                  } as React.CSSProperties
                }
                aria-current={active ? "step" : undefined}
              >
                <span className={styles.marker} aria-hidden="true">
                  {done ? <Check /> : stopped ? <CircleAlert /> : <span />}
                </span>
                <span className={styles.phaseLabel}>
                  {t(`monitor.phases.${phase}.label`)}
                </span>
                <span className={styles.srOnly}>
                  {t(`monitor.phases.${phase}.label`)}: {t(`monitor.state.${state}`)}
                </span>
              </li>
            );
          })}
        </ol>
      </section>

      <div className={styles.liveDetail} aria-live="polite" aria-atomic="true">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={`${status}:${detail.title}:${detail.detail}`}
            initial={reduceMotion ? false : { opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={reduceMotion ? { opacity: 0 } : { opacity: 0, y: -5 }}
            transition={{
              duration: reduceMotion ? 0 : 0.2,
              ease: [0.23, 1, 0.32, 1],
            }}
          >
            <span>
              {String(activeIndex + 1).padStart(2, "0")} /{" "}
              {String(PHASES.length).padStart(2, "0")}
            </span>
            <div>
              <strong>{detail.title}</strong>
              <p>{detail.detail}</p>
            </div>
          </motion.div>
        </AnimatePresence>
      </div>

      <div className={styles.footer}>
        {cancelError ? (
          <p role="alert">
            <CircleAlert aria-hidden="true" /> {cancelError}
          </p>
        ) : error ? (
          <p role="status">
            <CircleAlert aria-hidden="true" />{" "}
            {t(
              serverDown
                ? "monitor.footerDown"
                : error instanceof TypeError
                  ? "monitor.footerOffline"
                  : "monitor.footerError",
            )}
          </p>
        ) : isLoading && !data ? (
          <p>
            <Radio aria-hidden="true" /> {t("monitor.footerReconnecting")}
          </p>
        ) : status === "completed" ? (
          <p>
            <Check aria-hidden="true" /> {t("monitor.footerDone")}
          </p>
        ) : failed ? (
          <p>
            <CircleAlert aria-hidden="true" /> {t("monitor.footerFailed")}
          </p>
        ) : (
          <p>
            <Radio aria-hidden="true" />{" "}
            {t(queued ? "monitor.footerQueued" : "monitor.footerRunning")}
          </p>
        )}
        {queued ? (
          <Button variant="secondary" size="sm" onClick={() => void cancel()} disabled={canceling}>
            {t(canceling ? "monitor.canceling" : "monitor.cancel")}
          </Button>
        ) : (
          <span>{t("monitor.honesty")}</span>
        )}
      </div>
    </ProductPanel>
  );
}

function phaseForStep(step: string | null) {
  if (!step) return "queued";
  if (["validate_url", "download", "probe", "check_credits"].includes(step))
    return "downloading";
  if (step === "transcribe") return "transcribing";
  if (
    [
      "select_arcs",
      "video_map",
      "story_arcs",
      "anchor_arcs",
      "verify_arcs",
      "snap_segments",
      "deep_vision",
    ].includes(step)
  )
    return "analyzing";
  if (["render", "render_qc"].includes(step)) return "rendering";
  if (step === "completed") return "completed";
  return "queued";
}

const STEP_KEYS: Record<string, MessageKey> = {
  validate_url: "monitor.steps.validate_url",
  download: "monitor.steps.download",
  probe: "monitor.steps.probe",
  check_credits: "monitor.steps.check_credits",
  transcribe: "monitor.steps.transcribe",
  select_arcs: "monitor.steps.select_arcs",
  video_map: "monitor.steps.video_map",
  story_arcs: "monitor.steps.story_arcs",
  anchor_arcs: "monitor.steps.anchor_arcs",
  verify_arcs: "monitor.steps.verify_arcs",
  snap_segments: "monitor.steps.snap_segments",
  deep_vision: "monitor.steps.deep_vision",
  render: "monitor.steps.render",
  render_qc: "monitor.steps.render_qc",
  series_claimed: "monitor.steps.series_claimed",
  completed: "monitor.steps.completed",
  restarting: "monitor.steps.restarting",
};

function humanizeStep(step: string, t: Translator) {
  const key = STEP_KEYS[step];
  return key ? t(key) : step.replaceAll("_", " ");
}
