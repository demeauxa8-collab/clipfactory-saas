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
  video_too_heavy: {
    title: "jobFailure.video_too_heavy.title",
    body: "jobFailure.video_too_heavy.body",
  },
  video_not_finished: {
    title: "jobFailure.video_not_finished.title",
    body: "jobFailure.video_not_finished.body",
  },
  download_failed: {
    title: "jobFailure.download_failed.title",
    body: "jobFailure.download_failed.body",
  },
  probe_failed: { title: "jobFailure.probe_failed.title", body: "jobFailure.probe_failed.body" },
  no_speech: { title: "jobFailure.no_speech.title", body: "jobFailure.no_speech.body" },
  source_blocked: {
    title: "jobFailure.source_blocked.title",
    body: "jobFailure.source_blocked.body",
  },
  provider_unavailable: {
    title: "jobFailure.provider_unavailable.title",
    body: "jobFailure.provider_unavailable.body",
  },
  network_unavailable: {
    title: "jobFailure.network_unavailable.title",
    body: "jobFailure.network_unavailable.body",
  },
  clips_missing: {
    title: "jobFailure.clips_missing.title",
    body: "jobFailure.clips_missing.body",
  },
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

/** The same link would end the same way: another video is the answer. */
const NEEDS_ANOTHER_VIDEO = new Set([
  "invalid_url",
  "video_too_long",
  "video_too_heavy",
  "no_clips_selected",
  "no_speech",
  "probe_failed",
]);
const NEEDS_A_PLAN = new Set(["no_active_subscription", "insufficient_credits"]);

/** Ended without the clips asked for, or without all of them: its page says why. */
export function fellShort({ status, error_code }: { status: string; error_code: string | null }): boolean {
  return status === "failed" || status === "canceled" || error_code === "clips_missing";
}

/** What gets the customer their clips after a failure. */
export function nextStep(code: string | null | undefined): "relaunch" | "another_video" | "plan" {
  if (NEEDS_ANOTHER_VIDEO.has(code ?? "")) return "another_video";
  return NEEDS_A_PLAN.has(code ?? "") ? "plan" : "relaunch";
}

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
  if (copy) return { title: t(copy.title), body: t(copy.body, { email: SITE.contactEmail }) };
  return {
    title: t("jobFailure.generic.title"),
    body: t("jobFailure.generic.body", { email: SITE.contactEmail }),
  };
}
