import type { Route } from "next";
import { notFound, redirect } from "next/navigation";
import { ClipWall } from "@/components/workspace/clip-wall";
import { LaunchButton, LaunchForm } from "@/components/workspace/launch-form";
import { Page } from "@/components/workspace/page";
import { Pages, pageNumber } from "@/components/workspace/pages";
import { ButtonLink, Disclosure, EmptyBox, PageTitle, Section } from "@/components/workspace/parts";
import { RefreshWhile } from "@/components/workspace/refresh";
import { PageHeader } from "@/components/workspace/shell";
import { UpgradeWall } from "@/components/workspace/upgrade-wall";
import { VideoList } from "@/components/workspace/video-list";
import { ViewTabs } from "@/components/workspace/view-tabs";
import { formatDate, formatRelative, inOneLine } from "@/lib/i18n/format";
import { getI18n } from "@/lib/i18n/server";
import type { Translator } from "@/lib/i18n/translate";
import { requireAccount, type Account } from "@/lib/workspace/account";
import { decisionOf, isOpen, type Vote } from "@/lib/workspace/clip";
import { usualMinutes } from "@/lib/workspace/pace";
import {
  CLIPS_PER_PAGE,
  countVotes,
  getCampaign,
  listClips,
  listVideos,
  runningVideo,
  VIDEOS_PER_PAGE,
  type Campaign,
} from "@/lib/workspace/queries";

type Props = {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ verdict?: string; page?: string; add?: string }>;
};

export async function generateMetadata({ params }: Props) {
  const { id } = await params;
  const campaign = await getCampaign(id).catch(() => null);
  if (campaign) return { title: campaign.name };
  const { t } = await getI18n();
  return { title: t("campaign.metaTitle") };
}

/** The videos sent for one brief, the clips kept from them, and the brief itself. */
export default async function CampaignPage({ params, searchParams }: Props) {
  const [{ id }, search] = await Promise.all([params, searchParams]);
  const vote: Vote | null = search.verdict === "good" || search.verdict === "bad" ? search.verdict : null;
  const page = pageNumber(search.page);

  const [{ locale, t }, account, campaign, running, minutes] = await Promise.all([
    getI18n(),
    requireAccount(),
    getCampaign(id),
    runningVideo(),
    usualMinutes(),
  ]);
  if (!campaign) notFound();
  const [{ videos, total }, votes] = await Promise.all([
    listVideos({ campaignId: id }, vote ? 1 : page),
    countVotes(id),
  ]);
  // Made for one video: that video is its page.
  if (campaign.origin === "video" && videos[0]) redirect(`/app/jobs/${videos[0].id}` as Route);

  const choosing = videos.some((video) => video.clips.some((clip) => isOpen(decisionOf(clip))));
  const form = {
    campaignId: id,
    brief: campaign.posting_brief,
    admission: account.admission,
    plan: account.starter,
    lastLook: videos[0]?.look,
    running,
    minutes,
  };
  const base = `/app/campaigns/${id}`;

  return (
    <>
      <PageHeader campaignId={id} crumbs={[{ label: t("ws.home.title"), href: "/app" }, { label: campaign.name }]} />
      <Page>
        <PageTitle
          title={campaign.name}
          meta={inOneLine([
            t("ws.campaign.createdOn", { date: formatDate(campaign.created_at, locale) }),
            page === 1 && videos[0]
              ? t("ws.campaign.lastVideo", { when: formatRelative(videos[0].queued_at, locale) })
              : null,
          ])}
          actions={total > 0 ? <LaunchButton {...form} defaultOpen={search.add === "1"} quiet={choosing} /> : null}
        />

        {total === 0 && page === 1 ? (
          <Section id="first-video" title={t("ws.campaign.firstVideo")} meta={t("ws.campaign.firstVideoBody")}>
            <div className="max-w-[760px] rounded-xl border border-border bg-surface p-5 max-md:p-4">
              <LaunchForm {...form} />
            </div>
          </Section>
        ) : (
          <div className="mt-6">
            <RefreshWhile moving={running !== null} />
            {/* Nothing decided yet: one list, nothing to sort it by. */}
            {votes.good + votes.bad > 0 || vote ? (
              <ViewTabs
                label={t("ws.campaign.views.label")}
                items={[
                  { label: t("ws.campaign.views.videos"), count: total, href: base, active: !vote },
                  {
                    label: t("ws.campaign.views.good"),
                    count: votes.good,
                    href: `${base}?verdict=good`,
                    active: vote === "good",
                  },
                  {
                    label: t("ws.campaign.views.bad"),
                    count: votes.bad,
                    href: `${base}?verdict=bad`,
                    active: vote === "bad",
                  },
                ]}
              />
            ) : null}
            {vote ? (
              <DecidedClips campaignId={id} vote={vote} page={page} base={base} account={account} t={t} />
            ) : (
              <>
                {/* One hairline between the views and the first video, not two. */}
                <div className="-mt-px">
                  <VideoList
                    videos={videos}
                    admission={account.admission}
                    plan={account.starter}
                    busy={running !== null}
                    campaignId={id}
                  />
                </div>
                {account.downloadsLocked && account.starter ? (
                  <UpgradeWall
                    plan={account.starter}
                    clips={videos.reduce((sum, video) => sum + video.clips.length, 0)}
                    quiet={choosing}
                  />
                ) : null}
                <Pages
                  label={t("ws.campaign.views.videos")}
                  href={(target) => (target === 1 ? base : `${base}?page=${target}`)}
                  page={page}
                  perPage={VIDEOS_PER_PAGE}
                  total={total}
                  t={t}
                />
              </>
            )}
          </div>
        )}

        <Brief campaign={campaign} t={t} />
      </Page>
    </>
  );
}

