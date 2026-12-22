"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import useSWR from "swr";
import { CheckIcon, CircleIcon, LoaderCircleIcon } from "lucide-react";
import { ButtonLink } from "@/components/workspace/parts";
import { apiFetch } from "@/lib/api";
import { useI18n } from "@/lib/i18n/client";
import type { MessageKey } from "@/lib/i18n/translate";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { cn } from "@/lib/utils";

const PHASES = ["queued", "downloading", "transcribing", "analyzing", "rendering", "completed"] as const;

// jobs.current_step values written by the worker, in its own words.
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
  montage_scout: "monitor.steps.montage_scout",
  montage_edit: "monitor.steps.montage_edit",
  montage_check: "monitor.steps.montage_check",
  montage_retouch: "monitor.steps.montage_retouch",
  render: "monitor.steps.render",
  render_qc: "monitor.steps.render_qc",
  series_claimed: "monitor.steps.series_claimed",
  completed: "monitor.steps.completed",
};

/** Editing starts while the job is still "analyzing": the step says more than the status. */
const STEP_PHASE: Record<string, (typeof PHASES)[number]> = {
  montage_edit: "rendering",
  montage_check: "rendering",
  montage_retouch: "rendering",
};

const POLL_INTERVAL_MS = 5000;

type JobView = { job: { id: string; status: string; current_step: string | null } };

/**
 * Live state of one running video, from the statuses and steps the worker
 * writes. No percentage: the worker does not report one. Refreshes the page
 * when the video ends, so clips or the failure take its place.
 */
export function VideoProgress({
  videoId,
  initialStatus,
  initialStep,
  title,
  meta,
  detailHref,
  waitingBehind = 0,
}: {
  videoId: string;
  initialStatus: string;
  initialStep: string | null;
  title: string;
  meta?: string;
  /** Set where this is a summary, to reach the video's own page. */
  detailHref?: string;
  waitingBehind?: number;
}) {
  const router = useRouter();
  const { t } = useI18n();
  const { data, error } = useSWR<JobView>(
    `/jobs/${videoId}`,
    (path: string) => apiFetch<JobView>(path),
    {
      refreshInterval: (latest) =>
        RUNNING_STATUSES.has(latest?.job.status ?? initialStatus) ? POLL_INTERVAL_MS : 0,
      errorRetryInterval: POLL_INTERVAL_MS,
      revalidateOnFocus: true,
    },
  );
  const status = data?.job.status ?? initialStatus;
  const step = data?.job.current_step ?? initialStep;
  const ended = !RUNNING_STATUSES.has(status);

  React.useEffect(() => {
    if (ended) router.refresh();
  }, [ended, router]);

  const active = Math.max(0, PHASES.findIndex((phase) => phase === ((!ended && step && STEP_PHASE[step]) || status)));
  const phase = PHASES[active] ?? "queued";
  const stepKey = step ? STEP_KEYS[step] : undefined;

  return (
    <section aria-label={t("ws.video.progress")} className="overflow-hidden rounded-md border border-border bg-surface">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-4 pt-3 pb-3">
        <div className="min-w-0">
          <p className="text-[14px]">
            <span className="font-semibold">{title}</span>
            {meta ? <span className="text-muted-foreground"> · {meta}</span> : null}
          </p>
          <p aria-live="polite" className="mt-0.5 text-[14px]">
            {stepKey ? t(stepKey) : t(`monitor.phases.${phase}.description`)}
          </p>
        </div>
        {detailHref ? (
          <ButtonLink href={detailHref} variant="outline" size="sm">
            {t("ws.video.follow")}
          </ButtonLink>
        ) : null}
      </div>
      <ol className="grid grid-cols-6 border-t border-border">
        {PHASES.map((key, index) => {
          const state = ended || index < active ? "done" : index === active ? "active" : "pending";
          return (
            <li
              key={key}
              aria-current={state === "active" ? "step" : undefined}
              className={cn(
                "flex min-w-0 items-center gap-1.5 border-border px-4 py-2.5 text-[13px] not-first:border-l max-md:flex-col max-md:gap-1 max-md:px-0.5 max-md:text-[12px]",
                state === "pending" && "text-muted-foreground",
                state === "active" && "font-semibold text-primary shadow-[inset_0_-2px_0_var(--color-primary)]",
              )}
            >
              {state === "done" ? (
                <CheckIcon aria-hidden="true" className="size-4 shrink-0 text-ok" />
              ) : state === "active" ? (
                <LoaderCircleIcon aria-hidden="true" className="size-4 shrink-0 animate-spin motion-reduce:animate-none" />
              ) : (
                <CircleIcon aria-hidden="true" className="size-4 shrink-0 text-tick" />
              )}
              <span className="max-w-full truncate">{t(`monitor.phases.${key}.label`)}</span>
              <span className="sr-only">
                {t(`monitor.state.${state}`)}
              </span>
            </li>
          );
        })}
      </ol>
      <p role={error ? "status" : undefined} className={cn("border-t border-border px-4 py-2 text-[13px]", error ? "bg-wait-soft" : "text-muted-foreground")}>
        {error
          ? t("ws.video.lost")
          : waitingBehind > 0
            ? `${t("ws.video.waitingBehind", { count: waitingBehind })} ${t("ws.video.leave")}`
            : t("ws.video.leave")}
      </p>
    </section>
  );
}
