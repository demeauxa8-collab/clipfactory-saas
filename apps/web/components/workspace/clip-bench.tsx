"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { ChevronLeftIcon, ChevronRightIcon, ExternalLinkIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { ClipPlayer } from "@/components/workspace/clip-player";
import { ClipVerdict } from "@/components/workspace/clip-verdict";
import { DownloadClip } from "@/components/workspace/download-clip";
import { ButtonLink } from "@/components/workspace/parts";
import { PageHeader } from "@/components/workspace/shell";
import { SourceStrip } from "@/components/workspace/source-strip";
import { ClipThumb } from "@/components/workspace/thumb";
import { Button } from "@/components/workspace/ui/button";
import { useI18n } from "@/lib/i18n/client";
import { formatClock, formatLength, formatPassage } from "@/lib/i18n/format";
import type { MessageKey } from "@/lib/i18n/translate";
import {
  clipSeconds,
  clipTimeOf,
  MANY_PASSAGES,
  playedSeconds,
  repeats,
  segmentsOf,
  sourcePosition,
  voteOf,
  type ClipDetail,
  type ClipRow,
} from "@/lib/workspace/clip";
import { leaveFrom } from "@/lib/workspace/morph";
import { usePosters } from "@/lib/workspace/posters";
import { sourceUrlAt, youtubeId } from "@/lib/workspace/video";
import { cn } from "@/lib/utils";

// score_breakdown keys the selection step writes; an unknown key is left out.
const SCORE_KEYS: Record<string, MessageKey> = {
  hook: "clip.scores.hook",
  emotion: "clip.scores.emotion",
  visual: "clip.scores.visual",
  campaign_fit: "clip.scores.campaign_fit",
  editing_difficulty: "clip.scores.editing_difficulty",
  editing_continuity: "clip.scores.editing_continuity",
  payoff_strength: "clip.scores.payoff_strength",
  setup_clarity: "clip.scores.setup_clarity",
  visual_proof: "clip.scores.visual_proof",
  retention: "clip.scores.retention",
};

