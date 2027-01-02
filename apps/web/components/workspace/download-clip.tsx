"use client";

import * as React from "react";
import { CheckIcon, DownloadIcon, LoaderCircleIcon, LockIcon, ShareIcon } from "lucide-react";
import { PaywallDialog, type PaywallPlan } from "@/components/product/paywall-dialog";
import { Problem } from "@/components/workspace/problem";
import { Button } from "@/components/workspace/ui/button";
import { apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { track } from "@/lib/analytics";
import { bringClip, leavesByTheSheet } from "@/lib/clip-file";
import { useI18n } from "@/lib/i18n/client";
import { cn } from "@/lib/utils";

const never = () => () => {};

/** How long the button shows that the film has left the page: the sheet closes without a word. */
const DONE_MS = 2500;

/** How much of the film has come. After the circle of @hextaui/progress. */
function Ring({ percent }: { percent: number }) {
  return (
    <svg viewBox="0 0 16 16" fill="none" strokeWidth={2} aria-hidden="true" className="-rotate-90 stroke-current">
      <circle cx={8} cy={8} r={6.5} className="opacity-25" />
      <circle
        cx={8}
        cy={8}
        r={6.5}
        pathLength={100}
        strokeDasharray={`${percent} 100`}
        strokeLinecap="round"
        className="transition-[stroke-dasharray] duration-200 ease-out motion-reduce:transition-none"
      />
    </svg>
  );
}

/**
 * The MP4 of a clip. On the trial (`locked`) the same button opens the paywall;
 * the API answers 402 anyway if the page is stale.
 *
 * On an iPhone the film is brought into the page, then handed to the sheet of the phone. Safari
 * lets a press open it for five seconds: past that, the film waits for a second press.
 */
export function DownloadClip({
  clipId,
  version,
  revision = 0,
  name,
  locked,
  plan,
  compact = false,
  label: asked,
  className,
}: {
  clipId: string;
  /** The version in use when left out. */
  version?: number;
  /** Goes up each time the film is made again, as in the player: the one brought before is not the clip any more. */
  revision?: number;
  name: string;
  locked: boolean;
  plan: PaywallPlan | null;
  /** Icon only: on a card, or beside a stronger button. */
  compact?: boolean;
  /** Said in full beside a stronger button, in place of its usual words. */
  label?: string;
  className?: string;
}) {
  const { t } = useI18n();
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState<string | null>(null);
  const [error, setError] = React.useState<DescribedError | null>(null);
  const [paywallOpen, setPaywallOpen] = React.useState(false);

  const sheet = React.useSyncExternalStore(never, () => leavesByTheSheet(navigator), () => false);
  const [percent, setPercent] = React.useState<number | null>(null);
  const [brought, setBrought] = React.useState<{ of: string; file: File; pressAgain: boolean } | null>(null);
  // The button stays when another version is kept: a film only serves the version it was brought for.
  const film = `${clipId} ${version} ${revision}`;
  const waiting = brought?.of === film ? brought : null;
  const [done, setDone] = React.useState(false);

  React.useEffect(() => {
    if (!done) return;
    const timer = setTimeout(() => setDone(false), DONE_MS);
    return () => clearTimeout(timer);
  }, [done]);

  async function openSheet(file: File) {
    try {
      await navigator.share({ files: [file] });
      setBrought(null);
      setDone(true);
      setMessage(t("actions.sheetDone"));
    } catch (caught) {
      const { name: reason } = caught as Error;
      setBrought({ of: film, file, pressAgain: reason === "NotAllowedError" });
      // AbortError: the sheet was closed without choosing anything.
      if (reason === "NotAllowedError") setMessage(t("actions.sheetReady"));
      else if (reason !== "AbortError") setError({ message: t("errors.unknown") });
    }
  }

  async function download() {
    setError(null);
    setMessage(null);
    if (waiting) return openSheet(waiting.file);
    void track("clip_download_clicked", { clip_id: clipId, version, locked });
    if (locked && plan) {
      setPaywallOpen(true);
      return;
    }
    setBusy(true);
    try {
      const query = version ? `?version=${version}` : "";
      const { url } = await apiFetch<{ url: string }>(`/clips/${clipId}/download${query}`);
      if (sheet) {
        void openSheet(await bringClip(url, setPercent));
        return;
      }
      // The URL answers with Content-Disposition: attachment, so the page stays.
      // Unlike window.open after an await, Safari never blocks this.
      window.location.assign(url);
      setMessage(t("actions.downloadStarted"));
    } catch (caught) {
      const described = describeApiError(caught, t);
      if (described.paywall === "upgrade_required" && plan) setPaywallOpen(true);
      setError(described);
    } finally {
      setBusy(false);
      setPercent(null);
    }
  }

  const label = busy
    ? percent === null
      ? t("actions.downloading")
      : t("actions.downloadingPercent", { percent })
    : locked
      ? t("actions.downloadLocked")
      : sheet
        ? t("actions.saveOrShare")
        : (asked ?? t("actions.download"));
  const icon = busy ? (
    percent === null ? (
      <LoaderCircleIcon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
    ) : (
      <Ring percent={percent} />
    )
  ) : locked ? (
    <LockIcon aria-hidden="true" />
  ) : done ? (
    <CheckIcon aria-hidden="true" />
  ) : sheet ? (
    <ShareIcon aria-hidden="true" />
  ) : (
    <DownloadIcon aria-hidden="true" />
  );
  // How far it is stays readable, unlike a button that is only off.
  const waited = percent !== null && "aria-disabled:opacity-100";
  const problem = error ? <Problem error={error} className="mt-1" /> : null;
  const paywall =
    paywallOpen && plan ? (
      <PaywallDialog reason="upgrade_required" plan={plan} open onOpenChange={setPaywallOpen} />
    ) : null;

  if (compact)
    return (
      <>
        <span className="relative shrink-0">
          <Button
            variant="outline"
            size="icon"
            onClick={download}
            inactive={busy}
            title={label}
            aria-label={`${label} (${name})`}
            className={cn(waited, className)}
          >
            {icon}
          </Button>
          {/* A slow connection used the press up: said on the button itself, there is no room beside it. */}
          <span
            role="status"
            className={
              waiting?.pressAgain
                ? "absolute right-0 bottom-full z-10 mb-2 w-max rounded-lg bg-foreground px-3 py-2 text-[13px] font-medium text-background"
                : "sr-only"
            }
          >
            {message}
          </span>
        </span>
        {problem}
        {paywall}
      </>
    );
  return (
    <>
      <Button
        size={asked ? "default" : "lg"}
        variant={asked ? "outline" : "default"}
        onClick={download}
        inactive={busy}
        className={cn("tabular-nums", !asked && "w-full", waited, className)}
      >
        {icon}
        {label}
      </Button>
      <span
        role="status"
        className={cn(
          "text-[13px] empty:hidden",
          waiting?.pressAgain ? "font-medium" : "text-muted-foreground",
        )}
      >
        {message}
      </span>
      {problem}
      {paywall}
    </>
  );
}
