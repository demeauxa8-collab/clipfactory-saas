"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import useSWR from "swr";
import { CheckIcon, CircleIcon, LoaderCircleIcon } from "lucide-react";
import { ButtonLink } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import { ApiError, apiFetch } from "@/lib/api";
import { describeApiError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { describeWait, type JobWaiting } from "@/lib/job-wait";
import { cn } from "@/lib/utils";
import { phaseOf, PHASES, stepText } from "@/lib/workspace/progress";

const POLL_INTERVAL_MS = 5000;
// SWR's own retries back off to twenty minutes: long after we are back, the page would not know.
const RETRY_INTERVAL_MS = 10000;

type JobView = {
  job: { id: string; status: string; current_step: string | null };
  clips: unknown[];
  waiting: JobWaiting | null;
};

/**
 * Live state of one running video, from the statuses and steps the worker
 * writes. No percentage: the worker does not report one. Refreshes the page
 * at each clip that is ready and when the video ends.
 */
export function VideoProgress({
  videoId,
  initialStatus,
  initialStep,
  initialReady,
  clipCount,
  title,
  meta,
  detailHref,
  waitingBehind = 0,
}: {
  videoId: string;
  initialStatus: string;
  initialStep: string | null;
  /** Clips the page already shows. */
  initialReady: number;
  clipCount: number;
  title: string;
  meta?: string;
  /** Set where this is a summary, to reach the video's own page. */
  detailHref?: string;
  waitingBehind?: number;
}) {
  const router = useRouter();
  const { t } = useI18n();
  const { data, error, mutate } = useSWR<JobView>(
    `/jobs/${videoId}`,
    (path: string) => apiFetch<JobView>(path),
    {
      refreshInterval: (latest) =>
        RUNNING_STATUSES.has(latest?.job.status ?? initialStatus) ? POLL_INTERVAL_MS : 0,
      onErrorRetry: (_error, _key, _config, revalidate, { retryCount }) => {
        window.setTimeout(() => void revalidate({ retryCount }), RETRY_INTERVAL_MS);
      },
      revalidateOnFocus: true,
    },
  );
  const status = data?.job.status ?? initialStatus;
  const step = data?.job.current_step ?? initialStep;
  const ready = data?.clips.length ?? initialReady;
  const ended = !RUNNING_STATUSES.has(status);
  const queued = status === "queued";
  const serverDown = error instanceof ApiError && error.status >= 500;

  React.useEffect(() => {
    if (ended) router.refresh();
  }, [ended, router]);

  // Each step may have found something the page shows: the title, then who is in the video.
  const shownStep = React.useRef(initialStep);
  React.useEffect(() => {
    if (step === shownStep.current) return;
    shownStep.current = step;
    router.refresh();
  }, [step, router]);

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
      await apiFetch(`/jobs/${videoId}/cancel`, { method: "POST" });
    } catch (caught) {
      setCancelError(describeApiError(caught, t).message);
    }
    await mutate();
    setCanceling(false);
  }

  const phase = phaseOf(status, step);
  const active = PHASES.indexOf(phase);
  const wait = queued ? describeWait({ step, waiting: data?.waiting, unreachable: serverDown }, t) : null;
  const now = wait
    ? wait.title
    : !ended && ready > 0
      ? t("monitor.readyClips", { count: ready, total: clipCount })
      : (stepText(step, t) ?? t(`monitor.phases.${phase}.description`));
  const note = error
    ? t(serverDown ? "monitor.footerDown" : error instanceof TypeError ? "monitor.footerOffline" : "ws.video.lost")
    : wait
      ? `${wait.detail} ${t("monitor.footerQueued")}`
      : waitingBehind > 0
        ? `${t("ws.video.waitingBehind", { count: waitingBehind })} ${t("ws.video.leave")}`
        : t("ws.video.leave");

  return (
    <section aria-label={t("ws.video.progress")} className="overflow-hidden rounded-md border border-border bg-surface">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-4 pt-3 pb-3">
        <div className="min-w-0">
          <p className="text-[14px]">
            <span className="font-semibold">{title}</span>
            {meta ? <span className="text-muted-foreground"> · {meta}</span> : null}
          </p>
          <p aria-live="polite" className="mt-0.5 text-[14px]">
            {now}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {queued ? (
            <Button variant="outline" size="sm" onClick={() => void cancel()} disabled={canceling}>
              {t(canceling ? "monitor.canceling" : "monitor.cancel")}
            </Button>
          ) : null}
          {detailHref ? (
            <ButtonLink href={detailHref} variant="outline" size="sm">
              {t("ws.video.follow")}
            </ButtonLink>
          ) : null}
        </div>
      </div>
      {cancelError ? (
        <p role="alert" className="px-4 pb-3 text-[14px] text-destructive">
          {cancelError}
        </p>
      ) : null}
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
        {note}
      </p>
    </section>
  );
}
