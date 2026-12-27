"use client";

import Link from "next/link";
import type { Route } from "next";
import { CheckIcon, LoaderCircleIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { Badge, ButtonLink, VideoStatus } from "@/components/workspace/parts";
import { ClipThumb, Pile, VideoThumb } from "@/components/workspace/thumb";
import { RetryVideo } from "@/components/workspace/video-failure";
import { useI18n } from "@/lib/i18n/client";
import { formatLength, formatRelative } from "@/lib/i18n/format";
import type { Locale } from "@/lib/i18n/config";
import { describeJobFailure, nextStep } from "@/lib/job-failure";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { cn } from "@/lib/utils";
import type { Admission } from "@/lib/workspace/admission";
import { clipSeconds, clipsLeft, decisionOf, isOpen } from "@/lib/workspace/clip";
import { usePosters, type Stills } from "@/lib/workspace/posters";
import { phaseOf, stepText } from "@/lib/workspace/progress";
import type { VideoWithClips } from "@/lib/workspace/queries";
import { shortSource } from "@/lib/workspace/video";

type Clip = VideoWithClips["clips"][number];

const clipIsOpen = (clip: Clip) => isOpen(decisionOf(clip));

export const videoTitle = (video: VideoWithClips) => video.source_title ?? shortSource(video.source_url);

/** Whose video, how long, when, and the campaign it belongs to when that is not where we are. */
export const videoMeta = (video: VideoWithClips, locale: Locale, campaignId?: string) =>
  [
    video.source_channel,
    video.duration_seconds ? formatLength(Number(video.duration_seconds)) : null,
    formatRelative(video.queued_at, locale),
    video.campaigns?.origin === "owner" && video.campaigns.id !== campaignId ? video.campaigns.name : null,
  ]
    .filter(Boolean)
    .join(" · ");

/**
 * Every video beside the clips it gave: one long picture, its tall ones. Last sent first,
 * so nothing moves when something is decided.
 */
export function VideoList({
  videos,
  admission,
  plan,
  busy = false,
  campaignId,
}: {
  videos: VideoWithClips[];
  admission: Admission;
  plan: PaywallPlan | null;
  /** A video is being made: none can be sent again before it is done. */
  busy?: boolean;
  /** The campaign the page is about: not said again on every line. */
  campaignId?: string;
}) {
  const { locale } = useI18n();
  const posters = usePosters(videos.flatMap((video) => video.clips.map((clip) => clip.id)));
  const first = videos.find((video) => video.clips.some(clipIsOpen));

  return (
    <ul className="@container divide-y divide-border border-t border-border">
      {videos.map((video) => (
        <li
          key={video.id}
          className="grid gap-x-8 gap-y-4 py-6 @min-[720px]:grid-cols-[minmax(0,1fr)_auto] @max-[719px]:py-5"
        >
          <div className="group relative flex gap-5 @max-[719px]:gap-3">
            <VideoThumb
              source={video.source_url}
              className="w-44 self-start rounded-md @max-[899px]:w-32 @max-[719px]:w-24"
            />
            <div className="flex min-w-0 flex-1 flex-col items-start">
              <h2 className="text-[17px] leading-snug font-semibold tracking-[-0.01em] @max-[719px]:text-[15px]">
                <Link
                  href={`/app/jobs/${video.id}` as Route}
                  className="line-clamp-2 outline-none [overflow-wrap:anywhere] after:absolute after:inset-0 after:rounded-md group-hover:underline group-hover:underline-offset-4 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-offset-4 focus-visible:after:ring-offset-background"
                >
                  {videoTitle(video)}
                </Link>
              </h2>
              {/* "4 min ago" may be 5 by the time the browser takes over: the server's word stands. */}
              <p suppressHydrationWarning className="mt-1 text-[13px] leading-relaxed text-muted-foreground">
                {videoMeta(video, locale, campaignId)}
              </p>
              <div className="mt-3 text-[14px] @min-[720px]:mt-auto @min-[720px]:pt-4">
                <State
                  video={video}
                  admission={admission}
                  plan={plan}
                  busy={busy}
                  strong={video === first}
                />
              </div>
            </div>
          </div>
          {video.clips.length > 0 ? (
            <ClipTiles
              clips={video.clips}
              places={RUNNING_STATUSES.has(video.status) ? video.target_clip_count : 0}
              posters={posters}
            />
          ) : null}
        </li>
      ))}
    </ul>
  );
}

/** The clips of a video in one row, with the place of those still being made. */
export function ClipTiles({
  clips,
  places,
  posters,
}: {
  clips: Clip[];
  places: number;
  posters: Map<string, Stills>;
}) {
  return (
    <ul className="grid auto-cols-[108px] grid-flow-col items-end gap-2.5 @max-[719px]:auto-cols-[minmax(0,108px)] @max-[719px]:gap-2">
      {clips.map((clip) => (
        <li key={clip.id}>
          <ClipTile clip={clip} stills={posters.get(clip.id)} />
        </li>
      ))}
      {Array.from({ length: Math.max(0, places - clips.length) }, (_, index) => (
        <li key={index} aria-hidden="true" className="aspect-[9/16] rounded-(--radius-clip) border border-dashed border-border" />
      ))}
    </ul>
  );
}

function ClipTile({ clip, stills }: { clip: Clip; stills: Stills | undefined }) {
  const { t } = useI18n();
  const { kept, refused } = decisionOf(clip);
  const title = clip.title || t("clip.fallbackTitle", { index: clip.idx + 1 });
  const state = refused ? "refused" : kept === null ? "open" : "kept";
  return (
    <Link
      href={`/app/clips/${clip.id}` as Route}
      title={title}
      aria-label={`${title}, ${t(`ws.campaign.clips.${state}`).toLowerCase()}`}
      className="group/clip relative block rounded-(--radius-clip) outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
    >
      <Pile twice={clip.second_version !== null} open={state === "open"} other={stills?.other}>
        <span className="relative block">
          <ClipThumb
            url={stills?.shown}
            className={cn("w-full rounded-(--radius-clip)", refused && "opacity-35 group-hover/clip:opacity-70")}
          />
          <span className="absolute bottom-1.5 left-1.5 rounded-sm bg-film/90 px-1 py-0.5 text-[12px] leading-none font-medium text-film-foreground tabular-nums">
            {formatLength(clipSeconds(clip))}
          </span>
          {kept !== null ? (
            <span aria-hidden="true" className="absolute top-1.5 right-1.5 grid size-5 place-items-center rounded-full bg-ok text-background">
              <CheckIcon className="size-3.5" strokeWidth={3} />
            </span>
          ) : null}
        </span>
      </Pile>
    </Link>
  );
}

/** What is left to do about a video, or what it is doing. */
function State({
  video,
  admission,
  plan,
  busy,
  strong,
}: {
  video: VideoWithClips;
  admission: Admission;
  plan: PaywallPlan | null;
  busy: boolean;
  strong: boolean;
}) {
  const { t } = useI18n();
  const { clips } = video;
  if (RUNNING_STATUSES.has(video.status)) {
    if (video.status === "queued") return <VideoStatus status="queued" t={t} />;
    const phase = phaseOf(video.status, video.current_step);
    return (
      <p className="flex items-center gap-2">
        <LoaderCircleIcon aria-hidden="true" className="size-4 shrink-0 animate-spin text-primary motion-reduce:animate-none" />
        {[t(`monitor.phases.${phase}.label`), stepText(video.current_step, t)].filter(Boolean).join(" · ")}
      </p>
    );
  }
  if (video.status === "failed") {
    const again = nextStep(video.error_code) === "relaunch";
    const failure = describeJobFailure(video.error_code ?? "", video.error_message, t, admission.maxVideoMinutes);
    return (
      <div className="space-y-1.5">
        <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
          <VideoStatus status="failed" t={t} />
          {failure.title}
        </p>
        <p className="max-w-[60ch] text-[13px] leading-relaxed text-pretty text-muted-foreground">
          {failure.body} {again && busy ? t("ws.video.relaunchLater") : null}
        </p>
        {again && !busy ? (
          <div className="relative z-10 pt-1.5">
            <RetryVideo video={video} admission={admission} plan={plan} variant="outline" />
          </div>
        ) : null}
      </div>
    );
  }
  if (video.status !== "completed") return <VideoStatus status={video.status} t={t} />;
  if (clips.length === 0) return <Badge>{t("ws.home.none")}</Badge>;
  const open = clips.filter(clipIsOpen);
  if (open[0]) {
    return (
      <div className="space-y-2.5">
        <p>{clipsLeft(clips, t)}</p>
        <ButtonLink href={`/app/clips/${open[0].id}`} variant={strong ? "default" : "outline"} className="relative z-10">
          {open.length === clips.length
            ? t("ws.video.choose", { count: clips.length })
            : t("ws.video.chooseNext")}
        </ButtonLink>
      </div>
    );
  }
  const kept = clips.filter((clip) => decisionOf(clip).kept !== null).length;
  return (
    <p className="text-muted-foreground">
      {kept > 0 ? t("ws.home.kept", { count: kept, total: clips.length }) : t("ws.home.noneKept")}
    </p>
  );
}
