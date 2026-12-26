"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import useSWR from "swr";
import { CheckIcon, CircleIcon, LoaderCircleIcon } from "lucide-react";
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
  minutes,
  then,
  bare = false,
}: {
  videoId: string;
  initialStatus: string;
  initialStep: string | null;
  /** Clips the page already shows. */
  initialReady: number;
  clipCount: number;
  /** How long a video usually takes. */
  minutes: number | null;
  /** What comes after it. */
  then?: React.ReactNode;
  /** Part of a block that has its own frame. */
  bare?: boolean;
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

  const side = bare ? "px-5 max-md:px-4" : "px-4";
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
      : minutes === null
        ? t("ws.video.leave")
        : t("ws.video.usual", { minutes });

  return (
    <section
      aria-label={t("ws.video.progress")}
      className={cn(
        "@container",
        bare ? "border-t border-border" : "overflow-hidden rounded-md border border-border bg-surface",
      )}
    >
      <div className={cn("flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3", side)}>
        <p aria-live="polite" className="min-w-0 text-[14px] font-semibold">
          {now}
        </p>
        {queued ? (
          <Button variant="outline" size="sm" onClick={() => void cancel()} disabled={canceling}>
            {t(canceling ? "monitor.canceling" : "monitor.cancel")}
          </Button>
        ) : null}
      </div>
      {cancelError ? (
        <p role="alert" className={cn("pb-3 text-[14px] text-destructive", side)}>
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
                "flex min-w-0 items-center gap-1.5 border-border px-4 py-2.5 text-[13px] not-first:border-l @max-[719px]:flex-col @max-[719px]:gap-1 @max-[719px]:px-0.5 @max-[719px]:text-[12px]",
                bare && "@min-[720px]:first:pl-5",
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
      <p
        role={error ? "status" : undefined}
        className={cn(
          "border-t border-border py-2.5 text-[13px] leading-relaxed text-pretty",
          side,
          error ? "bg-wait-soft" : "text-muted-foreground",
        )}
      >
        {note} {then}
      </p>
    </section>
  );
}
