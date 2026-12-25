import Link from "next/link";
import { notFound } from "next/navigation";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { Container } from "@/components/ui/container";
import { formatDateTime } from "@/lib/i18n/format";
import { getI18n } from "@/lib/i18n/server";
import type { MessageKey } from "@/lib/i18n/translate";
import { readableJobStatus } from "@/lib/job-status";
import { createSupabaseServerClient } from "@/lib/supabase/server";
import { SubmitJobForm, type Admission } from "./submit-job-form";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("campaign.metaTitle") };
}

type JobRow = {
  id: string;
  source_url: string;
  status: string;
  target_clip_count: number;
  queued_at: string;
  series_id: string | null;
};

type SeriesRow = { id: string; created_at: string };

type PlanLimits = PaywallPlan & { max_series_sources: number };

const PLAN_COLUMNS =
  "code, name, price_eur_cents, credits_per_period, max_video_minutes, max_clips_per_video, max_series_sources";

export default async function CampaignDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const supabase = await createSupabaseServerClient();
  const { locale, t } = await getI18n();

  const { data: campaign } = await supabase
    .from("campaigns")
    .select("id, name, audience, niche, tone, goal, avoid_topics, example_hooks, created_at")
    .eq("id", id)
    .maybeSingle();

  if (!campaign) {
    notFound();
  }

  const [{ data: jobs }, { data: series }, { data: subscription }, { data: trial }, { data: plans }, { data: balance }] =
    await Promise.all([
      supabase.from("jobs")
        .select("id, source_url, status, target_clip_count, queued_at, series_id")
        .eq("campaign_id", id).order("queued_at", { ascending: false }).limit(50),
      supabase.from("clip_series")
        .select("id, created_at")
        .eq("campaign_id", id).order("created_at", { ascending: false }).limit(20),
      supabase.from("subscriptions")
        .select("plan_code, status")
        .in("status", ["active", "trialing", "past_due"])
        .order("current_period_end", { ascending: false, nullsFirst: false }).limit(1).maybeSingle(),
      supabase.from("trial_entitlements")
        .select("trial_used, max_video_minutes, max_clips_per_video, max_series_sources")
        .maybeSingle(),
      supabase.from("plan_definitions").select(PLAN_COLUMNS).in("code", ["starter", "pro"]),
      supabase.from("credit_balances").select("balance").maybeSingle(),
    ]);
  const planRows = (plans ?? []) as PlanLimits[];
  // Admission uses a paid plan first (past_due does not admit), then the trial.
  const paidPlan = subscription && subscription.status !== "past_due"
    ? planRows.find((plan) => plan.code === subscription.plan_code)
    : undefined;
  const limits = paidPlan ?? trial ?? null;
  const admission: Admission = {
    maxSources: Number(limits?.max_series_sources ?? 1),
    maxClips: Number(limits?.max_clips_per_video ?? 3),
    trial: !paidPlan && trial
      ? {
          used: Boolean(trial.trial_used),
          maxVideoMinutes: Number(trial.max_video_minutes),
          maxClips: Number(trial.max_clips_per_video),
        }
      : null,
    subscriptionStatus: subscription?.status ?? null,
    balance: typeof balance?.balance === "number" ? balance.balance : 0,
  };
  const starter = planRows.find((plan) => plan.code === "starter") ?? null;
  const standaloneJobs = ((jobs ?? []) as JobRow[]).filter((job) => !job.series_id);
  const fields: Array<[MessageKey, string]> = [
    ["campaign.fields.audience", campaign.audience || "—"],
    ["campaign.fields.niche", campaign.niche || "—"],
    ["campaign.fields.tone", campaign.tone || "—"],
    ["campaign.fields.goal", campaign.goal || "—"],
    ["campaign.fields.avoid", (campaign.avoid_topics || []).join(", ") || "—"],
    ["campaign.fields.hooks", (campaign.example_hooks || []).slice(0, 3).join(" / ") || "—"],
  ];

  return (
    <Container className="py-10">
      <div className="flex items-baseline justify-between">
        <div>
          <p className="text-xs uppercase tracking-wider text-[var(--color-muted-foreground)]">{t("campaign.eyebrow")}</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">{campaign.name}</h1>
        </div>
        <Link href="/app" className="text-sm text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)]">{t("common.back")}</Link>
      </div>

      <div className="mt-6 grid gap-4 md:grid-cols-2">
        {fields.map(([label, value]) => (
          <Card key={label} title={t(label)} value={value} />
        ))}
      </div>

      <section className="mt-10">
        <h2 className="text-lg font-semibold">{t("campaign.create.title")}</h2>
        <p className="mt-1 text-sm text-[var(--color-muted-foreground)]">
          {admission.maxSources > 1
            ? t("campaign.create.series", { count: admission.maxSources })
            : t("campaign.create.single")}
        </p>
        <div className="pro-panel mt-4 rounded-lg p-5">
          <SubmitJobForm
            campaignId={String(campaign.id)}
            admission={admission}
            paywallPlan={starter}
          />
        </div>
      </section>

      {(series?.length ?? 0) > 0 && (
        <section className="mt-10">
          <h2 className="text-lg font-semibold">{t("campaign.series.title")}</h2>
          <div className="pro-card mt-4 divide-y divide-[var(--color-border)] overflow-hidden rounded-lg">
            {(series as SeriesRow[]).map((item) => (
              <Link key={item.id} href={`/app/series/${item.id}`} className="flex items-center justify-between gap-4 p-4 text-sm hover:bg-white/[0.035]">
                <span>{t("campaign.series.item", { date: formatDateTime(item.created_at, locale) })}</span>
                <span className="text-[var(--color-muted-foreground)]">{t("common.open")}</span>
              </Link>
            ))}
          </div>
        </section>
      )}

      <section className="mt-10">
        <h2 className="text-lg font-semibold">{t("campaign.singles.title")}</h2>
        <div className="pro-card mt-4 overflow-hidden rounded-lg">
          {standaloneJobs.length === 0 ? (
            <p className="p-6 text-sm text-[var(--color-muted-foreground)]">{t("campaign.singles.empty")}</p>
          ) : (
            <ul className="divide-y divide-[var(--color-border)]">
              {standaloneJobs.map((j) => (
                <li
                  key={j.id}
                  className="flex items-center justify-between gap-4 p-4 transition-colors duration-200 hover:bg-white/[0.035] motion-reduce:transition-none"
                >
                  <div className="min-w-0">
                    <p className="truncate text-sm">{j.source_url}</p>
                    <p className="mt-0.5 text-xs text-[var(--color-muted-foreground)]">
                      <span className="status-pill mr-2">{readableJobStatus(j.status, t)}</span>
                      {formatDateTime(j.queued_at, locale)}
                    </p>
                  </div>
                  <Link href={`/app/jobs/${j.id}`} className="text-sm text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)]">
                    {t("common.open")}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </Container>
  );
}

function Card({ title, value }: { title: string; value: string }) {
  return (
    <div className="pro-card rounded-lg p-4">
      <p className="text-xs uppercase tracking-wider text-[var(--color-muted-foreground)]">{title}</p>
      <p className="mt-1 text-sm">{value}</p>
    </div>
  );
}
