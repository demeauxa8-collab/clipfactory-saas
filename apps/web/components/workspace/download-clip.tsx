"use client";

import * as React from "react";
import { DownloadIcon, LoaderCircleIcon, LockIcon } from "lucide-react";
import { PaywallDialog, type PaywallPlan } from "@/components/product/paywall-dialog";
import { Button } from "@/components/workspace/ui/button";
import { apiFetch } from "@/lib/api";
import { describeApiError } from "@/lib/api-errors";
import { track } from "@/lib/analytics";
import { useI18n } from "@/lib/i18n/client";
import { cn } from "@/lib/utils";

/**
 * The MP4 of a clip. On the trial (`locked`) the same button opens the paywall;
 * the API answers 402 anyway if the page is stale.
 */
export function DownloadClip({
  clipId,
  version,
  name,
  locked,
  plan,
  compact = false,
  className,
}: {
  clipId: string;
  /** The version in use when left out. */
  version?: number;
  name: string;
  locked: boolean;
  plan: PaywallPlan | null;
  /** Icon only: on a card, or beside a stronger button. */
  compact?: boolean;
  className?: string;
}) {
  const { t } = useI18n();
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [paywallOpen, setPaywallOpen] = React.useState(false);

  async function download() {
    setError(null);
    setMessage(null);
    void track("clip_download_clicked", { clip_id: clipId, version, locked });
    if (locked && plan) {
      setPaywallOpen(true);
      return;
    }
    setBusy(true);
    try {
      const query = version ? `?version=${version}` : "";
      const { url } = await apiFetch<{ url: string }>(`/clips/${clipId}/download${query}`);
      // The URL answers with Content-Disposition: attachment, so the page stays.
      // Unlike window.open after an await, Safari never blocks this.
      window.location.assign(url);
      setMessage(t("actions.downloadStarted"));
    } catch (caught) {
      const described = describeApiError(caught, t);
      if (described.paywall === "upgrade_required" && plan) setPaywallOpen(true);
      setError(described.message);
    } finally {
      setBusy(false);
    }
  }

  const label = t(busy ? "actions.downloading" : locked ? "actions.downloadLocked" : "actions.download");
  const icon = busy ? (
    <LoaderCircleIcon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
  ) : locked ? (
    <LockIcon aria-hidden="true" />
  ) : (
    <DownloadIcon aria-hidden="true" />
  );

  return (
    <>
      {compact ? (
        <Button
          variant="outline"
          size="icon"
          onClick={download}
          disabled={busy}
          title={label}
          aria-label={`${label} (${name})`}
          className={className}
        >
          {icon}
        </Button>
      ) : (
        <Button size="lg" onClick={download} disabled={busy} className={cn("w-full", className)}>
          {icon}
          {label}
        </Button>
      )}
      <span role="status" className={compact ? "sr-only" : "text-[13px] text-muted-foreground empty:hidden"}>
        {message}
      </span>
      {error ? (
        <span role="alert" className="mt-1 block text-[13px] text-destructive">
          {error}
        </span>
      ) : null}
      {paywallOpen && plan ? (
        <PaywallDialog reason="upgrade_required" plan={plan} open onOpenChange={setPaywallOpen} />
      ) : null}
    </>
  );
}