export function ClipBench({
  clip,
  title,
  video,
  siblings,
  campaign,
  nav,
  locked,
  plan,
}: {
  clip: ClipDetail;
  title: string;
  video: { id: string; number: number; url: string; duration: number | null };
  /** The other clips of the same video. */
  siblings: ClipRow[];
  campaign: { id: string; name: string } | null;
  nav: {
    back: string;
    previous: string | null;
    next: string | null;
    position: number;
    total: number;
    query: string;
  };
  locked: boolean;
  plan: PaywallPlan | null;
}) {
  const { t, locale } = useI18n();
  const router = useRouter();
  const mediaRef = React.useRef<HTMLVideoElement>(null);
  const [position, setPosition] = React.useState<{ index: number; seconds: number } | null>(null);
  const posters = usePosters(siblings.map((sibling) => sibling.id));
  const segments = segmentsOf(clip);
  const played = playedSeconds(clip);
  const length = clipSeconds(clip);
  const many = segments.length > MANY_PASSAGES;
  const { montage } = clip;
  // The montage names its passages better than the four generic roles do.
  const plans = montage?.plans.length === segments.length ? montage.plans : null;
  const roles = segments.map((segment, index) => {
    const role = plans?.[index]?.role;
    if (role) return t(`ws.bench.plan.${role}`);
    return segments.length > 1 && segment.role ? t(`clip.roles.${segment.role}`) : null;
  });
  const again = segments.map((_, index) => repeats(segments, index));
  const videoName = t("ws.campaign.videos.name", { number: video.number });

  function seek(index: number) {
    const media = mediaRef.current;
    if (!media) return;
    const duration = Number.isFinite(media.duration) ? media.duration : length;
    media.currentTime = clipTimeOf(played, index, duration);
    void media.play().catch(() => undefined);
    // On a phone the player is above: bring it back into view.
    media.scrollIntoView({ block: "nearest" });
  }

  const leave = () => leaveFrom(clip.id, document.querySelector("[data-strip]"));

  React.useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      // The player uses K when it has the focus, and says so.
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      if ((event.target as HTMLElement).closest("input, textarea, [role=dialog]")) return;
      if (document.fullscreenElement) return;
      const key = event.key.toLowerCase();
      const target =
        key === "escape" ? nav.back : key === "j" ? nav.next : key === "k" ? nav.previous : null;
      if (!target) return;
      if (key === "escape") leaveFrom(clip.id, document.querySelector("[data-strip]"));
      router.push(target as Route);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [router, clip.id, nav.back, nav.next, nav.previous]);

  const scores = Object.entries(clip.score_breakdown ?? {}).filter(([key]) => SCORE_KEYS[key]);
  const heading = "text-[13px] font-semibold";

  return (
    <>
      <PageHeader
        campaignId={campaign?.id}
        crumbs={[
          { label: t("ws.home.title"), href: "/app" },
          campaign
            ? { label: campaign.name, href: nav.back }
            : { label: t("ws.video.noCampaign"), href: nav.back },
          { label: `${videoName} · ${t("clip.fallbackTitle", { index: clip.idx + 1 }).toLowerCase()}` },
        ]}
      >
        <span className="mr-1 text-[13px] text-muted-foreground max-sm:hidden">
          {t("ws.bench.position", { index: nav.position, total: nav.total })}
        </span>
        <Step href={nav.previous} label={t("ws.bench.previous")} shortcut="K">
          <ChevronLeftIcon aria-hidden="true" />
        </Step>
        <Step href={nav.next} label={t("ws.bench.next")} shortcut="J">
          <ChevronRightIcon aria-hidden="true" />
        </Step>
      </PageHeader>

      <main
        id="main-content"
        className="grid flex-1 content-start gap-x-6 lg:grid-cols-[272px_minmax(0,1fr)_340px] lg:grid-rows-[auto_auto_1fr]"
      >
        <section
          aria-label={t("clip.viewerLabel", { title })}
          className="pt-6 lg:pl-6 max-lg:mx-auto max-lg:w-[272px] max-lg:pt-4"
        >
          <ClipPlayer
            key={locked ? "marked" : "clean"}
            clipId={clip.id}
            title={title}
            watchOnly={locked}
            mediaRef={mediaRef}
            onTime={(seconds, duration) =>
              setPosition(sourcePosition(segments, played, seconds, Number.isFinite(duration) ? duration : length))
            }
          />
        </section>

        <aside className="space-y-6 border-border bg-surface p-6 max-lg:mt-6 max-lg:border-y max-lg:px-8 max-md:px-4 lg:col-start-3 lg:row-span-3 lg:row-start-1 lg:border-l">
          <div>
            <h1 className="text-[17px] leading-snug font-semibold tracking-[-0.01em] [overflow-wrap:anywhere]">
              {title}
            </h1>
            <div className="mt-4 flex flex-col gap-2">
              <DownloadClip clipId={clip.id} name={title} locked={locked} plan={plan} />
            </div>
          </div>
          <section aria-labelledby="bench-verdict">
            <h2 id="bench-verdict" className={cn(heading, "mb-2")}>
              {t("ws.bench.verdict")}
            </h2>
            <ClipVerdict clipId={clip.id} initial={voteOf(clip)} />
          </section>
          {clip.hook_text ? (
            <section aria-labelledby="bench-hook">
              <h2 id="bench-hook" className={heading}>
                {t("ws.bench.hook")}
              </h2>
              <p className="mt-1 text-[14px] leading-relaxed [overflow-wrap:anywhere]">{clip.hook_text}</p>
            </section>
          ) : null}
          {montage?.question ? (
            <section aria-labelledby="bench-question">
              <h2 id="bench-question" className={heading}>
                {t("ws.bench.question")}
              </h2>
              <p className="mt-1 text-[14px] leading-relaxed [overflow-wrap:anywhere]">{montage.question}</p>
            </section>
          ) : null}
          {montage ? (
            <section aria-labelledby="bench-montage">
              <h2 id="bench-montage" className={heading}>
                {t("ws.bench.montage")}
              </h2>
              {montage.structure ? (
                <p className="mt-1 text-[14px] leading-relaxed">
                  {t(`ws.bench.structures.${montage.structure}.name`)}
                  {". "}
                  <span className="text-muted-foreground">
                    {t(`ws.bench.structures.${montage.structure}.help`)}
                  </span>
                </p>
              ) : null}
              <p className="mt-1 text-[13px] text-muted-foreground">
                {t("ws.bench.plans", { count: segments.length, length: formatLength(length) })}
              </p>
            </section>
          ) : null}
          <section aria-labelledby="bench-why">
            <h2 id="bench-why" className={heading}>
              {t("ws.bench.why")}
            </h2>
            <p className="mt-1 text-[14px] leading-relaxed [overflow-wrap:anywhere]">
              {clip.rationale || t("clip.rationaleFallback")}
            </p>
            {clip.score_total !== null ? (
              <details className="mt-2 text-[13px] text-muted-foreground">
                <summary className="w-fit cursor-pointer rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:py-3">
                  {t("ws.bench.score", { score: clip.score_total })}
                </summary>
                <p className="mt-1 leading-relaxed">{t("ws.bench.scoreHelp")}</p>
                {scores.length ? (
                  <dl className="mt-2 space-y-1">
                    {scores.map(([key, value]) => (
                      <div key={key} className="flex justify-between gap-4">
                        <dt>{t(SCORE_KEYS[key]!)}</dt>
                        <dd className="text-foreground">{value}</dd>
                      </div>
                    ))}
                  </dl>
                ) : null}
              </details>
            ) : null}
          </section>
          {clip.visual_summary ? (
            <section aria-labelledby="bench-picture">
              <h2 id="bench-picture" className={heading}>
                {t("ws.bench.picture")}
              </h2>
              <p className="mt-1 text-[14px] leading-relaxed [overflow-wrap:anywhere]">{clip.visual_summary}</p>
            </section>
          ) : null}
        </aside>

        <section
          aria-labelledby="bench-said"
          className="min-w-0 pt-6 max-lg:px-8 max-md:px-4 lg:col-start-2 lg:row-start-1"
        >
          <h2 id="bench-said" className="text-[15px] font-semibold">
            {t("ws.bench.said")}
          </h2>
          <ol className={cn("mt-3", many ? "space-y-2.5 max-md:space-y-3" : "space-y-5")}>
            {segments.map((segment, index) => {
              const source = youtubeId(video.url) ? sourceUrlAt(video.url, segment.start) : null;
              const active = position?.index === index;
              return (
                <li key={index} className={cn(many && "md:grid md:grid-cols-[148px_minmax(0,1fr)] md:gap-x-4")}>
                  <p
                    className={cn(
                      "flex flex-wrap items-center gap-x-3 text-[13px] text-muted-foreground",
                      many && "gap-x-2 md:content-start md:pt-0.5",
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => seek(index)}
                      title={t("ws.bench.playFrom")}
                      aria-current={active ? "true" : undefined}
                      className={cn(
                        "rounded-sm font-medium text-foreground outline-none hover:underline hover:underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring max-md:py-2.5",
                        active && "text-primary",
                      )}
                    >
                      {formatClock(segment.start)}
                      {many ? null : ` – ${formatClock(segment.end)}`}
                    </button>
                    {many ? null : <span>{formatPassage(segment.end - segment.start, locale)}</span>}
                    {roles[index] ? <span>{roles[index]}</span> : null}
                    {source ? (
                      <a
                        href={source}
                        target="_blank"
                        rel="noreferrer"
                        aria-label={t("ws.bench.onYoutube", { at: formatClock(segment.start) })}
                        title={t("ws.bench.onYoutube", { at: formatClock(segment.start) })}
                        className="inline-flex items-center gap-1 rounded-sm outline-none hover:text-foreground hover:underline hover:underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring max-md:py-2.5"
                      >
                        {many ? null : "YouTube"}
                        <ExternalLinkIcon aria-hidden="true" className="size-3" />
                      </a>
                    ) : null}
                  </p>
                  <p
                    className={cn(
                      "max-w-[62ch] [overflow-wrap:anywhere]",
                      many ? "text-[15px] leading-snug" : "mt-1 text-[16px] leading-relaxed",
                    )}
                  >
                    {segment.transcript_excerpt || (
                      <span className="text-muted-foreground">{t("ws.bench.noTranscript")}</span>
                    )}
                  </p>
                </li>
              );
            })}
          </ol>
        </section>

        <div className="min-w-0 space-y-6 pt-6 pb-16 max-lg:px-8 max-md:px-4 lg:col-span-2 lg:row-start-2 lg:pl-6">
          <section
            aria-labelledby="bench-strip"
            className="rounded-md border border-border bg-surface p-5 max-md:p-4"
          >
            <div className="mb-4 flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <h2 id="bench-strip" className="text-[15px] font-semibold">
                {t("ws.bench.strip")}
              </h2>
              <Link
                href={`/app/jobs/${video.id}` as Route}
                className="rounded-sm text-[13px] text-muted-foreground underline underline-offset-4 outline-none max-md:py-2 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
              >
                {video.duration
                  ? t("ws.bench.stripOf", { number: video.number, length: formatLength(video.duration) })
                  : videoName}
              </Link>
            </div>
            <SourceStrip
              clipId={clip.id}
              segments={segments}
              played={played}
              roles={roles}
              again={again}
              others={siblings.flatMap(segmentsOf)}
              duration={video.duration}
              clipLength={length}
              active={position?.index ?? null}
              playhead={position?.seconds ?? null}
              onSeek={seek}
            />
            {video.duration && siblings.length > 0 ? (
              <p className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-muted-foreground">
                <span className="inline-flex items-center gap-1.5">
                  <span aria-hidden="true" className="h-3 w-2 bg-primary" />
                  {t("ws.bench.thisClip")}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span aria-hidden="true" className="h-3 w-2 bg-tick" />
                  {t("ws.bench.others")}
                </span>
              </p>
            ) : null}
          </section>

          {siblings.length > 0 ? (
            <section aria-labelledby="bench-others">
              <h2 id="bench-others" className="mb-2 text-[15px] font-semibold">
                {t("ws.bench.others")}
              </h2>
              <ul className="divide-y divide-border rounded-md border border-border bg-surface">
                {siblings.map((other) => (
                  <li key={other.id}>
                    <Link
                      href={`/app/clips/${other.id}` as Route}
                      className="flex min-h-11 items-center gap-4 px-4 py-2.5 text-[14px] outline-none transition-colors duration-150 hover:bg-background focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
                    >
                      <ClipThumb url={posters.get(other.id)} className="w-8" />
                      <span className="min-w-0 flex-1 font-medium [overflow-wrap:anywhere]">
                        {other.title || t("clip.fallbackTitle", { index: other.idx + 1 })}
                      </span>
                      <span className="shrink-0 text-[13px] text-muted-foreground">
                        {formatLength(clipSeconds(other))}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <ButtonLink href={nav.back} variant="outline" onClick={leave}>
              <ChevronLeftIcon aria-hidden="true" />
              {t("ws.bench.back")}
            </ButtonLink>
            <p className="text-[13px] text-muted-foreground max-lg:hidden">{t("ws.bench.shortcuts")}</p>
          </div>
        </div>
      </main>
    </>
  );
}

function Step({
  href,
  label,
  shortcut,
  children,
}: {
  href: string | null;
  label: string;
  shortcut: string;
  children: React.ReactNode;
}) {
  const props = {
    variant: "outline" as const,
    size: "icon" as const,
    "aria-label": label,
    title: `${label} (${shortcut})`,
  };
  return href ? (
    <ButtonLink href={href} {...props}>
      {children}
    </ButtonLink>
  ) : (
    <Button disabled {...props}>
      {children}
    </Button>
  );
}
