import Link from "next/link";
import { notFound } from "next/navigation";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { Container } from "@/components/ui/container";
import { ClipActions } from "@/app/app/jobs/[id]/clip-actions";
import { getI18n } from "@/lib/i18n/server";
import { createSupabaseServerClient } from "@/lib/supabase/server";
import { SeriesMonitor, type SeriesJob } from "./series-monitor";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("series.metaTitle") };
}

type ClipRow = {
  id: string;
  job_id: string;
  title: string | null;
  hook_text: string | null;
  score_total: number | null;
  campaign_feedback: Array<{ kind: "good" | "bad"; note: string | null }> | null;
};

export default async function SeriesPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const supabase = await createSupabaseServerClient();
  const [{ t }, { data: series }, { data: jobs }, { data: trial }, { data: starter }] = await Promise.all([
    getI18n(),
    supabase.from("clip_series").select("id, campaign_id, created_at").eq("id", id).maybeSingle(),
    supabase
      .from("jobs")
      .select("id, source_url, status, current_step, error_code, error_message, credits_charged, series_position")
      .eq("series_id", id).order("series_position", { ascending: true }),
    supabase.from("trial_entitlements").select("max_video_minutes").maybeSingle(),
    supabase.from("plan_definitions")
      .select("code, name, price_eur_cents, credits_per_period, max_video_minutes, max_clips_per_video")
      .eq("code", "starter").maybeSingle(),
  ]);
  if (!series) notFound();
  const sourceJobs = (jobs ?? []) as SeriesJob[];
  const ids = sourceJobs.map((job) => job.id);
  const { data: clips } = ids.length > 0
    ? await supabase.from("clips")
      .select("id, job_id, title, hook_text, score_total, campaign_feedback(kind, note)")
      .in("job_id", ids).order("score_total", { ascending: false })
    : { data: [] as ClipRow[] };
  const sourceByJob = new Map(sourceJobs.map((job) => [job.id, job]));
  const clipRows = (clips ?? []) as ClipRow[];

  return (
    <Container className="py-10">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-xs uppercase tracking-wider text-[var(--color-muted-foreground)]">{t("series.eyebrow")}</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">{t("series.title", { count: sourceJobs.length })}</h1>
          <p className="mt-2 text-sm text-[var(--color-muted-foreground)]">
            {t("series.description")}
          </p>
        </div>
        <Link href={`/app/campaigns/${series.campaign_id}`} className="text-sm text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)]">
          {t("series.back")}
        </Link>
      </div>

      <SeriesMonitor seriesId={String(series.id)} initialJobs={sourceJobs} />

      <section className="mt-10">
        <div className="flex items-baseline justify-between gap-3">
          <h2 className="text-lg font-semibold">{t("series.clipsTitle")}</h2>
          <span className="text-sm text-[var(--color-muted-foreground)]">{t("series.ready", { count: clipRows.length })}</span>
        </div>
        {clipRows.length === 0 ? (
          <div className="pro-panel mt-4 rounded-lg p-6 text-sm text-[var(--color-muted-foreground)]">
            {t("series.empty")}
          </div>
        ) : (
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            {clipRows.map((clip) => {
              const source = sourceByJob.get(clip.job_id);
              const vote = clip.campaign_feedback?.[0];
              return (
                <article key={clip.id} className="pro-card min-w-0 rounded-lg p-5">
                  <div className="flex items-start justify-between gap-4">
                    <div className="min-w-0">
                      <p className="text-xs text-[var(--color-muted-foreground)]">{t("series.video", { index: (source?.series_position ?? 0) + 1 })}</p>
                      <h3 className="mt-1 text-base font-medium">{clip.title || t("series.untitled")}</h3>
                    </div>
                    <span className="rounded-md border border-[var(--color-border)] px-2 py-1 text-sm font-medium tabular-nums">
                      {clip.score_total ?? "—"}
                    </span>
                  </div>
                  {clip.hook_text && <p className="mt-2 line-clamp-2 text-sm text-[var(--color-muted-foreground)]">{clip.hook_text}</p>}
                  {source && (
                    <Link href={`/app/jobs/${source.id}`} className="mt-3 block truncate text-xs text-[var(--color-brand)] hover:underline" title={source.source_url}>
                      {t("series.source", { url: source.source_url })}
                    </Link>
                  )}
                  <ClipActions
                    clipId={clip.id}
                    locked={trial !== null}
                    initialFeedback={vote ? { kind: vote.kind, note: vote.note } : null}
                    paywallPlan={(starter ?? null) as PaywallPlan | null}
                  />
                </article>
              );
            })}
          </div>
        )}
      </section>
    </Container>
  );
}
