"use client";

import { ApiError } from "@/lib/api";
import type { Locale } from "@/lib/i18n/config";
import { formatDateTime } from "@/lib/i18n/format";
import type { MessageKey, Translator } from "@/lib/i18n/translate";
import { SITE } from "@/lib/site";

/** Why the paywall dialog opens; each reason has its own copy and action. */
export type PaywallReason =
  | "no_subscription"
  | "insufficient_credits"
  | "past_due"
  | "upgrade_required"
  | "trial_used";

export type ApiErrorContext = {
  /** Status of the account's latest live subscription, to tell past_due apart. */
  subscriptionStatus?: string | null;
  maxClips?: number;
  maxSources?: number;
  locale?: Locale;
};

export type DescribedError = {
  message: string;
  /** Set when the answer is a plan, not a retry. */
  paywall?: PaywallReason;
  /** Waiting is the other way out: the plans are a link, no dialog opens. */
  plans?: boolean;
  /** Set when signing in again is the fix. */
  signIn?: boolean;
};

const CODE_MESSAGES: Record<string, MessageKey> = {
  no_active_subscription: "errors.codes.no_active_subscription",
  insufficient_credits: "errors.codes.insufficient_credits",
  trial_used: "errors.codes.trial_used",
  upgrade_required: "errors.codes.upgrade_required",
  concurrent_jobs_exceeded: "errors.codes.concurrent_jobs_exceeded",
  campaign_not_found: "errors.codes.campaign_not_found",
  duplicate_source: "errors.codes.duplicate_source",
  unsupported_source: "errors.codes.unsupported_source",
  queue_unavailable: "errors.codes.queue_unavailable",
  invalid_url: "errors.codes.invalid_url",
  video_too_long: "errors.codes.video_too_long",
  subscription_exists: "errors.codes.subscription_exists",
  plan_unavailable: "errors.codes.plan_unavailable",
  // No payment is set up here yet: waiting a few minutes changes nothing.
  billing_unavailable: "errors.codes.plan_unavailable",
  billing_provider_unavailable: "errors.codes.billing_unavailable",
  customer_not_found: "errors.codes.customer_not_found",
  clip_not_found: "errors.codes.clip_not_found",
  job_not_found: "errors.codes.job_not_found",
  not_waiting: "errors.codes.not_waiting",
  words_changed: "errors.codes.words_changed",
  words_closed: "errors.codes.words_closed",
  words_ceiling: "errors.codes.words_ceiling",
  word_too_long: "errors.codes.word_too_long",
  word_unreadable: "errors.codes.word_unreadable",
  too_many_reports: "errors.codes.too_many_reports",
  too_many_campaigns: "errors.codes.too_many_campaigns",
  unknown_profile: "errors.codes.unknown_profile",
  profile_is_a_video: "errors.codes.profile_is_a_video",
  already_yours: "errors.codes.already_yours",
  who_are_you: "errors.codes.who_are_you",
  too_many_letters: "errors.codes.too_many_letters",
  letters_full: "errors.codes.letters_full",
  letter_too_long: "errors.codes.letter_too_long",
  prospect_not_found: "errors.codes.prospect_not_found",
  answer_missing: "errors.codes.answer_missing",
};

const SESSION_CODES = new Set([
  "not_authenticated",
  "missing_authorization",
  "invalid_authorization",
  "invalid_token",
  "token_expired",
  "invalid_token_subject",
  "account_not_found",
]);

/** Field-level 422 from FastAPI/Pydantic: { detail: [{ loc: [...], msg }] }. */
function validationMessage(detail: unknown, t: Translator): string | null {
  if (!Array.isArray(detail)) return null;
  const fields = detail.flatMap((item) =>
    Array.isArray((item as { loc?: unknown[] })?.loc) ? (item as { loc: unknown[] }).loc : [],
  );
  if (fields.some((field) => field === "source_url" || field === "source_urls"))
    return t("errors.validation.sourceUrl");
  if (fields.includes("target_clip_count")) return t("errors.validation.clipCount");
  return t("errors.validation.generic");
}

export function describeApiError(
  error: unknown,
  t: Translator,
  context: ApiErrorContext = {},
): DescribedError {
  if (!(error instanceof ApiError)) {
    // fetch() rejects with a TypeError when the network or the proxy is down.
    return { message: t(error instanceof TypeError ? "errors.network" : "errors.unknown") };
  }
  const code = error.code ?? "";
  if (SESSION_CODES.has(code) || error.status === 401) {
    return { message: t("errors.session"), signIn: true };
  }
  const body = error.detail as { detail?: unknown } | undefined;
  const fieldMessage = error.status === 422 ? validationMessage(body?.detail, t) : null;
  if (fieldMessage) return { message: fieldMessage };

  switch (code) {
    case "no_active_subscription":
      return {
        message: t("errors.codes.no_active_subscription"),
        paywall: context.subscriptionStatus === "past_due" ? "past_due" : "no_subscription",
      };
    case "insufficient_credits":
      return { message: t("errors.codes.insufficient_credits"), paywall: "insufficient_credits" };
    case "trial_used":
      return { message: t("errors.codes.trial_used"), paywall: "trial_used" };
    case "upgrade_required":
      return { message: t("errors.codes.upgrade_required"), paywall: "upgrade_required" };
    case "too_many_empty_videos": {
      const { retry_at } = (body?.detail ?? {}) as { retry_at?: string };
      return {
        message: retry_at
          ? t("errors.codes.too_many_empty_videos", { when: formatDateTime(retry_at, context.locale ?? "fr") })
          : t("errors.rateLimited"),
      };
    }
    case "too_many_videos": {
      const { retry_at } = (body?.detail ?? {}) as { retry_at?: string };
      return {
        message: retry_at
          ? t("errors.codes.too_many_videos", { when: formatDateTime(retry_at, context.locale ?? "fr") })
          : t("errors.rateLimited"),
      };
    }
    case "trials_full": {
      // No time: the free trials are closed, not only full for the day.
      const { retry_at } = (body?.detail ?? {}) as { retry_at?: string };
      return {
        message: retry_at
          ? t("errors.codes.trials_full", { when: formatDateTime(retry_at, context.locale ?? "fr") })
          : t("errors.codes.trials_closed"),
        plans: true,
      };
    }
    case "clip_count_exceeded":
      return { message: t("errors.codes.clip_count_exceeded", { count: context.maxClips ?? 3 }) };
    case "series_not_in_plan":
      return {
        message:
          context.maxSources && context.maxSources > 1
            ? t("errors.codes.series_limit", { count: context.maxSources })
            : t("errors.codes.series_not_in_plan"),
      };
  }
  const known = CODE_MESSAGES[code];
  if (known) return { message: t(known) };
  if (error.status === 429 || code === "rate_limit_exceeded") {
    return { message: t("errors.rateLimited") };
  }
  if (error.status >= 500) {
    return { message: t("errors.server", { email: SITE.contactEmail }) };
  }
  return { message: t("errors.unknown") };
}
