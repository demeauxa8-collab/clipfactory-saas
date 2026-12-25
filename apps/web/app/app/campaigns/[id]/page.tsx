import { notFound } from "next/navigation";
import { ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import { AddVideoButton, AddVideoForm } from "@/components/workspace/add-video-form";
import { ClipsTable } from "@/components/workspace/clips-table";
import { Counters } from "@/components/workspace/counters";
import { Page } from "@/components/workspace/page";
import { ButtonLink, EmptyBox, PageTitle, Section } from "@/components/workspace/parts";
import { PageHeader } from "@/components/workspace/shell";
import { UpgradeWall } from "@/components/workspace/upgrade-wall";
import { VideoFailure } from "@/components/workspace/video-failure";
import { VideoProgress } from "@/components/workspace/video-progress";
import { VideosTable } from "@/components/workspace/videos-table";
import { formatDate, formatLength, formatRelative } from "@/lib/i18n/format";
import { getI18n } from "@/lib/i18n/server";
import type { Translator } from "@/lib/i18n/translate";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { requireAccount } from "@/lib/workspace/account";
import type { Vote } from "@/lib/workspace/clip";
import {
  clipCount,
  CLIPS_PER_PAGE,
  countVotes,
  getCampaign,
  listClips,
  listVideos,
  type Campaign,
} from "@/lib/workspace/queries";
import { shortSource } from "@/lib/workspace/video";

type Props = {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ verdict?: string; page?: string; add?: string }>;
};

/** Videos shown before "show more": enough to see what is going on. */
const VIDEOS_SHOWN = 8;

export async function generateMetadata({ params }: Props) {
  const { id } = await params;
  const campaign = await getCampaign(id).catch(() => null);
  if (campaign) return { title: campaign.name };
  const { t } = await getI18n();
  return { title: t("campaign.metaTitle") };
}

