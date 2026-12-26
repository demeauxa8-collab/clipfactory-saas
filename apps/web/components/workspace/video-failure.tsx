"use client";

import { RotateCcwIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { ButtonLink, Notice } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import { useLaunch } from "@/components/workspace/use-launch";
import { useI18n } from "@/lib/i18n/client";
import { describeJobFailure, nextStep } from "@/lib/job-failure";
import type { Admission } from "@/lib/workspace/admission";
import type { Video } from "@/lib/workspace/queries";

type FailedVideo = Pick<
  Video,
  "campaign_id" | "source_url" | "status" | "target_clip_count" | "look" | "error_code" | "error_message"
>;

function useRetry(video: FailedVideo, admission: Admission, plan: PaywallPlan | null) {
  const launch = useLaunch({ campaignId: video.campaign_id ?? undefined, admission, plan });
  return {
    ...launch,
    retry: () => launch.launch([video.source_url], Math.min(video.target_clip_count, admission.maxClips), video.look),
  };
}

export function VideoFailure({
  video,
  admission,
  plan,
  maxVideoMinutes,
}: {
  video: FailedVideo;
  admission: Admission;
  plan: PaywallPlan | null;
  maxVideoMinutes: number | null;
}) {
  const { t } = useI18n();
  const retry = useRetry(video, admission, plan);
  const code = video.error_code ?? "";
  const canceled = video.status === "canceled";
  const copy = canceled
    ? { title: t("ws.video.canceled"), body: t("ws.video.canceledBody") }
    : describeJobFailure(code, video.error_message, t, maxVideoMinutes);
  const next = canceled ? "relaunch" : nextStep(code);

  return (
    <div className="space-y-2">
      <Notice
        tone="bad"
        title={copy.title}
        action={
          <>
            {next === "another_video" ? (
              <ButtonLink href="/app">{t("ws.video.another")}</ButtonLink>
            ) : next === "relaunch" ? (
              <Button onClick={() => void retry.retry()} disabled={retry.busy}>
                <RotateCcwIcon aria-hidden="true" />
                {t(retry.busy ? "ws.video.retrying" : "ws.video.retry")}
              </Button>
            ) : null}
            {next === "plan" || code === "video_too_long" ? (
              <ButtonLink href="/app/billing" variant="outline">
                {t("common.seePlans")}
              </ButtonLink>
            ) : null}
          </>
        }
      >
        {copy.body}
      </Notice>
      {retry.feedback}
      {retry.dialog}
    </div>
  );
}
