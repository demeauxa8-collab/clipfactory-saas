"use client";

import * as React from "react";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import {
  PaywallDialog,
  type PaywallPlan,
  type PaywallReason,
} from "@/components/product/paywall-dialog";
import { Problem } from "@/components/workspace/problem";
import { useRefresh } from "@/components/workspace/refresh";
import { apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { track } from "@/lib/analytics";
import { useI18n } from "@/lib/i18n/client";
import type { Admission } from "@/lib/workspace/admission";
import { launchRequest } from "@/lib/workspace/launch";
import type { Look } from "@/lib/workspace/looks";
import type { NewCampaign } from "@/lib/workspace/trade";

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
  const { locale, t } = useI18n();
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<DescribedError | null>(null);
  const [paywall, setPaywall] = React.useState<{ reason: PaywallReason; source?: string } | null>(null);

  // Made for a launch that was then refused: the next try goes in the same one.
  const made = React.useRef<{ like: string; id: string } | null>(null);

  async function campaignFor(into?: string | NewCampaign): Promise<string | undefined> {
    if (typeof into !== "object") return into ?? campaignId;
    const like = JSON.stringify(into);
    if (made.current?.like !== like) {
      const { id } = await apiFetch<{ id: string }>("/campaigns", { method: "POST", json: into });
      made.current = { like, id };
    }
    return made.current.id;
  }

  /**
   * `into`: another campaign than the hook's, made first when it does not exist. Without `brief`:
   * the one that the campaign, or this same video, had last time.
   */
  async function launch(
    urls: string[],
    clipCount: number,
    look: Look | null,
    { into, brief }: { into?: string | NewCampaign; brief?: string } = {},
  ) {
    if (busy) return;
    setBusy(true);
    setError(null);
    void track("job_submit_clicked", {
      campaign_id: campaignId ?? null,
      source_count: urls.length,
      target_clip_count: clipCount,
    });
    try {
      const campaign = await campaignFor(into);
      const { path, page, json } = launchRequest({ urls, clipCount, look, brief, campaign });
      const created = await apiFetch<{ id: string }>(path, { method: "POST", json });
      router.push(`/app/${page}/${created.id}` as Route);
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

  const feedback = error ? <Problem error={error} className="text-[14px]" /> : null;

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