export default async function CampaignPage({ params, searchParams }: Props) {
  const [{ id }, search] = await Promise.all([params, searchParams]);
  const vote: Vote | undefined =
    search.verdict === "good" || search.verdict === "bad" ? search.verdict : undefined;
  const page = Math.max(1, Math.trunc(Number(search.page)) || 1);

  const [{ locale, t }, account, campaign] = await Promise.all([getI18n(), requireAccount(), getCampaign(id)]);
  if (!campaign) notFound();
  const [videos, { clips, total }, votes] = await Promise.all([
    listVideos(id),
    listClips({ campaignId: id, vote }, page),
    countVotes(id),
  ]);

  const delivered = videos.reduce((sum, video) => sum + clipCount(video), 0);
  const running = videos.filter((video) => RUNNING_STATUSES.has(video.status));
  // The one being worked on, else the first in line.
  const current = running.findLast((video) => video.status !== "queued") ?? running.at(-1);
  const failed = videos[0]?.status === "failed" ? videos[0] : null;
  const seconds = videos.reduce(
    (sum, video) => sum + (video.status === "completed" ? Number(video.duration_seconds ?? 0) : 0),
    0,
  );
  const name = (number: number) => t("ws.campaign.videos.name", { number });
  const form = { campaignId: id, admission: account.admission, plan: account.starter };
  const base = `/app/campaigns/${id}`;

  return (
    <>
      <PageHeader
        campaignId={id}
        crumbs={[{ label: t("ws.home.title"), href: "/app" }, { label: campaign.name }]}
      />
      <Page>
        <PageTitle
          title={campaign.name}
          meta={
            <>
              {t("ws.campaign.createdOn", { date: formatDate(campaign.created_at, locale) })}
              {videos[0]
                ? ` · ${t("ws.campaign.lastVideo", { when: formatRelative(videos[0].queued_at, locale) })}`
                : null}
            </>
          }
          actions={videos.length > 0 ? <AddVideoButton {...form} defaultOpen={search.add === "1"} quiet={failed !== null} /> : null}
        />

        {videos.length === 0 ? (
          <Section id="first-video" title={t("ws.campaign.firstVideo")} meta={t("ws.campaign.firstVideoBody")}>
            <div className="max-w-[720px] rounded-md border border-border bg-surface p-5 max-md:p-4">
              <AddVideoForm {...form} />
            </div>
          </Section>
        ) : (
          <>
            <div className="mt-6 space-y-4">
              {current ? (
                <VideoProgress
                  key={current.id}
                  videoId={current.id}
                  initialStatus={current.status}
                  initialStep={current.current_step}
                  initialReady={clipCount(current)}
                  clipCount={current.target_clip_count}
                  title={name(current.number)}
                  meta={shortSource(current.source_url)}
                  detailHref={`/app/jobs/${current.id}`}
                  waitingBehind={running.length - 1}
                />
              ) : null}
              {failed ? (
                <VideoFailure
                  video={failed}
                  title={name(failed.number)}
                  admission={account.admission}
                  plan={account.starter}
                  maxVideoMinutes={account.maxVideoMinutes}
                />
              ) : null}
              {/* One video and no verdict: nothing to count yet, the clips come first. */}
              {delivered > 0 && (videos.length > 1 || votes.good + votes.bad > 0) ? (
              <Counters
                label={t("ws.campaign.summary")}
                items={[
                  {
                    label: t("ws.campaign.counters.videos"),
                    value: videos.length,
                    sub: seconds
                      ? t("ws.campaign.counters.analysed", { length: formatLength(seconds) })
                      : t("ws.campaign.counters.nothingAnalysed"),
                    href: "#videos",
                  },
                  {
                    label: t("ws.campaign.counters.clips"),
                    value: delivered,
                    sub: t("ws.campaign.counters.allClips"),
                    href: base,
                    active: !vote,
                  },
                  {
                    label: t("ws.campaign.counters.good"),
                    value: votes.good,
                    sub: t("ws.campaign.counters.byYou"),
                    href: `${base}?verdict=good`,
                    active: vote === "good",
                  },
                  {
                    label: t("ws.campaign.counters.bad"),
                    value: votes.bad,
                    sub: t("ws.campaign.counters.byYou"),
                    href: `${base}?verdict=bad`,
                    active: vote === "bad",
                  },
                ]}
              />
              ) : null}
            </div>

            <Section
              id="clips"
              title={vote ? t(`ws.campaign.counters.${vote}`) : t("ws.campaign.clips.title")}
              meta={
                total > CLIPS_PER_PAGE
                  ? t("ws.campaign.clips.range", {
                      from: (page - 1) * CLIPS_PER_PAGE + 1,
                      to: Math.min(page * CLIPS_PER_PAGE, total),
                      total,
                    })
                  : total > 0
                    ? t("ws.campaign.clips.total", { count: total })
                    : undefined
              }
            >
              {clips.length > 0 ? (
                <>
                  <ClipsTable
                    clips={clips}
                    sources={Object.fromEntries(
                      videos.map((video) => [
                        video.id,
                        { number: video.number, duration: Number(video.duration_seconds) || null },
                      ]),
                    )}
                    query={vote ? `?verdict=${vote}` : ""}
                    locked={account.downloadsLocked}
                    plan={account.starter}
                  />
                  <Pages base={base} vote={vote} page={page} total={total} t={t} />
                </>
              ) : (
                <EmptyBox
                  title={
                    delivered > 0 && vote
                      ? t("ws.campaign.clips.emptyFilter", { vote: t(`ws.campaign.counters.${vote}`) })
                      : t("ws.campaign.clips.emptyTitle")
                  }
                  action={
                    delivered > 0 ? (
                      <ButtonLink href={base} variant="outline">
                        {t("ws.campaign.clips.showAll")}
                      </ButtonLink>
                    ) : null
                  }
                >
                  {delivered > 0
                    ? null
                    : t(running.length > 0 ? "ws.campaign.clips.emptyRunning" : "ws.campaign.clips.emptyDone")}
                </EmptyBox>
              )}
              {/* After the clips: they are what sells the plan. */}
              {account.downloadsLocked && account.starter && delivered > 0 ? (
                <div className="mt-4">
                  <UpgradeWall plan={account.starter} />
                </div>
              ) : null}
            </Section>

            <Section
              id="videos"
              title={t("ws.campaign.videos.title")}
              meta={t("common.videos", { count: videos.length })}
            >
              <VideosTable videos={videos.slice(0, VIDEOS_SHOWN)} account={account} locale={locale} t={t} />
              {videos.length > VIDEOS_SHOWN ? (
                <details className="group mt-2">
                  <summary className="w-fit cursor-pointer rounded-sm py-1 text-[14px] font-medium outline-none group-open:mb-2 focus-visible:ring-2 focus-visible:ring-ring max-md:py-3">
                    {t("ws.campaign.videos.more", { count: videos.length - VIDEOS_SHOWN })}
                  </summary>
                  <VideosTable videos={videos.slice(VIDEOS_SHOWN)} account={account} locale={locale} t={t} />
                </details>
              ) : null}
            </Section>
          </>
        )}

        <Brief campaign={campaign} t={t} />
      </Page>
    </>
  );
}

