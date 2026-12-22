"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { track } from "@/lib/analytics";
import { useI18n } from "@/lib/i18n/client";
import styles from "./job-page.module.css";

/** Sends the same video again and opens its new page. */
export function RelaunchButton({
  campaignId,
  sourceUrl,
  clipCount,
}: {
  campaignId: string;
  sourceUrl: string;
  clipCount: number;
}) {
  const router = useRouter();
  const { t } = useI18n();
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<DescribedError | null>(null);

  async function relaunch() {
    setBusy(true);
    setError(null);
    void track("job_submit_clicked", {
      campaign_id: campaignId,
      source_count: 1,
      target_clip_count: clipCount,
      relaunch: true,
    });
    try {
      const job = await apiFetch<{ id: string }>("/jobs", {
        method: "POST",
        json: { campaign_id: campaignId, source_url: sourceUrl, target_clip_count: clipCount },
      });
      router.push(`/app/jobs/${job.id}`);
      router.refresh();
    } catch (caught) {
      setError(describeApiError(caught, t));
      setBusy(false);
    }
  }

  return (
    <>
      <Button size="sm" onClick={() => void relaunch()} disabled={busy}>
        <RotateCcw aria-hidden="true" />
        {t(busy ? "job.relaunching" : "job.relaunch")}
      </Button>
      {error ? (
        <p role="alert" className={styles.relaunchError}>
          {error.message}{" "}
          {error.paywall ? <Link href="/app/billing">{t("common.seePlans")}</Link> : null}
        </p>
      ) : null}
    </>
  );
}
