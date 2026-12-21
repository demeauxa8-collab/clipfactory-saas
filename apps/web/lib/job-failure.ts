import type { MessageKey, Translator } from "@/lib/i18n/translate";
import { SITE } from "@/lib/site";

type FailureCopy = { title: MessageKey; body: MessageKey };

// Codes written to jobs.error_code by the worker (runner.py, job_state.py) and
// by the API when a job cannot be queued.
const FAILURES: Record<string, FailureCopy> = {
  invalid_url: { title: "jobFailure.invalid_url.title", body: "jobFailure.invalid_url.body" },
  no_clips_selected: {
    title: "jobFailure.no_clips_selected.title",
    body: "jobFailure.no_clips_selected.body",
  },
  render_qc_failed: {
    title: "jobFailure.render_qc_failed.title",
    body: "jobFailure.render_qc_failed.body",
  },
  download_failed: {
    title: "jobFailure.download_failed.title",
    body: "jobFailure.download_failed.body",
  },
  probe_failed: { title: "jobFailure.probe_failed.title", body: "jobFailure.probe_failed.body" },
  insufficient_credits: {
    title: "jobFailure.insufficient_credits.title",
    body: "jobFailure.insufficient_credits.body",
  },
  no_active_subscription: {
    title: "jobFailure.no_active_subscription.title",
    body: "jobFailure.no_active_subscription.body",
  },
  queue_unavailable: {
    title: "jobFailure.queue_unavailable.title",
    body: "jobFailure.queue_unavailable.body",
  },
  clip_count_exceeded: {
    title: "jobFailure.clip_count_exceeded.title",
    body: "jobFailure.clip_count_exceeded.body",
  },
  campaign_not_found: {
    title: "jobFailure.campaign_not_found.title",
    body: "jobFailure.campaign_not_found.body",
  },
};

/** The limit the worker applied: "Video exceeds the 15 minute plan limit." */
function limitFromMessage(message: string | null | undefined): number | null {
  const match = /(\d+)\s*minute/i.exec(message ?? "");
  return match ? Number(match[1]) : null;
}

/**
 * Human title and explanation for a failed job. For video_too_long the limit
 * is the one the worker applied (from its message), else the plan's current one.
 */
export function describeJobFailure(
  code: string,
  errorMessage: string | null | undefined,
  t: Translator,
  currentMaxVideoMinutes?: number | null,
): { title: string; body: string } {
  if (code === "video_too_long") {
    const minutes = limitFromMessage(errorMessage) ?? currentMaxVideoMinutes ?? null;
    return {
      title: t("jobFailure.video_too_long.title"),
      body: minutes
        ? t("jobFailure.video_too_long.body", { minutes })
        : t("jobFailure.video_too_long.bodyNoLimit"),
    };
  }
  const copy = FAILURES[code];
  if (copy) return { title: t(copy.title), body: t(copy.body) };
  return {
    title: t("jobFailure.generic.title"),
    body: t("jobFailure.generic.body", { email: SITE.contactEmail }),
  };
}
