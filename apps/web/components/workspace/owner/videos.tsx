import { ExternalLinkIcon } from "lucide-react";
import { Section, VideoStatus } from "@/components/workspace/parts";
import { FirstLines } from "@/components/workspace/owner/first-lines";
import { dollars } from "@/components/workspace/owner/money";
import { VideoThumb } from "@/components/workspace/thumb";
import type { Locale } from "@/lib/i18n/config";
import { formatRelative, inOneLine } from "@/lib/i18n/format";
import type { Translator } from "@/lib/i18n/translate";
import { describeJobFailure } from "@/lib/job-failure";
import { shortSource } from "@/lib/workspace/video";
import type { OwnerVideo } from "@/lib/workspace/owner";

/** What people sent last, whatever came of it. */
export function OwnerVideos({ videos, locale, t }: { videos: OwnerVideo[]; locale: Locale; t: Translator }) {
  return (
    <Section id="videos" title={t("ws.admin.videos.title")}>
      {videos.length === 0 ? (
        <p className="border-y border-border py-5 text-[14px] text-muted-foreground">{t("ws.admin.videos.none")}</p>
      ) : (
        <FirstLines
          more={(count) => t("ws.admin.more", { count })}
          lines={videos.map((video) => (
            <li key={video.id} className="flex items-center gap-4 py-3.5 max-md:items-start max-md:gap-3">
              <VideoThumb source={video.source_url} className="w-24 rounded-md max-md:w-20" />
              <div className="min-w-0 flex-1">
                <a
                  href={video.source_url}
                  target="_blank"
                  rel="noreferrer"
                  className="relative flex w-fit max-w-full items-center gap-1.5 rounded-sm text-[15px] font-medium outline-none after:absolute after:inset-x-0 after:-inset-y-2.5 hover:underline hover:underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <span className="truncate">{video.source_title ?? shortSource(video.source_url)}</span>
                  <ExternalLinkIcon aria-hidden="true" className="size-3.5 shrink-0 text-muted-foreground" />
                </a>
                <p className="mt-0.5 text-[13px] text-muted-foreground [overflow-wrap:anywhere]">
                  {inOneLine([video.email, formatRelative(video.queued_at, locale)])}
                </p>
                <p className="text-[13px] text-muted-foreground">
                  {video.status === "failed"
                    ? describeJobFailure(video.error_code ?? "", video.error_message, t).title
                    : inOneLine([
                        video.clips > 0 && t("ws.admin.people.clips", { count: video.clips }),
                        video.cost_cents !== null && t("ws.admin.videos.cost", { cost: dollars(video.cost_cents, locale) }),
                      ])}
                </p>
                <p className="mt-1.5 md:hidden">
                  <VideoStatus status={video.status} t={t} />
                </p>
              </div>
              <span className="max-md:hidden">
                <VideoStatus status={video.status} t={t} />
              </span>
            </li>
          ))}
        />
      )}
    </Section>
  );
}
