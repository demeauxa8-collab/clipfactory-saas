"use client";

import * as React from "react";
import useSWR from "swr";
import { CheckIcon, CircleIcon, LoaderCircleIcon } from "lucide-react";
import { Problem } from "@/components/workspace/problem";
import { useCatchUp, useReturns } from "@/components/workspace/refresh";
import { Button } from "@/components/workspace/ui/button";
import { ApiError, apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { describeWait, type JobWaiting } from "@/lib/job-wait";
import { cn } from "@/lib/utils";
import { isBehind, type Progress } from "@/lib/workspace/follow";
import { leaveNote, minutesSince, phaseOf, PHASES, stepText } from "@/lib/workspace/progress";

const POLL_INTERVAL_MS = 5000;
/** Behind another tab, only the title of this one is seen. */
const POLL_HIDDEN_MS = 30_000;
// SWR's own retries back off to twenty minutes: long after we are back, the page would not know.
const RETRY_INTERVAL_MS = 10000;

type JobView = {
  job: { id: string; status: string; current_step: string | null; started_at: string | null };
  clips: unknown[];
  waiting: JobWaiting | null;
};

/** One function for all: given a new one, SWR starts its count again. Nothing is left to ask about a video that is over. */
function untilNext(latest?: JobView): number {
  if (latest && !RUNNING_STATUSES.has(latest.job.status)) return 0;
  return document.hidden ? POLL_HIDDEN_MS : POLL_INTERVAL_MS;
}

/** People go elsewhere while a video is made: the title of the tab tells them it is over, until they come back. */
function useNewsInTab(news: string | null) {
  React.useEffect(() => {
    if (!news || !document.hidden) return;
    const title = document.title;
    const back = () => {
      // The page read again has its own title: the video may have found its name meanwhile.
      if (document.title === news) document.title = title;
    };
    document.title = news;
    document.addEventListener("visibilitychange", back, { once: true });
    return () => {
      document.removeEventListener("visibilitychange", back);
      back();
    };
  }, [news]);
}

/**
 * Live state of one running video, from the statuses and steps the worker
 * writes. No percentage: the worker does not report one. The page around it is
 * read again whenever it is behind: a new step may have found the title or who
 * is in the video, a clip can be watched while the others are being made, and
 * at the end the clips take the place of this block.
 */
export function VideoProgress({
  videoId,
  shown,
  clipCount,
  minutes,
  writesTo = null,
  then,
  bare = false,
}: {
  videoId: string;
  /** The video as the page around shows it. */
  shown: Progress;
  clipCount: number;
  /** How long a video usually takes. */
  minutes: number | null;
  /** Where an e-mail goes when it is over, for whoever closed the page. Null when none leaves. */
  writesTo?: string | null;
  /** What comes after it. */
  then?: React.ReactNode;
  /** Part of a block that has its own frame. */
  bare?: boolean;
}) {
  const { t } = useI18n();
  const { data, error, mutate } = useSWR<JobView>(
    `/jobs/${videoId}`,
    (path: string) => apiFetch<JobView>(path),
    {
      refreshInterval: untilNext,
      refreshWhenHidden: true,
      onErrorRetry: (_error, _key, _config, revalidate, { retryCount }) => {
        window.setTimeout(() => void revalidate({ retryCount }), RETRY_INTERVAL_MS);
      },
      revalidateOnFocus: false,
    },
  );
  const read = data
    ? { status: data.job.status, step: data.job.current_step, ready: data.clips.length }
    : shown;
  const { status, step, ready } = read;
  const ended = !RUNNING_STATUSES.has(status);
  const queued = status === "queued";
  const serverDown = error instanceof ApiError && error.status >= 500;

  const returns = useReturns();
  React.useEffect(() => {
    if (returns > 0) void mutate();
  }, [returns, mutate]);
  const missed = useCatchUp(isBehind(shown, read), `${status} ${step} ${ready}`) && ended;
  useNewsInTab(ended ? (ready > 0 ? t("ws.video.tabReady", { count: ready }) : t("ws.video.tabStopped")) : null);

  const [canceling, setCanceling] = React.useState(false);
  const [cancelError, setCancelError] = React.useState<DescribedError | null>(null);
  async function cancel() {
    setCanceling(true);
    setCancelError(null);
    try {
      await apiFetch(`/jobs/${videoId}/cancel`, { method: "POST" });
    } catch (caught) {
      setCancelError(describeApiError(caught, t));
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
  const since = queued ? null : minutesSince(data?.job.started_at ?? null, Date.now());
  const note = error
    ? t(serverDown ? "monitor.footerDown" : error instanceof TypeError ? "monitor.footerOffline" : "ws.video.lost")
    : wait
      ? `${wait.detail} ${t("monitor.footerQueued")} ${writesTo ? t("ws.video.written", { email: writesTo }) : ""}`
      : leaveNote({ minutes, since, writesTo }, t);

  return (
    <section
      aria-label={t("ws.video.progress")}
      className={cn(
        "@container",
        bare ? "border-t border-border" : "overflow-hidden rounded-xl border border-border bg-surface",
      )}
    >
      <div className={cn("flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3", side)}>
        <p aria-live="polite" className="min-w-0 text-[14px] font-semibold">
          {now}
        </p>
        {queued ? (
          <Button variant="outline" size="sm" onClick={() => void cancel()} inactive={canceling}>
            {t(canceling ? "monitor.canceling" : "monitor.cancel")}
          </Button>
        ) : missed ? (
          // A whole load: the router is what did not bring the page.
          <Button asChild size="sm">
            <a href={`/app/jobs/${videoId}`}>
              {ready > 0 ? t("ws.video.choose", { count: ready }) : t("billing.checkoutReturn.reload")}
            </a>
          </Button>
        ) : null}
      </div>
      {cancelError ? <Problem error={cancelError} className={cn("pb-3 text-[14px]", side)} /> : null}
      <ol className="grid grid-cols-6 border-t border-border">
        {PHASES.map((key, index) => {
          const state = ended || index < active ? "done" : index === active ? "active" : "pending";
          return (
            <li
              key={key}
              aria-current={state === "active" ? "step" : undefined}
              className={cn(
                "flex min-w-0 items-center gap-1.5 border-border px-4 py-2.5 text-[13px] not-first:border-l @max-[719px]:flex-col @max-[719px]:gap-1 @max-[719px]:px-0.5 @max-[719px]:text-[12px] @max-[340px]:tracking-tight",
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
      {missed && !error ? null : (
        <p
          role={error ? "status" : undefined}
          className={cn(
            "border-t border-border py-2.5 text-[13px] leading-relaxed text-pretty [overflow-wrap:anywhere]",
            side,
            error ? "bg-wait-soft" : "text-muted-foreground",
          )}
        >
          {note} {then}
        </p>
      )}
    </section>
  );
}
