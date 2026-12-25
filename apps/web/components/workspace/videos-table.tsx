import Link from "next/link";
import type { Route } from "next";
import { ExternalLinkIcon } from "lucide-react";
import { VideoStatus } from "@/components/workspace/parts";
import { VideoThumb } from "@/components/workspace/thumb";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/workspace/ui/table";
import { RetryButton } from "@/components/workspace/video-failure";
import type { Locale } from "@/lib/i18n/config";
import { formatLength, formatRelative } from "@/lib/i18n/format";
import type { Translator } from "@/lib/i18n/translate";
import { describeJobFailure } from "@/lib/job-failure";
import type { Account } from "@/lib/workspace/account";
import { clipCount, type NumberedVideo } from "@/lib/workspace/queries";
import { shortSource, sourceUrlAt } from "@/lib/workspace/video";

export function VideosTable({
  videos,
  account,
  locale,
  t,
  linkSeries = true,
}: {
  videos: NumberedVideo[];
  account: Account;
  locale: Locale;
  t: Translator;
  linkSeries?: boolean;
}) {
  return (
    <Table>
      <TableHeader className="max-md:sr-only">
        <TableRow>
          <TableHead>{t("ws.campaign.videos.columns.video")}</TableHead>
          <TableHead className="w-[96px] text-right max-md:hidden">{t("ws.campaign.videos.columns.length")}</TableHead>
          <TableHead className="w-[72px] text-right max-md:hidden">{t("ws.campaign.videos.columns.clips")}</TableHead>
          <TableHead className="w-[88px] text-right max-lg:hidden">{t("ws.campaign.videos.columns.credits")}</TableHead>
          <TableHead className="w-[136px] max-lg:hidden">{t("ws.campaign.videos.columns.added")}</TableHead>
          <TableHead className="w-[30%] max-md:w-[136px]">{t("ws.campaign.videos.columns.state")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {videos.map((video) => {
          const name = t("ws.campaign.videos.name", { number: video.number });
          const source = sourceUrlAt(video.source_url);
          const failed = video.status === "failed";
          const length = video.duration_seconds ? formatLength(Number(video.duration_seconds)) : null;
          const clips = clipCount(video);
          return (
            <TableRow key={video.id}>
              <TableCell>
                <div className="flex items-center gap-3 max-md:items-start">
                  <VideoThumb source={video.source_url} className="w-20 max-md:w-16" />
                  <div className="min-w-0">
                    <span className="flex min-w-0 flex-wrap items-baseline gap-x-2">
                      <Link
                        href={`/app/jobs/${video.id}` as Route}
                        className="rounded-sm text-[14px] font-medium outline-none hover:underline hover:underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring max-md:py-1"
                      >
                        {name}
                      </Link>
                      {linkSeries && video.series_id ? (
                        <Link
                          href={`/app/series/${video.series_id}` as Route}
                          className="rounded-sm text-[12px] text-muted-foreground underline underline-offset-4 outline-none max-md:py-2 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                        >
                          {t("ws.campaign.videos.inSeries")}
                        </Link>
                      ) : null}
                    </span>
                    <SourceLink url={source} label={shortSource(video.source_url)} />
                    <span className="mt-0.5 block text-[12px] text-muted-foreground md:hidden">
                      {[length, clips ? t("common.clips", { count: clips }) : null].filter(Boolean).join(" · ")}
                    </span>
                  </div>
                </div>
              </TableCell>
              <TableCell className="text-right tabular-nums max-md:hidden">{length ?? "–"}</TableCell>
              <TableCell className="text-right tabular-nums max-md:hidden">{clips}</TableCell>
              <TableCell className="text-right tabular-nums max-lg:hidden">{video.credits_charged ?? 0}</TableCell>
              <TableCell className="max-lg:hidden">{formatRelative(video.queued_at, locale)}</TableCell>
              <TableCell className="max-md:w-[136px]">
                <div className="flex flex-col items-start gap-1.5">
                  <VideoStatus status={video.status} t={t} />
                  {failed ? (
                    <>
                      <span className="leading-snug text-foreground">
                        {
                          describeJobFailure(video.error_code ?? "", video.error_message, t, account.maxVideoMinutes)
                            .title
                        }
                      </span>
                      <RetryButton video={video} name={name} admission={account.admission} plan={account.starter} />
                    </>
                  ) : null}
                </div>
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}

export function SourceLink({ url, label }: { url: string | null; label: string }) {
  if (!url) return <span className="block truncate text-[12px] text-muted-foreground">{label}</span>;
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      className="inline-flex max-w-full items-center gap-1 rounded-sm text-[12px] text-muted-foreground outline-none hover:text-foreground hover:underline hover:underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring max-md:py-1.5"
    >
      <span className="truncate">{label}</span>
      <ExternalLinkIcon aria-hidden="true" className="size-3 shrink-0" />
    </a>
  );
}
