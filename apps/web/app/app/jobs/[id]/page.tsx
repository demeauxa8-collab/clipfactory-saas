import { notFound } from "next/navigation";
import { StripeRefresh } from "@/components/product/stripe-refresh";
import { ClipWall } from "@/components/workspace/clip-wall";
import { Page } from "@/components/workspace/page";
import { ButtonLink, EmptyBox, PageTitle, Section, VideoStatus } from "@/components/workspace/parts";
import { PageHeader } from "@/components/workspace/shell";
import { SourceLink } from "@/components/workspace/source-link";
import { VideoThumb } from "@/components/workspace/thumb";
import { UpgradeWall } from "@/components/workspace/upgrade-wall";
import { VideoBrief } from "@/components/workspace/video-brief";
import { VideoDossier } from "@/components/workspace/video-dossier";
import { VideoFailure } from "@/components/workspace/video-failure";
import { VideoProgress } from "@/components/workspace/video-progress";
import { formatLength, formatRelative, inOneLine } from "@/lib/i18n/format";
import { getI18n } from "@/lib/i18n/server";
import { fellShort } from "@/lib/job-failure";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { requireAccount } from "@/lib/workspace/account";
import { clipsLeft, decisionOf, isOpen } from "@/lib/workspace/clip";
import { usualMinutes } from "@/lib/workspace/pace";
import { phaseOf } from "@/lib/workspace/progress";
import { getCampaign, getVideo, listClips, runningVideo } from "@/lib/workspace/queries";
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
  const [{ locale, t }, account, video, other] = await Promise.all([
    getI18n(),
    requireAccount(),
    getVideo(id),
    runningVideo(),
  ]);
  if (!video) notFound();
  const [campaign, { clips }, minutes] = await Promise.all([
    video.campaign_id ? getCampaign(video.campaign_id) : null,
    listClips({ jobIds: [id] }),
    usualMinutes(),
  ]);

  const source = shortSource(video.source_url);
  const title = video.source_title ?? source;
  const running = RUNNING_STATUSES.has(video.status);
  const stopped = fellShort(video);
  // A campaign made for this video is the video: only one its owner opened is a place of its own.
  const parent = campaign?.origin === "owner" ? campaign : null;
  const open = clips.filter((clip) => isOpen(decisionOf(clip)));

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
          video.posting_brief || video.dossier || running ? (
            <div className="space-y-10">
              {video.posting_brief ? (
                <VideoBrief
                  videoId={video.id}
                  brief={video.posting_brief}
                  rules={video.posting_rules}
                  running={running}
                  clips={clips.length}
                  t={t}
                />
              ) : null}
              {video.dossier ? (
                <VideoDossier videoId={video.id} found={video.dossier} />
              ) : running ? (
                <p className="text-[14px] leading-relaxed text-muted-foreground">{t("ws.dossier.waiting")}</p>
              ) : null}
            </div>
          ) : undefined
        }
      >
        <PageTitle
          media={<VideoThumb source={video.source_url} className="w-32 rounded-md max-md:hidden" />}
          title={title}
          status={video.status === "completed" ? null : <VideoStatus status={running ? phaseOf(video.status, video.current_step) : video.status} t={t} />}
          meta={
            <>
              {inOneLine([
                t("ws.video.launched", { when: formatRelative(video.queued_at, locale) }),
                video.source_channel,
                video.duration_seconds ? formatLength(Number(video.duration_seconds)) : null,
              ])}
              <span className="block">
                <SourceLink url={sourceUrlAt(video.source_url)} label={source} />
              </span>
            </>
          }
          actions={
            open[0] && !running ? (
              <ButtonLink href={`/app/clips/${open[0].id}`} size="lg" className="max-md:w-full">
                {open.length < clips.length
                  ? t("ws.video.chooseNext")
                  : t("ws.video.choose", { count: clips.length })}
              </ButtonLink>
            ) : null
          }
        />

        {running || stopped ? (
          <div className="mt-6">
            {running ? (
              <VideoProgress
                videoId={video.id}
                shown={{ status: video.status, step: video.current_step, ready: clips.length }}
                clipCount={video.target_clip_count}
                minutes={minutes}
                writesTo={account.letters ? account.email : null}
              />
            ) : (
              <VideoFailure video={video} admission={account.admission} plan={account.starter} busy={other !== null} />
            )}
          </div>
        ) : null}

        {clips.length > 0 ? (
          <Section
            id="clips"
            title={t("ws.campaign.clips.title")}
            meta={clipsLeft(clips, t)}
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
            {account.starter && !running ? <UpgradeWall plan={account.starter} clips={clips.length} /> : null}
          </div>
        ) : null}
      </Page>
    </>
  );
}
