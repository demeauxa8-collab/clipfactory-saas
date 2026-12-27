"use client";

import { RotateCcwIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { ButtonLink, Notice } from "@/components/workspace/parts";
import { ReportProblem } from "@/components/workspace/report-problem";
import { Button } from "@/components/workspace/ui/button";
import { useLaunch } from "@/components/workspace/use-launch";
import { useI18n } from "@/lib/i18n/client";
import { describeJobFailure, nextStep } from "@/lib/job-failure";
import type { Admission } from "@/lib/workspace/admission";
import type { Video } from "@/lib/workspace/queries";

type FailedVideo = Pick<
  Video,
  "id" | "campaign_id" | "source_url" | "status" | "target_clip_count" | "look" | "error_code" | "error_message"
>;

/** Sends the same video again, as it was asked for the first time. */
export function RetryVideo({
  video,
  admission,
  plan,
  variant,
}: {
  video: FailedVideo;
  admission: Admission;
  plan: PaywallPlan | null;
  variant?: "default" | "outline";
}) {
  const { t } = useI18n();
  const launch = useLaunch({ campaignId: video.campaign_id ?? undefined, admission, plan });
  return (
    <div className="space-y-2">
      <Button
        variant={variant}
        disabled={launch.busy}
        onClick={() =>
          void launch.launch([video.source_url], Math.min(video.target_clip_count, admission.maxClips), video.look)
        }
      >
        <RotateCcwIcon aria-hidden="true" />
        {t(launch.busy ? "ws.video.retrying" : "ws.video.retry")}
      </Button>
      {launch.feedback}
      {launch.dialog}
    </div>
  );
}

export function VideoFailure({
  video,
  admission,
  plan,
  busy,
}: {
  video: FailedVideo;
  admission: Admission;
  plan: PaywallPlan | null;
  /** Another video is being made: this one waits for it. */
  busy: boolean;
}) {
  const { t } = useI18n();
  const code = video.error_code ?? "";
  const canceled = video.status === "canceled";
  const copy = canceled
    ? { title: t("ws.video.canceled"), body: t("ws.video.canceledBody") }
    : describeJobFailure(code, video.error_message, t, admission.maxVideoMinutes);
  const next = canceled ? "relaunch" : nextStep(code);

  return (
    <Notice
      tone={canceled ? "still" : "bad"}
      title={copy.title}
      action={
        <>
          {next === "another_video" ? (
            <ButtonLink href="/app">{t("ws.video.another")}</ButtonLink>
          ) : next === "relaunch" && !busy ? (
            // The clips that are ready come first.
            <RetryVideo
              video={video}
              admission={admission}
              plan={plan}
              variant={video.status === "completed" ? "outline" : "default"}
            />
          ) : null}
          {next === "plan" || code === "video_too_long" ? (
            <ButtonLink href="/app/billing" variant="outline">
              {t("common.seePlans")}
            </ButtonLink>
          ) : null}
          {canceled ? null : (
            <ReportProblem subject={{ jobId: video.id, error: `${code} ${copy.title}` }}>
              <Button variant="outline">{t("ws.report.open")}</Button>
            </ReportProblem>
          )}
        </>
      }
    >
      {copy.body} {next === "relaunch" && busy ? t("ws.video.relaunchLater") : null}
    </Notice>
  );
}
