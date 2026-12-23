import Link from "next/link";
import type { Route } from "next";
import { notFound } from "next/navigation";
import { AlertTriangle, Clapperboard } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { Button } from "@/components/ui/button";
import {
  ProductBackLink,
  ProductEmptyState,
  ProductPageIntro,
  ProductPanel,
  ProductSectionTitle,
  ProductStatus,
} from "@/components/product/product-primitives";
import { StripeRefresh } from "@/components/product/stripe-refresh";
import { getI18n } from "@/lib/i18n/server";
import { describeJobFailure, nextStep } from "@/lib/job-failure";
import { readableJobStatus, RUNNING_STATUSES } from "@/lib/job-status";
import { createSupabaseServerClient } from "@/lib/supabase/server";
import type { ClipFeedback } from "./clip-actions";
import { ClipReview, type ClipReviewData } from "./clip-review";
import { JobMonitor } from "./job-monitor";
import { RelaunchButton } from "./relaunch-button";
import { UpgradeWall } from "./upgrade-wall";
import styles from "./job-page.module.css";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("job.metaTitle") };
}

type ClipRow = ClipReviewData & {
  campaign_feedback: Array<{ kind: "good" | "bad"; note: string | null }> | null;
};

const PLAN_COLUMNS =
  "code, name, price_eur_cents, credits_per_period, max_video_minutes, max_clips_per_video";

