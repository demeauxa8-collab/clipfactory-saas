import { notFound } from "next/navigation";
import { StripeRefresh } from "@/components/product/stripe-refresh";
import { ClipWall } from "@/components/workspace/clip-wall";
import { Page } from "@/components/workspace/page";
import { ButtonLink, EmptyBox, PageTitle, Section, VideoStatus } from "@/components/workspace/parts";
import { PageHeader } from "@/components/workspace/shell";
import { VideoThumb } from "@/components/workspace/thumb";
import { UpgradeWall } from "@/components/workspace/upgrade-wall";
import { VideoDossier } from "@/components/workspace/video-dossier";
import { VideoFailure } from "@/components/workspace/video-failure";
import { VideoProgress } from "@/components/workspace/video-progress";
import { SourceLink } from "@/components/workspace/videos-table";
import { formatLength, formatRelative } from "@/lib/i18n/format";
import { getI18n } from "@/lib/i18n/server";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { requireAccount } from "@/lib/workspace/account";
import { decisionOf } from "@/lib/workspace/clip";
import { getCampaign, getVideo, listClips } from "@/lib/workspace/queries";
import { shortSource, sourceUrlAt } from "@/lib/workspace/video";

type Props = { params: Promise<{ id: string }> };

export async function generateMetadata({ params }: Props) {
  const [{ id }, { t }] = await Promise.all([params, getI18n()]);
  const video = await getVideo(id).catch(() => null);
  return { title: video?.source_title ?? t("job.metaTitle") };
}

/** One video: where it is, the clips it gave, and what was understood of it. */
export default async function VideoPage({ params }: Props) {
  const { id } = await params;
  const [{ locale, t }, account, video] = await Promise.all([getI18n(), requireAccount(), getVideo(id)]);
  if (!video) notFound();
  const [campaign, { clips }] = await Promise.all([
    video.campaign_id ? getCampaign(video.campaign_id) : null,
    listClips({ jobIds: [id] }),
  ]);

  const source = shortSource(video.source_url);
  const title = video.source_title ?? source;
  const running = RUNNING_STATUSES.has(video.status);
  const stopped = video.status === "failed" || video.status === "canceled";
  // A campaign made for this video is the video: only one its owner opened is a place of its own.
  const parent = campaign?.origin === "owner" ? campaign : null;
  const decisions = clips.map(decisionOf);
  const next = clips.find((_, index) => decisions[index]!.kept === null && !decisions[index]!.refused);
  const open = decisions.filter((decision) => decision.kept === null && !decision.refused).length;
  const kept = decisions.filter((decision) => decision.kept !== null).length;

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
      <Page
        aside={
          video.dossier ? (
            <VideoDossier videoId={video.id} found={video.dossier} />
          ) : running ? (
            <p className="text-[14px] leading-relaxed text-muted-foreground">{t("ws.dossier.waiting")}</p>
          ) : undefined
        }
      >
        <PageTitle
          media={<VideoThumb source={video.source_url} className="w-32 rounded-md max-md:hidden" />}
          title={title}
          status={video.status === "completed" ? null : <VideoStatus status={video.status} t={t} />}
          meta={
            <>
              {[
                video.source_channel,
                video.duration_seconds ? formatLength(Number(video.duration_seconds)) : null,
                t("ws.video.launched", { when: formatRelative(video.queued_at, locale) }),
              ]
                .filter(Boolean)
                .join(" · ")}
              <span className="block">
                <SourceLink url={sourceUrlAt(video.source_url)} label={source} />
              </span>
            </>
          }
          actions={
            next && !running ? (
              <ButtonLink href={`/app/clips/${next.id}`} size="lg" className="max-md:w-full">
                {t(kept + open < clips.length || kept > 0 ? "ws.video.chooseNext" : "ws.video.choose")}
              </ButtonLink>
            ) : null
          }
        />

        {running || stopped ? (
          <div className="mt-6">
            {running ? (
              <VideoProgress
                videoId={video.id}
                initialStatus={video.status}
                initialStep={video.current_step}
                initialReady={clips.length}
                clipCount={video.target_clip_count}
                title={t("ws.video.progress")}
              />
            ) : (
              <VideoFailure
                video={video}
                admission={account.admission}
                plan={account.starter}
                maxVideoMinutes={account.maxVideoMinutes}
              />
            )}
          </div>
        ) : null}

        {clips.length > 0 ? (
          <Section
            id="clips"
            title={t("ws.campaign.clips.title")}
            meta={[
              open > 0 ? t("ws.bench.clipsLeft", { count: open }) : null,
              kept > 0 ? t("ws.bench.clipsKept", { count: kept }) : null,
            ]
              .filter(Boolean)
              .join(", ")}
          >
            <ClipWall clips={clips} locked={account.downloadsLocked} plan={account.starter} />
          </Section>
        ) : video.status === "completed" ? (
          <div className="mt-6">
            <EmptyBox
              title={t("job.empty.completedTitle")}
              action={<ButtonLink href="/app">{t("ws.video.another")}</ButtonLink>}
            >
              {t("job.empty.completedBody")}
            </EmptyBox>
          </div>
        ) : null}

        {/* After the clips: they are what sells the plan. */}
        {account.downloadsLocked && clips.length > 0 ? (
          <div className="mt-8 space-y-4">
            {/* Paid in another tab, or the tab was closed too soon: these files may be theirs already. */}
            {account.openedCheckout ? <StripeRefresh /> : null}
            {account.starter && !running ? <UpgradeWall plan={account.starter} /> : null}
          </div>
        ) : null}
      </Page>
    </>
  );
}
