import Link from "next/link";
import type { Route } from "next";
import {
  AlertTriangle,
  ArrowUpRight,
  Clapperboard,
  Play,
  Plus,
  Target,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  ProductEmptyState,
  ProductPageIntro,
  ProductPanel,
  ProductSectionTitle,
  ProductStatus,
} from "@/components/product/product-primitives";
import { formatRelative } from "@/lib/i18n/format";
import { getI18n } from "@/lib/i18n/server";
import type { Translator } from "@/lib/i18n/translate";
import { readableJobStatus, RUNNING_STATUSES } from "@/lib/job-status";
import { createSupabaseServerClient } from "@/lib/supabase/server";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("home.metaTitle") };
}

type CampaignRow = {
  id: string;
  name: string;
  audience: string | null;
  niche: string | null;
  goal: string | null;
  created_at: string;
  // Embedded count of the campaign's jobs (one per source video), under RLS.
  jobs: Array<{ count: number }> | null;
};

type JobRow = {
  id: string;
  source_url: string;
  status: string;
  target_clip_count: number;
  campaign_id: string | null;
  queued_at: string;
};

export default async function AppHome() {
  const supabase = await createSupabaseServerClient();
  const [{ locale, t }, campaignResult, jobResult, balanceResult] = await Promise.all([
    getI18n(),
    supabase
      .from("campaigns")
      .select("id, name, audience, niche, goal, created_at, jobs(count)")
      .order("created_at", { ascending: false })
      .limit(8),
    supabase
      .from("jobs")
      .select(
        "id, source_url, status, target_clip_count, campaign_id, queued_at",
      )
      .order("queued_at", { ascending: false })
      .limit(12),
    // The same view as the header chip: one balance everywhere, never a
    // client-side sum of ledger rows (PostgREST caps those at 1,000).
    supabase.from("credit_balances").select("balance").maybeSingle(),
  ]);

  const campaigns = (campaignResult.data ?? []) as CampaignRow[];
  const jobs = (jobResult.data ?? []) as JobRow[];
  const balance =
    typeof balanceResult.data?.balance === "number" ? balanceResult.data.balance : 0;
  const hasDataError = Boolean(
    campaignResult.error || jobResult.error || balanceResult.error,
  );
  const activeJob = jobs.find((job) => RUNNING_STATUSES.has(job.status));
  const readyJob = jobs.find((job) => job.status === "completed");
  const latestCampaign = campaigns[0];
  const primary = getPrimaryAction({ activeJob, readyJob, latestCampaign, t });

  return (
    <div className="cf-page">
      <ProductPageIntro
        eyebrow={t("home.eyebrow")}
        title={t("home.title")}
        description={t("home.description")}
        actions={
          <Button asChild>
            <Link href="/app/campaigns/new">
              <Plus aria-hidden="true" />
              {t("home.newCampaign")}
            </Link>
          </Button>
        }
      />

      {hasDataError ? (
        <ProductPanel
          tone="signal"
          className="cf-inline-notice cf-workspace-notice"
        >
          <AlertTriangle aria-hidden="true" />
          <div>
            <strong>{t("home.loadErrorTitle")}</strong>
            <p>{t("home.loadErrorBody")}</p>
          </div>
        </ProductPanel>
      ) : null}

      <ProductPanel className="cf-next-action cf-enter-delay">
        <div className="cf-thread-rail" aria-hidden="true">
          <span />
        </div>
        <div className="cf-next-action__copy">
          <ProductStatus tone={primary.tone} pulse={primary.pulse}>
            {primary.status}
          </ProductStatus>
          <p className="cf-next-action__kicker">{t("home.nextKicker")}</p>
          <h2>{primary.title}</h2>
          <p>{primary.description}</p>
          <div className="cf-next-action__actions">
            <Button asChild size="lg">
              <Link href={primary.href as Route}>
                {primary.icon === "play" ? (
                  <Play aria-hidden="true" />
                ) : (
                  <ArrowUpRight aria-hidden="true" />
                )}
                {primary.cta}
              </Link>
            </Button>
            <span>{t("common.creditsAvailable", { count: balance })}</span>
          </div>
        </div>
        <div className="cf-next-action__visual" aria-hidden="true">
          <div className="cf-source-frame">
            <span>9:16</span>
            <div className="cf-source-frame__subject" />
            <div className="cf-source-frame__caption">
              {t("home.frameCaption")}
            </div>
          </div>
          <div className="cf-source-thread-mini">
            <span />
            <span className="is-active" />
            <span />
          </div>
        </div>
      </ProductPanel>

      <div className="cf-workspace-grid">
        <ProductPanel className="cf-list-panel">
          <ProductSectionTitle
            eyebrow={t("home.campaigns.eyebrow")}
            title={t("home.campaigns.title")}
            description={t("home.campaigns.description")}
            action={
              <Button asChild variant="secondary" size="sm">
                <Link href="/app/campaigns/new">{t("home.campaigns.action")}</Link>
              </Button>
            }
          />
          {campaigns.length === 0 ? (
            <ProductEmptyState
              icon={Target}
              title={t("home.campaigns.emptyTitle")}
              description={t("home.campaigns.emptyBody")}
              action={
                <Button asChild>
                  <Link href="/app/campaigns/new">{t("home.campaigns.emptyAction")}</Link>
                </Button>
              }
            />
          ) : (
            <ul className="cf-work-list">
              {campaigns.map((campaign) => (
                <li key={campaign.id}>
                  <Link href={`/app/campaigns/${campaign.id}`}>
                    <span className="cf-work-list__icon">
                      <Target aria-hidden="true" />
                    </span>
                    <span className="cf-work-list__main">
                      <strong>{campaign.name}</strong>
                      <span>
                        {campaign.goal ||
                          campaign.audience ||
                          t("home.campaigns.fallback")}
                      </span>
                    </span>
                    <span className="cf-work-list__meta">
                      {t("common.videos", { count: campaign.jobs?.[0]?.count ?? 0 })}
                    </span>
                    <ArrowUpRight aria-hidden="true" />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </ProductPanel>

        <ProductPanel className="cf-list-panel">
          <ProductSectionTitle
            eyebrow={t("home.jobs.eyebrow")}
            title={t("home.jobs.title")}
            description={t("home.jobs.description")}
          />
          {jobs.length === 0 ? (
            <ProductEmptyState
              icon={Clapperboard}
              title={t("home.jobs.emptyTitle")}
              description={t("home.jobs.emptyBody")}
            />
          ) : (
            <ul className="cf-work-list">
              {jobs.slice(0, 7).map((job) => (
                <li key={job.id}>
                  <Link href={`/app/jobs/${job.id}`}>
                    <span className="cf-work-list__icon">
                      <Clapperboard aria-hidden="true" />
                    </span>
                    <span className="cf-work-list__main">
                      <strong>{readableSource(job.source_url)}</strong>
                      <span>
                        {t("home.jobs.requested", { count: job.target_clip_count })} ·{" "}
                        {formatRelative(job.queued_at, locale)}
                      </span>
                    </span>
                    <ProductStatus
                      tone={
                        job.status === "completed"
                          ? "success"
                          : job.status === "failed"
                            ? "danger"
                            : "neutral"
                      }
                      pulse={RUNNING_STATUSES.has(job.status)}
                    >
                      {readableJobStatus(job.status, t)}
                    </ProductStatus>
                    <ArrowUpRight aria-hidden="true" />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </ProductPanel>
      </div>
    </div>
  );
}

function getPrimaryAction({
  activeJob,
  readyJob,
  latestCampaign,
  t,
}: {
  activeJob?: JobRow;
  readyJob?: JobRow;
  latestCampaign?: CampaignRow;
  t: Translator;
}) {
  if (activeJob) {
    return {
      status: readableJobStatus(activeJob.status, t),
      tone: "action" as const,
      pulse: true,
      title: t("home.next.running.title"),
      description: t("home.next.running.description"),
      href: `/app/jobs/${activeJob.id}`,
      cta: t("home.next.running.cta"),
      icon: "play" as const,
    };
  }
  if (readyJob) {
    return {
      status: t("home.next.ready.status"),
      tone: "success" as const,
      pulse: false,
      title: t("home.next.ready.title"),
      description: t("home.next.ready.description"),
      href: `/app/jobs/${readyJob.id}`,
      cta: t("home.next.ready.cta"),
      icon: "play" as const,
    };
  }
  if (latestCampaign) {
    return {
      status: t("home.next.campaign.status"),
      tone: "success" as const,
      pulse: false,
      title: t("home.next.campaign.title"),
      description: t("home.next.campaign.description", { name: latestCampaign.name }),
      href: `/app/campaigns/${latestCampaign.id}`,
      cta: t("home.next.campaign.cta"),
      icon: "arrow" as const,
    };
  }
  return {
    status: t("home.next.start.status"),
    tone: "action" as const,
    pulse: false,
    title: t("home.next.start.title"),
    description: t("home.next.start.description"),
    href: "/app/campaigns/new",
    cta: t("home.next.start.cta"),
    icon: "arrow" as const,
  };
}

function readableSource(source: string) {
  try {
    const url = new URL(source);
    return url.hostname.replace("www.", "") + url.pathname.slice(0, 28);
  } catch {
    return source;
  }
}
