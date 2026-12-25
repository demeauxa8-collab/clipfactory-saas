import { notFound } from "next/navigation";
import { StripeRefresh } from "@/components/product/stripe-refresh";
import { ClipsTable } from "@/components/workspace/clips-table";
import { Page } from "@/components/workspace/page";
import { ButtonLink, EmptyBox, PageTitle, Section, VideoStatus } from "@/components/workspace/parts";
import { PageHeader } from "@/components/workspace/shell";
import { UpgradeWall } from "@/components/workspace/upgrade-wall";
import { VideoFailure } from "@/components/workspace/video-failure";
import { VideoProgress } from "@/components/workspace/video-progress";
import { SourceLink } from "@/components/workspace/videos-table";
import { formatLength, formatRelative } from "@/lib/i18n/format";
import { getI18n } from "@/lib/i18n/server";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { requireAccount } from "@/lib/workspace/account";
import { getCampaign, getVideo, listClips, listVideos } from "@/lib/workspace/queries";
import { shortSource, sourceUrlAt } from "@/lib/workspace/video";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("job.metaTitle") };
}

/** One video: where its analysis is, why it failed, or the clips it gave. */
export default async function VideoPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const [{ locale, t }, account, video] = await Promise.all([getI18n(), requireAccount(), getVideo(id)]);
  if (!video) notFound();
  const [campaign, siblings, { clips }] = await Promise.all([
    video.campaign_id ? getCampaign(video.campaign_id) : null,
    video.campaign_id ? listVideos(video.campaign_id) : [],
    listClips({ jobIds: [id] }),
  ]);

  const number = siblings.find((sibling) => sibling.id === id)?.number ?? 1;
  const title = campaign ? t("ws.campaign.videos.name", { number }) : t("ws.video.noCampaign");
  const running = RUNNING_STATUSES.has(video.status);
  const stopped = video.status === "failed" || video.status === "canceled";

  return (
    <>
      <PageHeader
        campaignId={campaign?.id}
        crumbs={[
          { label: t("ws.home.title"), href: "/app" },
          ...(campaign ? [{ label: campaign.name, href: `/app/campaigns/${campaign.id}` }] : []),
          { label: title },
        ]}
      />
      <Page>
        <PageTitle
          title={title}
          status={<VideoStatus status={video.status} t={t} />}
          meta={[
            t("ws.video.launched", { when: formatRelative(video.queued_at, locale) }),
            video.duration_seconds
              ? t("ws.video.length", { length: formatLength(Number(video.duration_seconds)) })
              : null,
            t("ws.video.requested", { count: video.target_clip_count }),
            video.credits_charged ? t("ws.video.charged", { count: video.credits_charged }) : null,
          ]
            .filter(Boolean)
            .join(" · ")}
        />
        <SourceLink url={sourceUrlAt(video.source_url)} label={shortSource(video.source_url)} />

        <div className="mt-6 space-y-4">
          {running ? (
            <VideoProgress
              videoId={video.id}
              initialStatus={video.status}
              initialStep={video.current_step}
              initialReady={clips.length}
              clipCount={video.target_clip_count}
              title={t("ws.video.progress")}
            />
          ) : null}
          {stopped ? (
            <VideoFailure
              video={video}
              admission={account.admission}
              plan={account.starter}
              maxVideoMinutes={account.maxVideoMinutes}
            />
          ) : null}
          {/* Paid in another tab, or the tab was closed too soon: these files may be theirs already. */}
          {account.downloadsLocked && account.openedCheckout ? <StripeRefresh /> : null}
          {account.downloadsLocked && account.starter && clips.length > 0 && !running ? (
            <UpgradeWall plan={account.starter} />
          ) : null}
        </div>

        {clips.length > 0 ? (
          <Section
            id="clips"
            title={t("ws.campaign.clips.title")}
            meta={t("ws.campaign.clips.total", { count: clips.length })}
          >
            <ClipsTable
              clips={clips}
              sources={{ [video.id]: { number, duration: Number(video.duration_seconds) || null } }}
              locked={account.downloadsLocked}
              plan={account.starter}
            />
          </Section>
        ) : video.status === "completed" ? (
          <EmptyBox
            title={t("job.empty.completedTitle")}
            action={
              campaign ? (
                <ButtonLink href={`/app/campaigns/${campaign.id}?add=1`}>{t("ws.video.another")}</ButtonLink>
              ) : null
            }
          >
            {t("job.empty.completedBody")}
          </EmptyBox>
        ) : null}
      </Page>
    </>
  );
}