function Pages({
  base,
  vote,
  page,
  total,
  t,
}: {
  base: string;
  vote?: Vote;
  page: number;
  total: number;
  t: Translator;
}) {
  const last = Math.ceil(total / CLIPS_PER_PAGE);
  if (last <= 1) return null;
  const href = (target: number) =>
    `${base}?${new URLSearchParams({ ...(vote ? { verdict: vote } : {}), page: String(target) })}#clips`;
  return (
    <nav className="mt-3 flex justify-end gap-2" aria-label={t("ws.campaign.clips.title")}>
      {page > 1 ? (
        <ButtonLink href={href(page - 1)} variant="outline" size="sm">
          <ChevronLeftIcon aria-hidden="true" />
          {t("ws.campaign.clips.previous")}
        </ButtonLink>
      ) : null}
      {page < last ? (
        <ButtonLink href={href(page + 1)} variant="outline" size="sm">
          {t("ws.campaign.clips.next")}
          <ChevronRightIcon aria-hidden="true" />
        </ButtonLink>
      ) : null}
    </nav>
  );
}

function Brief({ campaign, t }: { campaign: Campaign; t: Translator }) {
  const fields = [
    { label: t("campaign.fields.audience"), value: campaign.audience },
    { label: t("campaign.fields.goal"), value: campaign.goal },
    { label: t("campaign.fields.niche"), value: campaign.niche },
    { label: t("campaign.fields.tone"), value: campaign.tone },
    { label: t("campaign.fields.avoid"), value: campaign.avoid_topics?.join(", ") },
    { label: t("campaign.fields.hooks"), value: campaign.example_hooks?.join("\n") },
  ];
  const filled = fields.filter((field) => field.value);
  return (
    <Section id="brief" title={t("ws.campaign.brief.title")} meta={t("ws.campaign.brief.lead")}>
      {filled.length === 0 ? (
        <p className="text-[14px] text-muted-foreground">{t("ws.campaign.brief.allEmpty")}</p>
      ) : (
        <dl className="divide-y divide-border rounded-md border border-border bg-surface text-[14px]">
          {filled.map((field) => (
            <div key={field.label} className="grid grid-cols-[176px_minmax(0,1fr)] gap-x-4 px-4 py-3 max-md:grid-cols-1">
              <dt className="text-muted-foreground">{field.label}</dt>
              <dd className="max-w-[68ch] leading-relaxed whitespace-pre-line [overflow-wrap:anywhere]">{field.value}</dd>
            </div>
          ))}
        </dl>
      )}
    </Section>
  );
}