export default async function JobPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const supabase = await createSupabaseServerClient();
  const [{ t }, { data: job }, { data: clips }, { data: trial }, { data: subscription }, { data: plans }, { data: profile }] =
    await Promise.all([
      getI18n(),
      supabase
        .from("jobs")
        .select(
          "id, source_url, status, current_step, target_clip_count, duration_seconds, credits_charged, error_code, error_message, queued_at, finished_at, campaign_id",
        )
        .eq("id", id)
        .maybeSingle(),
      supabase
        .from("clips")
        .select(
          "id, idx, title, hook_text, rationale, visual_summary, transcript_excerpt, start_seconds, end_seconds, duration_seconds, rendered_duration_seconds, segments, score_total, score_breakdown, campaign_feedback(kind, note)",
        )
        .eq("job_id", id)
        .order("idx", { ascending: true }),
      // Only accounts that never paid appear here: their files need a plan.
      supabase.from("trial_entitlements").select("max_video_minutes").maybeSingle(),
      supabase
        .from("subscriptions")
        .select("plan_code")
        .in("status", ["active", "trialing"])
        .order("current_period_end", { ascending: false, nullsFirst: false })
        .limit(1)
        .maybeSingle(),
      supabase.from("plan_definitions").select(PLAN_COLUMNS).in("code", ["starter", "pro"]),
      supabase.from("profiles").select("stripe_customer_id").maybeSingle(),
    ]);

  if (!job) notFound();

  const clipRows = (clips ?? []) as ClipRow[];
  const clipList: ClipReviewData[] = clipRows;
  const feedbackByClip: Record<string, ClipFeedback> = {};
  for (const clip of clipRows) {
    const vote = clip.campaign_feedback?.[0];
    if (vote) feedbackByClip[clip.id] = { kind: vote.kind, note: vote.note };
  }
  const planRows = (plans ?? []) as PaywallPlan[];
  const starter = planRows.find((plan) => plan.code === "starter") ?? null;
  const downloadsLocked = trial !== null;
  const currentMaxMinutes =
    trial?.max_video_minutes ??
    planRows.find((plan) => plan.code === subscription?.plan_code)?.max_video_minutes ??
    null;
  const backHref = (
    job.campaign_id ? `/app/campaigns/${job.campaign_id}` : "/app"
  ) as Route;
  const isRunning = RUNNING_STATUSES.has(job.status);
  const canceled = job.status === "canceled";
  const outcome = canceled
    ? { title: t("job.canceled.title"), body: t("job.canceled.body") }
    : job.error_code
      ? describeJobFailure(job.error_code, job.error_message, t, currentMaxMinutes)
      : null;
  const next = canceled ? "relaunch" : nextStep(job.error_code);
  // Without a clip, the panel above already says why and what to do.
  const showResults = clipList.length > 0 || !(canceled || job.status === "failed");

  return (
    <div className="cf-page">
      <ProductBackLink href={backHref}>
        {job.campaign_id ? t("job.backCampaign") : t("job.backHome")}
      </ProductBackLink>
      <ProductPageIntro
        className={styles.intro}
        eyebrow={t("job.eyebrow")}
        title={readableSource(job.source_url)}
        description={t("job.description")}
        actions={
          <ProductStatus
            tone={
              job.status === "completed"
                ? "success"
                : job.status === "failed"
                  ? "danger"
                  : "action"
            }
            pulse={isRunning}
          >
            {readableJobStatus(job.status, t)}
          </ProductStatus>
        }
      />

      {/* Paid in another tab, or the tab was closed too soon: these files may be theirs already. */}
      {downloadsLocked && profile?.stripe_customer_id ? <StripeRefresh /> : null}
      <JobMonitor
        jobId={String(job.id)}
        initialStatus={String(job.status)}
        initialStep={job.current_step as string | null}
        initialReady={clipList.length}
        clipCount={Number(job.target_clip_count)}
      />

      {outcome ? (
        <ProductPanel tone="signal" className={styles.errorPanel}>
          <AlertTriangle aria-hidden="true" />
          <div>
            <strong>{outcome.title}</strong>
            <p>{outcome.body}</p>
            <div className={styles.outcomeActions}>
              {next === "relaunch" && job.campaign_id ? (
                <RelaunchButton
                  campaignId={String(job.campaign_id)}
                  sourceUrl={String(job.source_url)}
                  clipCount={Number(job.target_clip_count)}
                />
              ) : null}
              {next === "plan" ? (
                <Button asChild size="sm">
                  <Link href="/app/billing">{t("common.seePlans")}</Link>
                </Button>
              ) : null}
              <Button asChild variant={next === "another_video" ? "primary" : "secondary"} size="sm">
                <Link href={backHref}>
                  {t(next === "another_video" ? "job.empty.tryAnother" : "job.returnToCampaign")}
                </Link>
              </Button>
            </div>
          </div>
        </ProductPanel>
      ) : null}

      {downloadsLocked && clipList.length > 0 && !isRunning && starter ? (
        <UpgradeWall plan={starter} />
      ) : null}

      {showResults ? <section className={styles.results}>
        <ProductSectionTitle
          eyebrow={t("job.results.eyebrow")}
          title={
            clipList.length
              ? t("job.results.title", { count: clipList.length })
              : t("job.results.waitingTitle")
          }
          description={
            clipList.length
              ? t(
                  isRunning
                    ? "job.results.partialDescription"
                    : downloadsLocked
                      ? "job.results.trialDescription"
                      : "job.results.description",
                )
              : t("job.results.waitingDescription")
          }
        />

        {clipList.length ? (
          <ClipReview
            clips={clipList}
            downloadsLocked={downloadsLocked}
            feedbackByClip={feedbackByClip}
            paywallPlan={starter}
          />
        ) : (
          <ProductPanel className={styles.emptyPanel}>
            <ProductEmptyState
              icon={Clapperboard}
              title={
                job.status === "completed"
                  ? t("job.empty.completedTitle")
                  : t("job.empty.runningTitle")
              }
              description={
                job.status === "completed"
                  ? t("job.empty.completedBody")
                  : t("job.empty.runningBody")
              }
              action={
                job.status === "completed" ? (
                  <Button asChild>
                    <Link href={backHref}>{t("job.empty.tryAnother")}</Link>
                  </Button>
                ) : undefined
              }
            />
          </ProductPanel>
        )}
      </section> : null}
    </div>
  );
}

function readableSource(source: string) {
  try {
    const url = new URL(source);
    return `${url.hostname.replace("www.", "")}${url.pathname.slice(0, 48)}`;
  } catch {
    return source;
  }
}
