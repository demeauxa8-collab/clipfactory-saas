"use client";

import Link from "next/link";
import type { Route } from "next";
import { VideoThumb } from "@/components/workspace/thumb";
import { ClipTiles, videoMeta, videoTitle } from "@/components/workspace/video-list";
import { VideoProgress } from "@/components/workspace/video-progress";
import { useI18n } from "@/lib/i18n/client";
import { usePosters } from "@/lib/workspace/posters";
import type { VideoWithClips } from "@/lib/workspace/queries";

/**
 * Videos are made one at a time: the one being made stands where the next link will
 * go, so there is never a field that would only refuse.
 */
export function VideoSlot({
  video,
  others,
  minutes,
  writesTo,
  last,
  waiting,
}: {
  video: VideoWithClips;
  /** Videos sent with it that come after. */
  others: number;
  /** How long a video usually takes. */
  minutes: number | null;
  /** Where an e-mail goes when it is over, null when none leaves. */
  writesTo: string | null;
  /** The account cannot send another one after it. */
  last: boolean;
  /** Somebody came with a link from the site: it stays in the address, and the field takes it when it comes back. */
  waiting: boolean;
}) {
  const { locale, t } = useI18n();
  const posters = usePosters(video.clips);
  return (
    <section aria-labelledby="slot" className="@container mb-10 overflow-hidden rounded-xl border border-border bg-surface max-md:mb-8">
      <div className="grid gap-x-8 gap-y-4 p-5 max-md:p-4 @min-[720px]:grid-cols-[minmax(0,1fr)_auto]">
        <div className="group relative flex gap-4 max-md:gap-3">
          <VideoThumb source={video.source_url} className="w-32 self-start rounded-md max-md:w-24" />
          <div className="min-w-0 flex-1">
            <h2 id="slot" className="text-[17px] leading-snug font-semibold tracking-[-0.01em] max-md:text-[15px]">
              <Link
                href={`/app/jobs/${video.id}` as Route}
                className="line-clamp-2 outline-none [overflow-wrap:anywhere] after:absolute after:inset-0 after:rounded-md group-hover:underline group-hover:underline-offset-4 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-offset-4 focus-visible:after:ring-offset-surface"
              >
                {videoTitle(video)}
              </Link>
            </h2>
            <p suppressHydrationWarning className="mt-1 text-[13px] leading-relaxed text-muted-foreground">
              {videoMeta(video, locale)}
            </p>
          </div>
        </div>
        {video.clips.length > 0 ? (
          <ClipTiles clips={video.clips} places={video.target_clip_count} posters={posters} />
        ) : null}
      </div>
      <VideoProgress
        key={video.id}
        bare
        videoId={video.id}
        shown={{ status: video.status, step: video.current_step, ready: video.clips.length }}
        clipCount={video.target_clip_count}
        minutes={minutes}
        writesTo={writesTo}
        then={
          others > 0 && video.series_id ? (
            <Link
              href={`/app/series/${video.series_id}` as Route}
              className="rounded-sm underline underline-offset-4 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              {t("ws.home.then", { count: others })}
            </Link>
          ) : last ? null : (
            t(waiting ? "ws.video.nextWaits" : "ws.video.next")
          )
        }
      />
    </section>
  );
}