/** Every clip of the campaign its owner said the same thing about, wherever it comes from. */
async function DecidedClips({
  campaignId,
  vote,
  page,
  base,
  account,
  t,
}: {
  campaignId: string;
  vote: Vote;
  page: number;
  base: string;
  account: Account;
  t: Translator;
}) {
  const { clips, total } = await listClips({ campaignId, vote }, page);
  if (clips.length === 0)
    return (
      <div className="mt-6">
        <EmptyBox
          title={t(`ws.campaign.views.${vote === "good" ? "noneGood" : "noneBad"}`)}
          action={
            <ButtonLink href={base} variant="outline">
              {t("ws.campaign.views.back")}
            </ButtonLink>
          }
        />
      </div>
    );
  return (
    <div className="mt-6">
      <ClipWall clips={clips} query={`?verdict=${vote}`} locked={account.downloadsLocked} plan={account.starter} />
      <Pages
        label={t(`ws.campaign.views.${vote}`)}
        href={(target) => `${base}?verdict=${vote}${target === 1 ? "" : `&page=${target}`}`}
        page={page}
        perPage={CLIPS_PER_PAGE}
        total={total}
        t={t}
      />
    </div>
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
    { label: t("ws.brief.name"), value: campaign.posting_brief, long: true },
  ];
  const filled = fields.filter((field) => field.value);
  return (
    <Section id="brief" title={t("ws.campaign.brief.title")} meta={t("ws.campaign.brief.lead")}>
      {filled.length === 0 ? (
        <p className="text-[14px] text-muted-foreground">{t("ws.campaign.brief.allEmpty")}</p>
      ) : (
        <dl className="divide-y divide-border rounded-lg border border-border bg-surface text-[14px]">
          {filled.map((field) => (
            <div key={field.label} className="grid grid-cols-[176px_minmax(0,1fr)] gap-x-4 px-4 py-3 max-md:grid-cols-1">
              <dt className="text-muted-foreground">{field.label}</dt>
              <dd className="max-w-[68ch] leading-relaxed whitespace-pre-line [overflow-wrap:anywhere]">
                {field.long ? (
                  <div className="-my-1 max-md:-my-3">
                    <Disclosure label={t("ws.brief.whole")}>{field.value}</Disclosure>
                  </div>
                ) : (
                  field.value
                )}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </Section>
  );
}
