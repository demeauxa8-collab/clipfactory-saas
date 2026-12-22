import Link from "next/link";
import type { Route } from "next";
import { PlusIcon } from "lucide-react";
import { Page } from "@/components/workspace/page";
import { Badge, ButtonLink, PageTitle, VideoStatus } from "@/components/workspace/parts";
import { PageHeader } from "@/components/workspace/shell";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/workspace/ui/table";
import { UpgradeWall } from "@/components/workspace/upgrade-wall";
import { formatRelative } from "@/lib/i18n/format";
import { getI18n } from "@/lib/i18n/server";
import type { Translator } from "@/lib/i18n/translate";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { requireAccount, type Account } from "@/lib/workspace/account";
import { clipCount, listCampaigns, type CampaignSummary } from "@/lib/workspace/queries";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("ws.home.metaTitle") };
}

export default async function CampaignsPage() {
  const [{ locale, t }, account, campaigns] = await Promise.all([getI18n(), requireAccount(), listCampaigns()]);
  const rows = campaigns.map(summarize).sort((a, b) => b.activity.localeCompare(a.activity));
  const hasClips = rows.some((row) => row.clips > 0);

  return (
    <>
      <PageHeader crumbs={[{ label: t("ws.home.title") }]} />
      <Page>
        {rows.length === 0 ? (
          <FirstCampaign account={account} t={t} />
        ) : (
          <>
            <PageTitle
              title={t("ws.home.title")}
              meta={t("ws.home.total", { count: rows.length })}
              actions={
                <ButtonLink href="/app/campaigns/new" className="max-md:w-full">
                  <PlusIcon aria-hidden="true" />
                  {t("ws.shell.newCampaign")}
                </ButtonLink>
              }
            />
            {account.downloadsLocked && account.starter && hasClips ? (
              <div className="mt-6">
                <UpgradeWall plan={account.starter} />
              </div>
            ) : null}
            <div className="mt-6">
              <Table>
                <TableHeader className="max-md:sr-only">
                  <TableRow>
                    <TableHead>{t("ws.home.columns.campaign")}</TableHead>
                    <TableHead className="w-[88px] text-right max-md:hidden">{t("ws.home.columns.videos")}</TableHead>
                    <TableHead className="w-[88px] text-right max-md:hidden">{t("ws.home.columns.clips")}</TableHead>
                    <TableHead className="w-[168px] pl-8 max-md:hidden">{t("ws.home.columns.activity")}</TableHead>
                    <TableHead className="w-[176px] max-md:w-[136px]">{t("ws.home.columns.state")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((row) => (
                    <TableRow key={row.id} className="relative">
                      <TableCell>
                        <Link
                          href={`/app/campaigns/${row.id}` as Route}
                          title={row.name}
                          className="line-clamp-2 rounded-sm text-[14px] leading-snug font-medium outline-none [overflow-wrap:anywhere] after:absolute after:inset-0 hover:underline hover:underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring"
                        >
                          {row.name}
                        </Link>
                        {row.goal ? (
                          <span className="mt-0.5 block truncate text-muted-foreground max-md:hidden" title={row.goal}>
                            {row.goal}
                          </span>
                        ) : null}
                        <span className="mt-0.5 block text-muted-foreground md:hidden">
                          {t("common.videos", { count: row.videos })} · {t("common.clips", { count: row.clips })}
                        </span>
                      </TableCell>
                      <TableCell className="text-right tabular-nums max-md:hidden">{row.videos}</TableCell>
                      <TableCell className="text-right tabular-nums max-md:hidden">{row.clips}</TableCell>
                      <TableCell className="pl-8 max-md:hidden">
                        {row.videos > 0
                          ? formatRelative(row.activity, locale)
                          : t("ws.home.created", { when: formatRelative(row.activity, locale) })}
                      </TableCell>
                      {/* Without its header the first row sets the widths on a phone. */}
                      <TableCell className="max-md:w-[140px] max-md:text-right">
                        {row.status ? (
                          <VideoStatus status={row.status} t={t} />
                        ) : (
                          <Badge>{t(row.videos ? "ws.home.state.ready" : "ws.home.state.empty")}</Badge>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          </>
        )}
      </Page>
    </>
  );
}

function summarize(campaign: CampaignSummary) {
  const videos = [...(campaign.jobs ?? [])].sort((a, b) => b.queued_at.localeCompare(a.queued_at));
  const running = videos.find((video) => RUNNING_STATUSES.has(video.status) && video.status !== "queued");
  const waiting = videos.find((video) => video.status === "queued");
  const last = videos[0];
  return {
    id: campaign.id,
    name: campaign.name,
    goal: campaign.goal,
    videos: videos.length,
    clips: videos.reduce((sum, video) => sum + clipCount(video), 0),
    activity: last?.queued_at ?? campaign.created_at,
    /** What deserves a look: work in progress, else a last video that failed. */
    status: running?.status ?? waiting?.status ?? (last?.status === "failed" ? "failed" : null),
  };
}

const STEPS = ["brief", "video", "clips"] as const;

function FirstCampaign({ account, t }: { account: Account; t: Translator }) {
  const trial = account.admission.trial;
  return (
    <div className="max-w-[720px] pt-6 max-md:pt-0">
      <h1 className="text-[28px] leading-tight font-semibold tracking-[-0.02em]">{t("ws.home.first.title")}</h1>
      <p className="mt-2 max-w-[60ch] text-[16px] leading-relaxed text-muted-foreground">
        {trial && !trial.used
          ? t("ws.home.first.trial", { minutes: trial.maxVideoMinutes, clips: trial.maxClips })
          : t("ws.home.first.plain")}
      </p>
      <ButtonLink href="/app/campaigns/new" size="lg" className="mt-6 max-md:w-full">
        {t("ws.home.first.action")}
      </ButtonLink>
      <ol className="mt-8 divide-y divide-border rounded-md border border-border bg-surface">
        {STEPS.map((step, index) => (
          <li key={step} className="flex gap-4 px-5 py-4">
            <span className="w-4 shrink-0 text-[14px] leading-6 font-semibold text-primary tabular-nums">
              {index + 1}
            </span>
            <div>
              <p className="text-[15px] leading-6 font-semibold">{t(`ws.home.first.steps.${step}.title`)}</p>
              <p className="mt-0.5 text-[14px] leading-relaxed text-muted-foreground">
                {t(`ws.home.first.steps.${step}.body`)}
              </p>
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}
