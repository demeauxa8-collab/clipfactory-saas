"use client";

import { RotateCcwIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import type { Admission } from "@/components/workspace/add-video-form";
import { ButtonLink, Notice } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import { useLaunch } from "@/components/workspace/use-launch";
import { useI18n } from "@/lib/i18n/client";
import { describeJobFailure, nextStep } from "@/lib/job-failure";
import type { Video } from "@/lib/workspace/queries";

type FailedVideo = Pick<
  Video,
  "campaign_id" | "source_url" | "status" | "target_clip_count" | "error_code" | "error_message"
>;

function useRetry(video: FailedVideo, admission: Admission, plan: PaywallPlan | null) {
  const launch = useLaunch({ campaignId: video.campaign_id ?? "", admission, plan });
  return {
    ...launch,
    retry: () => launch.launch([video.source_url], Math.min(video.target_clip_count, admission.maxClips)),
  };
}

export function VideoFailure({
  video,
  title,
  admission,
  plan,
  maxVideoMinutes,
}: {
  video: FailedVideo;
  /** Names the video where several could be meant. */
  title?: string;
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
        title={
          title ? (
            <>
              <span className="font-normal">{title} · </span>
              {copy.title}
            </>
          ) : (
            copy.title
          )
        }
        action={
          <>
            {video.campaign_id && next === "another_video" ? (
              <ButtonLink href={`/app/campaigns/${video.campaign_id}?add=1`}>
                {t("ws.video.another")}
              </ButtonLink>
            ) : video.campaign_id ? (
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

export function RetryButton({
  video,
  name,
  admission,
  plan,
}: {
  video: FailedVideo;
  name: string;
  admission: Admission;
  plan: PaywallPlan | null;
}) {
  const { t } = useI18n();
  const retry = useRetry(video, admission, plan);
  if (!video.campaign_id || nextStep(video.error_code) === "another_video") return null;
  return (
    <div>
      <Button
        size="sm"
        variant="outline"
        onClick={() => void retry.retry()}
        disabled={retry.busy}
        aria-label={`${t("ws.video.retry")} (${name})`}
      >
        <RotateCcwIcon aria-hidden="true" />
        {t(retry.busy ? "ws.video.retrying" : "ws.video.retryShort")}
      </Button>
      {retry.feedback}
      {retry.dialog}
    </div>
  );
}
