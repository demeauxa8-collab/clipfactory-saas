import { notFound } from "next/navigation";
import { ClipsTable } from "@/components/workspace/clips-table";
import { Page } from "@/components/workspace/page";
import { EmptyBox, PageTitle, Section } from "@/components/workspace/parts";
import { PageHeader } from "@/components/workspace/shell";
import { VideoProgress } from "@/components/workspace/video-progress";
import { VideosTable } from "@/components/workspace/videos-table";
import { formatDate } from "@/lib/i18n/format";
import { getI18n } from "@/lib/i18n/server";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { requireAccount } from "@/lib/workspace/account";
import { clipCount, getCampaign, getSeries, listClips, listVideos } from "@/lib/workspace/queries";
import { shortSource } from "@/lib/workspace/video";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("series.metaTitle") };
}

/** Videos launched together: what each one is doing, then all their clips. */
export default async function SeriesPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const [{ locale, t }, account, series] = await Promise.all([getI18n(), requireAccount(), getSeries(id)]);
  if (!series) notFound();
  const [campaign, all] = await Promise.all([getCampaign(series.campaign_id), listVideos(series.campaign_id)]);
  const videos = all
    .filter((video) => video.series_id === id)
    .sort((a, b) => (a.series_position ?? 0) - (b.series_position ?? 0));
  const { clips } = await listClips({ jobIds: videos.map((video) => video.id) });

  const running = videos.filter((video) => RUNNING_STATUSES.has(video.status));
  const current = running.find((video) => video.status !== "queued") ?? running[0];
  const title = t("ws.series.title", { count: videos.length });

  return (
    <>
      <PageHeader
        campaignId={series.campaign_id}
        crumbs={[
          { label: t("ws.home.title"), href: "/app" },
          ...(campaign ? [{ label: campaign.name, href: `/app/campaigns/${campaign.id}` }] : []),
          { label: title },
        ]}
      />
      <Page>
        <PageTitle title={title} meta={`${formatDate(series.created_at, locale)} · ${t("ws.series.order")}`} />
        {current ? (
          <div className="mt-6">
            <VideoProgress
              key={current.id}
              videoId={current.id}
              initialStatus={current.status}
              initialStep={current.current_step}
              initialReady={clipCount(current)}
              clipCount={current.target_clip_count}
              title={t("ws.campaign.videos.name", { number: current.number })}
              meta={shortSource(current.source_url)}
              detailHref={`/app/jobs/${current.id}`}
              waitingBehind={running.length - 1}
            />
          </div>
        ) : null}
        <Section id="videos" title={t("ws.campaign.videos.title")}>
          <VideosTable videos={videos} account={account} locale={locale} t={t} linkSeries={false} />
        </Section>
        <Section
          id="clips"
          title={t("ws.campaign.clips.title")}
          meta={clips.length ? t("ws.campaign.clips.total", { count: clips.length }) : undefined}
        >
          {clips.length > 0 ? (
            <ClipsTable
              clips={clips}
              sources={Object.fromEntries(
                videos.map((video) => [
                  video.id,
                  { number: video.number, duration: Number(video.duration_seconds) || null },
                ]),
              )}
              locked={account.downloadsLocked}
              plan={account.starter}
            />
          ) : (
            <EmptyBox title={t("ws.campaign.clips.emptyTitle")}>
              {running.length ? t("series.empty") : t("job.empty.completedBody")}
            </EmptyBox>
          )}
        </Section>
      </Page>
    </>
  );
}
