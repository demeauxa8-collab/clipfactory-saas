import { notFound } from "next/navigation";
import { Page } from "@/components/workspace/page";
import { PageTitle } from "@/components/workspace/parts";
import { RefreshWhile } from "@/components/workspace/refresh-while";
import { PageHeader } from "@/components/workspace/shell";
import { VideoList } from "@/components/workspace/video-list";
import { formatRelative } from "@/lib/i18n/format";
import { getI18n } from "@/lib/i18n/server";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { requireAccount } from "@/lib/workspace/account";
import { getCampaign, getSeries, listVideos } from "@/lib/workspace/queries";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("series.metaTitle") };
}

/** Videos sent together, in the order they are made. */
export default async function SeriesPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const [{ locale, t }, account, series] = await Promise.all([getI18n(), requireAccount(), getSeries(id)]);
  if (!series) notFound();
  const [campaign, { videos, total }] = await Promise.all([
    getCampaign(series.campaign_id),
    listVideos({ seriesId: id }),
  ]);
  const running = videos.some((video) => RUNNING_STATUSES.has(video.status));
  const parent = campaign?.origin === "owner" ? campaign : null;
  const title = t("ws.series.title", { count: total });

  return (
    <>
      <PageHeader
        campaignId={parent?.id}
        crumbs={[
          { label: t("ws.home.title"), href: "/app" },
          ...(parent ? [{ label: parent.name, href: `/app/campaigns/${parent.id}` }] : []),
          { label: title },
        ]}
      />
      <Page>
        <RefreshWhile moving={running} />
        <PageTitle
          title={title}
          meta={
            running ? t("ws.series.order") : t("ws.video.launched", { when: formatRelative(series.created_at, locale) })
          }
        />
        <div className="mt-6">
          <VideoList
            videos={videos}
            admission={account.admission}
            plan={account.starter}
            busy={running}
            campaignId={series.campaign_id}
          />
        </div>
      </Page>
    </>
  );
}
