"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { Plus, X } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import {
  PaywallDialog,
  type PaywallPlan,
  type PaywallReason,
} from "@/components/product/paywall-dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { apiFetch } from "@/lib/api";
import { describeApiError } from "@/lib/api-errors";
import { track } from "@/lib/analytics";
import { useI18n } from "@/lib/i18n/client";

type Created = { id: string };

/** What admission will allow, read by the page from the account's plan or trial. */
export type Admission = {
  maxSources: number;
  maxClips: number;
  trial: { used: boolean; maxVideoMinutes: number; maxClips: number } | null;
  subscriptionStatus: string | null;
  balance: number;
};

type FormError = { message: string; paywall?: PaywallReason; signIn?: boolean };

export function SubmitJobForm({
  campaignId,
  admission,
  paywallPlan,
}: {
  campaignId: string;
  admission: Admission;
  paywallPlan: PaywallPlan | null;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const { t } = useI18n();
  const sourceLimit = Math.min(5, Math.max(1, admission.maxSources));
  const clipLimit = Math.min(3, Math.max(1, admission.maxClips));
  const [sources, setSources] = React.useState([""]);
  const [clipCount, setClipCount] = React.useState(clipLimit);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<FormError | null>(null);
  const [paywall, setPaywall] = React.useState<PaywallReason | null>(null);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const urls = sources.map((source) => source.trim());
    if (new Set(urls).size !== urls.length) {
      setError({ message: t("submit.duplicate") });
      return;
    }
    setBusy(true);
    setError(null);

    void track("job_submit_clicked", {
      campaign_id: campaignId,
      source_count: urls.length,
      target_clip_count: clipCount,
    });
    try {
      if (urls.length === 1) {
        const job = await apiFetch<Created>("/jobs", {
          method: "POST",
          json: { campaign_id: campaignId, source_url: urls[0], target_clip_count: clipCount },
        });
        router.push(`/app/jobs/${job.id}`);
      } else {
        const series = await apiFetch<Created>("/series", {
          method: "POST",
          json: { campaign_id: campaignId, source_urls: urls, target_clip_count: clipCount },
        });
        router.push(`/app/series/${series.id}`);
      }
      router.refresh();
    } catch (caught) {
      const described = describeApiError(caught, t, {
        subscriptionStatus: admission.subscriptionStatus,
        maxClips: clipLimit,
        maxSources: sourceLimit,
      });
      setError(described);
      if (described.paywall && paywallPlan) setPaywall(described.paywall);
      setBusy(false);
    }
  }

  const hint = admission.trial
    ? admission.trial.used
      ? t("submit.trialUsed")
      : t("submit.trial", {
          minutes: admission.trial.maxVideoMinutes,
          clips: admission.trial.maxClips,
        })
    : sourceLimit === 1
      ? t("submit.oneAtATime")
      : sources.length === 1
        ? t("submit.single")
        : t("submit.many", { count: sources.length });

  return (
    <form onSubmit={handleSubmit} className="max-w-2xl space-y-5">
      <div className="space-y-3">
        {sources.map((source, index) => (
          <div key={index} className="space-y-1.5">
            <label htmlFor={`source_url_${index}`} className="text-sm font-medium">
              {t("submit.sourceLabel", { index: index + 1 })}
            </label>
            <div className="flex gap-2">
              <Input
                id={`source_url_${index}`}
                type="url"
                inputMode="url"
                autoComplete="off"
                required
                value={source}
                onChange={(event) => {
                  setSources((current) => current.map((value, i) => i === index ? event.target.value : value));
                  setError(null);
                }}
                onBlur={(event) => {
                  if (event.target.value && !event.target.validity.valid) {
                    setError({ message: t("submit.invalidUrl", { index: index + 1 }) });
                  }
                }}
                placeholder="https://www.youtube.com/watch?v=..."
              />
              {sources.length > 1 && (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  aria-label={t("submit.remove", { index: index + 1 })}
                  onClick={() => setSources((current) => current.filter((_, i) => i !== index))}
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </Button>
              )}
            </div>
          </div>
        ))}
        {sources.length < sourceLimit && (
          <Button type="button" variant="secondary" size="sm" onClick={() => setSources((current) => [...current, ""])}>
            <Plus className="h-4 w-4" aria-hidden="true" /> {t("submit.add")}
          </Button>
        )}
      </div>

      <div className="space-y-1.5">
        <label htmlFor="target_clip_count" className="text-sm font-medium">{t("submit.clipCount")}</label>
        <Input
          id="target_clip_count"
          type="number"
          min={1}
          max={clipLimit}
          required
          value={clipCount}
          onChange={(event) => setClipCount(Number(event.target.value))}
          className="max-w-32"
        />
      </div>
      <p className="text-sm text-[var(--color-muted-foreground)]">
        {hint} {t("submit.creditRule")}
      </p>
      {error && (
        <p role="alert" className="text-sm text-[var(--color-danger)]">
          {error.message}{" "}
          {error.paywall ? (
            <Link href="/app/billing" className="font-medium underline underline-offset-4">
              {t("common.seePlans")}
            </Link>
          ) : error.signIn ? (
            <Link
              href={`/login?next=${encodeURIComponent(pathname)}` as Route}
              className="font-medium underline underline-offset-4"
            >
              {t("common.signInAgain")}
            </Link>
          ) : null}
        </p>
      )}
      <Button type="submit" disabled={busy}>
        {busy ? t("submit.busy") : sources.length === 1 ? t("submit.submitOne") : t("submit.submitMany")}
      </Button>
      {paywall && paywallPlan ? (
        <PaywallDialog
          reason={paywall}
          plan={paywallPlan}
          open
          onOpenChange={(open) => {
            if (!open) setPaywall(null);
          }}
          sourceContext={sources[0]?.trim() || undefined}
          availableCredits={paywall === "insufficient_credits" ? admission.balance : undefined}
        />
      ) : null}
    </form>
  );
}
