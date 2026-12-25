"use client";

import Link from "next/link";
import type { Route } from "next";
import { CheckIcon, LoaderCircleIcon } from "lucide-react";
import { Badge, ButtonLink, VideoStatus } from "@/components/workspace/parts";
import { ClipThumb, VideoThumb } from "@/components/workspace/thumb";
import { useI18n } from "@/lib/i18n/client";
import { formatLength, formatRelative } from "@/lib/i18n/format";
import { describeJobFailure } from "@/lib/job-failure";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { cn } from "@/lib/utils";
import { clipSeconds, decisionOf, isOpen, type Decision } from "@/lib/workspace/clip";
import { usePosters } from "@/lib/workspace/posters";
import { phaseOf, stepText } from "@/lib/workspace/progress";
import type { VideoWithClips } from "@/lib/workspace/queries";
import { shortSource } from "@/lib/workspace/video";

type Clip = VideoWithClips["clips"][number] & Decision;

/**
 * Every video beside the clips it gave: one long picture, its tall ones. Last sent first,
 * so nothing moves when something is decided.
 */
export function VideoList({
  videos,
  maxVideoMinutes,
  campaignId,
}: {
  videos: VideoWithClips[];
  maxVideoMinutes: number | null;
  /** The campaign the page is about: not said again on every line. */
  campaignId?: string;
}) {
  const { locale, t } = useI18n();
  const posters = usePosters(videos.flatMap((video) => video.clips.map((clip) => clip.id)));
  const rows = videos.map((video) => ({ video, clips: video.clips.map((clip) => ({ ...clip, ...decisionOf(clip) })) }));
  const first = rows.find(({ clips }) => clips.some(isOpen));

  return (
    <ul className="@container divide-y divide-border border-t border-border">
      {rows.map(({ video, clips }) => {
        const making = RUNNING_STATUSES.has(video.status) && video.status !== "queued";
        const empty = making ? Math.max(0, video.target_clip_count - clips.length) : 0;
        return (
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
                    {video.source_title ?? shortSource(video.source_url)}
                  </Link>
                </h2>
                {/* "4 min ago" may be 5 by the time the browser takes over: the server's word stands. */}
                <p suppressHydrationWarning className="mt-1 text-[13px] leading-relaxed text-muted-foreground">
                  {[
                    video.source_channel,
                    video.duration_seconds ? formatLength(Number(video.duration_seconds)) : null,
                    formatRelative(video.queued_at, locale),
                    video.campaigns?.origin === "owner" && video.campaigns.id !== campaignId ? video.campaigns.name : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
                <div className="mt-3 text-[14px] @min-[720px]:mt-auto @min-[720px]:pt-4">
                  <State video={video} clips={clips} maxVideoMinutes={maxVideoMinutes} strong={video === first?.video} />
                </div>
              </div>
            </div>
            {clips.length + empty > 0 ? (
              <ul className="grid auto-cols-[108px] grid-flow-col gap-2.5 @max-[719px]:auto-cols-[minmax(0,108px)] @max-[719px]:gap-2">
                {clips.map((clip) => (
                  <li key={clip.id}>
                    <ClipTile clip={clip} poster={posters.get(clip.id)} />
                  </li>
                ))}
                {Array.from({ length: empty }, (_, index) => (
                  // The place of a clip that is still being made.
                  <li key={index} aria-hidden="true" className="aspect-[9/16] rounded-md border border-dashed border-border" />
                ))}
              </ul>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

function ClipTile({ clip, poster }: { clip: Clip; poster: string | null | undefined }) {
  const { t } = useI18n();
  const title = clip.title || t("clip.fallbackTitle", { index: clip.idx + 1 });
  const state = clip.refused ? "refused" : clip.kept === null ? "open" : "kept";
  return (
    <Link
      href={`/app/clips/${clip.id}` as Route}
      title={title}
      aria-label={`${title}, ${t(`ws.campaign.clips.${state}`).toLowerCase()}`}
      className="group/clip relative block rounded-md outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
    >
      <ClipThumb
        url={poster}
        className={cn(
          "w-full rounded-md transition-opacity duration-150 ease-out group-hover/clip:opacity-85",
          clip.refused && "opacity-35 group-hover/clip:opacity-70",
        )}
      />
      <span className="absolute bottom-1.5 left-1.5 rounded-sm bg-film/80 px-1 py-0.5 text-[12px] leading-none font-medium text-film-foreground tabular-nums">
        {formatLength(clipSeconds(clip))}
      </span>
      {clip.kept !== null ? (
        <span aria-hidden="true" className="absolute top-1.5 right-1.5 grid size-5 place-items-center rounded-full bg-ok text-background">
          <CheckIcon className="size-3.5" strokeWidth={3} />
        </span>
      ) : null}
    </Link>
  );
}

/** What is left to do about a video, or what it is doing. */
function State({
  video,
  clips,
  maxVideoMinutes,
  strong,
}: {
  video: VideoWithClips;
  clips: Clip[];
  maxVideoMinutes: number | null;
  strong: boolean;
}) {
  const { t } = useI18n();
  if (RUNNING_STATUSES.has(video.status)) {
    if (video.status === "queued") return <VideoStatus status="queued" t={t} />;
    const phase = phaseOf(video.status, video.current_step);
    return (
      <p className="flex items-center gap-2">
        <LoaderCircleIcon aria-hidden="true" className="size-4 shrink-0 animate-spin text-primary motion-reduce:animate-none" />
        {stepText(video.current_step, t) ?? t(`monitor.phases.${phase}.description`)}
      </p>
    );
  }
  if (video.status === "failed")
    return (
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <VideoStatus status="failed" t={t} />
        {describeJobFailure(video.error_code ?? "", video.error_message, t, maxVideoMinutes).title}
      </div>
    );
  if (video.status !== "completed") return <VideoStatus status={video.status} t={t} />;
  if (clips.length === 0) return <Badge>{t("ws.home.none")}</Badge>;
  const open = clips.filter(isOpen);
  if (open[0])
    return (
      <ButtonLink href={`/app/clips/${open[0].id}`} variant={strong ? "default" : "outline"} className="relative z-10">
        {clips.length === 1 ? t("ws.home.see") : t("ws.home.choose", { count: open.length })}
      </ButtonLink>
    );
  const kept = clips.filter((clip) => clip.kept !== null).length;
  return (
    <p className="text-muted-foreground">
      {kept > 0 ? t("ws.home.kept", { count: kept, total: clips.length }) : t("ws.home.noneKept")}
    </p>
  );
}
