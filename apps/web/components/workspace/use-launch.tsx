"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { usePathname, useRouter } from "next/navigation";
import {
  PaywallDialog,
  type PaywallPlan,
  type PaywallReason,
} from "@/components/product/paywall-dialog";
import { useRefresh } from "@/components/workspace/refresh";
import { apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { track } from "@/lib/analytics";
import { useI18n } from "@/lib/i18n/client";
import type { Admission } from "@/lib/workspace/admission";
import { cn } from "@/lib/utils";
import type { Look } from "@/lib/workspace/looks";

/** Starts one video or a series, and opens the paywall when the answer is a plan. */
export function useLaunch({
  campaignId,
  admission,
  plan,
}: {
  /** Left out: the API gives the video a campaign of its own. */
  campaignId?: string;
  admission: Admission;
  plan: PaywallPlan | null;
}) {
  const router = useRouter();
  const refresh = useRefresh();
  const pathname = usePathname();
  const { locale, t } = useI18n();
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<DescribedError | null>(null);
  const [paywall, setPaywall] = React.useState<{ reason: PaywallReason; source?: string } | null>(null);

  async function launch(urls: string[], clipCount: number, look: Look | null) {
    if (busy) return;
    setBusy(true);
    setError(null);
    void track("job_submit_clicked", {
      campaign_id: campaignId ?? null,
      source_count: urls.length,
      target_clip_count: clipCount,
    });
    try {
      const single = urls.length === 1;
      const created = await apiFetch<{ id: string }>(single ? "/jobs" : "/series", {
        method: "POST",
        json: {
          ...(campaignId ? { campaign_id: campaignId } : {}),
          target_clip_count: clipCount,
          look,
          ...(single ? { source_url: urls[0] } : { source_urls: urls }),
        },
      });
      router.push(`/app/${single ? "jobs" : "series"}/${created.id}` as Route);
      refresh();
    } catch (caught) {
      const described = describeApiError(caught, t, {
        subscriptionStatus: admission.subscriptionStatus,
        maxClips: admission.maxClips,
        maxSources: admission.maxSources,
        locale,
      });
      setError(described);
      if (described.paywall && plan) setPaywall({ reason: described.paywall, source: urls[0] });
      setBusy(false);
    }
  }

  const link = "font-medium underline underline-offset-4";
  const feedback = error ? (
    <p role="alert" className={cn("text-[14px]", !error.plans && "text-destructive")}>
      {error.message}{" "}
      {error.paywall || error.plans ? (
        <Link href="/app/billing" className={link}>
          {t("common.seePlans")}
        </Link>
      ) : error.signIn ? (
        <Link href={`/login?next=${encodeURIComponent(pathname)}` as Route} className={link}>
          {t("common.signInAgain")}
        </Link>
      ) : null}
    </p>
  ) : null;

  const dialog =
    paywall && plan ? (
      <PaywallDialog
        reason={paywall.reason}
        plan={plan}
        open
        onOpenChange={(open) => {
          if (!open) setPaywall(null);
        }}
        sourceContext={paywall.source}
        availableCredits={
          paywall.reason === "insufficient_credits" ? (admission.balance ?? undefined) : undefined
        }
      />
    ) : null;

  return {
    busy,
    launch,
    fail: (message: string) => setError({ message }),
    clear: () => setError(null),
    openPaywall: (reason: PaywallReason) => setPaywall({ reason }),
    feedback,
    dialog,
  };
}
